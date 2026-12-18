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
from app.core.job_manager import BackgroundJobManager, JobType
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

    def run_rule(self, rule: AutomationRuleRecord, *, actor: str = "automation") -> dict[str, Any]:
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
                back = self._vault.sync_from_vault(actor="obsidian_auto")
                self._vault.refresh_knowledge_map()
                self._vault.refresh_homepage()
                res = back.model_dump()
            elif rule.rule_type == "periodic_notion_sync":
                if not self._credentials.has_credential("notion"):
                    self._record_rule_outcome(rule.rule_id, "skipped_no_token", "未配置 Notion Token，已跳过")
                    return {"status": "skipped_no_token"}
                job = self._jobs.submit_job(
                    JobType.NOTION_SYNC,
                    payload={"full_sync": False, "actor": actor},
                    actor=actor,
                )
                res = {"job_id": job.id, "status": job.status.value}
            elif rule.rule_type == "periodic_backup":
                job = self._jobs.submit_job(
                    JobType.BACKUP,
                    payload={"verify_after_create": True, "actor": actor},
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

            self._record_rule_outcome(rule.rule_id, "ok", "")
            self._audit.record(
                actor=actor,
                action="automation.rule_executed",
                target_type="automation_rule",
                target_id=rule.rule_id,
                details={"rule_type": rule.rule_type},
            )
            return res
        except Exception as exc:  # noqa: BLE001
            self._record_rule_outcome(rule.rule_id, "error", str(exc))
            self._logger.error(
                "自动化规则执行异常（已记录以供排查恢复）",
                extra={"rule_id": rule.rule_id, "error": str(exc)},
            )
            raise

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
