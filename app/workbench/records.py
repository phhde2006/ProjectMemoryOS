"""个人记录。普通名片写入数据库，微信名册只写本机独立密文。"""

from datetime import datetime, date
import json
from app.memory.models import VERIFICATION_GRADE_MAP
from app.memory.people_manager import RelationshipType
from app.security.local_contacts import ContactConflict, LocalContacts, LocalContactsError
from app.workbench.common import (
    Fault,
    conflict,
    flag,
    hit,
    need,
    number,
    now,
    PENDING_MEMORY,
    memory_counts,
)


def card(m):
    return dict(
        id=m.memory_id,
        rev=m.current_revision,
        title=m.title or m.content[:70],
        category=m.category,
        verification_status=m.verification_status,
        verification_grade=m.verification_grade,
        expiration_status=m.expiration_status,
        confidence=m.confidence,
        updated_at=m.updated_at,
    )


def memories(c):
    q = c.q
    filters, args = [], []
    for k in ("category", "expiration_status", "verification_status"):
        if k in q:
            filters.append(k + "=?")
            args.append(q[k])
    if flag(q, "needs_verification"):
        filters.append(PENDING_MEMORY)
    elif not flag(q, "include_inactive") and "expiration_status" not in q:
        filters.append("expiration_status IN ('active','expiring_soon')")
    if "query" in q:
        filters.append("instr(lower(title||content||tags),?)")
        args.append(q["query"].lower())
    minimum = float(q.get("min_confidence", 0))
    if not 0 <= minimum <= 1:
        raise Fault()
    cond = " AND ".join(["confidence>=?", *filters])
    order = {"recent": "updated_at DESC,memory_id DESC", "earliest": "updated_at,memory_id",
             "title": "title COLLATE NOCASE,memory_id", "confidence": "confidence DESC,updated_at DESC"}.get(
        q.get("sort", "recent"))
    if not order:
        raise Fault()
    rows = c.all(
        f"""SELECT memory_id id,current_revision rev,
    coalesce(nullif(title,''),substr(content,1,70)) title,category,verification_status,
    expiration_status,confidence,updated_at,
    EXISTS(SELECT 1 FROM memory_revisions r WHERE r.memory_id=personal_memories.memory_id
           AND r.revision_number=personal_memories.current_revision AND r.operation='review_checked') reviewed
    FROM personal_memories WHERE {cond} ORDER BY {order}""",
        minimum,
        *args,
    )
    return c.page(
        rows, lambda r: dict(r, verification_grade=VERIFICATION_GRADE_MAP[r["verification_status"]])
    )


def memory(c):
    mid = c.ident
    mm = c.rt.memories
    if c.op == "add_memory":
        body = dict(c.body)
        if body.get("source_id"):
            need(c.one("SELECT id FROM source_materials WHERE id=?", body["source_id"]))
        else:
            body["source_id"] = ""
        if body.get("expires_at"):
            body["expires_at"] = body["expires_at"].isoformat()
        rec = mm.create_memory(**body, actor=c.author)
        mid = rec.memory_id
        c.mirror("memory", mid, rec.current_revision)
    if c.op == "memory_revision":
        return c.revision("memory", mid, c.path["number"])
    p = mm.trace_provenance(mid)
    return dict(
        **card(p.memory),
        reviewed=any(r.revision_number==p.memory.current_revision and r.operation=="review_checked" for r in p.revisions),
        evidence_assets=[
            hit("asset", a["id"], a["name"]) for a in c.all(
                """SELECT DISTINCT a.id,a.name FROM assets a
                   WHERE a.security_classification IN ('public','internal')
                     AND (a.id IN (SELECT linked_asset_id FROM source_materials WHERE id=?)
                     OR a.id IN (SELECT ka.asset_id FROM knowledge_assets ka
                                 JOIN knowledge k ON k.id=ka.knowledge_id
                                 WHERE k.source_material_id=?)) LIMIT 20""",
                p.memory.source_id, p.memory.source_id)
        ] if p.memory.source_id else [],
        content=p.memory.content,
        tags=p.memory.tags,
        expires_at=p.memory.expires_at,
        source=c.excerpt(p.memory.source_id),
        related=[hit("memory", r.memory_id, r.title) for r in p.related_memories],
        revisions=[c.rev_label(r.model_dump()) for r in p.revisions],
        impacted=[
            hit("knowledge", x["id"], x["title"])
            for x in p.impacted_knowledge
            if x.get("id") and x.get("title")
        ],
    )


def applied(c, m, op):
    return dict(
        target_id=m.memory_id,
        rev=m.current_revision,
        grade=m.verification_grade,
        operation=op,
        mirror=c.mirror("memory", m.memory_id, m.current_revision),
    )


def update(c):
    mm = c.rt.memories
    b = dict(c.body)
    mid = c.ident or b["primary_id"]
    rec = need(mm.get_memory(mid))
    c.check(rec.current_revision)
    reason = b.pop("reason")
    if c.op == "review_memory":
        action = b["action"]
        if rec.verification_grade == "A":
            raise Fault(403, "native_required", "A 级记忆须通过原生窗口逐条确认")
        if action == "restore":
            if rec.expiration_status not in ("archived", "expired", "revoked"):
                conflict()
            fields = {"expiration_status": "active"}
            operation = "restore"
        elif action == "downgrade":
            if rec.verification_grade not in ("B","C") or rec.expiration_status not in ("active","expiring_soon"):
                conflict()
            fields = {"verification_status": "unconfirmed", "confidence": min(rec.confidence, .5)}
            operation = "downgrade"
        else:
            # 核实只标记当前修订，不伪造来源或把推断升级为本人亲述。正文再改后重新待核实。
            if not c.one(f"SELECT 1 FROM personal_memories WHERE memory_id=? AND {PENDING_MEMORY}",mid):
                conflict()
            fields = {}
            operation = "review_checked"
        result = mm.update_memory(mid, **fields, actor=c.author, change_reason=reason, operation=operation)
        return applied(c, result.memory, operation)
    if c.op == "confirm_memory":
        if rec.expiration_status not in ("active", "expiring_soon"):
            conflict()
        return applied(c, mm.confirm_memory(mid, reason=reason, actor="user").memory, "confirm")
    if c.op == "merge":
        if rec.verification_grade == "A" or rec.expiration_status != "active":
            conflict()
        ids = []
        for d in b["duplicates"]:
            m = need(mm.get_memory(d["id"]))
            if m.current_revision != d["rev"]:
                raise Fault(412, "stale_revision", "副本已更新")
            if (
                m.category != rec.category
                or m.verification_grade != rec.verification_grade
                or m.expiration_status != "active"
                or d["id"] in [mid, *ids]
            ):
                conflict()
            ids.append(m.memory_id)
        result = mm.merge_memories(primary_id=mid, duplicate_ids=ids, reason=reason, actor="user")
        for key in ids:
            c.mirror("memory", key, mm.get_memory(key).current_revision)
        return applied(c, result.memory, "merge")

    op = "update"
    if c.op == "rollback_memory":
        old = c.revision("memory", mid, b["target_revision"])
        if old["content"] == "内容已隐藏":
            raise Fault(403,"sensitive_blocked","请在原生窗口核对受限版本")
        b = {"content": old["content"], "title": old["title"]}
        if rec.verification_grade != "A":
            b["verification_status"] = "unconfirmed"
        op = "rollback"
    elif c.op == "retire_memory":
        b = {"expiration_status": b["mode"]}
        op = "archive"
    elif rec.verification_grade == "B" and b.get("content", rec.content) != rec.content:
        b["verification_status"] = "unconfirmed"
    if rec.verification_grade == "A":
        if set(b) - {"content", "title", "expiration_status", "category"}:
            conflict()
        approval = mm.create_pending_approval(
            action_type="memory_update_user_stated",
            target_type="personal_memory",
            target_id=mid,
            summary=f"请求修改已确认的记忆《{rec.title[:80]}》",
            payload=dict(b, memory_id=mid, change_reason=reason),
            requested_by="desktop_ui",
        )
        c.status = 202
        return dict(
            approval_id=approval.id, target_id=mid, status="pending", base_rev=rec.current_revision
        )
    res = mm.update_memory(mid, **b, actor=c.author, change_reason=reason, operation=op)
    return applied(c, res.memory, op)


def review(c, r, detail=False):
    m = c.rt.memories.get_memory(r["target_id"])
    can = bool(
        m
        and r["action_type"] == "memory_update_user_stated"
        and r["status"] == "pending"
        and m.current_revision == r["base_rev"]
    )
    out = {
        k: r[k]
        for k in (
            "id",
            "target_id",
            "base_rev",
            "status",
            "action_type",
            "summary",
            "requested_by",
            "created_at",
        )
    }
    out.update(rev=c.rev("approval", r["id"]), can_approve=can)
    if detail:
        b = json.loads(r["payload_json"])
        if can and b.get("file_digest"):
            out["can_approve"] = c.rt.vault.versions.approval_current(r["id"], b["file_digest"])
        out.update(
            target_title=m.title if m else "",
            reason=str(b.get("change_reason") or b.get("reason") or ""),
            decision_note=r.get("decision_note",""),
            changes=[
                dict(field=k, before=str(getattr(m, k, "")), after=str(v))
                for k, v in b.items()
                if k in {"title", "content", "category", "confidence", "expiration_status"}
                and v is not None
                and str(v) != str(getattr(m, k, ""))
            ],
            source=c.excerpt(m.source_id if m else None),
        )
    return out


def approvals(c):
    if c.op == "approvals":
        return c.page(
            c.all(
                "SELECT * FROM pending_approvals WHERE status=? ORDER BY created_at DESC,id DESC",
                c.q.get("status", "pending"),
            ),
            lambda r: review(c, r),
        )

    def current():
        return need(c.one("SELECT * FROM pending_approvals WHERE id=?", c.ident))

    rec = review(c, current(), c.op == "approval")
    if c.op == "approval":
        return rec
    c.check(rec["rev"])
    if rec["status"] != "pending" or (c.body.get("decision") == "approved" and not rec["can_approve"]):
        conflict()
    if c.op == "supplement":
        # 本地留下补充说明，保持待处理状态，不代表已向申请人发信。
        c.db.write_transaction(lambda conn: conn.execute(
            "UPDATE pending_approvals SET decision_note=? WHERE id=? AND status='pending'",
            (c.body["note"], c.ident)))
        c.rt.audit.record(actor=c.author,action="approval.supplement",target_type="approval",
                          target_id=c.ident,details={"status":"pending"})
        return review(c, current(), True)
    result = c.rt.memories.decide_approval(c.ident, **c.body, actor="user")
    m = c.rt.memories.get_memory(rec["target_id"])
    return dict(
        approval=review(c, current()),
        applied=applied(c, m, "approved") if result.status == "approved" else None,
    )


def _local_label(row):
    # 微信只代表来源，不据此推断关系或亲密度。列表不返回昵称、原图或其他个人资料。
    return dict(
        id=row["id"], rev=row["rev"], display_name=row["name"], relationship_type="wechat",
        organization="", role="", closeness=None, last_contact_date="", needs_review=row["needs_review"],
        status=row["status"], updated_at=row["updated_at"],
    )


def _local_person(c):
    store = LocalContacts(c.rt.config.data_dir)
    try:
        if c.op not in ("person", "edit_person", "archive_person"):
            raise Fault(404, "not_found", "本机名片不提供该操作。")
        row = need(store.get(c.ident))
        if c.op == "person":
            return dict(
                **_local_label(row), contact_hidden=False, mirror="off",
                profile={k: row[k] for k in ("name", "nickname", "image")},
            )
        c.check(row["rev"])
        if c.op == "archive_person":
            changes = {"status": "archived" if c.body["archived"] else "active"}
        else:
            changes = c.body
            if set(changes) - {"name", "nickname", "needs_review"} or len(changes.get("nickname", "")) > 200:
                raise Fault()
        return _local_label(store.update(c.ident, row["rev"], **changes))
    except ContactConflict:
        raise Fault(412, "stale_revision", "名片已变化，请刷新后重试。") from None
    except LocalContactsError:
        raise Fault(409, "local_contacts_unavailable", "本机微信名册暂时不可用，请核对后重试。") from None


def people(c):
    q = c.q
    args = [number(q.get("min_closeness", 1), 1, 5)]
    filters = ["closeness>=?"]
    archived = flag(q, "include_archived")
    if not archived:
        filters.append("status='active'")
    requested = q.get("relationship_type", [])
    kinds = [RelationshipType(x) for x in requested if x != "wechat"]
    if "relationship_type" in q:
        filters.append("relationship_type IN (" + ",".join("?" * len(kinds)) + ")" if kinds else "0")
        args += kinds
    if "q" in q:
        filters.append("instr(lower(name||nickname||organization||tags||role||relationship),?)")
        args.append(q["q"].lower())
    rows = c.all(
        """SELECT p.id,p.name,coalesce(nullif(nickname,''),name) display_name,organization,role,
        relationship_type,closeness,last_contact_date,status,updated_at,v.rev FROM people_entities p
        JOIN entity_versions v ON v.kind='person' AND v.id=p.id WHERE """
        + " AND ".join(filters)
        + " ORDER BY closeness DESC,last_contact_date DESC,p.id DESC",
        *args,
    )
    if "min_closeness" not in q and (not requested or "wechat" in requested):
        term = q.get("q", "").casefold()
        try:
            contacts = LocalContacts(c.rt.config.data_dir).summaries()
        except LocalContactsError:
            if "wechat" in requested:
                raise Fault(409, "local_contacts_unavailable", "当前账户无法打开本机微信名册。") from None
            # 单独名册不可用时，普通人物的分页、检索和编辑仍能继续。
            contacts = []
        rows.extend(
            _local_label(r) for r in contacts
            if (archived or r["status"] == "active")
            and (not term or term in r["name"].casefold() or term in r["nickname"].casefold())
        )
    return c.page(rows)


def person_label(c, p):
    return dict(
        id=p.id,
        rev=c.rev("person", p.id),
        name=p.name,
        display_name=p.nickname or p.name,
        organization=p.organization,
        role=p.role,
        relationship_type=p.relationship_type,
        closeness=p.closeness,
        last_contact_date=p.last_contact_date,
        status=p.status,
        updated_at=p.updated_at,
    )


def refresh_contact(c, pid):
    c.db.write_transaction(
        lambda conn: conn.execute(
            """UPDATE people_entities SET last_contact_date=
        max(manual_last_contact_date,coalesce((SELECT max(interaction_date) FROM person_interactions
        WHERE person_id=? AND archived_at IS NULL),'')),updated_at=? WHERE id=?""",
            (pid, now(), pid),
        )
    )


def person(c):
    pm = c.rt.people
    b = c.body
    pid = c.ident
    if pid and pid.startswith("wx-"):
        return _local_person(c)
    if "needs_review" in b:
        raise Fault()
    for k in ("first_met_date", "last_contact_date", "birthday"):
        if b.get(k):
            d = b[k]
            datetime.strptime("2000-" + d if k == "birthday" and len(d) == 5 else d, "%Y-%m-%d")
    for k, table, pk in (
        ("related_memory_ids", "personal_memories", "memory_id"),
        ("related_project_ids", "projects", "id"),
    ):
        if k in b:
            b[k] = list(dict.fromkeys(b[k]))
            for key in b[k]:
                need(c.one(f"SELECT 1 FROM {table} WHERE {pk}=?", key))
    if any(
        (isinstance(v, str) and len(v) > 2000) or (isinstance(v, list) and len(v) > 64) for v in b.values()
    ):
        raise Fault()
    if c.op == "add_person":
        pid = pm.create_person(**b, actor=c.author).id
    else:
        p = need(pm.get_person(pid))
        if c.op == "person":
            fields = p.model_dump(
                exclude={"id", "status", "updated_at", "created_at", "vault_note_path", "vault_checksum"}
            )
            fields["contact_info"] = ""
            return dict(
                **person_label(c, p),
                profile=fields,
                contact_hidden=bool(p.contact_info),
                mirror=c.mirror_status("person", pid),
            )
        if c.op == "contact":
            return dict(contact_info=p.contact_info, hide_after_seconds=30)
        c.check(c.rev("person", pid))
        if c.op == "archive_person":
            pm.archive_person(pid, **b, actor=c.author)
        else:
            pm.update_person(pid, **b, actor=c.author)
    if "last_contact_date" in b:
        c.db.write_transaction(
            lambda conn: conn.execute(
                "UPDATE people_entities SET manual_last_contact_date=? WHERE id=?",
                (b["last_contact_date"], pid),
            )
        )
        refresh_contact(c, pid)
    p = pm.get_person(pid)
    c.mirror("person", pid, c.rev("person", pid))
    return person_label(c, p)


def interactions(c):
    pid = c.ident
    p = need(c.rt.people.get_person(pid))

    def one(r):
        return dict(
            **{
                k: r[k]
                for k in (
                    "id",
                    "person_id",
                    "interaction_date",
                    "channel",
                    "summary",
                    "follow_up",
                    "mood",
                    "created_at",
                )
            },
            archived=r["archived_at"] is not None,
            rev=c.rev("interaction", r["id"]),
        )

    if c.op == "interactions":
        cond = "" if flag(c.q, "include_archived") else " AND archived_at IS NULL"
        return c.page(
            c.all(
                "SELECT * FROM person_interactions WHERE person_id=?"
                + cond
                + " ORDER BY interaction_date DESC,created_at DESC,id DESC",
                pid,
            ),
            one,
        )
    iid = c.path.get("interaction_id")

    def row():
        return need(c.one("SELECT * FROM person_interactions WHERE id=? AND person_id=?", iid, pid))

    if c.op == "interaction":
        return one(row())
    if p.status != "active":
        conflict()
    b = dict(c.body)
    if "interaction_date" in b:
        if b["interaction_date"] > date.today():
            raise Fault()
        b["interaction_date"] = b["interaction_date"].isoformat()
    if c.op == "add_interaction":
        c.check(c.rev("person", pid))
        iid = c.rt.people.add_interaction(person_id=pid, actor=c.author, **b).id
    else:
        current = one(row())
        c.check(current["rev"])
        if c.op == "archive_interaction":
            b = {"archived_at": now() if b["archived"] else None}
        elif current["archived"]:
            conflict()
        b["updated_at"] = now()
        # Keys originate exclusively from InteractionInPatch or the archive mapping above.
        cols = ", ".join(k + "=?" for k in b)
        c.db.write_transaction(
            lambda conn: conn.execute(
                f"UPDATE person_interactions SET {cols} WHERE id=? AND person_id=?",
                (*b.values(), iid, pid),
            )
        )
        c.rt.audit.record(
            actor=c.author,
            action=c.op,
            target_type="person",
            target_id=pid,
            details={"interaction_id": iid},
        )
        refresh_contact(c, pid)
    rev = c.rev("person", pid)
    return dict(
        interaction=one(row()),
        person_rev=rev,
        last_contact_date=c.rt.people.get_person(pid).last_contact_date,
        mirror=c.mirror("person", pid, rev),
    )


HANDLERS = {
    "memories": memories,
    "memory_counts": memory_counts,
    "people": people,
    **dict.fromkeys(("memory", "memory_revision", "add_memory"), memory),
    **dict.fromkeys(("edit_memory", "retire_memory", "rollback_memory", "confirm_memory", "review_memory", "merge"), update),
    **dict.fromkeys(("approvals", "approval", "decide", "supplement"), approvals),
    **dict.fromkeys(("person", "add_person", "edit_person", "archive_person", "contact"), person),
    **dict.fromkeys(
        ("interaction", "interactions", "edit_interaction", "archive_interaction", "add_interaction"),
        interactions,
    ),
}
