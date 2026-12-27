"""Only allowlisted telemetry crosses the desktop boundary."""

from datetime import datetime
import json
import os
import platform
import re
import uuid

from app.backup.optional_channels import notion_databases_ready
from app.core.job_manager import JobType
from app.core.logging_config import redact_text
from app.security.private_identity import has_private_identity
from app.mcp.permissions import CORE_READONLY_TOOLS, TOOL_REQUIRED_PERMISSION
from .common import Fault, conflict, digest, flag, need, now, ticket, safe

LANES = {
    "rule-vault-sync": "vault_sync",
    "rule-notion-sync": "notion_sync",
    "rule-encrypted-backup": "backup",
}
# 仅在展现和筛选时合并来源，原客户端配置、授权与历史记录保留各自身份。
CLIENT_GROUPS = {
    "Antigravity": ("Antigravity", "Gemini"),
    "ChatGPT": ("ChatGPT", "Codex"),
    "Claude": ("Claude",),
}
CLIENTS = tuple(CLIENT_GROUPS)
_CLIENT_ALIASES = {
    alias.casefold() + suffix: group
    for group, aliases in CLIENT_GROUPS.items()
    for alias in aliases for suffix in ("", "desktop")
}
VAULT_KINDS = ("knowledge", "memory", "project", "person", "source")


def _client_label(value):
    """会话名可能是用户填入的自由文本，传到前端之前只保留可识别的来源类别。"""
    key = re.sub(r"[\s_.-]", "", str(value or "")).casefold()
    return _CLIENT_ALIASES.get(key, "其他来源")


def vault_comparison(c):
    preview = c.rt.vault.versions.preview(c.ident)
    for field in ("local", "remote"):
        text = preview[field]
        if text == "内容已隐藏" or safe(c.rt, text) != text:
            preview[field] = "内容已隐藏"
            preview["can_keep_local"] = preview["can_accept_remote"] = False
            preview["reason"] = "包含受保护内容，请在原端核对"
    return preview


def _notion_ready(rt):
    # 初始化单独征得同意。执行同步、拉取或开启计划不隐式创建镜像库。
    if not rt.credentials.has_credential("notion"):
        raise Fault(409, "not_configured", "请先配置 Notion 集成令牌")
    if not notion_databases_ready(rt):
        raise Fault(409, "not_initialized", "请先在备份页完成 Notion 镜像库初始化")


def conflicts(c):
    if c.op == "vault_history":
        return c.page(
            c.all("""SELECT id,label,local_revision,decision,decided_at
            FROM vault_resolution_history ORDER BY decided_at DESC,id DESC""")
        )
    if c.op == "vault_record":
        # Never stream the original Markdown envelope, identifiers or embedded metadata.
        return need(
            c.one(
                """SELECT id,label,local_revision,decision,decided_at,
            local_body AS local, reviewed_body AS remote FROM vault_resolution_history WHERE id=?""",
                c.ident,
            )
        )
    if c.op == "vault_comparison":
        return vault_comparison(c)
    if c.op == "resolve_vault":
        c.check(c.rev("vault", c.ident))
        view = c.observed
        if view["rev"] != c.expected or view["comparison"] != c.body["comparison"]:
            raise Fault(409, "stale_comparison", "对照后有改动，请重新读取双方版本")
        if not view["can_" + c.body["resolution"]]:
            raise Fault(403, "manual_resolution", "暂不能应用这项裁决")
        return ticket(
            c.rt.jobs.submit_job(
                JobType.VAULT_SYNC,
                {"sync_id": c.ident, "expected_rev": c.expected, **c.body},
                actor=c.author,
                max_retries=0,
            )
        )

    if c.op == "resolve_mirror":
        row = c.one(
            """SELECT m.entity_type,m.entity_id,n.changes FROM notion_sync_mappings m JOIN notion_comparisons n ON m.id=n.id
                    WHERE m.id=? AND m.sync_status='conflict'""",
            c.ident,
        )
        if not row or not json.loads(row["changes"]):
            raise Fault(403, "manual_resolution", "请先核对单条差异，当前保留两份内容")
        c.check(c.rev("notion", c.ident))
        _notion_ready(c.rt)
        return ticket(
            c.rt.jobs.submit_job(
                JobType.NOTION_SYNC,
                {
                    **c.body,
                    "entity_type": row["entity_type"],
                    "entity_id": row["entity_id"],
                    "expected_rev": c.expected,
                },
                actor=c.author,
                max_retries=0,
            )
        )
    rows = []
    for provider, table in (("vault", "vault_sync_state"), ("notion", "notion_sync_mappings")):
        if c.q.get("provider", provider) != provider:
            continue
        for r in c.all(
            f"SELECT id,entity_type,entity_id FROM {table} WHERE sync_status='conflict' ORDER BY id"
        ):
            label = f"{r['entity_type']} · {r['entity_id'][-8:]}"
            if provider == "vault" and r["entity_type"] in ("memory", "knowledge"):
                memory = r["entity_type"] == "memory"
                query = (
                    "SELECT title FROM personal_memories WHERE memory_id=?"
                    if memory
                    else "SELECT title FROM knowledge WHERE id=?"
                )
                title = (c.one(query, r["entity_id"]) or {}).get("title")
                label = title or ("未命名记忆" if memory else "未命名笔记")
            snapshot = (
                c.one("SELECT changes FROM notion_comparisons WHERE id=?", r["id"])
                if provider == "notion"
                else None
            )
            changes = json.loads(snapshot["changes"]) if snapshot else []
            rev = c.rev(provider, r["id"])
            event = c.one(
                """SELECT at FROM ui_events WHERE topic='sync' AND entity_id=? AND rev=?
                ORDER BY seq DESC LIMIT 1""", r["id"], rev,
            )
            rows.append(
                dict(
                    **r,
                    provider=provider,
                    rev=rev,
                    observed_at=event and event["at"],
                    label=label,
                    can_accept_remote=bool(changes),
                    can_keep_local=bool(changes),
                    changes=changes,
                )
            )
    return c.page(rows)


def suite(c):
    rt = c.rt
    if c.op == "notion":
        s = rt.notion_sync.get_sync_summary()
        n = s["databases_configured"]
        return dict(
            notion_credential_configured=s["notion_credential_configured"],
            notion_sync_module_status=f"{n}/6",
            total_sync_records=s["total_records"],
            by_status=s["by_status"],
            last_synced_at=s["last_synced_at"],
        )

    def active(rid):
        # Google 归档和本地归档都使用 backup 队列，但任务回执与渠道开关彼此独立。
        r = c.one(
            """SELECT id FROM jobs WHERE job_type=? AND status IN
              ('pending','running','retry_scheduled')
              AND (job_type!='backup' OR (json_extract(payload,'$.destination') IS NULL
                   AND json_extract(payload,'$.verify_only') IS NULL))
              ORDER BY created_at DESC LIMIT 1""", LANES[rid],
        )
        return r and r["id"]

    if c.op in ("set_channel", "schedule", "run_channel"):
        rid = c.ident
        if rid not in LANES:
            raise Fault()
        c.check(c.rev("sync", rid))
        channel = need(next((i for i in rt.automation.get_sync_backup_suite()["items"]
                             if i["rule_id"] == rid), None))
        local = rid == "rule-encrypted-backup"
        if c.op == "set_channel":
            if not c.body["added"] and active(rid):
                raise Fault(409, "busy", "该方式仍有任务，请先完成或取消任务再移除")
            rt.automation.set_channel_added(rid, c.body["added"], actor=c.author)
        elif not channel.get("added") and c.op == "schedule" and c.body == {"enabled": False}:
            # 兼容旧客户端关闭残留计划。只接受单纯的关闭请求，不添加方式或改写间隔。
            rt.automation.set_channel_added(rid, False, actor=c.author)
        else:
            if not channel.get("added"):
                raise Fault(409, "not_added", "请先在「设置 → 备份方式」添加此项")
            options = dict(c.body)
            scope_rev = options.pop("backup_scope_rev", None)
            if not local and (scope_rev is not None or "include_inbox_once" in options):
                raise Fault(422, "invalid_scope", "仅本地加密备份可以选择原稿范围")
            if local and (c.op == "run_channel" or options.get("enabled") is True):
                if scope_rev != c.rev("backup_scope", "inbox"):
                    raise Fault(412, "stale_revision", "备份范围已有变化，请重新核对")
            if rid == "rule-notion-sync" and (c.op == "run_channel" or options.get("enabled")):
                _notion_ready(rt)
            if c.op == "schedule":
                if not options:
                    raise Fault()
                if options.get("enabled") and not rt.config.settings.automation.enabled:
                    raise Fault(409, "disabled", "请先启用本机后台任务")
                rt.automation.configure_channel(rid, actor=c.author, **options)
            else:
                if active(rid):
                    raise Fault(409, "busy", "该方式已有任务，请等待当前任务完成")
                result = rt.automation.run_sync_backup_suite(
                    include_obsidian=rid == "rule-vault-sync", include_notion=rid == "rule-notion-sync",
                    include_backup=local, via_job_queue=True, actor=c.author,
                    confirmed_inbox_scope=rt.backups.include_inbox if local else None, **options,
                )
                item = result["results"].get(rid) or {}
                if not item.get("job_id"):
                    raise Fault(409, "unavailable", "未能提交任务，请检查授权或等待正在运行的任务完成")
                return ticket(need(rt.jobs.get_job(item["job_id"])))

    if c.op == "run_suite":
        options = dict(c.body)
        scope_rev = options.pop("backup_scope_rev", None)
        if scope_rev is not None:
            if scope_rev != c.rev("backup_scope", "inbox"):
                raise Fault(412, "stale_revision", "备份选项已有变化，请重新核对范围")
            options["confirmed_inbox_scope"] = rt.backups.include_inbox
        res = rt.automation.run_sync_backup_suite(**options, via_job_queue=True, actor="user")
        out = []
        for k, v in res["results"].items():
            status = "queued" if v.get("job_id") else v["status"]
            out.append(
                dict(
                    rule_id=k,
                    status=status,
                    job_id=v.get("job_id") or active(k),
                    code="unconfigured" if status == "skipped_no_token" else None,
                )
            )
        for k in res["errors"]:
            out.append(dict(rule_id=k, status="error", job_id=None, code="failed"))
        return dict(items=out, partial=any(i["code"] for i in out))
    result = rt.automation.get_sync_backup_suite()
    lanes = []
    for r in result["items"]:
        rid = r["rule_id"]
        table = {"vault_sync": "vault_sync_state", "notion_sync": "notion_sync_mappings"}.get(LANES[rid])
        count = c.one(f"SELECT COUNT(*) n FROM {table} WHERE sync_status='conflict'")["n"] if table else 0
        item = {
            k: r.get(k)
            for k in (
                "rule_id",
                "enabled",
                "interval_minutes",
                "last_run_at",
                "next_due_at",
                "is_due",
                "credential_ready",
            )
        }
        status = r["last_status"]
        if status not in ("never_run", "queued", "ok", "warn_conflict", "error", "skipped_no_token"):
            status = "unknown"
        item.update(
            last_status=status,
            added=r.get("added") is True,
            scope_changed=r.get("scope_changed") is True,
            rev=c.rev("sync", rid),
            active_job_id=active(rid),
            last_success_at=r["last_run_at"] if status == "ok" else None,
            conflict_count=count,
            issue_code="check_settings" if r["last_error"] else None,
        )
        if c.ident == rid:
            return item
        lanes.append(item)
    registered = {k: 0 for k in VAULT_KINDS}
    for row in c.all("SELECT entity_type,COUNT(DISTINCT entity_id) n FROM vault_sync_state GROUP BY entity_type"):
        if row["entity_type"] in registered:
            registered[row["entity_type"]] = row["n"]
    return {**result, "items": lanes, "registered_counts": registered}


def _drive_receipt(row, connection_id):
    from app.backup.google_drive import failure_message

    # 历史结果只展示允许的计数及状态，不返回路径、任务载荷、连接标识或底层命令行。
    state = row["status"]
    result = json.loads(row["result"] or "{}")
    payload = json.loads(row["payload"])
    stage = result.get("stage")
    if state == "cancelled":
        stage = "uploaded" if result.get("uploaded") else "cancelled"
    elif state in ("pending", "retry_scheduled"):
        stage = "waiting"
    elif state == "running":
        stage = "uploading" if row["progress"] >= .72 else stage or "encrypting"
    elif state == "completed":
        stage = "uploaded" if result.get("uploaded") else "failed"
    elif stage not in ("authorization", "verify_failed", "upload_failed", "backup_failed"):
        stage = "failed"
    return dict(job_id=row["id"], status=state, stage=stage,
                created_at=row["created_at"], updated_at=row["updated_at"],
                completed_at=row["completed_at"], progress=row["progress"],
                size_bytes=result.get("size_bytes"), backup_id=result.get("backup_id"),
                include_inbox=payload.get("include_inbox") is True, include_cas=payload.get("include_cas") is True,
                include_private_identity=result.get("includes_private_identity") is True,
                automatic=payload.get("automatic") is True, retry_of=payload.get("retry_of"),
                recovered_at=row.get("recovered_at") if stage == "upload_failed" else None,
                verified_existing=result.get("verified_existing") is True and stage == "uploaded",
                issue_message=failure_message(result["issue_code"]) if result.get("issue_code") else None,
                same_connection=bool(connection_id and payload.get("connection_id") == connection_id))


def drive(c):
    from app.backup import drive_workflow as flow

    rt = c.rt
    if c.op in ("drive_schedule", "drive_backup"):
        c.check(c.rev("sync", flow.RULE))
        if c.body["backup_scope_rev"] != c.rev("backup_scope", "inbox"):
            raise Fault(412, "stale_revision", "备份范围有变化，请重新核对")
        try:
            if c.op == "drive_schedule":
                flow.configure(rt, **c.body)
            else:
                return ticket(flow.submit(rt, actor=c.author, **c.body))
        except flow.DriveBlocked as exc:
            raise Fault(409, "drive_unavailable", str(exc)) from None
    info = flow.local_status(rt)
    connection = info["connection_id"]
    base = """SELECT j.id,j.created_at,j.updated_at,j.completed_at,j.status,j.progress,j.payload,j.result,
                CASE WHEN j.status='failed' THEN (SELECT MAX(a.timestamp) FROM audit_logs a
                    WHERE a.action='drive.uploaded' AND a.target_type='backup'
                    AND a.target_id=json_extract(j.result,'$.backup_id')) END AS recovered_at
                FROM jobs j WHERE j.job_type='backup'
                AND json_extract(CASE WHEN json_valid(j.payload) THEN j.payload ELSE '{}' END,'$.destination')='google_drive'
                AND EXISTS(SELECT 1 FROM audit_logs a WHERE a.target_type='job' AND a.target_id=j.id AND a.action='drive.queued')"""
    order = " ORDER BY j.created_at DESC,j.id DESC"
    if c.op == "drive_receipts":
        return c.page(c.all(base + order), lambda r: _drive_receipt(r, connection))
    current = base + " AND json_extract(j.payload,'$.connection_id')=?"
    last = c.one(current + order + " LIMIT 1", connection) if connection else None
    success = c.one(current + """ AND j.status='completed' AND json_extract(j.result,'$.uploaded')=1
                                    ORDER BY j.completed_at DESC LIMIT 1""", connection) if connection else None
    active = c.one(current + " AND j.status IN ('pending','running','retry_scheduled') LIMIT 1",
                   connection) if connection else None
    rule = need(flow.rule_of(rt))
    scope = flow.scope_of(rt)
    automatic = rt.config.settings.automation.enabled
    changed = rule.enabled and not flow.matches(rule, info, scope)
    return dict(available=info["available"], connected=info["connected"], reason=info["reason"],
                rule_id=flow.RULE, rev=c.rev("sync", flow.RULE), enabled=rule.enabled,
                automation_enabled=automatic, interval_minutes=rule.interval_minutes,
                scope_changed=changed, next_due_at=flow.next_due(rule) if automatic and not changed else None,
                last_run_at=last["created_at"] if last else None, last_status=last["status"] if last else "never_run",
                last_success_at=success["completed_at"] if success else None,
                active_job_id=active["id"] if active else None,
                latest=_drive_receipt(last, connection) if last else None, **scope)


def _job_details(j, request_short):
    """只读取明确列出的计数及状态。任务载荷、异常原文和远端响应不跨过桌面边界。"""
    result = j.result
    payload = j.payload
    mode = "other"
    if j.job_type == JobType.BACKUP:
        mode = "verify" if payload.get("verify_only") else "backup"
    if j.job_type in (JobType.VAULT_SYNC, JobType.NOTION_SYNC):
        mode = "resolve" if payload.get("resolution") else "pull" if payload.get("pull_only") else "sync"
    counts = {}
    for key, fields in {
        "created": ("created_count",),
        "updated": ("updated_count", "pulled_updated"),
        "synced": ("synced_count",),
        "skipped": ("skipped_unchanged", "skipped_count", "inbox_skipped_count"),
        "conflicts": ("conflict_count", "conflicts_detected"),
        "blocked": ("blocked_sensitive",),
        "failed": ("failed_count",),
        "imported": ("imported_from_vault",),
        "files": ("file_count",),
    }.items():
        for field in fields:
            value = result.get(field)
            if type(value) is int and value >= 0:
                counts[key] = value
                break
    exports = [result.get("exported_" + k) for k in ("knowledge", "memories", "projects", "people")]
    if all(type(n) is int and n >= 0 for n in exports):
        counts["exported"] = sum(exports)
    if isinstance(result.get("errors"), list) and "failed" not in counts:
        counts["failed"] = len(result["errors"])
    decision = result.get("decision") or payload.get("resolution")
    inbox = result.get("includes_inbox", payload.get("include_inbox"))
    return dict(
        operation=mode, counts=counts, created_at=j.created_at, started_at=j.started_at,
        completed_at=j.completed_at, request_short=request_short,
        includes_inbox=inbox if mode == "backup" and type(inbox) is bool else None,
        include_inbox_once=inbox if mode == "backup" and payload.get("scope_once") is True
        and type(inbox) is bool else None,
        resolution=decision if decision in ("keep_local", "accept_remote", "request_approval") else None,
    )


def jobs(c):
    rt = c.rt
    if c.op in ("backup_scope", "set_backup_scope"):
        rev = c.rev("backup_scope", "inbox")
        if c.op == "set_backup_scope":
            c.check(rev)
            enabled = c.body["include_inbox"]
            rt.db.write_transaction(
                lambda conn: conn.execute(
                    """INSERT INTO backup_preferences(id,include_inbox) VALUES(1,?)
                   ON CONFLICT(id) DO UPDATE SET include_inbox=excluded.include_inbox""",
                    (int(enabled),),
                )
            )
            rev = c.bump("backup_scope", "inbox")
            rt.audit.record(
                actor=c.author,
                action="backup.scope",
                target_type="backup",
                target_id="inbox",
                details={"include_inbox": enabled, "rev": rev},
            )
        settings = rt.config.settings.backup
        return dict(
            include_inbox=rt.backups.include_inbox,
            include_cas=bool(settings.include_cas_assets),
            include_private_identity=has_private_identity(rt.config),
            rev=rev,
            secondary=bool(settings.secondary_backup_dir),
            offsite=bool(settings.offsite_encrypted_dir),
            auto_verify=True,
            single_run_override=True,
        )
    if c.op == "backups":
        return c.page(
            c.all("""SELECT id,created_at,verified_at,encrypted,verification_status,status,total_size_bytes,
            includes_inbox,inbox_file_count,inbox_skipped_count,
            CASE WHEN length(archive_sha256)=64 AND lower(archive_sha256) NOT GLOB '*[^a-f0-9]*'
            THEN lower(substr(archive_sha256,1,12)) END checksum_short,
            '本机加密归档' location_label,NULL secondary_verified,NULL offsite_verified
            FROM backup_records ORDER BY created_at DESC,id""")
        )
    if c.op == "scan":
        source = need(rt.sources.get_source(c.body["source_id"]))
        if not source.enabled or source.source_type != "local_directory":
            raise Fault()
        jt = (
            JobType.INCREMENTAL_SCAN if c.body.get("incremental", True) else JobType.INITIAL_DIRECTORY_SCAN
        )
        return ticket(rt.jobs.submit_job(jt, c.body, actor=c.author))
    if c.op in ("verify", "pull"):
        if c.op == "verify":
            need(c.one("SELECT id FROM backup_records WHERE encrypted=1 AND id=?", c.ident))
            jt, payload = JobType.BACKUP, {"verify_only": c.ident}
        else:
            if not any(r.rule_id == "rule-notion-sync" and r.config.get("desktop_added") is True
                       for r in rt.automation.list_rules()):
                raise Fault(409, "not_added", "请先在「设置 → 备份方式」添加 Notion")
            _notion_ready(rt)
            if c.one("SELECT 1 FROM jobs WHERE job_type='notion_sync' "
                     "AND status IN ('pending','running','retry_scheduled') LIMIT 1"):
                raise Fault(409, "busy", "请先等待当前 Notion 任务完成")
            jt, payload = JobType.NOTION_SYNC, {"pull_only": True}
        job = rt.jobs.submit_job(jt, payload, actor=c.author, max_retries=0)
        if job.payload != payload:
            conflict()
        return ticket(job)

    request_ids = {}
    for row_ in c.all(
        """SELECT substr(r.id,1,8) short_id,j.value job_id FROM operation_receipts r,
        json_each(CASE WHEN json_valid(r.job_ids) THEN r.job_ids ELSE '[]' END) j
        WHERE r.job_ids != '[]' ORDER BY r.created_at"""
    ):
        if re.fullmatch("[a-f0-9]{8}", row_["short_id"] or ""):
            request_ids.setdefault(row_["job_id"], row_["short_id"])

    def row(j):
        warn = any(
            j.result.get(k) for k in ("conflicts_detected", "conflict_count", "conflict_ids",
                                      "errors", "failed", "blocked_sensitive", "resumed")
        )
        outcome = (
            ("warning" if warn else "ok")
            if j.status == "completed"
            else "error"
            if j.status == "failed"
            else None
        )
        # 历史渠道及云端传输不能通过通用重试复用授权，只允许纯本机归档校验。
        local_check = (j.job_type == JobType.BACKUP and set(j.payload) == {"verify_only"}
                       and bool(j.payload["verify_only"]))
        can_retry = j.status in ("failed", "cancelled") and (
            j.job_type in (JobType.INCREMENTAL_SCAN, JobType.WIKI_INGEST) or local_check
        )
        return dict(
            id=j.id,
            rev=c.rev("job", j.id),
            job_type=j.job_type,
            status=j.status,
            progress=j.progress,
            message="任务未完成，请检查来源与授权"
            if j.status == "failed"
            else {
                "completed": "已完成，请核对结果" if warn else "已完成",
                "pending": "等待处理",
                "running": "正在处理",
                "cancelled": "已取消",
                "retry_scheduled": "等待重试",
            }[j.status],
            cancel_requested=j.cancel_requested,
            retry_count=j.retry_count,
            next_retry_at=j.next_retry_at,
            updated_at=j.updated_at,
            outcome=outcome,
            issue_code="job_failed" if outcome == "error" else None,
            related_id=j.payload.get("source_id"),
            can_retry=can_retry,
            google_drive=bool(j.job_type == JobType.BACKUP and j.payload.get("destination") == "google_drive"
                              and c.one("""SELECT 1 FROM audit_logs WHERE action='drive.queued'
                                          AND target_type='job' AND target_id=? LIMIT 1""", j.id)),
            **_job_details(j, request_ids.get(j.id)),
        )

    if c.op == "jobs":
        st, kind = c.q.get("status", ""), c.q.get("job_type", "")
        only_lanes = flag(c.q, "lane_only")
        current_only = flag(c.q, "current_only")
        channel = c.q.get("channel")
        if channel and channel not in LANES:
            raise Fault()
        # 设置中的当前队列和各渠道的任务列表只展示已添加方式。历史行不删除。
        visible = set()
        if current_only or channel:
            visible = {r.rule_id for r in rt.automation.list_rules()
                       if r.rule_id in LANES and r.config.get("desktop_added") is True}
        if channel and channel not in visible:
            return c.page([])
        where, args = [], []
        for field, value in (("status", st), ("job_type", kind)):
            if value:
                where.append(field + "=?")
                args.append(value)
        if only_lanes:
            where.append("job_type IN ('backup','vault_sync','notion_sync')")
        local = """(job_type='backup' AND json_extract(payload,'$.destination') IS NULL
                    AND json_extract(payload,'$.verify_only') IS NULL)"""
        if channel:
            where.append("job_type=?")
            args.append(LANES[channel])
            if channel == "rule-encrypted-backup":
                where.append(local)
        if current_only:
            shown = ["""job_type NOT IN ('backup','vault_sync','notion_sync')""",
                     """(job_type='backup' AND (json_extract(payload,'$.verify_only') IS NOT NULL
                         OR (json_extract(payload,'$.destination')='google_drive' AND EXISTS(
                           SELECT 1 FROM audit_logs a WHERE a.target_type='job' AND a.target_id=jobs.id
                             AND a.action='drive.queued'))))"""]
            for rid in sorted(visible):
                if rid == "rule-encrypted-backup":
                    shown.append(local)
                else:
                    shown.append("job_type=?")
                    args.append(LANES[rid])
            where.append("(" + " OR ".join(shown) + ")")
        rows = c.all("SELECT id,updated_at FROM jobs WHERE " + (" AND ".join(where) or "1")
                     + " ORDER BY created_at DESC,id DESC LIMIT ?", *args, 50 if only_lanes else -1)
        return c.page(rows, lambda r: row(need(rt.jobs.get_job(r["id"]))))
    j = need(rt.jobs.get_job(c.ident))
    if c.op == "job":
        return row(j)
    c.check(c.rev("job", j.id))
    if c.op == "cancel":
        return row(rt.jobs.cancel_job(j.id, actor=c.author))
    if not row(j)["can_retry"]:
        conflict()
    if j.job_type == JobType.WIKI_INGEST:
        # Preserve the existing checkpoint and avoid paying twice for step 5.
        need(c.one("SELECT job_id FROM wiki_runs WHERE job_id=?", j.id))
        c.db.write_transaction(
            lambda db: db.execute(
                """UPDATE jobs SET status='pending',cancel_requested=0,
            completed_at=NULL,progress=0,error_message='',updated_at=? WHERE id=?""",
                (now(), j.id),
            )
        )
        return ticket(rt.jobs.get_job(j.id))
    return ticket(rt.jobs.submit_job(j.job_type, j.payload, actor=c.author, max_retries=0))


def sources(c):
    if c.op == "sources":
        rows = c.all("""SELECT id,source_type,enabled,last_scanned_at,
          (SELECT COUNT(*) FROM discovery_candidates d WHERE d.source_id=s.id AND status='pending') pending_count
          FROM source_registry s ORDER BY s.id""")
        return c.page(rows, lambda r: {**r, "label": "来源 · " + r["id"][-6:]})
    if c.op == "toggle":
        if c.ident == "rule-google-drive":
            raise Fault(403, "confirmation_required", "请在同步页核对备份范围与 Google 云端硬盘授权")
        if c.ident in LANES and c.body["enabled"]:
            raise Fault(409, "confirmation_required", "请在备份页确认对应方式的自动计划")
        c.check(c.rev("sync", c.ident))
        c.rt.automation.set_rule_enabled(c.ident, c.body["enabled"], actor=c.author)
    items = []
    for rule in c.rt.automation.list_rules():
        r = rule.model_dump(
            include={"rule_id", "name", "enabled", "risk_level", "interval_minutes", "last_status"}
        )
        r["rev"] = c.rev("sync", rule.rule_id)
        if rule.rule_id == c.ident:
            return r
        items.append(r)
    return items


def activity(c):
    if c.op == "tools":
        return [dict(name=n, min_permission=p) for n, p in TOOL_REQUIRED_PERMISSION.items()]
    selected = c.q.get("client")
    if selected:
        group = _client_label(selected)
        if group == "其他来源" and selected != group:
            return c.page([])
        selected = group
    if c.op == "agents":
        rows = c.all(
            "SELECT id,agent_name client,project_id,started_at,ended_at FROM agent_sessions ORDER BY started_at DESC,id"
        )
        for row in rows:
            row["client"] = _client_label(row["client"])
        return c.page([row for row in rows if not selected or row["client"] == selected])
    where = []
    params = []
    if selected in CLIENT_GROUPS:
        keys = [key for key, group in _CLIENT_ALIASES.items() if group == selected]
        placeholders = ",".join("?" for _ in keys)
        where.append("lower(replace(replace(replace(replace(client,' ',''),'-',''),'_',''),'.',''))"
                     f" IN ({placeholders})")
        params.extend(keys)
    elif selected:
        where.append("client=?")
        params.append(selected)
    for key in ("decision", "action"):
        if key in c.q:
            where.append(key + "=?")
            params.append(c.q[key])
    rows = c.all(
        """SELECT call_id id,at,client,tool,required,granted,action,decision,reason_code,
        duration_ms,NULL target FROM agent_activity WHERE """
        + (" AND ".join(where) or "1")
        + " ORDER BY at DESC,id",
        *params,
    )
    for row in rows:
        row["client"] = _client_label(row["client"])
    return c.page(rows)


def _signal_sources(c):
    from .mcp_status import read_configured

    latest = {}
    for row in c.all("SELECT client,MAX(at) at FROM agent_activity GROUP BY client ORDER BY at"):
        latest[_client_label(row["client"])] = row["at"]
    # 供应商凭据与外部客户端授权不同。活动只代表曾经调用，不能作为可用性证明。
    configured = read_configured(c.rt.config)
    sources = []
    for client, aliases in CLIENT_GROUPS.items():
        states = [configured.get(alias) for alias in aliases]
        available = True if True in states else False if False in states else None
        sources.append(dict(client=client, last_activity_at=latest.get(client), read_configured=available))
    return sources


def system(c):
    rt = c.rt
    cfg = rt.config.settings
    if c.op == "health":
        return dict(app_name=cfg.app_name, version=cfg.version, timestamp=now())
    if c.op in ("budget", "usage"):
        cost = rt.cost_controller
        if c.op == "budget":
            c.check(c.rev("settings", "budget"))
            cost.update_limits(explicit_user_change=True, **c.body)
            c.bump("settings", "budget")
        return dict(
            **cost.get_usage_summary().model_dump(exclude={"by_provider"}),
            scope="runtime",
            timezone="UTC",
            per_task_max_tokens=cost.budget.per_task_max_tokens,
            rev=c.rev("settings", "budget"),
        )

    def model(name):
        p = rt.ai_registry.get(name)
        return dict(
            provider=name,
            enabled=name in rt.ai_registry.list_names(),
            rev=c.rev("model", name),
            configured=p.is_configured(),
            current_model=p.default_model(),
            available_models=p.available_models(),
        )

    if c.op == "switch":
        n = c.body["provider"]
        c.check(c.rev("model", n))
        if c.body["model"] not in model(n)["available_models"]:
            raise Fault()
        rt.ai_gateway.switch_provider_model(n, c.body["model"], actor="user")
        c.bump("model", n)
        return model(n)
    try:
        size = rt.config.db_path.stat().st_size
    except OSError:
        size = None
    return dict(
        app_name=cfg.app_name,
        version=cfg.version,
        configured={
            n: rt.credentials.has_credential(n)
            for n in ("openai", "gemini", "local_api", "github", "notion")
        },
        job_worker_running=rt.jobs.is_running,
        file_monitor_running=rt.monitor.is_running,
        migrations=[m.version for m in rt.migrations.get_applied_migrations()],
        models=[model(name) for name in rt.ai_registry.list_names() if name in ("openai", "gemini")],
        platform=platform.system(),
        database_size_bytes=size,
        database_under_data=rt.config.db_path.parent == rt.config.database_dir,
        mcp_clients=_signal_sources(c),
        mcp_core_read_tools=list(CORE_READONLY_TOOLS),
    )


_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
_LOG_ID_LIST = re.compile(r"[a-f0-9]{16}(?:,[a-f0-9]{16}){0,99}")
_LOG_PATH = re.compile(
    r"(?i)(?:file:/{1,3}|[A-Z]:[\\/]|\\\\|(?<![\w:])/(?:[^/\s]+/)+|~[\\/]|(?<!\w)\.{1,2}[\\/])"
    r"[^\r\n，。；|]*"
)
_LOG_USER = re.compile(
    r"""(?i)(\b(?:user(?:name)?|login|account)|用户名|用户帐号|用户账号)['"]?\s*[:=：]\s*"""
    r"""(?:"[^"]*"|'[^']*'|[^\s,;，。；|'"]+)"""
)
_LOG_PRIVATE = re.compile(
    r"(?i)(?:authorization|password|passwd|token|api[_ -]?key|secret|cookie|bearer|credential|private[_ -]?key"
    r"|密码|口令|密钥|令牌|访问凭据|请求正文|返回正文|提示词|聊天记录|\[redacted"
    r"""|(?:request|response|payload|prompt|body|content|query|messages?|completion|input|output)['"]?\s*[:=：]"""
    r"|[\w-]{32,}\.[\w-]{8,}\.[\w-]{8,}|[A-Za-z0-9_+/=-]{36,})"
)


def _log_text(rt, text):
    """消息与组件均走相同脱敏链。上下文、堆栈、正文等额外字段一律不读入展示对象。"""
    value = " ".join(str(text).split())
    value = _LOG_PATH.sub("…", value)
    value = _LOG_USER.sub(r"\1=‹用户›", value)
    user = os.environ.get("USERNAME") or os.environ.get("USER")
    if user:
        value = re.sub(r"(?<!\w)" + re.escape(user) + r"(?!\w)", "‹用户›", value, flags=re.I)
    value = re.sub(r"(?i)\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b", "‹用户›", value)
    value = re.sub(r"(?i)\b(?:https?://|www\.)[^\s，。；]+", "…", value)
    if redact_text(value) != value or _LOG_PRIVATE.search(value):
        return "内容已隐藏"
    return safe(rt, value).replace("本地文件", "…")[:220]


def _log_rows(rt, level=None):
    path = rt.config.log_file_path
    if not path.is_file():
        return []
    with path.open("rb") as stream:
        offset = max(0, os.fstat(stream.fileno()).st_size - 512 * 1024)
        if offset:
            stream.seek(offset - 1)
            # 窗口从半行开始时舍弃残片，不将内部字段错认成独立日志。
            if stream.read(1) != b"\n":
                stream.readline(512 * 1024)
        lines = stream.read(512 * 1024).splitlines()
    rows = []
    for line in reversed(lines):
        try:
            raw = json.loads(line)
            if not isinstance(raw, dict) or raw.get("level") not in _LOG_LEVELS:
                continue
            if level and raw["level"] != level:
                continue
            stamp = datetime.fromisoformat(raw["timestamp"])
            if stamp.tzinfo is None or not all(isinstance(raw[k], str) for k in ("logger", "message")):
                continue
            row = dict(at=stamp.isoformat(), level=raw["level"], component=_log_text(rt, raw["logger"])[:72],
                       message=_log_text(rt, raw["message"]), request_id=None)
            row["log_id"] = digest(row)[:16]
            rows.append(row)
        except (KeyError, ValueError, TypeError, OverflowError, RecursionError):
            continue
    return rows


def copy_log_text(rt, ids):
    """仅从本机日志重建已展示的脱敏行。文件已滚动、未知编号或重复编号均拒绝。"""
    if not isinstance(ids, str) or not _LOG_ID_LIST.fullmatch(ids):
        return None
    keys = ids.split(",")
    if len(keys) != len(set(keys)):
        return None
    try:
        rows = {row["log_id"]: row for row in _log_rows(rt)}
    except OSError:
        return None
    if not all(key in rows for key in keys):
        return None
    return "\n".join(" · ".join(row[k] for k in ("at", "level", "component", "message"))
                     for row in (rows[key] for key in keys))


def _write_export(rt, kind, data):
    """导出目标和文件名均由宿主决定，前端只能选择预定义的内容集合。"""
    target = rt.config.logs_dir / "diagnostics"
    target.mkdir(exist_ok=True)
    prefix = "settings-" if kind == "settings" else "workbench-"
    p = target / (prefix + uuid.uuid4().hex[:10] + ".json")
    report = dict(version=rt.config.settings.version, exported_at=now(), **data)
    with p.open("x", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, allow_nan=False)
    return dict(filename=p.name, size_bytes=p.stat().st_size, exported_at=report["exported_at"])


def diagnostics(c):
    rt = c.rt
    if c.op == "logs":
        return c.page(_log_rows(rt, c.q.get("level")))
    if c.op == "export" and c.body.get("kind") == "settings":
        # 不序列化配置对象。授权状态、目标路径、规则参数和凭据均不在白名单内。
        schedules = {
            r.rule_id: dict(enabled=r.enabled, interval_minutes=r.interval_minutes)
            for r in rt.automation.list_rules() if r.rule_id == "rule-google-drive"
            or (r.rule_id in LANES and r.config.get("desktop_added") is True)
        }
        budget = rt.cost_controller.budget
        return _write_export(rt, "settings", dict(
            schedules=schedules,
            backup=dict(include_inbox=rt.backups.include_inbox),
            runtime_budget=dict(
                daily_limit_usd=budget.daily_spending_limit_usd,
                monthly_limit_usd=budget.monthly_spending_limit_usd,
                per_task_max_tokens=budget.per_task_max_tokens,
            ),
        ))
    checks = [
        dict(
            name=i.title,
            state="ok"
            if i.status == "completed"
            else "warning"
            if i.required_for_local_core
            else "unknown",
            message="就绪"
            if i.status == "completed"
            else "需要设置"
            if i.required_for_local_core
            else "可选",
        )
        for i in rt.diagnostics.build_first_run_checklist()
        if not re.search(r"Notion|Obsidian|Vault|3-2-1", i.title, re.IGNORECASE)
    ]
    if c.op == "export" or flag(c.q, "check_db_integrity"):
        ok = rt.db.query_one("PRAGMA quick_check")[0] == "ok"
        checks.append(
            dict(name="本机数据库", state="ok" if ok else "failed", message="正常" if ok else "请检查")
        )
    if c.op != "export":
        return checks
    return _write_export(rt, "diagnostics", dict(checks=checks))


HANDLERS = {
    op: f
    for f, names in [
        (drive, "drive drive_schedule drive_backup drive_receipts"),
        (suite, "notion suite run_suite schedule set_channel run_channel"),
        (
            conflicts,
            "mirror_conflicts resolve_mirror vault_comparison resolve_vault vault_history vault_record",
        ),
        (jobs, "jobs job retry cancel verify backups backup_scope set_backup_scope scan pull"),
        (sources, "sources rules toggle"),
        (activity, "activity agents tools"),
        (system, "health system switch budget usage"),
        (diagnostics, "logs diagnostics export"),
    ]
    for op in names.split()
}
