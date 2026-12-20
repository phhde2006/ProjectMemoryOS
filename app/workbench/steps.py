"""Durable, observed ingestion. Original documents are never moved."""

from datetime import datetime, timezone
from hashlib import sha256

from app.core.job_manager import JobType
from app.ingestion.document_parser import DocumentParser
from .assets import read_local
from .common import Fault, conflict, digest, need, now, screen, ticket


def files(rt):
    root = rt.vault.vault_dir / "00-Inbox"
    for path in rt.vault.list_inbox_files():
        if any(
            p.is_symlink() or getattr(p, "is_junction", lambda: False)() for p in [path, *path.parents]
        ):
            continue
        if path.suffix.lower() not in {".md", ".txt", ".pdf", ".docx", ".html", ".htm", ".json", ".csv"}:
            continue
        stat = path.stat()
        yield digest([path.relative_to(root).as_posix(), stat.st_size, stat.st_mtime_ns]), path, stat


def inbox(c):
    if c.op == "vault":
        v = c.rt.vault.get_vault_status()
        return dict(
            initialized=v.initialized,
            notes=v.total_markdown_notes,
            inbox=len(v.inbox_pending_files),
            conflicts=v.sync_conflicts,
            as_of=now(),
        )
    return c.page(
        [
            dict(
                id=k,
                rev=1,
                title=p.stem,
                source_type=p.suffix[1:],
                state="inbox",
                updated_at=datetime.fromtimestamp(s.st_mtime, timezone.utc).isoformat(),
            )
            for k, p, s in files(c.rt)
        ]
    )


def origin(rt, key):
    p = need(next((p for i, p, _ in files(rt) if i == key), None))
    return p, sha256(read_local(p, 16 * 1024**2)).hexdigest()


def run_wiki(c):
    b = dict(c.body)
    if b.get("project_id"):
        need(c.rt.projects.get_project(b["project_id"]))
    if b.get("inbox_id"):
        b["hash"] = c.inbox_hash
    fingerprint = digest([b.get("hash") or b.get("text", "").strip(), b.get("project_id")])
    r = c.one("SELECT job_id FROM wiki_runs WHERE fingerprint=?", fingerprint)
    if r:
        return ticket(need(c.rt.jobs.get_job(r["job_id"])))
    job = c.rt.jobs.submit_job(JobType.WIKI_INGEST, b, actor=c.author, max_retries=0)

    def save(db):
        db.execute("INSERT INTO wiki_runs(job_id,fingerprint) VALUES(?,?)", (job.id, fingerprint))
        db.executemany(
            "INSERT INTO wiki_steps(job_id,step,state) VALUES(?,?,'waiting')",
            [(job.id, i) for i in range(1, 10)],
        )

    c.db.write_transaction(save)
    return ticket(job)


def wiki_run(c):
    j = need(c.rt.jobs.get_job(c.ident))
    r = need(c.one("SELECT * FROM wiki_runs WHERE job_id=?", j.id))
    return dict(
        job_id=j.id,
        status=j.status,
        extraction_mode=r["mode"],
        source_id=r["source_id"],
        knowledge_id=r["knowledge_id"],
        relation_count=j.result.get("relation_count", 0),
        candidate_memory_ids=j.result.get("candidate_memory_ids", []),
        conflict_ids=j.result.get("conflict_ids", []),
        deduplicated_source=bool(r["dedup"]),
        stages=c.all("SELECT step,state,at,code FROM wiki_steps WHERE job_id=? ORDER BY step", j.id),
    )


def process(rt, payload, ctx):
    key = ctx.job_id
    current = 0

    def mark(i, state, code=None):
        rt.db.write_transaction(
            lambda db: db.execute(
                "UPDATE wiki_steps SET state=?,at=?,code=? WHERE job_id=? AND step=?",
                (state, now(), code, key, i),
            )
        )

    def observe(i, **extra):
        nonlocal current
        if i <= current:
            return
        if current:
            mark(current, "done")
        current = i
        if i == 4:
            rt.db.write_transaction(
                lambda db: db.execute(
                    "UPDATE wiki_runs SET source_id=?,dedup=? WHERE job_id=?",
                    (extra["source"], extra["dedup"], key),
                )
            )
        if i == 5:
            rt.db.write_transaction(
                lambda db: db.execute("UPDATE wiki_runs SET mode=? WHERE job_id=?", (extra["mode"], key))
            )
            if extra["fallback"]:
                mark(4, "warning", "offline_fallback")
        mark(i, "running")
        ctx.raise_if_cancelled()
        ctx.report_progress((i - 1) / 9, f"整理手稿 · {i}/9")

    def store(**kw):
        def save(db):
            k = rt.knowledge.create_knowledge(**kw)
            db.execute("UPDATE wiki_runs SET knowledge_id=?,checkpoint=5 WHERE job_id=?", (k.id, key))
            return k

        return rt.db.atomic(save)

    try:
        row = need(rt.db.query_one("SELECT * FROM wiki_runs WHERE job_id=?", (key,)))
        if row["knowledge_id"]:
            for n in range(1, 9):
                old = rt.db.query_one("SELECT state FROM wiki_steps WHERE job_id=? AND step=?", (key, n))
                if old["state"] not in ("done", "warning"):
                    mark(n, "skipped", "resume")
            observe(9)
            rt.vault.write_knowledge_note(need(rt.knowledge.get_knowledge(row["knowledge_id"])))
            mark(9, "done")
            return {"resumed": True}
        observe(1)
        if payload.get("inbox_id"):
            path, h = origin(rt, payload["inbox_id"])
            if h != payload["hash"]:
                conflict()
            doc = DocumentParser.parse_file(path)
            if doc.content_hash != h:
                conflict()
        else:
            doc = DocumentParser.parse_inline_text(
                title=payload.get("title") or "随手记", text=payload["text"], source_type="manual"
            )
        observe(2)
        screen(rt, [doc.title, doc.text])
        result = rt.wiki.ingest_document(
            doc,
            actor="desktop_ui",
            observe=observe,
            store=store,
            **{
                k: payload[k]
                for k in ("use_ai", "project_id", "preferred_provider", "extract_memories")
                if k in payload
            },
            **({} if "use_ai" in payload else {"use_ai": False}),
        )
        mark(9, "done")
        return dict(
            relation_count=len(result.relations_created),
            conflict_ids=[r.id for r in result.conflicts_detected],
            candidate_memory_ids=[m.memory_id for m in result.candidate_memories],
        )
    except Exception as exc:
        if current:
            mark(current, "blocked" if isinstance(exc, Fault) else "failed", "check_source")
        raise


def drain(rt):
    """Run from the single desktop owner. A newer revision always wins."""
    for r in rt.db.query_all("SELECT * FROM mirror_outbox WHERE state='pending' LIMIT 8"):
        kind, key = r["kind"], r["id"]
        try:
            manager = {
                "project": rt.projects,
                "person": rt.people,
                "knowledge": rt.knowledge,
                "memory": rt.memories,
                "review": rt.reviews,
            }[kind]
            obj = (
                manager._row_to_report(rt.db.query_one("SELECT * FROM review_reports WHERE id=?", (key,)))
                if kind == "review"
                else getattr(manager, "get_" + kind)(key)
            )
            written = getattr(rt.vault, f"write_{kind}_note")(need(obj))
            state = "synced" if written else "conflict"
        except FileExistsError:
            state = "conflict"
        except Exception:
            state = "failed"
        rt.db.write_transaction(
            lambda db: db.execute(
                "UPDATE mirror_outbox SET state=? WHERE kind=? AND id=? AND rev=?",
                (state, kind, key, r["rev"]),
            )
        )


HANDLERS = dict(inbox=inbox, vault=inbox, run_wiki=run_wiki, wiki_run=wiki_run)
