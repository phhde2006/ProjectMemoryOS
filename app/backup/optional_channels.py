"""可选同步渠道的计划与队列校验。旧开关和手动执行都不能授予定时权限。"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta

from app.core.job_manager import JobCancelledError, JobType

VAULT = "rule-vault-sync"
NOTION = "rule-notion-sync"
LOCAL = "rule-encrypted-backup"
CHANNELS = {
    VAULT: ("periodic_vault_sync", JobType.VAULT_SYNC),
    NOTION: ("periodic_notion_sync", JobType.NOTION_SYNC),
    LOCAL: ("periodic_backup", JobType.BACKUP),
}


def clear_plan(config: dict) -> None:
    for key in ("desktop_plan_id", "desktop_approved_at", "desktop_scope"):
        config.pop(key, None)


def added(rule) -> bool:
    return (rule.rule_id in CHANNELS and CHANNELS[rule.rule_id][0] == rule.rule_type
            and rule.config.get("desktop_added") is True)


def next_due(rule) -> datetime | None:
    """历史 enabled 位不能单独生效，首次执行至少等待一个完整周期。"""
    plan = rule.config.get("desktop_plan_id")
    if (not added(rule) or not rule.enabled or not isinstance(plan, str)
            or not re.fullmatch("[a-f0-9]{32}", plan) or not 5 <= rule.interval_minutes <= 10080):
        return None
    try:
        start = datetime.fromisoformat(rule.config["desktop_approved_at"])
        if not start.tzinfo:
            return None
        if rule.last_run_at:
            start = max(start, datetime.fromisoformat(rule.last_run_at))
        return start + timedelta(minutes=rule.interval_minutes)
    except (KeyError, ValueError, TypeError, OverflowError):
        return None


def scope(rt) -> dict:
    # 与云端备份共用同一份版本和范围。这里只读本库偏好，不初始化任何远端连接。
    from app.backup.drive_workflow import scope_of

    return scope_of(rt)


def scope_changed(rt, rule) -> bool:
    from app.backup.drive_workflow import matches_scope

    if rule.rule_id != LOCAL or next_due(rule) is None:
        return False
    approved = rule.config.get("desktop_scope")
    if not isinstance(approved, dict) or rt is None:
        return True
    return not matches_scope(approved, scope(rt))


def notion_databases_ready(rt) -> bool:
    """只核对本机登记，建库须由用户另行确认。"""
    from app.notion.schemas import NotionEntityType

    if rt is None:
        return False
    databases = rt.notion_sync.get_registered_databases()
    return all(isinstance(databases.get(kind), str) and databases[kind].strip() for kind in NotionEntityType)


def scheduled_payload(rule, actor: str) -> dict:
    payload = dict(actor=actor, rule_id=rule.rule_id, automatic=True, desktop_plan_id=rule.config["desktop_plan_id"])
    if rule.rule_id == NOTION:
        payload["full_sync"] = False
    elif rule.rule_id == LOCAL:
        approved = rule.config["desktop_scope"]
        payload.update(encrypt=True, verify_after_create=True, primary_only=True, include_configs=False,
                       include_cas=approved["include_cas"], include_inbox=approved["include_inbox"],
                       backup_scope_rev=approved["backup_scope_rev"])
        # 旧计划沿用原任务摘要；新计划明确记录授权范围。
        if "include_private_identity" in approved:
            payload["include_private_identity"] = approved["include_private_identity"]
    return payload


def digest(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def check_job(rt, rule_id: str, payload: dict, ctx) -> None:
    """在执行前复核计划和最初入队的任务。复制任务、换计划或撤销后均不能继续。"""
    from app.backup.drive_workflow import reject_retired_schedule

    ctx.raise_if_cancelled()
    with rt.db.read_snapshot():
        queued = rt.db.query_one(
            """SELECT details FROM audit_logs WHERE action='automation.channel_queued'
               AND target_type='job' AND target_id=? LIMIT 1""", (ctx.job_id,),
        )
        if not queued and "desktop_plan_id" not in payload and "automatic" not in payload:
            reject_retired_schedule(payload)
            if rule_id == NOTION and payload.get("rule_id") == NOTION:
                if not any(r.rule_id == NOTION and added(r) for r in rt.automation.list_rules()):
                    raise JobCancelledError("Notion 已从设置移除，未执行此任务")
            return
        rule = next((r for r in rt.automation.list_rules() if r.rule_id == rule_id), None)
        if (not queued or not rule or not rt.config.settings.automation.enabled or next_due(rule) is None
                or rule.risk_level != "low" or scope_changed(rt, rule)):
            raise JobCancelledError("同步渠道已移除、暂停或范围已变化，未执行此计划")
        try:
            expected = json.loads(queued["details"])["plan_hash"]
        except (KeyError, TypeError, ValueError):
            expected = None
        if expected != digest(payload) or expected != digest(scheduled_payload(rule, payload.get("actor"))):
            raise JobCancelledError("同步授权已变化，未执行原计划")


def is_local_backup(payload: dict) -> bool:
    # 旧的手动套件没有 rule_id；它的本机备份同样不得写入历史镜像目录。
    return payload.get("rule_id") == LOCAL or (
        payload.get("verify_after_create") is True and payload.get("encrypt") is True
        and set(payload) <= {"actor", "verify_after_create", "encrypt", "include_inbox", "scope_once"}
    )
