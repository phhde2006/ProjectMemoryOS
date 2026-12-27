from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from datetime import datetime, timezone

from app.core.exceptions import EntityNotFoundError
from app.memory.models import VERIFICATION_GRADE_MAP

_SECRET = re.compile(
    r"(?i)\b(?:pmos_[a-z0-9_\-]{16,}|Bearer\s+\S+|(?:api[_ -]?key|token|password|authorization|private_key)\s*[:=]\s*\S+)"
)
_PATH = re.compile(r"(?i)(?:\b[A-Z]:[\\/]|\\\\)[^\n，。；|]*")
TITLES = {
    "project": "项目",
    "knowledge": "笔记",
    "asset": "标本",
    "memory": "记忆",
    "person": "人脉",
    "source": "来源",
}


def now():
    return datetime.now(timezone.utc).isoformat()


class Fault(Exception):
    def __init__(self, status=422, code="invalid_field", message="请核对填写的内容", **fields):
        self.status = status
        self.detail = dict(code=code, message=message, retryable=status in (429, 503), **fields)


def conflict():
    raise Fault(409, "state_conflict", "内容已经变化，请刷新后再试")


def missing():
    raise EntityNotFoundError("记录不存在")


def need(obj):
    if obj is None:
        missing()
    return obj


PENDING_MEMORY = (
    "verification_status IN ('ai_inferred','unconfirmed') "
    "AND expiration_status IN ('active','expiring_soon') "
    "AND NOT EXISTS (SELECT 1 FROM memory_revisions checked "
    "WHERE checked.memory_id=personal_memories.memory_id "
    "AND checked.revision_number=personal_memories.current_revision "
    "AND checked.operation='review_checked')"
)


def memory_counts(c):
    return dict(
        unverified=c.one(f"SELECT count(*) n FROM personal_memories WHERE {PENDING_MEMORY}")["n"],
        approvals=c.one("SELECT count(*) n FROM pending_approvals WHERE status='pending'")["n"],
    )


def flag(q, name, default=False):
    if name not in q:
        return default
    if q[name] not in ("true", "false"):
        raise Fault()
    return q[name] == "true"


def number(value, lo, hi):
    n = int(value)
    if not lo <= n <= hi:
        raise Fault()
    return n


def json_list(raw):
    if isinstance(raw, str):
        raw = json.loads(raw or "[]")
    return raw if isinstance(raw, list) else []


def hit(kind, key, name, hint="", version=None):
    return dict(
        kind=kind, id=key, label=name or TITLES[kind], hint=hint or TITLES[kind], version_id=version
    )


def ticket(j):
    return dict(job_id=j.id, job_type=j.job_type, status=j.status)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, default=str, ensure_ascii=False).encode()
    ).hexdigest()


def screen(rt, value):
    if isinstance(value, str):
        if value == "内容已隐藏":
            raise Fault(403, "redacted_input", "遮罩内容不能代替原文，请在本机原生窗口核对")
        if _SECRET.search(value) or rt.screener.screen_text(value).is_blocked:
            raise Fault(403, "sensitive_blocked", "内容可能包含凭据，已停止操作")
    elif isinstance(value, dict):
        for v in value.values():
            screen(rt, v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            screen(rt, v)


def safe(rt, value):
    if isinstance(value, dict):
        return {k: safe(rt, v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [safe(rt, v) for v in value]
    if isinstance(value, str):
        result = rt.screener.screen_text(value)
        if _SECRET.search(value) or result.is_blocked or not result.allow_cloud_sync:
            return "内容已隐藏"
        return _PATH.sub("本地文件", value)
    return value


class State:
    def __init__(self, rt):
        self.rt = rt
        self.cursors = {}
        self.lock = threading.RLock()
        self.key = object()
        self.born = self.last = 0.0
        self.cache = {}
        self.local_receipts = {}
        self.highwater = 0

    def revoke(self):
        with self.lock:
            self.born = self.last = 0.0
            self.cache.clear()
            self.local_receipts.clear()
            self.cursors.clear()

    @property
    def valid(self):
        t = time.monotonic()
        return self.born and t - self.born < 28800 and t - self.last < 1800


class Context:
    def __init__(self, state, op, path, q, body, expected=None):
        self.state, self.rt, self.db = state, state.rt, state.rt.db
        self.op, self.path, self.q, self.body, self.expected = op, path, q, body, expected
        self.ident = next(iter(path.values()), None)
        self.status = None
        self.changed = None
        self.author = "user"

    def one(self, sql, *params):
        row = self.db.query_one(sql, params)
        return dict(row) if row is not None else None

    def all(self, sql, *params):
        return [dict(r) for r in self.db.query_all(sql, params)]

    def rev(self, kind, key):
        r = self.one("SELECT rev FROM entity_versions WHERE kind=? AND id=?", kind, key)
        return r["rev"] if r else 1

    def check(self, actual):
        if self.expected is None:
            raise Fault(428, "precondition_required", "请先打开这份记录")
        if actual != self.expected:
            raise Fault(412, "stale_revision", "内容已被修改，请核对新版", current_rev=actual)

    def bump(self, kind, key):
        self.db.write_transaction(
            lambda c: c.execute(
                "INSERT INTO entity_versions VALUES(?,?,2) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1",
                (kind, key),
            )
        )
        return self.rev(kind, key)

    def mirror(self, kind, key, rev):
        if not self.rt.config.settings.obsidian.auto_sync_on_write:
            return "off"
        self.db.write_transaction(
            lambda c: c.execute(
                """INSERT INTO mirror_outbox(kind,id,rev) VALUES(?,?,?)
            ON CONFLICT(kind,id) DO UPDATE SET rev=excluded.rev,state='pending'""",
                (kind, key, rev),
            )
        )
        return "pending"

    def mirror_status(self, kind, key):
        if self.one(
            "SELECT 1 FROM vault_sync_state WHERE entity_type=? AND entity_id=? AND sync_status='conflict'",
            kind,
            key,
        ):
            return "conflict"
        row = self.one("SELECT state FROM mirror_outbox WHERE kind=? AND id=?", kind, key)
        if row:
            return row["state"]
        row = self.one(
            "SELECT sync_status FROM vault_sync_state WHERE entity_type=? AND entity_id=?", kind, key
        )
        return row["sync_status"] if row else "off"

    def page(self, rows, convert=lambda x: x):
        # Bounded, window-local immutable order. Never use a SQL OFFSET on a mutable index.
        limit = number(self.q.get("limit", 48), 1, 100)
        key = digest([self.op, self.path, {k: v for k, v in self.q.items() if k != "cursor"}])
        fingerprint = digest(rows)
        cur = self.q.get("cursor")
        start = 0
        stamp = now()
        with self.state.lock:
            pool = self.state.cursors
            if cur:
                entry = pool.get(cur)
                if not entry or time.monotonic() - entry[0] > 300:
                    raise Fault(410, "cursor_expired", "目录已过期，请刷新")
                _, owner, snapshot, start, stamp = entry
                if key != owner:
                    raise Fault(422, "invalid_cursor")
                if fingerprint != snapshot:
                    raise Fault(409, "cursor_stale", "目录已有变化，请刷新")
            end = start + limit
            nxt = None
            if end < len(rows):
                nxt = secrets.token_urlsafe(18)
                if len(pool) >= 512:
                    pool.pop(next(iter(pool)))
                pool[nxt] = (time.monotonic(), key, fingerprint, end, stamp)
        return dict(
            items=[convert(r) for r in rows[start:end]], total=len(rows), next_cursor=nxt, as_of=stamp
        )

    def revision(self, kind, key, n):
        if kind == "memory":
            table, pk = "memory_revisions", "memory_id"
        else:
            table, pk = "knowledge_revisions", "knowledge_id"
        r = need(self.one(f"SELECT * FROM {table} WHERE {pk}=? AND revision_number=?", key, n))
        v = json.loads(r["snapshot_json"])
        return dict(
            revision=self.rev_label(r),
            title=v.get("title", ""),
            content=v.get("content", ""),
            source=self.excerpt(v.get("source_id") or v.get("source_material_id")),
            grade=VERIFICATION_GRADE_MAP.get(v.get("verification_status")),
        )

    def rev_label(self, r):
        return dict(
            number=r["revision_number"],
            at=r["created_at"],
            author=r["actor"],
            reason=r["change_reason"],
            operation=r["operation"],
        )

    def excerpt(self, key):
        r = self.one("SELECT id,title,source_type,raw_excerpt FROM source_materials WHERE id=?", key)
        if not r:
            return dict(
                source_id=None,
                label="没有附材料" if not key else "原材料暂时找不到",
                locator="",
                quote=None,
                state="missing",
            )
        quote = safe(self.rt, r["raw_excerpt"] or "")[:600]
        return dict(
            source_id=r["id"],
            label=r["title"],
            locator=r["source_type"],
            quote=quote,
            state="redacted" if quote == "内容已隐藏" else "available",
        )
