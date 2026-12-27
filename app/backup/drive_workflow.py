"""Google 云端硬盘的备份编排。传输层只接收已经登记并校验通过的密文归档编号。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import uuid

from app.backup.google_drive import DriveError, failure_message
from app.core.job_manager import JobCancelledError, JobStatus, JobType, NonRetryableJobError
from app.security.private_identity import has_private_identity

RULE = "rule-google-drive"
TARGET = "google_drive"


class DriveBlocked(Exception):
    """工作台只能显示这里明确给出的本机原因，不转发外部错误及凭据。"""


def reject_retired_schedule(payload):
    """旧任务记录保留。上次退出时尚未执行的后台定时任务不得在重启后外发。"""
    if payload.get("actor") in {"auto_scheduler", "desktop_auto", "automation", "scheduler"}:
        raise JobCancelledError("旧版自动同步计划已停用，未执行此任务")


def local_status(rt):
    """只检查本机授权状态。这里不能触发下载、授权或远端探测。"""
    try:
        from app.backup import google_drive
        status = google_drive.status(rt)
        marker = status.get("connection_id")
        available = status.get("available") is True
        connected = bool(available and status.get("connected") is True and isinstance(marker, str) and marker)
        return dict(available=available, connected=connected,
                    connection_id=marker if connected else "",
                    reason="已保存本机授权，备份时将检查远端连接" if connected else
                    "尚未授权 Google 云端硬盘" if available else "请先安装或修复网盘传输组件，再连接 Google 云端硬盘")
    except Exception:
        return dict(available=False, connected=False, connection_id="", reason="本机授权状态暂时无法读取")


def rule_of(rt):
    return next((r for r in rt.automation.list_rules() if r.rule_id == RULE), None)


def scope_of(rt):
    row = rt.db.query_one("SELECT rev FROM entity_versions WHERE kind='backup_scope' AND id='inbox'")
    return dict(backup_scope_rev=row["rev"] if row else 1, include_inbox=bool(rt.backups.include_inbox),
                include_private_identity=has_private_identity(rt.config),
                include_cas=bool(rt.config.settings.backup.include_cas_assets), include_configs=False)


def matches_scope(approved, scope):
    # 历史计划未保存此字段，只能代表未授权加入个人资料。
    previous = {"include_private_identity": False, **approved}
    return all(type(previous.get(k)) is type(v) and previous[k] == v for k, v in scope.items())


def matches(rule, status, scope):
    return bool(rule and rule.enabled and status["connected"] and rule.config.get("plan_id")
                and rule.config.get("connection_id") == status["connection_id"]
                and matches_scope(rule.config, scope))


def next_due(rule):
    """首次启用从确认时间开始计算，避免授权刚完成即触发无人值守上传。"""
    if not rule or not rule.enabled:
        return None
    try:
        start = datetime.fromisoformat(rule.config["approved_at"])
        if rule.last_run_at:
            start = max(start, datetime.fromisoformat(rule.last_run_at))
        if not start.tzinfo:
            return None
        return start + timedelta(minutes=rule.interval_minutes)
    except (KeyError, ValueError, TypeError, OverflowError):
        return None


def configure(rt, *, enabled, interval_minutes, backup_scope_rev):
    status = local_status(rt)
    scope = scope_of(rt)
    if scope["backup_scope_rev"] != backup_scope_rev:
        raise DriveBlocked("备份范围有变化，请重新核对")
    if enabled and not (status["connected"] and rt.config.settings.automation.enabled):
        raise DriveBlocked("请先连接 Google 云端硬盘并启用后台任务")
    if type(enabled) is not bool or type(interval_minutes) is not int or not 60 <= interval_minutes <= 10080:
        raise DriveBlocked("自动备份间隔须在 1 小时至 7 天之间")
    stamp = datetime.now(timezone.utc).isoformat()
    config = dict(**scope, connection_id=status["connection_id"], plan_id=uuid.uuid4().hex,
                  approved_at=stamp) if enabled else {}

    def update(conn):
        changed = conn.execute(
            """UPDATE automation_rules SET enabled=?,interval_minutes=?,config_json=?,updated_at=?
            WHERE rule_id=?""", (int(enabled), interval_minutes, json.dumps(config), stamp, RULE),
        )
        if changed.rowcount != 1:
            raise DriveBlocked("本机未找到 Google 云端硬盘计划")
        rt.audit.record_in_tx(conn, actor="user", action="drive.schedule", target_type="automation_rule",
                              target_id=RULE, details=dict(enabled=enabled, interval_minutes=interval_minutes,
                                                           include_inbox=scope["include_inbox"],
                                                           include_private_identity=scope["include_private_identity"],
                                                           include_cas=scope["include_cas"]))

    rt.db.atomic(update)


def _digest(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def repair_source(rt, job_id, connection_id):
    """只允许核对当前连接下已确认、已校验、传输失败的原任务，不接受客户端提供的路径。"""
    original = rt.jobs.get_job(job_id)
    if (not original or original.job_type != JobType.BACKUP or original.status != JobStatus.FAILED
            or original.result.get("stage") != "upload_failed" or original.result.get("verified") is not True
            or not original.result.get("backup_id") or original.result.get("uploaded")
            or original.payload.get("destination") != TARGET or original.payload.get("retry_of")
            or not connection_id or original.payload.get("connection_id") != connection_id
            or original.payload.get("include_configs") is not False
            or not _approved(rt, original.payload, job_id)):
        raise DriveBlocked("只能补传当前网盘授权下已校验、上传未完成的原归档")
    rec = rt.backups.get_backup(original.result["backup_id"])
    if (not rec or not rec.encrypted or rec.status != "completed" or rec.verification_status != "verified"
            or rec.total_size_bytes != original.result.get("size_bytes")
            or rec.includes_inbox is not original.payload.get("include_inbox")
            or rec.includes_private_identity is not original.payload.get("include_private_identity", False)
            or rec.includes_private_identity is not original.result.get("includes_private_identity", False)
            or not rec.archive_sha256):
        raise DriveBlocked("原恢复点缺失或校验状态已变化，请检查本机备份")
    if rt.db.query_one("""SELECT 1 FROM audit_logs WHERE action='drive.uploaded'
                        AND target_type='backup' AND target_id=? LIMIT 1""", (rec.id,)):
        raise DriveBlocked("这份归档已经取得云端回执，无需再次补传")
    return original, rec


def submit(rt, *, actor, automatic=False, include_inbox_once=None, backup_scope_rev=None, retry_of=None):
    """提交和本机确认凭据在同一事务中落地，普通任务入口不能伪造云端传输授权。"""
    status = local_status(rt)
    if not status["connected"]:
        if automatic:
            return None
        raise DriveBlocked("请先连接 Google 云端硬盘")

    def queue(conn):
        rule = rule_of(rt)
        scope = scope_of(rt)
        if automatic:
            due = next_due(rule)
            if (not rt.config.settings.automation.enabled or not matches(rule, status, scope)
                    or due is None or datetime.now(timezone.utc) < due):
                return None
        elif backup_scope_rev != scope["backup_scope_rev"]:
            raise DriveBlocked("备份范围有变化，请重新核对")
        if conn.execute("""SELECT 1 FROM jobs WHERE job_type='backup' AND status IN
                         ('pending','running','retry_scheduled') LIMIT 1""").fetchone():
            if automatic:
                return None
            raise DriveBlocked("已有本机备份或校验任务，请等当前任务完成")
        if include_inbox_once is not None:
            if automatic or type(include_inbox_once) is not bool:
                raise DriveBlocked("这次备份的范围无效")
            scope["include_inbox"] = include_inbox_once
        if retry_of is not None:
            if automatic or include_inbox_once is not None:
                raise DriveBlocked("补传只能由本人确认，且不能修改原归档范围")
            original, rec = repair_source(rt, retry_of, status["connection_id"])
            scope.update(include_inbox=rec.includes_inbox, include_cas=original.payload["include_cas"],
                         include_private_identity=rec.includes_private_identity,
                         retry_of=original.id, backup_id=rec.id, archive_sha256=rec.archive_sha256)
        payload = dict(**scope, actor=actor, destination=TARGET, rule_id=RULE, encrypt=True,
                       verify_after_create=True, automatic=automatic, connection_id=status["connection_id"],
                       scope_once=include_inbox_once is not None, plan_id=rule.config["plan_id"] if automatic else "")
        job = rt.jobs.submit_job(JobType.BACKUP, payload, actor=actor, max_retries=0)
        if job.payload != payload:
            raise DriveBlocked("已有另一项备份，请稍后重新确认")
        rt.audit.record_in_tx(
            conn, actor=actor, action="drive.queued", target_type="job", target_id=job.id,
            details=dict(plan_hash=_digest(payload), automatic=automatic,
                         include_private_identity=scope["include_private_identity"],
                         include_inbox=scope["include_inbox"], include_cas=scope["include_cas"]),
        )
        rt.automation.mark_rule_outcome(RULE, "queued")
        return job

    return rt.db.atomic(queue)


def submit_due(rt, *, actor):
    rule = rule_of(rt)
    due = next_due(rule)
    if due is None or datetime.now(timezone.utc) < due:
        return None
    return submit(rt, actor=actor, automatic=True)


def _approved(rt, payload, job_id):
    row = rt.db.query_one("""SELECT details FROM audit_logs WHERE action='drive.queued'
        AND target_type='job' AND target_id=? LIMIT 1""", (job_id,))
    if not row:
        return False
    try:
        return json.loads(row["details"]).get("plan_hash") == _digest(payload)
    except (TypeError, ValueError, AttributeError):
        return False


def _authorized(rt, payload):
    status = local_status(rt)
    if not status["connected"] or payload.get("connection_id") != status["connection_id"]:
        return False
    if "retry_of" not in payload and payload.get("include_private_identity", False) is not has_private_identity(rt.config):
        return False
    if not payload.get("automatic"):
        return True
    rule = rule_of(rt)
    return (rt.config.settings.automation.enabled and matches(rule, status, scope_of(rt))
            and rule.config["plan_id"] == payload.get("plan_id"))


def _checkpoint(rt, job_id, result):
    # 传输失败或用户取消时也保留已通过校验的本机恢复点。不持久化路径、远端 ID 或命令输出。
    rt.db.write_transaction(lambda conn: conn.execute(
        "UPDATE jobs SET result=? WHERE id=? AND status='running'",
        (json.dumps(result, ensure_ascii=False), job_id),
    ))


def run_drive_backup(rt, payload, ctx):
    """一次授权只派发一个任务。禁止从通用任务接口绕过确认或重复发送。"""
    if not _approved(rt, payload, ctx.job_id):
        raise NonRetryableJobError("没有本机确认记录，请从同步页重新发起")
    result = {"stage": "authorization"}
    try:
        ctx.raise_if_cancelled()
        if not _authorized(rt, payload):
            raise DriveBlocked("授权或计划已有变化，未执行云端传输")
        if "retry_of" in payload:
            ctx.report_progress(.12, "正在核对原任务和本机恢复点")
            original, rec = repair_source(rt, payload["retry_of"], payload["connection_id"])
            if (rec.id != payload["backup_id"] or rec.archive_sha256 != payload["archive_sha256"]
                    or rec.includes_inbox is not payload["include_inbox"]
                    or original.payload["include_cas"] is not payload["include_cas"]):
                raise DriveBlocked("原归档已变化，未上传")
        else:
            result["stage"] = "encrypting"
            ctx.report_progress(.12, "正在本机创建加密副本并校验")
            rec = rt.backups.create_backup(
                encrypt=True, include_configs=False, include_cas=payload["include_cas"],
                include_inbox=payload["include_inbox"], verify_after_create=True, primary_only=True,
                expected_private_identity=payload.get("include_private_identity", False),
                actor=payload["actor"],
            )
        if not rec.encrypted or rec.status != "completed" or rec.verification_status != "verified":
            result["stage"] = "verify_failed"
            raise DriveBlocked("本机密文未通过校验，已阻止上传")
        if rec.includes_private_identity is not payload.get("include_private_identity", False):
            result["stage"] = "verify_failed"
            raise DriveBlocked("归档中的个人资料范围与确认不一致，已阻止上传")
        result.update(stage="verified", backup_id=rec.id, size_bytes=rec.total_size_bytes, verified=True,
                      includes_private_identity=rec.includes_private_identity)
        _checkpoint(rt, ctx.job_id, result)
        ctx.raise_if_cancelled()
        if not _authorized(rt, payload):
            result["stage"] = "authorization"
            raise DriveBlocked("授权或范围已有变化，已保留本机加密副本，未上传")
        from app.backup import google_drive
        result["stage"] = "uploading"
        if "retry_of" in payload:
            ctx.report_progress(.72, "正在核对云端同名归档")
            try:
                receipt = google_drive.verify_remote(rt, rec.id, expected_connection_id=payload["connection_id"])
                result["verified_existing"] = True
            except DriveError as exc:
                if exc.code != "not_found":
                    raise
                receipt = None
        else:
            receipt = None
        if receipt is None and not result.get("verified_existing"):
            ctx.report_progress(.8, "本机校验通过，正在传输加密归档")
            ctx.raise_if_cancelled()
            receipt = google_drive.upload_verified(rt, rec.id, expected_connection_id=payload["connection_id"])
        if not receipt.get("remote_id") or receipt.get("size_bytes") != rec.total_size_bytes:
            raise DriveBlocked("云端回执未通过核对，已保留本机副本")
        result.update(stage="uploaded", uploaded=True)
        _checkpoint(rt, ctx.job_id, result)
        rt.automation.mark_rule_outcome(RULE, "ok")
        rt.audit.record(actor=payload["actor"], action="drive.uploaded", target_type="backup",
                        target_id=rec.id, details={"size_bytes": rec.total_size_bytes, "verified": True})
        ctx.report_progress(1.0, "Google 云端硬盘已接收加密归档")
        return result
    except JobCancelledError:
        rt.automation.mark_rule_outcome(RULE, "cancelled")
        raise
    except Exception as exc:
        message = str(exc) if isinstance(exc, DriveBlocked) else (
            "传输未完成，已保留本机加密副本，请检查连接或云端空间"
            if result.get("verified") else "本机加密归档或校验未完成，请检查磁盘和密钥"
        )
        if result["stage"] == "uploading":
            result["stage"] = "upload_failed"
            if isinstance(exc, DriveError):
                result["issue_code"] = exc.code
                message = failure_message(exc.code)
        elif result["stage"] == "encrypting":
            result["stage"] = "backup_failed"
        _checkpoint(rt, ctx.job_id, result)
        rt.automation.mark_rule_outcome(RULE, "error", message)
        raise NonRetryableJobError(message) from None
