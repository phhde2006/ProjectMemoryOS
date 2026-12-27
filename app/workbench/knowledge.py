from collections import defaultdict
import re

from app.workbench.common import Fault, flag, number, need, conflict, hit, safe
from app.workbench.models import KnowledgeRelationType, ValidationStatus


def articles(c):
    filters = ["instr(lower(title||content||core_concepts),?)"]
    args = [c.q.get("query", "").lower()]
    for key in ("source_project_id", "knowledge_type", "validation_status"):
        if key in c.q:
            filters.append(key + "=?")
            args.append(c.q[key])

    def summary(r):
        result = hit("knowledge", r["id"], r["title"], r["knowledge_type"])
        return dict(
            **result, rev=r["current_revision"], updated_at=r["updated_at"],
            validation_status=r["validation_status"], citation_count=r["citations"],
            source_project_id=r["source_project_id"] if r["source_project_name"] else None,
            source_project_name=safe(c.rt, r["source_project_name"]) if r["source_project_name"] else None,
            lead=safe(c.rt, r["lead"]).split("\n", 1)[0][:160],
        )

    return c.page(
        c.all(
            """SELECT id,title,knowledge_type,updated_at,current_revision,validation_status,
               source_project_id,(SELECT p.name FROM projects p WHERE p.id=knowledge.source_project_id) AS source_project_name,
               CASE WHEN json_valid(source_citations) THEN json_array_length(source_citations) ELSE 0 END
                   AS citations,CASE WHEN knowledge_type='draft' THEN content ELSE '' END AS lead
               FROM knowledge WHERE """
            + " AND ".join(filters)
            + " ORDER BY updated_at DESC,id DESC",
            *args,
        ), summary,
    )


_CITATION = re.compile(r"pmos:(asset|memory|project|person|knowledge|source)/([\w-]{1,96})(?:/version/([\w-]{1,96}))?", re.ASCII)


def references(c, rec):
    # 只解析本机已有的显式关联，不把自然语言、路径或网址当成可执行链接。
    from app.workbench.catalog import DOMAINS

    found = {}
    for citation in rec.source_citations:
        match = _CITATION.fullmatch(citation)
        if not match:
            continue
        kind, key, version = match.groups()
        if version and kind != "asset":
            continue
        table, pk, title, _, visible = DOMAINS[kind]
        row = c.one(f"SELECT {title} AS label FROM {table} WHERE {pk}=? AND {visible}", key)
        if not row:
            continue
        hint = ""
        if version:
            v = c.one("SELECT version_number FROM asset_versions WHERE asset_id=? AND id=?", key, version)
            if not v:
                continue
            hint = "v" + str(v["version_number"])
        found[kind, key, version] = hit(kind, key, row["label"], hint, version)

    if rec.source_project_id:
        project = c.one("SELECT id,name FROM projects WHERE id=?", rec.source_project_id)
        if project:
            found["project", project["id"], None] = hit("project", project["id"], project["name"])
    for row in c.all(
        """SELECT DISTINCT a.id,a.name FROM assets a WHERE a.security_classification IN ('public','internal')
        AND (a.id IN (SELECT asset_id FROM knowledge_assets WHERE knowledge_id=?)
          OR a.id IN (SELECT linked_asset_id FROM source_materials WHERE id=?)) ORDER BY a.name,a.id""",
        rec.id, rec.source_material_id,
    ):
        if not any(k == "asset" and i == row["id"] for k, i, _ in found):
            found["asset", row["id"], None] = hit("asset", row["id"], row["name"])
    return list(found.values())


_CHECKBOX = re.compile(r"^([ \t]*(?:[-*+]|\d+[.)])\s+\[)([ xX-])(\]\s+)(\S.*)$")
_TASK_STATES = {" ": "open", "x": "done", "-": "ignored"}


def _checkboxes(content):
    # 仅识别原笔记的 Markdown 待办。代码示例和模型推断附录不能直接改写。
    fence = None
    for index, line in enumerate(content.split("### AI 推断补充", 1)[0].splitlines()):
        stripped = line.lstrip()
        if stripped.startswith(("```", "~~~")):
            marker = stripped[0]
            if fence in (None, marker):
                fence = None if fence else marker
        if not fence and (match := _CHECKBOX.fullmatch(line)):
            yield index, match


def tasks(c):
    if c.op == "article_tasks":
        rows = []
        for rec in c.all(
            """SELECT id,current_revision,title,content FROM knowledge WHERE instr(content,']')
               AND validation_status NOT IN ('deprecated','rejected') ORDER BY updated_at DESC,id"""
        ):
            if safe(c.rt, rec["content"]) != rec["content"]:
                continue
            for line, match in _checkboxes(rec["content"]):
                rows.append(dict(
                    id=rec["id"], rev=rec["current_revision"], line=line, title=rec["title"],
                    text=match[4], state=_TASK_STATES[match[2].lower()],
                ))
        return c.page(rows)
    rec = need(c.rt.knowledge.get_knowledge(c.ident))
    c.check(rec.current_revision)
    if safe(c.rt, rec.content) != rec.content or rec.validation_status in ("deprecated", "rejected"):
        raise Fault(403, "protected_note", "当前笔记不可改写")
    line = c.body["line"]
    match = need(dict(_checkboxes(rec.content)).get(line))
    mark = {"open": " ", "done": "x", "ignored": "-"}[c.body["action"]]
    lines = rec.content.splitlines(keepends=True)
    pos = match.start(2)
    lines[line] = lines[line][:pos] + mark + lines[line][pos + 1:]
    saved = c.rt.knowledge.update_knowledge(
        rec.id, content="".join(lines), actor=c.author, change_reason="更新笔记中的待办状态",
    )
    c.mirror("knowledge", rec.id, saved.current_revision)
    return dict(id=rec.id, rev=saved.current_revision, line=line, title=rec.title,
                text=match[4], state=_TASK_STATES[mark])


def edge(r, origin="record", src="knowledge", dest="knowledge"):
    return dict(
        id=r["id"],
        source_id=src + "_" + r["source_knowledge_id"],
        target_id=dest + "_" + r["target_knowledge_id"],
        relation_type=r["relation_type"].upper(),
        evidence=r["evidence"],
        confidence=r["confidence"],
        origin=origin,
        source=None,
    )


def article(c):
    k = c.rt.knowledge
    b = dict(c.body)
    if any(not x.strip() or x.lower().startswith("api:") for x in b.get("source_citations", [])):
        raise Fault(422, "missing_evidence", "请填写具体来源")
    if c.op == "write_article":
        rec = k.create_knowledge(**b, actor=c.author)
    elif c.op == "article_revision":
        return c.revision("knowledge", c.ident, c.path["number"])
    else:
        rec = need(k.get_knowledge(c.ident))
        if c.op != "article":
            c.check(rec.current_revision)
            if c.op == "check_candidate":
                if rec.validation_status != ValidationStatus.CANDIDATE:
                    conflict()
                rec = k.update_knowledge(
                    c.ident, validation_status=ValidationStatus(b["decision"]),
                    actor=c.author, change_reason="核对候选知识",
                )
            elif c.op == "edit_article":
                reason = b.pop("reason")
                if not b.get("source_citations", rec.source_citations):
                    raise Fault(422, "missing_evidence")
                if (
                    "content" in b
                    and "### AI 推断补充" in rec.content
                    and "### AI 推断补充" not in b["content"]
                ):
                    b["content"] += "\n\n### AI 推断补充" + rec.content.split("### AI 推断补充", 1)[1]
                rec = k.update_knowledge(c.ident, **b, change_reason=reason, actor=c.author)
            else:
                rec = k.rollback_knowledge(c.ident, b["target_revision"], actor=c.author)
                if not rec.source_citations:
                    raise Fault(422, "missing_evidence")
    rid = rec.id
    out = rec.model_dump(
        include={
            "id",
            "title",
            "content",
            "source_citations",
            "knowledge_type",
            "core_concepts",
            "applicable_conditions",
            "limitations",
            "source_project_id",
            "extraction_mode",
            "validation_status",
        }
    )
    parts = rec.content.split("### AI 推断补充", 1)
    out["content"] = parts[0]
    relations = c.all(
        "SELECT * FROM knowledge_relations WHERE source_knowledge_id=? OR target_knowledge_id=?", rid, rid
    )
    return dict(
        **out,
        rev=rec.current_revision,
        references=references(c, rec),
        facts=rec.key_facts,
        inferred_notes=parts[1:],
        sources=[c.excerpt(rec.source_material_id)] if rec.source_material_id else [],
        revisions=[c.rev_label(x.model_dump()) for x in k.list_revisions(rid)],
        conflict_ids=[
            r["id"]
            for r in c.all(
                """SELECT id FROM knowledge_conflicts
                    WHERE status='open' AND (entity_a_id=? OR entity_b_id=?)""",
                rid,
                rid,
            )
        ],
        relations=[edge(x) for x in relations if len(x["evidence"].strip()) >= 4],
        mirror=c.mirror("knowledge", rid, rec.current_revision)
        if c.op != "article"
        else c.mirror_status("knowledge", rid),
    )


def link(c):
    b = c.body
    if c.one(
        "SELECT id FROM knowledge_relations WHERE source_knowledge_id=? AND target_knowledge_id=? AND upper(relation_type)=?",
        b["source_knowledge_id"],
        b["target_knowledge_id"],
        b["relation_type"],
    ):
        conflict()
    return edge(c.rt.knowledge.link_knowledge(**b, actor=c.author).model_dump())


def graph(c):
    q = c.q
    cap = number(q.get("max_nodes", 80), 10, 300)
    depth = number(q.get("depth", 2), 1, 5)
    types = {KnowledgeRelationType(v).value for v in q.get("relation_types", [])}
    nodes = {}
    edges = {}
    truncated = False
    absent = 0
    allowed = {"knowledge"}
    for k, field, default in [
        ("project", "include_projects", True),
        ("memory", "include_memories", True),
        ("source", "include_sources", False),
    ]:
        if flag(q, field, default):
            allowed.add(k)
    info = {
        "knowledge": ("knowledge", "id", "title"),
        "memory": ("personal_memories", "memory_id", "title"),
        "project": ("projects", "id", "name"),
        "source": ("source_materials", "id", "title"),
    }
    clashes = defaultdict(list)
    for x in c.all("SELECT id,entity_a_id,entity_b_id FROM knowledge_conflicts WHERE status='open'"):
        for side in ("a", "b"):
            clashes[x["entity_" + side + "_id"]].append(x["id"])

    def node(kind, key, label):
        nonlocal truncated
        uid = kind + "_" + key
        if uid in nodes:
            return True
        if len(nodes) >= cap:
            truncated = True
            return False
        nodes[uid] = dict(**hit(kind, uid, label), entity_id=key, degree=0, conflict_ids=clashes[key])
        return True

    def insert(e):
        nonlocal truncated
        if e["id"] in edges or (types and e["relation_type"] not in types):
            return
        if len(edges) >= 800:
            truncated = True
            return
        if e["source_id"] in nodes and e["target_id"] in nodes:
            edges[e["id"]] = e
            for k in ("source_id", "target_id"):
                nodes[e[k]]["degree"] += 1

    if q.get("center_id"):
        key = q["center_id"]
        for kind, (table, pk, label) in info.items():
            if kind not in allowed or q.get("center_kind", kind) != kind:
                continue
            r = c.one(f"SELECT {label} label FROM {table} WHERE {pk}=?", key)
            if r:
                node(kind, key, r["label"])
                break
        if not nodes:
            need(None)
    else:
        rows = c.all("SELECT id,title FROM knowledge ORDER BY updated_at DESC,id LIMIT ?", cap + 1)
        for r in rows[: max(1, int(cap * 0.7))]:
            node("knowledge", r["id"], r["title"])
        truncated = len(rows) > len(nodes)
    seen = set()
    for level in range(depth + 1):
        frontier = [n for n in nodes.values() if n["id"] not in seen]
        if not frontier:
            break
        seen.update(n["id"] for n in frontier)
        for n in frontier:
            kind, key = n["kind"], n["entity_id"]
            if kind == "knowledge":
                rows = c.all(
                    """SELECT r.*,a.title st,b.title tt FROM knowledge_relations r
                    JOIN knowledge a ON a.id=r.source_knowledge_id JOIN knowledge b ON b.id=r.target_knowledge_id
                    WHERE r.source_knowledge_id=? OR r.target_knowledge_id=?
                    ORDER BY r.relation_type='CONTRADICTS' DESC,r.id LIMIT 801""",
                    key,
                    key,
                )
                for r in rows:
                    if types and r["relation_type"].upper() not in types:
                        continue
                    if len(r["evidence"].strip()) < 4:
                        absent += int(key == r["source_knowledge_id"])
                        continue
                    if level < depth:
                        node(kind, r["source_knowledge_id"], r["st"])
                        node(kind, r["target_knowledge_id"], r["tt"])
                    insert(edge(r))

            def projection(src, dest, rel, caption):
                if types and rel not in types:
                    return
                if level < depth:
                    node(*src)
                    node(*dest)
                from app.workbench.common import digest

                insert(
                    edge(
                        dict(
                            id=digest([src[1], dest[1], rel]),
                            source_knowledge_id=src[1],
                            target_knowledge_id=dest[1],
                            relation_type=rel,
                            evidence=caption,
                            confidence=1,
                        ),
                        "projection",
                        src[0],
                        dest[0],
                    )
                )

            for target, table, col, field, rel in [
                ("project", "projects", "name", "source_project_id", "APPLIED_IN"),
                ("source", "source_materials", "title", "source_material_id", "DERIVED_FROM"),
            ]:
                if target not in allowed or kind not in ("knowledge", target):
                    continue
                keycol = "k.id" if kind == "knowledge" else "t.id"
                for r in c.all(
                    f"SELECT k.id,k.title,t.id tid,t.{col} label FROM knowledge k JOIN {table} t ON k.{field}=t.id WHERE {keycol}=? LIMIT 301",
                    key,
                ):
                    projection(
                        ("knowledge", r["id"], r["title"]),
                        (target, r["tid"], r["label"]),
                        rel,
                        "笔记登记的关联项目" if target == "project" else "笔记保存的原始来源",
                    )
            if kind == "memory":
                m = need(c.rt.memories.get_memory(key))
                for target in m.related_memory_ids[:cap]:
                    other = c.rt.memories.get_memory(target)
                    if other:
                        projection(
                            ("memory", key, m.title),
                            ("memory", target, other.title),
                            "RELATED_TO",
                            "明确关联的记忆",
                        )
        if not q.get("center_id") and level == 0 and "memory" in allowed:
            for r in c.all(
                "SELECT memory_id,title FROM personal_memories WHERE expiration_status='active' ORDER BY updated_at DESC LIMIT 12"
            ):
                node("memory", r["memory_id"], r["title"])
    return dict(
        nodes=list(nodes.values()),
        edges=list(edges.values()),
        truncated=truncated,
        missing_evidence_count=absent,
        watermark=c.one("SELECT coalesce(max(seq),0) n FROM ui_events")["n"],
    )


def clash(c, r):
    out = {k: r[k] for k in ("id", "evidence", "status", "severity", "resolution_note")}
    for side in ("a", "b"):
        key = r["entity_" + side + "_id"]
        kind = r["entity_" + side + "_type"]
        if kind in ("memory", "personal_memory"):
            kind = "memory"
            obj = c.rt.memories.get_memory(key)
        else:
            kind = "knowledge"
            obj = c.rt.knowledge.get_knowledge(key)
        out[side] = hit(kind, key, obj.title if obj else "材料缺失", obj.content[:250] if obj else "")
        out[side + "_rev"] = obj.current_revision if obj else 1
    return dict(**out, rev=c.rev("conflict", r["id"]), summary=r["conflict_summary"])


def conflicts(c):
    if c.op == "conflicts":
        return c.page(
            c.all(
                "SELECT * FROM knowledge_conflicts WHERE status=? ORDER BY created_at DESC,id DESC",
                c.q.get("status", "open"),
            ),
            lambda r: clash(c, r),
        )

    def get():
        return clash(c, need(c.one("SELECT * FROM knowledge_conflicts WHERE id=?", c.ident)))

    r = get()
    c.check(r["rev"])
    if r["status"] != "open" or any(c.body[k] != r[k] for k in ("a_rev", "b_rev")):
        conflict()
    choice = c.body.get("choice", "explain")
    if choice in ("source", "merge"):
        if r["a"]["kind"] != "knowledge" or r["b"]["kind"] != "knowledge":
            raise Fault(422, "not_two_notes", "涉及记忆，请先到记忆页逐条核对")
        a, b = (need(c.rt.knowledge.get_knowledge(r[side]["id"])) for side in ("a", "b"))
        if a.id == b.id or c.body["status"] != "resolved":
            raise Fault()
        if any(safe(c.rt, x.content) != x.content for x in (a, b)):
            raise Fault(403, "protected_note", "不能直接采用受保护的正文")
        # 仅替换用户所见的笔记正文，保留原笔记单列的 AI 附录，不将推断变成事实。
        original = a.content.partition("### AI 推断补充")
        content = b.content.partition("### AI 推断补充")[0] if choice == "source" else c.body.get("merged_content")
        if not content or not content.strip() or "### AI 推断补充" in content:
            raise Fault(422, "empty_merge", "请核对要写入的正文")
        content = content.strip() + (("\n\n" + original[1] + original[2]) if original[1] else "")
        refs = list(dict.fromkeys([*a.source_citations, "pmos:knowledge/" + b.id]))
        if len(refs) > 32 or len(content) > 30000:
            raise Fault(422, "note_limit", "请先整理过长的正文或超过 32 项的来源")
        saved = c.rt.knowledge.update_knowledge(
            a.id, content=content, source_citations=refs, actor=c.author,
            change_reason="分歧核对 · 采用来源正文" if choice == "source" else "分歧核对 · 手工合并",
        )
        c.mirror("knowledge", a.id, saved.current_revision)
    elif c.body.get("merged_content") is not None:
        raise Fault()
    c.rt.knowledge.resolve_conflict(
        c.ident, status=c.body["status"], resolution_note=c.body["resolution_note"], actor=c.author
    )
    return get()


def materials(c):
    if c.op == "material":
        need(c.one("SELECT id FROM source_materials WHERE id=?", c.ident))
        return c.excerpt(c.ident)
    st = c.q.get("status", "")
    return c.page(
        c.all(
            """SELECT s.id,s.title,s.source_type,s.status state,s.updated_at,v.rev FROM source_materials s
        JOIN entity_versions v ON v.id=s.id AND v.kind='source' WHERE (?='' OR s.status=?)
        ORDER BY s.updated_at DESC,s.id DESC""",
            st,
            st,
        )
    )


def reports(c):
    def project(r):
        return dict(
            id=r["id"],
            review_type=r["review_type"],
            period_start=r["period_start"],
            period_end=r["period_end"],
            title=r["title"],
            summary=r["summary_markdown"],
            mirror=c.mirror_status("review", r["id"]),
        )

    if c.op == "reports":
        kind = c.q.get("review_type", "")
        return c.page(
            c.all(
                "SELECT * FROM review_reports WHERE (?='' OR review_type=?) ORDER BY period_end DESC,id DESC",
                kind,
                kind,
            ),
            project,
        )
    b = dict(c.body)
    export = b.pop("save_to_vault", True)
    if (c.op == "daily" and {"days", "end_date"} & b.keys()) or (c.op == "weekly" and "target_date" in b):
        raise Fault()
    func = c.rt.reviews.generate_daily_summary if c.op == "daily" else c.rt.reviews.generate_weekly_review
    r = func(**{k: v.isoformat() if hasattr(v, "isoformat") else v for k, v in b.items()}, actor=c.author)
    if export:
        c.mirror("review", r.id, 1)
    return project(r.model_dump())


HANDLERS = {
    "articles": articles,
    "article_tasks": tasks,
    "task_choice": tasks,
    "check_candidate": article,
    "link": link,
    "graph": graph,
    **dict.fromkeys(
        ("article", "write_article", "edit_article", "article_revision", "rollback_article"), article
    ),
    "resolve": conflicts,
    "conflicts": conflicts,
    "materials": materials,
    "material": materials,
    **dict.fromkeys(("daily", "weekly", "reports"), reports),
}
