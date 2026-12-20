"""Only allowlisted telemetry crosses the desktop boundary."""

import json
import uuid

from app.core.job_manager import JobType
from app.core.logging_config import redact_text
from app.mcp.permissions import TOOL_REQUIRED_PERMISSION
from .common import Fault, conflict, flag, need, now, ticket, safe

LANES = {
    "rule-vault-sync": "vault_sync",
    "rule-notion-sync": "notion_sync",
    "rule-encrypted-backup": "backup",
}


def vault_comparison(c):
    preview = c.rt.vault.versions.preview(c.ident)
    for field in ("local", "remote"):
        text = preview[field]
        if text == "内容已隐藏" or safe(c.rt, text) != text:
            preview[field] = "内容已隐藏"
            preview["can_keep_local"] = preview["can_accept_remote"] = False
            preview["reason"] = "包含受保护内容，请在原端核对"
    return preview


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
            rows.append(
                dict(
                    **r,
                    provider=provider,
                    rev=c.rev(provider, r["id"]),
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
    if c.op == "schedule":
        if c.ident not in LANES:
            raise Fault()
        c.check(c.rev("sync", c.ident))
        rt.automation.update_rule_schedule(c.ident, actor="user", **c.body)

    def active(rid):
        r = c.one(
            """SELECT id FROM jobs WHERE job_type=? AND status IN
          ('pending','running','retry_scheduled') ORDER BY created_at DESC LIMIT 1""",
            LANES[rid],
        )
        return r and r["id"]

    if c.op == "run_suite":
        res = rt.automation.run_sync_backup_suite(**c.body, via_job_queue=True, actor="user")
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
            rev=c.rev("sync", rid),
            active_job_id=active(rid),
            last_success_at=r["last_run_at"] if status == "ok" else None,
            conflict_count=count,
            issue_code="check_settings" if r["last_error"] else None,
        )
        if c.ident == rid:
            return item
        lanes.append(item)
    return {**result, "items": lanes}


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
            rev=rev,
            secondary=bool(settings.secondary_backup_dir),
            offsite=bool(settings.offsite_encrypted_dir),
        )
    if c.op == "backups":
        return c.page(
            c.all("""SELECT id,created_at,verified_at,encrypted,verification_status,status,total_size_bytes,
            includes_inbox,inbox_file_count,inbox_skipped_count,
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
            if not rt.credentials.has_credential("notion"):
                raise Fault(409, "not_configured", "请先连接 Notion")
            jt, payload = JobType.NOTION_SYNC, {"pull_only": True}
        job = rt.jobs.submit_job(jt, payload, actor=c.author, max_retries=0)
        if job.payload != payload:
            conflict()
        return ticket(job)

    def row(j):
        warn = any(
            j.result.get(k) for k in ("conflicts_detected", "conflict_ids", "errors", "failed", "resumed")
        )
        outcome = (
            ("warning" if warn else "ok")
            if j.status == "completed"
            else "error"
            if j.status == "failed"
            else None
        )
        can_retry = j.status in ("failed", "cancelled") and j.job_type in (
            JobType.VAULT_SYNC,
            JobType.NOTION_SYNC,
            JobType.INCREMENTAL_SCAN,
            JobType.BACKUP,
            JobType.WIKI_INGEST,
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
        )

    if c.op == "jobs":
        st, kind = c.q.get("status", ""), c.q.get("job_type", "")
        rows = c.all(
            """SELECT id,updated_at FROM jobs WHERE (?='' OR status=?) AND
          (?='' OR job_type=?) ORDER BY created_at DESC,id DESC""",
            st,
            st,
            kind,
            kind,
        )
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
    if c.op == "agents":
        return c.page(
            c.all(
                "SELECT id,agent_name client,project_id,started_at,ended_at FROM agent_sessions ORDER BY started_at DESC,id"
            )
        )
    where = []
    params = []
    for key in ("client", "decision", "action"):
        if key in c.q:
            where.append(key + "=?")
            params.append(c.q[key])
    return c.page(
        c.all(
            """SELECT call_id id,at,client,tool,required,granted,action,decision,reason_code,
        duration_ms,NULL target FROM agent_activity WHERE """
            + (" AND ".join(where) or "1")
            + " ORDER BY at DESC,id",
            *params,
        )
    )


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
    )


def diagnostics(c):
    rt = c.rt
    if c.op == "logs":
        rows = []
        p = rt.config.log_file_path
        if p.is_file():
            with p.open("rb") as f:
                f.seek(max(0, p.stat().st_size - 512 * 1024))
                for line in reversed(f.read(512 * 1024).splitlines()):
                    try:
                        d = json.loads(line)
                        if d["level"] != c.q.get("level", d["level"]):
                            continue
                        rows.append(
                            dict(
                                at=d["timestamp"],
                                level=d["level"],
                                component=d["logger"],
                                message=redact_text(str(d["message"]))[:220],
                                request_id=None,
                            )
                        )
                    except (KeyError, ValueError, TypeError):
                        continue
        return c.page(rows)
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
    ]
    if flag(c.q, "check_db_integrity"):
        ok = rt.db.query_one("PRAGMA quick_check")[0] == "ok"
        checks.append(
            dict(name="本机数据库", state="ok" if ok else "failed", message="正常" if ok else "请检查")
        )
    if c.op != "export":
        return checks
    target = rt.config.logs_dir / "diagnostics"
    target.mkdir(exist_ok=True)
    p = target / ("workbench-" + uuid.uuid4().hex[:10] + ".json")
    report = dict(version=rt.config.settings.version, checks=checks, exported_at=now())
    with p.open("x", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    return dict(filename=p.name, size_bytes=p.stat().st_size, exported_at=report["exported_at"])


HANDLERS = {
    op: f
    for f, names in [
        (suite, "notion suite run_suite schedule"),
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
