"""低风险自动化编排与高风险保护管理器（AutomationManager，规范第九节）。

核心原则：
- 自动化不等于无条件修改：仅对低风险、可逆操作自动执行（Inbox 整理、Vault 刷新、定期 Notion 同步、
  定期 3-2-1 加密备份、每日/每周学习与项目复盘）。
- 高风险操作（重要个人记忆修改、批量删除、覆盖原始材料）一律拦截保护，进入审批队列并记录审计。
- 每次自动执行均记录状态、错误与恢复建议至 `automation_rules` 表。
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.audit import AuditManager
from app.core.config import AutomationConfig
from app.core.exceptions import ValidationError
from app.core.job_manager import BackgroundJobManager, JobStatus, JobType
from app.memory.reviews import ReviewService
from app.security.credentials import CredentialManager
from app.storage.database import DatabaseManager
from app.vault.vault_manager import VaultManager
from app.wiki.engine import LLMWikiEngine


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso() -> str:
    return _utc_now().isoformat()


class AutomationRuleRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    rule_id: str
    name: str
    rule_type: str
    enabled: bool
    interval_minutes: int
    risk_level: str = "low"
    config: dict[str, Any] = Field(default_factory=dict)
    last_run_at: str | None = None
    last_status: str = "never_run"
    last_error: str = ""
    updated_at: str


class AutomationTickReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    executed_rules: list[str] = Field(default_factory=list)
    skipped_rules: list[str] = Field(default_factory=list)
    failed_rules: dict[str, str] = Field(default_factory=dict)
    details: dict[str, Any] = Field(default_factory=dict)


SYNC_BACKUP_RULE_IDS: tuple[str, ...] = (
    "rule-vault-sync",
    "rule-notion-sync",
    "rule-encrypted-backup",
)


class AutomationManager:
    """管理低风险周期性自动化策略与异常恢复状态追踪。"""

    def __init__(
        self,
        config: AutomationConfig,
        db: DatabaseManager,
        wiki: LLMWikiEngine,
        vault: VaultManager,
        reviews: ReviewService,
        jobs: BackgroundJobManager,
        credentials: CredentialManager,
        audit: AuditManager,
        logger: logging.Logger | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._wiki = wiki
        self._vault = vault
        self._reviews = reviews
        self._jobs = jobs
        self._credentials = credentials
        self._audit = audit
        self._logger = logger or logging.getLogger("pmos.automation")
        self._ensure_default_rules()

    def _ensure_default_rules(self) -> None:
        with self._db.read_connection() as conn:
            tbl = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='automation_rules'"
            ).fetchone()
            if tbl is None:
                return
        now = _utc_iso()
        defaults = [
            (
                "rule-inbox-auto",
                "Inbox 自动知识整理",
                "inbox_auto_ingest",
                1 if self._config.auto_process_inbox else 0,
                15,
                "low",
                {"use_ai": True},
            ),
            (
                "rule-vault-sync",
                "Obsidian Vault 双向同步与主页刷新",
                "periodic_vault_sync",
                1,
                30,
                "low",
                {},
            ),
            (
                "rule-notion-sync",
                "定期 Notion 云端同步",
                "periodic_notion_sync",
                1,
                self._config.auto_notion_sync_interval_minutes,
                "low",
                {"full_sync": False},
            ),
            (
                "rule-encrypted-backup",
                "定期 3-2-1 加密备份与校验",
                "periodic_backup",
                1,
                self._config.auto_backup_interval_minutes,
                "low",
                {"verify_after_create": True},
            ),
            (
                "rule-daily-summary",
                "每日学习与项目自动总结",
                "periodic_review",
                1 if self._config.auto_daily_summary else 0,
                1440,
                "low",
                {"review_type": "daily"},
            ),
        ]

        def _seed(conn: sqlite3.Connection) -> None:
            for rid, name, rtype, enabled, interval, risk, cfg in defaults:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO automation_rules (
                        rule_id, name, rule_type, enabled, interval_minutes,
                        risk_level, config_json, last_status, last_error, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'never_run', '', ?)
                    """,
                    (rid, name, rtype, enabled, interval, risk, json.dumps(cfg), now),
                )

        self._db.write_transaction(_seed)

    @staticmethod
    def _row_to_rule(row: sqlite3.Row) -> AutomationRuleRecord:
        return AutomationRuleRecord(
            rule_id=row["rule_id"],
            name=row["name"],
            rule_type=row["rule_type"],
            enabled=bool(row["enabled"]),
            interval_minutes=int(row["interval_minutes"]),
            risk_level=row["risk_level"],
            config=json.loads(row["config_json"] or "{}"),
            last_run_at=row["last_run_at"],
            last_status=row["last_status"],
            last_error=row["last_error"] or "",
            updated_at=row["updated_at"],
        )

    def list_rules(self) -> list[AutomationRuleRecord]:
        with self._db.read_connection() as conn:
            tbl = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='automation_rules'"
            ).fetchone()
            if tbl is None:
                return []
            rows = conn.execute("SELECT * FROM automation_rules ORDER BY rule_id ASC").fetchall()
        return [self._row_to_rule(r) for r in rows]

    def set_rule_enabled(self, rule_id: str, enabled: bool, *, actor: str = "user") -> AutomationRuleRecord:
        now = _utc_iso()

        def _upd(conn: sqlite3.Connection) -> AutomationRuleRecord:
            conn.execute(
                "UPDATE automation_rules SET enabled = ?, updated_at = ? WHERE rule_id = ?",
                (1 if enabled else 0, now, rule_id),
            )
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="automation.toggle_rule",
                target_type="automation_rule",
                target_id=rule_id,
                details={"enabled": enabled},
            )
            row = conn.execute("SELECT * FROM automation_rules WHERE rule_id = ?", (rule_id,)).fetchone()
            assert row is not None
            return self._row_to_rule(row)

        return self._db.write_transaction(_upd)

    def update_rule_schedule(
        self,
        rule_id: str,
        *,
        enabled: bool | None = None,
        interval_minutes: int | None = None,
        actor: str = "user",
    ) -> AutomationRuleRecord:
        """持久化更新规则的启用状态与执行间隔（分钟）。"""
        if interval_minutes is not None and (interval_minutes < 5 or interval_minutes > 10080):
            raise ValidationError("自动化周期必须在 5 分钟至 7 天（10080 分钟）之间")
        now = _utc_iso()

        def _upd(conn: sqlite3.Connection) -> AutomationRuleRecord:
            row = conn.execute("SELECT * FROM automation_rules WHERE rule_id = ?", (rule_id,)).fetchone()
            if row is None:
                raise ValidationError(f"未找到自动化规则: {rule_id}")
            new_enabled = int(bool(enabled)) if enabled is not None else int(row["enabled"])
            new_interval = int(interval_minutes) if interval_minutes is not None else int(row["interval_minutes"])
            conn.execute(
                """
                UPDATE automation_rules
                SET enabled = ?, interval_minutes = ?, updated_at = ?
                WHERE rule_id = ?
                """,
                (new_enabled, new_interval, now, rule_id),
            )
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="automation.update_schedule",
                target_type="automation_rule",
                target_id=rule_id,
                details={"enabled": bool(new_enabled), "interval_minutes": new_interval},
            )
            refreshed = conn.execute("SELECT * FROM automation_rules WHERE rule_id = ?", (rule_id,)).fetchone()
            assert refreshed is not None
            return self._row_to_rule(refreshed)

        return self._db.write_transaction(_upd)

    def mark_rule_outcome(self, rule_id: str, status: str, error: str = "") -> None:
        """供后台任务处理器在真正执行完成或失败时回写规则结果。"""
        with self._db.read_connection() as conn:
            tbl = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='automation_rules'"
            ).fetchone()
            if tbl is None:
                return
        self._record_rule_outcome(rule_id, status, error)

    def _has_active_job(self, job_type: JobType) -> bool:
        recent = self._jobs.list_jobs(job_type=job_type, limit=15)
        return any(
            j.status in (JobStatus.PENDING, JobStatus.RUNNING, JobStatus.RETRY_SCHEDULED)
            for j in recent
        )

    def _record_rule_outcome(self, rule_id: str, status: str, error: str = "") -> None:
        now = _utc_iso()
        self._db.write_transaction(
            lambda conn: conn.execute(
                """
                UPDATE automation_rules
                SET last_run_at = ?, last_status = ?, last_error = ?, updated_at = ?
                WHERE rule_id = ?
                """,
                (now, status, error[:500], now, rule_id),
            )
        )

    def _is_due(self, rule: AutomationRuleRecord, *, force: bool = False) -> bool:
        if not rule.enabled:
            return False
        if force or not rule.last_run_at:
            return True
        try:
            last_dt = datetime.fromisoformat(rule.last_run_at)
            return _utc_now() >= last_dt + timedelta(minutes=rule.interval_minutes)
        except ValueError:
            return True

    def run_rule(
        self,
        rule: AutomationRuleRecord,
        *,
        actor: str = "automation",
        via_job_queue: bool = False,
    ) -> dict[str, Any]:
        """执行单条低风险可逆自动化规则并记录状态。"""
        if rule.risk_level != "low" and self._config.protect_high_risk_operations:
            raise RuntimeError(f"安全护栏已拒绝自动执行高风险规则: {rule.rule_id}")

        try:
            if rule.rule_type == "inbox_auto_ingest":
                res = self._wiki.process_inbox(
                    use_ai=bool(rule.config.get("use_ai", True)),
                    actor=actor,
                )
            elif rule.rule_type == "periodic_vault_sync":
                if via_job_queue:
                    if self._has_active_job(JobType.VAULT_SYNC):
                        return {"status": "already_running"}
                    job = self._jobs.submit_job(
                        JobType.VAULT_SYNC,
                        payload={"actor": actor},
                        actor=actor,
                    )
                    res = {"job_id": job.id, "status": job.status.value}
                else:
                    back = self._vault.sync_from_vault(actor="obsidian_auto")
                    exp = self._vault.sync_all_to_vault()
                    res = {
                        **back.model_dump(),
                        "conflict_paths": sorted(set(back.conflict_paths) | set(exp.conflict_paths)),
                        "conflicts_detected": len(set(back.conflict_paths) | set(exp.conflict_paths)),
                        "exported_knowledge": exp.exported_knowledge,
                        "exported_memories": exp.exported_memories,
                        "exported_projects": exp.exported_projects,
                        "exported_people": exp.exported_people,
                    }
            elif rule.rule_type == "periodic_notion_sync":
                if not self._credentials.has_credential("notion"):
                    self._record_rule_outcome(rule.rule_id, "skipped_no_token", "未配置 Notion Token，已跳过")
                    return {"status": "skipped_no_token"}
                if self._has_active_job(JobType.NOTION_SYNC):
                    return {"status": "already_running"}
                job = self._jobs.submit_job(
                    JobType.NOTION_SYNC,
                    payload={"full_sync": False, "actor": actor},
                    actor=actor,
                )
                res = {"job_id": job.id, "status": job.status.value}
            elif rule.rule_type == "periodic_backup":
                if self._has_active_job(JobType.BACKUP):
                    return {"status": "already_running"}
                job = self._jobs.submit_job(
                    JobType.BACKUP,
                    payload={"verify_after_create": True, "actor": actor, "encrypt": True},
                    actor=actor,
                )
                res = {"job_id": job.id, "status": job.status.value}
            elif rule.rule_type == "periodic_review":
                rtype = str(rule.config.get("review_type", "daily"))
                rep = (
                    self._reviews.generate_weekly_review(actor=actor)
                    if rtype == "weekly"
                    else self._reviews.generate_daily_summary(actor=actor)
                )
                vpath = self._vault.write_review_note(rep)
                res = {"review_id": rep.id, "vault_note_path": vpath}
            else:
                res = {"status": "unknown_rule_type"}

            status_label = "queued" if (via_job_queue and "job_id" in res) else "ok"
            self._record_rule_outcome(rule.rule_id, status_label, "")
            self._audit.record(
                actor=actor,
                action="automation.rule_executed",
                target_type="automation_rule",
                target_id=rule.rule_id,
                details={"rule_type": rule.rule_type, "via_job_queue": via_job_queue},
            )
            return res
        except Exception as exc:  # noqa: BLE001
            self._record_rule_outcome(rule.rule_id, "error", str(exc))
            self._logger.error(
                "自动化规则执行异常（已记录以供排查恢复）",
                extra={"rule_id": rule.rule_id, "error": str(exc)},
            )
            raise

    def get_sync_backup_suite(self) -> dict[str, Any]:
        """返回 Obsidian / Notion / D 盘加密备份三端自动同步套件的聚合状态。"""
        rules_by_id = {r.rule_id: r for r in self.list_rules()}
        job_map = {
            "rule-vault-sync": JobType.VAULT_SYNC,
            "rule-notion-sync": JobType.NOTION_SYNC,
            "rule-encrypted-backup": JobType.BACKUP,
        }
        items: list[dict[str, Any]] = []
        for rid in SYNC_BACKUP_RULE_IDS:
            rule = rules_by_id.get(rid)
            if rule is None:
                continue
            next_due: str | None = None
            if rule.enabled:
                if rule.last_run_at:
                    try:
                        next_due = (
                            datetime.fromisoformat(rule.last_run_at) + timedelta(minutes=rule.interval_minutes)
                        ).isoformat()
                    except ValueError:
                        next_due = None
                else:
                    next_due = _utc_iso()
            jtype = job_map[rid]
            cred_ready = True if rid != "rule-notion-sync" else self._credentials.has_credential("notion")
            items.append(
                {
                    "rule_id": rule.rule_id,
                    "name": rule.name,
                    "rule_type": rule.rule_type,
                    "enabled": rule.enabled,
                    "interval_minutes": rule.interval_minutes,
                    "last_run_at": rule.last_run_at,
                    "next_due_at": next_due,
                    "is_due": self._is_due(rule),
                    "last_status": rule.last_status,
                    "last_error": rule.last_error,
                    "active_job_running": self._has_active_job(jtype),
                    "credential_ready": cred_ready,
                }
            )
        return {
            "automation_enabled": self._config.enabled,
            "any_enabled": any(i["enabled"] for i in items),
            "items": items,
        }

    def run_sync_backup_suite(
        self,
        *,
        include_obsidian: bool = True,
        include_notion: bool = True,
        include_backup: bool = True,
        via_job_queue: bool = True,
        actor: str = "user",
    ) -> dict[str, Any]:
        """一键按需执行或排队 Obsidian + Notion + D 盘加密备份。"""
        rules_by_id = {r.rule_id: r for r in self.list_rules()}
        selected: list[str] = []
        if include_obsidian:
            selected.append("rule-vault-sync")
        if include_notion:
            selected.append("rule-notion-sync")
        if include_backup:
            selected.append("rule-encrypted-backup")

        results: dict[str, Any] = {}
        errors: dict[str, str] = {}
        for rid in selected:
            rule = rules_by_id.get(rid)
            if rule is None:
                continue
            try:
                results[rid] = self.run_rule(rule, actor=actor, via_job_queue=via_job_queue)
            except Exception as exc:  # noqa: BLE001
                errors[rid] = str(exc)
        return {"results": results, "errors": errors}

    def poll_due_sync_and_backup(self, *, actor: str = "auto_scheduler") -> AutomationTickReport:
        """供桌面端/后台低频定时器轮询：仅对三端同步备份中已启用且到期的规则提交异步后台任务。"""
        if not self._config.enabled:
            return AutomationTickReport(skipped_rules=list(SYNC_BACKUP_RULE_IDS))
        rules_by_id = {r.rule_id: r for r in self.list_rules()}
        executed: list[str] = []
        skipped: list[str] = []
        failed: dict[str, str] = {}
        details: dict[str, Any] = {}
        for rid in SYNC_BACKUP_RULE_IDS:
            rule = rules_by_id.get(rid)
            if rule is None or not self._is_due(rule):
                skipped.append(rid)
                continue
            try:
                res = self.run_rule(rule, actor=actor, via_job_queue=True)
                details[rid] = res
                if res.get("status") in ("already_running", "skipped_no_token"):
                    skipped.append(rid)
                else:
                    executed.append(rid)
            except Exception as exc:  # noqa: BLE001
                failed[rid] = str(exc)
        return AutomationTickReport(
            executed_rules=executed,
            skipped_rules=skipped,
            failed_rules=failed,
            details=details,
        )

    def run_due_rules(self, *, force_all: bool = False, actor: str = "automation") -> AutomationTickReport:
        if not self._config.enabled and not force_all:
            return AutomationTickReport(skipped_rules=[r.rule_id for r in self.list_rules()])
        executed: list[str] = []
        skipped: list[str] = []
        failed: dict[str, str] = {}
        details: dict[str, Any] = {}
        for rule in self.list_rules():
            if not self._is_due(rule, force=force_all):
                skipped.append(rule.rule_id)
                continue
            try:
                details[rule.rule_id] = self.run_rule(rule, actor=actor)
                executed.append(rule.rule_id)
            except Exception as exc:  # noqa: BLE001
                failed[rule.rule_id] = str(exc)
        return AutomationTickReport(
            executed_rules=executed,
            skipped_rules=skipped,
            failed_rules=failed,
            details=details,
        )
