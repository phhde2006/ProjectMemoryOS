"""Read models. No opening files, remote calls or full graph in the orrery query."""

import json
import math
from datetime import datetime, timezone

from app.workbench.common import Context, Fault, hit, need, now, number, safe, memory_counts
from app.workbench.harness_archive import SOURCES, read_archives
from app.workbench.models import ProjectStatus, ProjectPatch
from app.workbench.recent_projects import LIMIT as ORBIT_LIMIT, recent_ids
from app.workbench.system import _client_label
from app.core.facets import FACET_LABELS, classify_asset_facet, is_bulk_archive_asset
from app.core.models import ProjectOrigin

PUBLIC = "a.security_classification IN ('public','internal')"
DOMAINS = {
    "project": ("projects", "id", "name", "progress_summary", "1"),
    "asset": ("assets", "id", "name", "description", "security_classification IN ('public','internal')"),
    "memory": (
        "personal_memories",
        "memory_id",
        "title",
        "content",
        "expiration_status IN ('active','expiring_soon')",
    ),
    "person": ("people_entities", "id", "name", "nickname", "status='active'"),
    "knowledge": ("knowledge", "id", "title", "content", "1"),
    "source": ("source_materials", "id", "title", "source_type", "1"),
}


def orrery(c: Context):
    q = c.q
    marks = []
    base = datetime.now(timezone.utc)

    def fresh(stamp):
        return 14 / (14 + max(0, (base - datetime.fromisoformat(stamp).astimezone(timezone.utc)).days))

    def core(category):
        r = c.one(
            """SELECT memory_id,title,content,tags FROM personal_memories
          WHERE category=? AND verification_status IN ('user_stated','source_backed') AND expiration_status='active'
          AND (expires_at IS NULL OR expires_at='' OR expires_at>?)
          ORDER BY verification_status='user_stated' DESC,updated_at DESC,memory_id DESC LIMIT 1""",
            category,
            now(),
        )
        if not r or not c.rt.screener.screen_text(f"{r['title']}\n{r['content']}\n{r['tags']}").allow_cloud_sync:
            return None
        return hit("memory", r["memory_id"], r["title"] or r["content"][:32], r["content"][:96])

    def excerpt(value):
        # 先筛查完整字段再截短，不能把凭据或路径截成可见的半段。
        return safe(c.rt, value or "").strip()[:140]

    # 普通读取、预览和自动刷新都不会改变打开顺序。星环与全库总数分别计算。
    def work(row):
        return dict(
            id=row["id"], label=row["name"], project_type=row["project_type"], updated_at=row["updated_at"],
            progress=excerpt(row["progress_summary"]), next_action=excerpt(row["plan_summary"]),
        )

    columns = "id,name,status,project_type,progress_summary,plan_summary,updated_at"
    project_limit = number(q.get("projects", 8), 1, 10)
    recent = c.all(
        f"""SELECT {columns} FROM projects WHERE status<>'deprecated'
            ORDER BY (status='active') DESC,updated_at DESC,id DESC LIMIT ?""", max(project_limit, ORBIT_LIMIT)
    )
    active = [row for row in recent if row["status"] == "active"]
    projects = active[:project_limit]
    recent_work = [work(r) for r in projects[:4]]
    opened = recent_ids(c.rt)
    orbit = []
    if opened:
        placeholders = ",".join("?" for _ in opened)
        found = c.all(
            f"SELECT {columns} FROM projects WHERE status<>'deprecated' AND id IN ({placeholders})", *opened
        )
        by_id = {p["id"]: p for p in found}
        orbit = [by_id[pid] for pid in opened if pid in by_id]
    orbit_from_history = bool(orbit)
    if not orbit:
        orbit = (active or recent)[:ORBIT_LIMIT]
    orbit_projects = [dict(work(row), kind="project", status=row["status"]) for row in orbit]
    memories = c.all(
        """SELECT memory_id id,COALESCE(NULLIF(title,''),substr(content,1,22)) name,updated_at
                 FROM personal_memories WHERE expiration_status IN ('active','expiring_soon')
                 ORDER BY updated_at DESC,memory_id DESC LIMIT ?""",
        number(q.get("memories", 12), 1, 14),
    )
    for kind, rows in (("project", projects), ("memory", memories)):
        for i, r in enumerate(sorted(rows, key=lambda r: r["id"])):
            marks.append(
                dict(id=r["id"], label=r["name"], kind=kind, n=1, slot=i, weight=fresh(r["updated_at"]))
            )
    group_count = number(q.get("groups", 8), 2, 12)
    # 复用统一 facets.py 9 大分类 + curated 核心精选作用域，与经典端/MCP 100% 同源
    raw_asset_rows = c.all(
        f"""SELECT a.id, a.name, a.asset_type, a.source_location, a.updated_at, p.name AS project_name
            FROM assets a LEFT JOIN projects p ON p.id=a.project_id WHERE {PUBLIC}"""
    )
    tag_map: dict[str, list[str]] = {}
    for tr in c.all("SELECT asset_id, tag FROM asset_tags"):
        tag_map.setdefault(tr["asset_id"], []).append(tr["tag"])
    grouped_assets: dict[str, dict] = {}
    for ar in raw_asset_rows:
        atags = tag_map.get(ar["id"], [])
        if is_bulk_archive_asset(ar["project_name"], atags):
            continue
        fk = classify_asset_facet(ar["asset_type"], ar["name"], ar["source_location"], atags).value
        bucket = grouped_assets.setdefault(fk, {"k": fk, "n": 0, "at": ar["updated_at"]})
        bucket["n"] += 1
        if ar["updated_at"] > bucket["at"]:
            bucket["at"] = ar["updated_at"]
    asset_group_rows = list(grouped_assets.values())

    for kind, rows, limit, labels in [
        (
            "asset_group",
            asset_group_rows,
            (group_count + 1) // 2,
            FACET_LABELS,
        ),
        (
            "people_group",
            c.all(
                "SELECT relationship_type k,count(*) n,max(updated_at) at FROM people_entities WHERE status='active' GROUP BY k"
            ),
            group_count // 2,
            dict(
                friend="朋友",
                family="家人",
                colleague="合作者",
                senior="同门",
                industry="同行",
                other="其他人",
                mentor="老师",
                classmate="同学",
            ),
        ),
    ]:
        if not rows:
            continue
        peak = max(r["n"] for r in rows)
        for r in rows:
            r["weight"] = 0.6 * fresh(r["at"]) + 0.4 * math.log1p(r["n"]) / math.log1p(peak)
        rows.sort(key=lambda r: (-r["weight"], r["k"]))
        for i, r in enumerate(rows[:limit]):
            subset = rows[i:] if i == limit - 1 else [r]
            marks.append(
                dict(
                    id=kind + "_" + r["k"],
                    label=labels.get(r["k"], "其他") if len(subset) == 1 else "其余",
                    kind=kind,
                    n=sum(x["n"] for x in subset),
                    slot=i,
                    weight=min(1, r["weight"]),
                    filter_keys=[x["k"] for x in subset],
                )
            )
    p = recent_work[0] if recent_work else None

    return dict(
        as_of=now(),
        watermark=c.one("SELECT coalesce(max(seq),0) n FROM ui_events")["n"],
        identity=core("identity"),
        goal=core("goals"),
        marks=marks,
        recent=hit("project", p["id"], p["label"], p["progress"]) if p else None,
        project_total=c.one("SELECT count(*) n FROM projects WHERE status<>'deprecated'")["n"],
        orbit_projects=orbit_projects,
        orbit_from_history=orbit_from_history,
        recent_work=recent_work,
        **memory_counts(c),
        conflicts=c.one("SELECT count(*) n FROM knowledge_conflicts WHERE status='open'")["n"],
        inbox=None,
    )


def find(c):
    text = c.body["text"].casefold()
    items = []
    for k in c.body.get("kinds") or DOMAINS:
        table, pk, label, hint, predicate = DOMAINS[k]
        rows = c.all(
            f"""SELECT {pk} id,{label} name,substr({hint},1,85) hint,updated_at,
        CASE WHEN lower({label})=? THEN 0 WHEN instr(lower({label}),?)=1 THEN 1 ELSE 2 END rank
        FROM {table} WHERE {predicate} AND (instr(lower({label}),?) OR instr(lower({hint}),?))
        ORDER BY rank,updated_at DESC,{pk} DESC LIMIT 20""",
            text,
            text,
            text,
            text,
        )
        items.extend(
            [
                (r["rank"], r["updated_at"], hit(k, r["id"], r["name"] or r["hint"][:28], r["hint"]))
                for r in rows
            ]
        )
    items.sort(key=lambda t: (t[1], t[2]["id"]), reverse=True)
    return [r[2] for r in sorted(items, key=lambda t: t[0])[: c.body.get("limit", 7)]]


def _project_sessions(c):
    """MCP 记录的内部编号与宿主会话编号不同，只读取明确标注的关联字段。"""
    clients = {"ChatGPT": "codex", "Antigravity": "antigravity", "Claude": "claude"}
    for row in c.all("""
        SELECT project_id, agent_name, json_extract(session_metadata,'$.harness_session_id') AS sid,
               json_extract(session_metadata,'$.thread_id') AS codex,
               json_extract(session_metadata,'$.conversation_id') AS antigravity,
               json_extract(session_metadata,'$.sessionId') AS claude
        FROM agent_sessions WHERE project_id IS NOT NULL AND json_valid(session_metadata)
    """):
        client = clients.get(_client_label(row["agent_name"]))
        if client:
            yield row["project_id"], client, row["sid"] or row[client]


def directory(c):
    """归档是跨来源的合集，保留真实进度，停用项仍单独查阅。"""
    keyword = c.q.get("q", "").casefold()
    group = c.q.get("project_type", "")
    status = ProjectStatus(c.q["status"]).value if c.q.get("status") else ""
    source = c.q.get("archive_source", "")
    if source and (status != "archived" or source not in (*SOURCES, "local")):
        raise Fault()
    data = c.all(
        """SELECT id,name,project_type,status,description,tech_stack,progress_summary,plan_summary,
           updated_at FROM projects ORDER BY updated_at DESC,id DESC"""
    )
    sources, health = read_archives(
        c.rt.config.data_dir, {row["id"] for row in data if row["status"] != "deprecated"}, _project_sessions(c)
    )
    counts = {s.value: 0 for s in ProjectStatus}
    archive_counts = dict.fromkeys((*SOURCES, "local"), 0)
    all_count = 0
    matches = []
    types = set()
    for row in data:
        kind = safe(c.rt, row["project_type"])
        types.add(kind)
        if group and group != kind:
            continue
        if keyword and not any(keyword in safe(c.rt, row[k] or "").casefold() for k in (
            "name", "project_type", "tech_stack", "description", "progress_summary", "plan_summary"
        )):
            continue
        state, pid = row["status"], row["id"]
        counts[state] += 1
        if state != "deprecated":
            all_count += 1
        if state == "archived":
            sources.setdefault(pid, []).append("local")
        elif pid in sources:
            counts["archived"] += 1
        origins = sources.get(pid, [])
        for origin in origins:
            archive_counts[origin] += 1
        if status == "archived":
            if not origins or (source and source not in origins):
                continue
        elif (status and state != status) or (not status and state == "deprecated"):
            continue
        matches.append(row)
    page = min(number(c.q.get("page", 1), 1, 100000), max(1, math.ceil(len(matches) / 20)))
    return dict(
        page=page, counts=counts, types=sorted(types), total=len(matches), all_count=all_count,
        archive_counts=archive_counts, archive_health=health,
        items=[
            dict(id=r["id"], label=r["name"], status=r["status"], project_type=r["project_type"],
                 archive_sources=sources.get(r["id"], []),
                 progress=safe(c.rt, r["progress_summary"] or "")[:180],
                 next_action=safe(c.rt, r["plan_summary"] or "")[:120], updated_at=r["updated_at"])
            for r in matches[(page - 1) * 20:page * 20]
        ]
    )


def _project_context(c, pid, name):
    memories = [
        hit("memory", m["memory_id"], m["title"] or safe(c.rt, m["content"])[:40],
            safe(c.rt, m["content"])[:100])
        for m in c.all("""SELECT m.memory_id,m.title,m.content FROM personal_memories m
             LEFT JOIN source_materials s ON s.id=m.source_id
             WHERE s.linked_project_id=? OR EXISTS (
             SELECT 1 FROM json_each(CASE WHEN json_valid(m.tags) THEN m.tags ELSE '[]' END) t
             WHERE t.value=? OR t.value=?)
             ORDER BY m.updated_at DESC,m.memory_id""", pid, pid, name)
    ]
    assets = [
        hit("asset", a["id"], a["name"], a["asset_type"])
        for a in c.all(f"SELECT id,name,asset_type FROM assets a WHERE project_id=? AND {PUBLIC} ORDER BY updated_at DESC", pid)
    ]
    links = [
        hit("knowledge", k["id"], k["title"])
        for k in c.all("SELECT id,title FROM knowledge WHERE source_project_id=? ORDER BY updated_at DESC", pid)
    ]
    reviews = []
    for r in c.all("""SELECT id,title,summary_markdown FROM review_reports
            WHERE instr(summary_markdown,?)>0 ORDER BY period_end DESC LIMIT 50""", name):
        # 先筛查原文，再截取提及本项目的行。
        review = safe(c.rt, r["summary_markdown"])
        excerpt = next((line for line in review.splitlines() if name in line), "")
        if excerpt:
            reviews.append(hit("source", r["id"], r["title"], excerpt[:240]))
    timeline = []
    for row in c.all("""SELECT actor,timestamp,details FROM audit_logs
            WHERE target_type='project' AND target_id=? AND action='project.update'
            ORDER BY timestamp DESC LIMIT 100""", pid):
        try:
            info = json.loads(row["details"] or "{}")
            names = info.get("changed_fields") if isinstance(info, dict) else None
        except (TypeError, ValueError):
            names = None
        # 旧版只有项目更新的时间，不把它推断为特定进展或下一步的修改。
        old = not isinstance(names, list)
        fields = [] if old else [k for k in names if k in ("progress_summary", "plan_summary")]
        if fields or old:
            diff = c.state.cache.get(("progress", pid, row["timestamp"]), [])
            timeline.append(dict(at=row["timestamp"], actor=row["actor"], fields=fields, changes=diff))
    return dict(memories=memories, assets=assets, links=links, reviews=reviews, timeline=timeline)


def projects(c):
    q = c.q
    status = ProjectStatus(q["status"]).value if "status" in q else ""
    return c.page(
        c.all(
            """SELECT id,name,substr(coalesce(nullif(progress_summary,''),description),1,90) hint,updated_at FROM projects
      WHERE (?='' OR status=?) AND instr(lower(name||description||project_type||tech_stack),?)
      ORDER BY updated_at DESC,id DESC""",
            status,
            status,
            q.get("q", "").lower(),
        ),
        lambda r: hit("project", r["id"], r["name"], r["hint"]),
    )


def book(c):
    pid = c.ident
    if c.op == "create_project":
        fields = dict(c.body)
        progress = {key: fields.pop(key, "") for key in ("progress_summary", "plan_summary")}
        pid = c.rt.projects.create_project(**fields, origin=ProjectOrigin.MANUAL, actor=c.author).id
        if any(progress.values()):
            # 与项目创建共用宿主的写事务和请求回执。
            c.rt.projects.update_project(pid, **progress, actor=c.author)
    elif c.op == "edit_project":
        c.check(c.rev("project", pid))
        old = need(c.rt.projects.get_project(pid)).model_dump(mode="json")
        delta = {}
        for key, value in c.body.items():
            visible = safe(c.rt, old[key])
            if visible != old[key]:
                # Never allow a masked path, missing control or empty string to replace the original.
                if value == visible or value in ("", []):
                    continue
                raise Fault(403, "protected_field", "受保护字段须在本机原生界面核对")
            if value != old[key]:
                delta[key] = value
        if not delta:
            raise Fault(422, "no_changes", "没有可保存的修改")
        updated = c.rt.projects.update_project(pid, **delta, actor=c.author)
        entry = c.one("""SELECT timestamp FROM audit_logs WHERE target_type='project' AND target_id=?
                      AND action='project.update' ORDER BY timestamp DESC LIMIT 1""", pid)
        if entry:
            # 正文不能写入审计日志。仅在本次已解锁会话保留可读的对照数据。
            changes = [
                dict(field=key, before=safe(c.rt, old[key]), after=safe(c.rt, getattr(updated, key)))
                for key in ("progress_summary", "plan_summary") if key in delta
            ]
            if changes:
                c.state.cache[("progress", pid, entry["timestamp"])] = changes
    r = need(c.rt.projects.get_project(pid))
    related = [
        hit("asset", v["id"], v["name"])
        for v in c.all(
            f"SELECT id,name FROM assets a WHERE project_id=? AND {PUBLIC} ORDER BY updated_at DESC LIMIT 3",
            pid,
        )
    ]
    related.extend(
        hit("knowledge", v["id"], v["title"])
        for v in c.all(
            "SELECT id,title FROM knowledge WHERE source_project_id=? ORDER BY updated_at DESC LIMIT 3",
            pid,
        )
    )
    rev = c.rev("project", pid)
    raw = r.model_dump(mode="json")
    return dict(
        protected_fields=[k for k in ProjectPatch.model_fields if safe(c.rt, raw[k]) != raw[k]],
        **r.model_dump(exclude={"vault_note_path"}),
        **_project_context(c, pid, r.name),
        rev=rev,
        related=related,
        mirror=c.mirror("project", pid, rev) if c.op != "project" else c.mirror_status("project", pid),
    )


def delete_project(c):
    """只解除登记关系。文件和素材版本留在原处，不执行外部同步。"""
    from app.core.fts_sync import sync_asset_fts_in_tx, sync_project_fts_in_tx

    pid = c.ident
    current = need(c.rt.projects.get_project(pid))
    rev = c.rev("project", pid)
    c.check(rev)
    if current.status != ProjectStatus.DEPRECATED:
        raise Fault(409, "active_project", "只有已停用项目可以删除")

    def remove(conn):
        assets = conn.execute("SELECT id FROM assets WHERE project_id=?", (pid,)).fetchall()
        for link in conn.execute(
            "SELECT id,related_project_ids FROM people_entities WHERE instr(related_project_ids,?)>0",
            (pid,),
        ).fetchall():
            ids = json.loads(link["related_project_ids"] or "[]")
            if isinstance(ids, list) and pid in ids:
                conn.execute("UPDATE people_entities SET related_project_ids=? WHERE id=?",
                             (json.dumps([i for i in ids if i != pid]), link["id"]))
        conn.execute("DELETE FROM vault_sync_state WHERE entity_type='project' AND entity_id=?", (pid,))
        conn.execute("DELETE FROM projects WHERE id=? AND status='deprecated'", (pid,))
        sync_project_fts_in_tx(conn, pid)
        for a in assets:
            sync_asset_fts_in_tx(conn, a["id"])
        conn.execute("DELETE FROM entity_versions WHERE kind='project' AND id=?", (pid,))
        conn.execute("INSERT INTO ui_events(topic,entity_id,rev) VALUES('project',?,?)", (pid, rev+1))
        c.rt.audit.record_in_tx(conn, actor=c.author, action="project.delete",
                                target_type="project", target_id=pid, details={"assets_retained":len(assets)})

    c.db.write_transaction(remove)
    return {"id": pid, "rev": rev + 1}


HANDLERS = {
    "orrery": orrery,
    "find": find,
    "directory": directory,
    "projects": projects,
    "project": book,
    "edit_project": book,
    "delete_project": delete_project,
    "create_project": book,
}
