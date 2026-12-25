"""Read models. No opening files, remote calls or full graph in the orrery query."""

import math
from datetime import datetime, timezone

from app.workbench.common import Context, Fault, hit, need, now, number, safe, memory_counts
from app.workbench.models import ProjectStatus, ProjectPatch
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

    projects = c.all(
        """SELECT id,name,progress_summary,plan_summary,updated_at FROM projects WHERE status='active'
                 ORDER BY updated_at DESC,id DESC LIMIT ?""",
        number(q.get("projects", 8), 1, 10),
    )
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
    p = projects[0] if projects else None

    def excerpt(value):
        # 先筛查完整字段再截短，不能把凭据或路径截成可见的半段。
        return safe(c.rt, value or "").strip()[:140]

    return dict(
        as_of=now(),
        watermark=c.one("SELECT coalesce(max(seq),0) n FROM ui_events")["n"],
        identity=core("identity"),
        goal=core("goals"),
        marks=marks,
        recent=hit("project", p["id"], p["name"], excerpt(p["progress_summary"])) if p else None,
        recent_work=[
            dict(
                id=r["id"],
                label=r["name"],
                updated_at=r["updated_at"],
                progress=excerpt(r["progress_summary"]),
                next_action=excerpt(r["plan_summary"]),
            )
            for r in projects[:4]
        ],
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
        pid = c.rt.projects.create_project(**c.body, origin=ProjectOrigin.MANUAL, actor=c.author).id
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
        c.rt.projects.update_project(pid, **delta, actor=c.author)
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
        **r.model_dump(exclude={"origin", "vault_note_path", "created_at"}),
        rev=rev,
        related=related,
        mirror=c.mirror("project", pid, rev) if c.op != "project" else c.mirror_status("project", pid),
    )


HANDLERS = {
    "orrery": orrery,
    "find": find,
    "projects": projects,
    "project": book,
    "edit_project": book,
    "create_project": book,
}
