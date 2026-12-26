"""低风险自动化编排与高风险保护管理器（AutomationManager，规范第九节）。

核心原则：
- 保留手动兼容接口。可选的同步与本地备份需要单独添加、确认后才会参与定时调度。
- 高风险操作（重要个人记忆修改、批量删除、覆盖原始材料）一律拦截保护，进入审批队列并记录审计。
- 每次自动执行均记录状态、错误与恢复建议至 `automation_rules` 表。
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.backup import optional_channels as channels
from app.core.audit import AuditManager
from app.core.config import AutomationConfig
from app.core.exceptions import ValidationError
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


DRIVE_RULE = "rule-google-drive"
SYNC_BACKUP_RULE_IDS = tuple(channels.CHANNELS)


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
        drive_runtime: Any = None,
    ) -> None:
        self._config = config
        self._db = db
        self._wiki = wiki
        self._vault = vault
        self._reviews = reviews
        self._jobs = jobs
        self._credentials = credentials
        self._audit = audit
        self._drive_runtime = drive_runtime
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
                0,
                30,
                "low",
                {},
            ),
            (
                "rule-notion-sync",
                "定期 Notion 云端同步",
                "periodic_notion_sync",
                0,
                self._config.auto_notion_sync_interval_minutes,
                "low",
                {"full_sync": False},
            ),
            (
                "rule-encrypted-backup",
                "定期 3-2-1 加密备份与校验",
                "periodic_backup",
                0,
                self._config.auto_backup_interval_minutes,
                "low",
                {"verify_after_create": True},
            ),
            (DRIVE_RULE, "Google 云端硬盘", "periodic_google_drive", 0, 1440, "low", {}),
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

    def _channel(self, conn: sqlite3.Connection, rule_id: str) -> AutomationRuleRecord:
        if not isinstance(rule_id, str) or rule_id not in channels.CHANNELS:
            raise ValidationError("不支持的同步或备份渠道")
        row = conn.execute("SELECT * FROM automation_rules WHERE rule_id=?", (rule_id,)).fetchone()
        if not row or row["rule_type"] != channels.CHANNELS[rule_id][0]:
            raise ValidationError("本机未找到对应的同步或备份规则")
        return self._row_to_rule(row)

    def _save_channel(self, conn, rule, config, enabled, interval, actor, action):
        conn.execute(
            """UPDATE automation_rules SET enabled=?, interval_minutes=?, config_json=?, updated_at=?
               WHERE rule_id=?""",
            (int(enabled), interval, json.dumps(config, ensure_ascii=False), _utc_iso(), rule.rule_id),
        )
        self._audit.record_in_tx(
            conn, actor=actor, action=action, target_type="automation_rule", target_id=rule.rule_id,
            details=dict(added=config.get("desktop_added") is True, enabled=enabled, interval_minutes=interval),
        )
        return self._channel(conn, rule.rule_id)

    def set_channel_added(self, rule_id: str, added: bool, *, actor: str = "user") -> AutomationRuleRecord:
        """添加与授权分离。重复添加不打断有效计划，移除时一并清理残留的旧开关。"""
        if type(added) is not bool:
            raise ValidationError("渠道的添加状态必须是布尔值")

        def change(conn):
            rule = self._channel(conn, rule_id)
            if added and channels.added(rule):
                return rule
            config = dict(rule.config)
            channels.clear_plan(config)
            if (not added and not rule.enabled and config == rule.config
                    and config.get("desktop_added", False) is False):
                return rule
            config["desktop_added"] = added
            return self._save_channel(conn, rule, config, False, rule.interval_minutes,
                                      actor, "automation.channel_added")

        return self._db.atomic(change)

    def configure_channel(
        self, rule_id: str, *, enabled: bool | None = None, interval_minutes: int | None = None,
        actor: str = "user",
    ) -> AutomationRuleRecord:
        """仅本人已添加的渠道可以获得一份新的定时计划，变更周期后重新计时。"""
        if enabled is not None and type(enabled) is not bool:
            raise ValidationError("自动开关必须是布尔值")
        if interval_minutes is not None and (type(interval_minutes) is not int or not 5 <= interval_minutes <= 10080):
            raise ValidationError("自动化周期必须在 5 分钟至 7 天（10080 分钟）之间")

        def change(conn):
            rule = self._channel(conn, rule_id)
            if not channels.added(rule):
                raise ValidationError("请先在设置中添加此渠道")
            interval = rule.interval_minutes if interval_minutes is None else interval_minutes
            active = channels.next_due(rule) is not None
            requested = active if enabled is None else enabled
            if enabled is True and (not self._config.enabled or rule.risk_level != "low"):
                raise ValidationError("当前后台设置不允许启用此计划")
            if requested and not 5 <= interval <= 10080:
                raise ValidationError("请先设置有效的执行周期")
            config = dict(rule.config)
            if not requested:
                channels.clear_plan(config)
            elif (not active or interval != rule.interval_minutes
                  or (enabled is True and channels.scope_changed(self._drive_runtime, rule))):
                config.update(desktop_plan_id=uuid.uuid4().hex, desktop_approved_at=_utc_iso())
                if rule_id == channels.LOCAL and enabled is True:
                    if self._drive_runtime is None:
                        raise ValidationError("无法核对本地备份范围")
                    config["desktop_scope"] = channels.scope(self._drive_runtime)
            if config == rule.config and requested == rule.enabled and interval == rule.interval_minutes:
                return rule
            return self._save_channel(conn, rule, config, requested, interval, actor, "automation.channel_schedule")

        return self._db.atomic(change)

    def set_rule_enabled(self, rule_id: str, enabled: bool, *, actor: str = "user") -> AutomationRuleRecord:
        if rule_id == DRIVE_RULE:
            raise ValidationError("请在同步页确认 Google 云端硬盘授权、范围和频率")
        if rule_id in SYNC_BACKUP_RULE_IDS:
            return self.update_rule_schedule(rule_id, enabled=enabled, actor=actor)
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
        if rule_id == DRIVE_RULE:
            raise ValidationError("请在同步页确认 Google 云端硬盘授权、范围和频率")
        if interval_minutes is not None and (interval_minutes < 5 or interval_minutes > 10080):
            raise ValidationError("自动化周期必须在 5 分钟至 7 天（10080 分钟）之间")
        now = _utc_iso()

        def _upd(conn: sqlite3.Connection) -> AutomationRuleRecord:
            row = conn.execute("SELECT * FROM automation_rules WHERE rule_id = ?", (rule_id,)).fetchone()
            if row is None:
                raise ValidationError(f"未找到自动化规则: {rule_id}")
            new_enabled = int(bool(enabled)) if enabled is not None else int(row["enabled"])
            new_interval = int(interval_minutes) if interval_minutes is not None else int(row["interval_minutes"])
            # 经典接口仍可保留原始开关值，但不能添加渠道、签发计划或恢复旧的自动授权。
            if rule_id in SYNC_BACKUP_RULE_IDS:
                rule = self._row_to_rule(row)
                config = dict(rule.config)
                if not new_enabled or not rule.enabled or new_interval != rule.interval_minutes:
                    channels.clear_plan(config)
                return self._save_channel(conn, rule, config, bool(new_enabled), new_interval,
                                          actor, "automation.update_schedule")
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

    def mark_notion_unavailable(self, plan_id: str | None, status: str, error: str) -> None:
        """不可用的自动计划不应继续外发。先核对编号，避免旧任务停掉用户刚确认的新计划。"""
        if not plan_id:
            self.mark_rule_outcome(channels.NOTION, status, error)
            return

        def pause(conn):
            current = self._channel(conn, channels.NOTION)
            if current.config.get("desktop_plan_id") != plan_id:
                return
            config = dict(current.config)
            channels.clear_plan(config)
            self._save_channel(conn, current, config, False, current.interval_minutes,
                               "automation", "automation.notion_paused")
            self._record_rule_outcome(channels.NOTION, status, error)

        self._db.atomic(pause)

    def _has_active_job(self, job_type: JobType) -> bool:
        # 不能只检查最近若干条，长时间运行的备份可能已被更晚的已取消任务挤出列表。
        return self._db.query_one(
            """SELECT 1 FROM jobs WHERE job_type=?
               AND status IN ('pending','running','retry_scheduled') LIMIT 1""", (job_type.value,),
        ) is not None

    def _submit_manual(self, job_type, payload, actor):
        # 手动和定时共用同一个写事务队列，避免同时检查都为空后各入队一份。
        def queue(conn):
            if self._has_active_job(job_type):
                return None
            return self._jobs.submit_job(job_type, payload=payload, actor=actor)

        return self._db.atomic(queue)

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
        if rule.rule_id in SYNC_BACKUP_RULE_IDS:
            due = channels.next_due(rule)
            return bool(self._config.enabled and rule.risk_level == "low" and due and _utc_now() >= due
                        and not channels.scope_changed(self._drive_runtime, rule))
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
        include_inbox_once: bool | None = None,
        confirmed_inbox_scope: bool | None = None,
    ) -> dict[str, Any]:
        """执行单条低风险可逆自动化规则并记录状态。"""
        if (rule.rule_id in SYNC_BACKUP_RULE_IDS or rule.rule_type in (
                "periodic_vault_sync", "periodic_notion_sync", "periodic_backup"
        )) and actor in {"auto_scheduler", "desktop_auto", "automation", "scheduler"}:
            raise ValidationError("旧版自动同步计划已停用")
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
                    job = self._submit_manual(
                        JobType.VAULT_SYNC,
                        payload={"actor": actor, "rule_id": rule.rule_id},
                        actor=actor,
                    )
                    if job is None:
                        return {"status": "already_running"}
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
                payload = {"full_sync": False, "actor": actor}
                if channels.added(rule):
                    if not channels.notion_databases_ready(self._drive_runtime):
                        self._record_rule_outcome(rule.rule_id, "error", "请先在设置中完成 Notion 六库初始化")
                        return {"status": "error"}
                    payload["rule_id"] = rule.rule_id
                job = self._submit_manual(JobType.NOTION_SYNC, payload, actor)
                if job is None:
                    return {"status": "already_running"}
                res = {"job_id": job.id, "status": job.status.value}
            elif rule.rule_type == "periodic_backup":
                # 工作台已确认的范围随本次任务保存，避免排队期间的设置变化影响已确认范围。
                payload = {"verify_after_create": True, "actor": actor, "encrypt": True}
                if channels.added(rule) or include_inbox_once is not None or confirmed_inbox_scope is not None:
                    if self._drive_runtime is None:
                        raise ValidationError("无法核对本机备份范围")
                    payload.update(channels.scope(self._drive_runtime), rule_id=rule.rule_id, primary_only=True)
                if include_inbox_once is not None:
                    payload.update(include_inbox=include_inbox_once, scope_once=True)
                elif confirmed_inbox_scope is not None:
                    payload.update(include_inbox=confirmed_inbox_scope)
                job = self._submit_manual(JobType.BACKUP, payload, actor)
                if job is None:
                    return {"status": "already_running"}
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
        """返回三个可选渠道的有效计划。旧的 enabled 位不能独自恢复自动任务。"""
        rules_by_id = {r.rule_id: r for r in self.list_rules()}
        items: list[dict[str, Any]] = []
        for rid in SYNC_BACKUP_RULE_IDS:
            rule = rules_by_id.get(rid)
            if rule is None:
                continue
            added = channels.added(rule)
            due = channels.next_due(rule)
            enabled = due is not None
            changed = channels.scope_changed(self._drive_runtime, rule)
            if changed or not self._config.enabled or rule.risk_level != "low":
                due = None
            jtype = channels.CHANNELS[rid][1]
            cred_ready = rid != channels.NOTION or (added and self._credentials.has_credential("notion"))
            items.append(
                {
                    "rule_id": rule.rule_id,
                    "name": rule.name,
                    "rule_type": rule.rule_type,
                    "added": added,
                    "enabled": enabled,
                    "scope_changed": changed,
                    "interval_minutes": rule.interval_minutes,
                    "last_run_at": rule.last_run_at,
                    "next_due_at": due.isoformat() if due else None,
                    "is_due": due is not None and _utc_now() >= due,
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
        include_inbox_once: bool | None = None,
        confirmed_inbox_scope: bool | None = None,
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
                scope = {}
                if rid == "rule-encrypted-backup":
                    if include_inbox_once is not None:
                        scope["include_inbox_once"] = include_inbox_once
                    elif confirmed_inbox_scope is not None:
                        scope["confirmed_inbox_scope"] = confirmed_inbox_scope
                results[rid] = self.run_rule(rule, actor=actor, via_job_queue=via_job_queue, **scope)
            except Exception as exc:  # noqa: BLE001
                errors[rid] = str(exc)
        return {"results": results, "errors": errors}

    def _submit_channel(self, rule, actor):
        if not self._is_due(rule):
            return None
        rid = rule.rule_id
        ready = rid != channels.NOTION or self._credentials.has_credential("notion")
        job_type = channels.CHANNELS[rid][1]

        def queue(conn):
            # 再次读取同一写事务中的计划。两个巡检同时到达时，只有一个可以签发任务。
            current = self._channel(conn, rid)
            if (not self._is_due(current)
                    or current.config["desktop_plan_id"] != rule.config["desktop_plan_id"]):
                return None
            if self._has_active_job(job_type):
                return None
            if not ready:
                self.mark_notion_unavailable(current.config["desktop_plan_id"], "skipped_no_token",
                                             "未配置 Notion 凭据，已暂停自动同步")
                return None
            if rid == channels.NOTION and not channels.notion_databases_ready(self._drive_runtime):
                self.mark_notion_unavailable(current.config["desktop_plan_id"], "error",
                                             "请完成 Notion 六库初始化后重新启用自动同步")
                return None
            payload = channels.scheduled_payload(current, actor)
            job = self._jobs.submit_job(job_type, payload, actor=actor, max_retries=0)
            if job.payload != payload:
                raise ValidationError("该渠道已有其他任务")
            self._audit.record_in_tx(
                conn, actor=actor, action="automation.channel_queued", target_type="job", target_id=job.id,
                details={"rule_id": rid, "plan_hash": channels.digest(payload)},
            )
            self._record_rule_outcome(rid, "queued")
            return job

        return self._db.atomic(queue)

    def poll_due_sync_and_backup(self, *, actor: str = "auto_scheduler") -> AutomationTickReport:
        """逐渠道独立调度，仅执行已添加、已确认并到期的计划。"""
        from app.backup.drive_workflow import submit_due

        report = AutomationTickReport()
        rules = {r.rule_id: r for r in self.list_rules()}
        for rid in (DRIVE_RULE, *SYNC_BACKUP_RULE_IDS):
            if not self._config.enabled or rid not in rules or (rid == DRIVE_RULE and self._drive_runtime is None):
                report.skipped_rules.append(rid)
                continue
            try:
                job = (submit_due(self._drive_runtime, actor=actor) if rid == DRIVE_RULE
                       else self._submit_channel(rules[rid], actor))
                if job:
                    report.executed_rules.append(rid)
                    report.details[rid] = {"job_id": job.id, "status": job.status.value}
                else:
                    report.skipped_rules.append(rid)
            except Exception:
                report.failed_rules[rid] = ("未能提交云端备份，请检查连接和计划" if rid == DRIVE_RULE
                                            else "未能提交计划，请检查当前渠道的设置")
        return report

    def run_due_rules(self, *, force_all: bool = False, actor: str = "automation") -> AutomationTickReport:
        if not self._config.enabled and not force_all:
            return AutomationTickReport(skipped_rules=[r.rule_id for r in self.list_rules()])
        # 强制巡检只能影响其他普通规则，不能跳过同步与备份的授权、周期和范围检查。
        report = self.poll_due_sync_and_backup(actor=actor)
        for rule in self.list_rules():
            if rule.rule_id == DRIVE_RULE or rule.rule_id in SYNC_BACKUP_RULE_IDS:
                continue
            if (rule.rule_type in ("periodic_vault_sync", "periodic_notion_sync", "periodic_backup")
                    or not self._is_due(rule, force=force_all)):
                report.skipped_rules.append(rule.rule_id)
                continue
            try:
                report.details[rule.rule_id] = self.run_rule(rule, actor=actor)
                report.executed_rules.append(rule.rule_id)
            except Exception as exc:  # noqa: BLE001
                report.failed_rules[rule.rule_id] = str(exc)
        return report
