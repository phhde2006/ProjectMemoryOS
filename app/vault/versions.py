"""Versioned two-way sync for managed knowledge and memory bodies only.

Local revisions belong to SQLite. A Markdown revision is informational only.
An unknown legacy base, edited envelope or stale choice must never auto-import.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

from app.core.exceptions import ValidationError
from app.vault.markdown_io import compute_body_checksum, parse_markdown_note

MAX_NOTE = 4 * 1024 * 1024
END = "<!-- pmos:end:{} -->"
BLOCKED = re.compile(
    r"(?i)\b(?:pmos_[\w-]{16,}|Bearer\s+\S+|(?:api[_ -]?key|token|password|authorization|private_key)\s*[:=]\s*\S+)"
)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _local(record) -> str:
    # A content hash also detects a plain SQL writer that forgot to increment the revision.
    return _hash(json.dumps([record.title, record.content], ensure_ascii=False))


def _stamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def _regular(path: Path, root: Path) -> bool:
    return path.resolve().is_relative_to(root) and not any(
        p.is_symlink()
        or getattr(p, "is_junction", lambda: False)()
        or (p.exists() and getattr(p.stat(follow_symlinks=False), "st_file_attributes", 0) & 0x400)
        for p in (path, *path.parents)
    )


def _read(path: Path) -> str | None:
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size > MAX_NOTE:
        raise ValueError("镜像文件无法安全读取")
    with path.open("rb") as f:
        data = f.read(MAX_NOTE + 1)
    if len(data) > MAX_NOTE:
        raise ValueError("笔记超过单次同步上限")
    return data.decode("utf-8-sig").replace("\r\n", "\n")


def _swap_windows(target: Path, staged: Path, backup: Path):
    # Keep the displaced file atomically, even if an editor saved after our last read.
    import ctypes
    from ctypes import wintypes

    swap = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW
    swap.argtypes = [wintypes.LPCWSTR] * 3 + [wintypes.DWORD, wintypes.LPVOID, wintypes.LPVOID]
    swap.restype = wintypes.BOOL
    if not swap(str(target), str(staged), str(backup), 0, None, None):
        raise ctypes.WinError(ctypes.get_last_error())


def _replace_checked(path: Path, old: str | None, new: str) -> bool:
    """Stage next to the mirror. Never overwrite a file newly created by another editor."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile(prefix=".pmos-", suffix=".tmp", dir=path.parent, delete=False)
    staged = Path(temp.name)
    prior = staged.with_suffix(".previous")
    try:
        with temp:
            temp.write(new.encode("utf-8"))
            temp.flush()
            os.fsync(temp.fileno())
        if _read(path) != old:
            return False
        if old is not None and os.name == "nt":
            _swap_windows(path, staged, prior)
            if _read(prior) != old:
                # If the target is still our staged version, put the user's newer
                # bytes back. A second competing writer is preserved as well.
                if _read(path) == new:
                    displaced = staged.with_suffix(".displaced")
                    _swap_windows(path, prior, displaced)
                    if _read(displaced) == new:
                        displaced.unlink()
                return False
            prior.unlink()
            return _read(path) == new
        if old is not None:
            # Retain the actual displaced bytes across the final comparison.
            os.rename(path, prior)
            if _read(prior) != old:
                return False
        try:
            if os.name == "nt":
                os.rename(staged, path)  # exclusive creation on Windows
            else:
                os.link(staged, path)
        except FileExistsError:
            return False
        if prior.exists() and _read(prior) == old:
            prior.unlink()
        return not prior.exists() and _read(path) == new
    finally:
        staged.unlink(missing_ok=True)
        if prior.exists() and not path.exists():
            try:
                if os.name == "nt":
                    os.rename(prior, path)
                else:
                    os.link(prior, path)
                    prior.unlink()
            except FileExistsError:
                pass  # another writer won; preserve both files


@dataclass(frozen=True)
class Note:
    text: str
    digest: str
    body_hash: str
    content: str
    layout: str
    tail_size: int
    valid: bool


def _note(raw: str, kind: str, key: str, row=None) -> Note:
    """Separate editable text from generated metadata, headings and provenance."""
    parsed = parse_markdown_note(raw)
    fm = parsed.frontmatter
    if fm.get("pmos_id") != key or fm.get("pmos_entity") != kind:
        raise ValueError("笔记身份与已登记的镜像不一致")
    marker = END.format(key)
    prefix = "## 核心内容与摘要\n\n" if kind == "knowledge" else "\n\n"
    before, sep, rest = raw.partition("\n---\n")
    heading, anchor, right = rest.lstrip("\n").partition(prefix)
    core, end, tail = right.partition(marker)
    valid = bool(sep and anchor and end and marker not in tail and heading.startswith("# "))
    if not valid:
        # Legacy notes have no reliable end marker. Provide their visible body
        # for manual comparison; never copy generated sections into SQLite.
        return Note(raw, _hash(raw), parsed.body_checksum, parsed.body, "", 0, False)
    size = row["tail_size"] if row and row["layout_digest"] else len(tail)
    layout = _hash(json.dumps([before, heading, tail[:size]], ensure_ascii=False))
    if row and row["layout_digest"] != layout:
        return Note(raw, _hash(raw), parsed.body_checksum, parsed.body, layout, size, False)
    # Plain text appended in Obsidian after the generated footer is user text.
    extra = tail[size:].strip()
    content = core.strip() + (("\n\n" + extra) if extra else "")
    return Note(raw, _hash(raw), parsed.body_checksum, content, layout, size, True)


class VaultVersions:
    def __init__(self, manager, screener):
        self.owner = manager
        self.db = manager._db
        self.screener = screener
        self.lock = threading.RLock()

    def _path(self, rel: str) -> Path:
        path = self.owner.vault_dir / rel
        if not re.fullmatch(
            r"(?:02-Knowledge|05-Goals|06-Experiences|99-System)/[^/\\:]+\.md", rel
        ) or not _regular(path, self.owner.vault_dir):
            raise ValueError("非受控笔记路径")
        return path

    def _row(self, rel):
        return self.db.query_one("SELECT * FROM vault_sync_state WHERE relative_path=?", (rel,))

    def _record(self, kind, key):
        if kind == "memory":
            return self.owner._memories.get_memory(key)
        if kind == "knowledge":
            return self.owner._knowledge.get_knowledge(key)
        return None

    def _parse(self, raw, row):
        """A legacy footer is editable only when its boundary can be proven from local history."""
        key, kind = row["entity_id"], row["entity_type"]
        note = _note(raw, kind, key, row)
        if note.valid or row["file_digest"] or END.format(key) in raw:
            return note
        parsed = parse_markdown_note(raw)
        rev = parsed.frontmatter.get("revision")
        if (
            type(rev) is not int
            or not 0 < rev < 2**62
            or parsed.frontmatter.get("pmos_checksum") != row["file_checksum"]
        ):
            return note
        table, pk = (
            ("knowledge_revisions", "knowledge_id")
            if kind == "knowledge"
            else ("memory_revisions", "memory_id")
        )
        snapshot = self.db.query_one(
            f"SELECT snapshot_json FROM {table} WHERE {pk}=? AND revision_number=?", (key, rev)
        )
        if not snapshot:
            return note
        previous = json.loads(snapshot[0]).get("content")
        if not isinstance(previous, str):
            return note
        header = "## 核心内容与摘要\n\n" if kind == "knowledge" else "\n\n"
        head, sep, body = parsed.body.partition(header)
        if not sep or not head.startswith("# "):
            return note
        # The frontmatter never decides which side wins. Test candidate cuts against
        # the checksum stored by SQLite; cap work for very large or malformed notes.
        ends = list(re.finditer(r"\n\n## ", body))
        if not 0 < len(ends) <= 64:
            return note
        for match in reversed(ends):
            original = head + sep + previous + body[match.start() :]
            if compute_body_checksum(original) == row["file_checksum"]:
                return replace(note, content=body[: match.start()].strip(), valid=True)
        return note

    def approval_current(self, approval_id: str, digest: str) -> bool:
        """Bounded recheck. Never take the mirror lock from a DB transaction."""
        row = self.db.query_one(
            """SELECT relative_path FROM vault_sync_state WHERE approval_id=?
               AND entity_type='memory' AND sync_status='conflict'""",
            (approval_id,),
        )
        if not row:
            return False
        try:
            raw = _read(self._path(row[0]))
        except (OSError, ValueError):
            return False
        return raw is not None and _hash(raw) == digest

    def _blocked(self, text):
        return bool(BLOCKED.search(text) or (self.screener and self.screener.screen_text(text).is_blocked))

    def _conflict(self, row, reason, approval=None):
        if not row:
            return

        def save(conn):
            current = self._row(row["relative_path"])
            if not current or dict(current) != dict(row):
                return
            if current["sync_status"] == "conflict" and not approval:
                return
            conn.execute(
                """UPDATE vault_sync_state SET sync_status='conflict',conflict_note=?,
                approval_id=coalesce(?,approval_id) WHERE id=?""",
                (reason, approval, row["id"]),
            )
            conn.execute(
                "UPDATE mirror_outbox SET state='conflict' WHERE kind=? AND id=?",
                (row["entity_type"], row["entity_id"]),
            )

        self.db.atomic(save)

    def _save(self, conn, rel, kind, key, note, record, status="synced"):
        args = (
            str(uuid.uuid4()),
            rel,
            kind,
            key,
            note.body_hash,
            _local(record),
            _stamp(),
            status,
            record.current_revision,
            note.digest,
            note.layout,
            note.tail_size,
        )
        conn.execute(
            """INSERT INTO vault_sync_state
            (id,relative_path,entity_type,entity_id,file_checksum,db_checksum,last_synced_at,
             sync_status,base_revision,file_digest,layout_digest,tail_size)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(relative_path) DO UPDATE SET file_checksum=excluded.file_checksum,
            db_checksum=excluded.db_checksum,last_synced_at=excluded.last_synced_at,
            sync_status=excluded.sync_status,conflict_note='',base_revision=excluded.base_revision,
            file_digest=excluded.file_digest,layout_digest=excluded.layout_digest,
            tail_size=excluded.tail_size,approval_id=NULL""",
            args,
        )
        if status == "synced":
            table, pk = ("knowledge", "id") if kind == "knowledge" else ("personal_memories", "memory_id")
            conn.execute(
                f"UPDATE {table} SET vault_note_path=?,vault_checksum=? WHERE {pk}=?",
                (rel, note.body_hash, key),
            )
        conn.execute(
            "UPDATE mirror_outbox SET state=? WHERE kind=? AND id=? AND rev<=?",
            (status, kind, key, record.current_revision),
        )

    @staticmethod
    def _same(a, b):
        return (a is None and b is None) or (a is not None and b is not None and dict(a) == dict(b))

    def publish(self, rel, kind, key, record, text):
        with self.lock:
            row = self._row(rel)
            if row and (row["entity_type"] != kind or row["entity_id"] != key):
                self._conflict(row, "登记的笔记身份不一致")
                return ""
            if (
                row
                and row["sync_status"] == "pending"
                and (
                    row["base_revision"] != record.current_revision or _local(record) != row["db_checksum"]
                )
            ):
                self._conflict(row, "裁决后本机再次发生变化")
                return ""
            if row and row["sync_status"] == "conflict":
                if not row["approval_id"] or self.pull(rel) != "approved":
                    return ""
                row = self._row(rel)
            current = self._record(kind, key)
            if (
                not current
                or current.current_revision != record.current_revision
                or _local(record) != _local(current)
            ):
                return ""
            try:
                path = self._path(rel)
                old = _read(path)
                if old is not None:
                    if not row:
                        return ""
                    if row["file_digest"]:
                        unchanged = _hash(old) == row["file_digest"]
                    else:
                        legacy = parse_markdown_note(old)
                        unchanged = (
                            legacy.body_checksum == row["file_checksum"]
                            and legacy.frontmatter.get("pmos_entity") == kind
                            and legacy.frontmatter.get("pmos_id") == key
                            and legacy.frontmatter.get("pmos_checksum") == row["file_checksum"]
                        )
                    if not unchanged:
                        self._conflict(row, "笔记文件有未合入的修改")
                        return ""
                elif row:
                    self._conflict(row, "镜像文件已移除，保留本机版本")
                    return ""
                text = text.replace("\r\n", "\n")
                note = _note(text, kind, key)
                if not note.valid or note.content != record.content.strip().replace("\r\n", "\n"):
                    self._conflict(row, "正文边界不明确，请在原端核对")
                    return ""
                if (
                    old == text
                    and row
                    and row["base_revision"] == record.current_revision
                    and row["db_checksum"] == _local(record)
                    and row["sync_status"] == "synced"
                ):
                    return rel
                if old != text and not _replace_checked(path, old, text):
                    self._conflict(row, "写入时文件发生变化，已停止覆盖")
                    return ""
            except (ValueError, OSError):
                if not row:
                    raise
                self._conflict(row, "文件不可用或身份不符，已停止覆盖")
                return ""

            def finish(conn):
                if not self._same(row, self._row(rel)):
                    return ""
                self._save(conn, rel, kind, key, note, record)
                return rel

            return self.db.atomic(finish)

    def _import(self, kind, key, note, actor):
        args = dict(content=note.content, change_reason="合入 Obsidian 正文", actor=actor)
        if kind == "knowledge":
            from app.core.models import ValidationStatus

            cur = self.owner._knowledge.get_knowledge(key)
            extra: dict = {}
            if cur is not None and cur.validation_status == ValidationStatus.VERIFIED and note.content != cur.content:
                # 实质改写已验证知识时绝不继承旧引文与 verified 背书，原修订在 revisions 中完整保留
                extra["validation_status"] = ValidationStatus.UNVERIFIED
                extra["source_citations"] = []
                args["change_reason"] = "合入 Obsidian 正文（正文已变，验证状态与旧引文已重置待复核）"
            return self.owner._knowledge.update_knowledge(key, operation="vault_sync", **args, **extra)
        from app.memory.models import MemoryVerificationStatus

        cur_mem = self.owner._memories.get_memory(key)
        extra_mem: dict = {}
        if (
            cur_mem is not None
            and cur_mem.verification_status == MemoryVerificationStatus.SOURCE_BACKED
            and note.content != cur_mem.content
        ):
            # 实质改写 B 级记忆时绝不挂旧出处继续以 B 级进入画像，原修订在 revisions 中保留原证据
            extra_mem["verification_status"] = MemoryVerificationStatus.AI_INFERRED
            extra_mem["source_id"] = ""
            extra_mem["confidence"] = min(cur_mem.confidence, 0.7)
            args["change_reason"] = "合入 Obsidian 正文（正文已变，已降级为待核实草稿，不再沿用旧出处）"
        return self.owner._memories.update_memory(key, operation="update", **args, **extra_mem).memory

    def _request(self, row, note):
        approval = self.owner._memories.create_pending_approval(
            action_type="memory_update_user_stated",
            target_type="personal_memory",
            target_id=row["entity_id"],
            summary="Obsidian 提议修改已确认记忆",
            payload={
                "memory_id": row["entity_id"],
                "content": note.content,
                "change_reason": "Obsidian 镜像编辑",
                "file_digest": note.digest,
            },
            requested_by="obsidian_sync",
        )
        self._conflict(row, "已确认的记忆需要本人审批", approval.id)
        return approval.id

    def _approval(self, row):
        if row["approval_id"]:
            return self.db.query_one("SELECT * FROM pending_approvals WHERE id=?", (row["approval_id"],))
        return None

    def pull(self, rel, actor="obsidian_sync"):
        with self.lock:
            row = self._row(rel)
            if not row or row["entity_type"] not in {"knowledge", "memory"}:
                return "skip"
            kind, key = row["entity_type"], row["entity_id"]
            try:
                raw = _read(self._path(rel))
                if raw is None:
                    raise ValueError()
                if row["sync_status"] in ("synced", "pending") and row["file_digest"] == _hash(raw):
                    return "skip"
                if row["sync_status"] == "pending":
                    self._conflict(row, "裁决后文件再次发生变化")
                    return "conflict"
                note = self._parse(raw, row)
            except (OSError, ValueError):
                self._conflict(row, "镜像缺失、无法读取或身份不符")
                return "conflict"
            if (
                not row["file_digest"]
                and row["sync_status"] == "synced"
                and note.body_hash == row["file_checksum"]
            ):
                return "skip"

            def apply(conn):
                if not self._same(row, self._row(rel)):
                    return "conflict"
                record = self._record(kind, key)
                if not record or record.vault_note_path != rel:
                    self._conflict(row, "笔记归属已改变")
                    return "conflict"
                if row["sync_status"] == "conflict":
                    approval = self._approval(row)
                    if (
                        approval
                        and approval["status"] == "approved"
                        and note.valid
                        and json.loads(approval["payload_json"]).get("file_digest") == note.digest
                        and approval["base_rev"] + 1 == record.current_revision
                        and record.content == note.content
                    ):
                        self._save(conn, rel, kind, key, note, record)
                        return "approved"
                    return "conflict"
                if (
                    record.current_revision != row["base_revision"]
                    or _local(record) != row["db_checksum"]
                    or record.vault_checksum != row["file_checksum"]
                ):
                    self._conflict(
                        row, "上次同步后，两边都改过" if row["base_revision"] else "旧版笔记需要先核对"
                    )
                    return "conflict"
                if not note.valid or not note.content.strip() or self._blocked(note.text):
                    self._conflict(row, "正文为空、格式已改动或含受保护信息")
                    return "conflict"
                if note.content == record.content:
                    self._save(conn, rel, kind, key, note, record)
                    return "skip"
                if kind == "memory" and record.verification_grade == "A":
                    self._request(row, note)
                    return "conflict"
                if kind == "memory" and record.verification_grade == "B":
                    self._conflict(
                        row,
                        "已附来源的 B 级记忆在 Obsidian 被实质改写，原出处不再自动背书，请核对后作为待核实草稿处理",
                    )
                    return "conflict"
                if kind == "knowledge" and getattr(record.validation_status, "value", str(record.validation_status)) == "verified":
                    self._conflict(
                        row,
                        "已验证知识在 Obsidian 被实质改写，原引文与已验证背书不可自动继承，请核对后作为未验证草稿处理",
                    )
                    return "conflict"
                updated = self._import(kind, key, note, actor if kind == "knowledge" else "obsidian_sync")
                self._save(conn, rel, kind, key, note, updated)
                return "imported"

            return self.db.atomic(apply)

    @staticmethod
    def _comparison_key(sync_id, rev, record, note, approval):
        return _hash(
            json.dumps(
                [
                    sync_id,
                    rev,
                    _local(record),
                    record.current_revision,
                    note.digest,
                    approval["status"] if approval else None,
                ]
            )
        )

    def _comparison(self, sync_id):
        row = self.db.query_one(
            "SELECT * FROM vault_sync_state WHERE id=? AND sync_status='conflict'", (sync_id,)
        )
        if not row:
            raise ValidationError("分歧已发生变化，请刷新")
        kind, key, rel = row["entity_type"], row["entity_id"], row["relative_path"]
        record = self._record(kind, key)
        if not record or record.vault_note_path != rel:
            raise ValidationError("只支持已登记的记忆与知识笔记")
        try:
            raw = _read(self._path(rel))
            if raw is None:
                raise ValueError()
            note = self._parse(raw, row)
        except (ValueError, OSError) as exc:
            raise ValidationError("请在原端恢复这份笔记或检查文件身份") from exc
        rev = self.db.query_one("SELECT rev FROM entity_versions WHERE kind='vault' AND id=?", (sync_id,))[
            0
        ]
        approval = self._approval(row)
        waiting = bool(
            approval
            and approval["status"] == "pending"
            and approval["base_rev"] == record.current_revision
            and json.loads(approval["payload_json"]).get("file_digest") == note.digest
        )
        protected = kind == "memory" and record.verification_grade == "A"
        token = self._comparison_key(sync_id, rev, record, note, approval)
        blocked = self._blocked(note.text) or self._blocked(record.content)
        view = dict(
            id=sync_id,
            rev=rev,
            local_revision=record.current_revision,
            base_revision=row["base_revision"],
            comparison=token,
            label=record.title or "未命名笔记",
            reason=row["conflict_note"],
            local=record.content if not blocked else "内容已隐藏",
            remote=(note.content if note.valid else note.text) if not blocked else "内容已隐藏",
            can_keep_local=not blocked,
            can_accept_remote=not blocked and note.valid and bool(note.content.strip()) and not waiting,
            needs_approval=protected,
            awaiting_approval=waiting,
            body_only=note.valid,
        )
        return view, row, record, note

    def preview(self, sync_id):
        with self.lock:
            return self._comparison(sync_id)[0]

    def resolve(self, *, sync_id, resolution, comparison, expected_rev):
        """Run once in the sync worker. No note content enters job arguments."""
        with self.lock:
            view, row, record, note = self._comparison(sync_id)
            if expected_rev != view["rev"] or comparison != view["comparison"]:
                raise ValidationError("对照后有新改动，请重新核对两边")
            if resolution not in {"keep_local", "accept_remote"} or not view["can_" + resolution]:
                raise ValidationError("当前不允许应用该决定")
            kind, key, rel = row["entity_type"], row["entity_id"], row["relative_path"]

            def choose(conn):
                current = self._record(kind, key)
                if (
                    not current
                    or current.vault_note_path != rel
                    or not self._same(row, self._row(rel))
                    or _local(current) != _local(record)
                    or current.current_revision != record.current_revision
                ):
                    raise ValidationError("本机版本已改变，请重新核对")
                old = self._approval(row)
                if comparison != self._comparison_key(sync_id, expected_rev, current, note, old):
                    raise ValidationError("审批状态已改变，请重新核对")
                if old and old["status"] == "pending":
                    self.owner._memories.decide_approval(
                        old["id"], decision="rejected", note="改用最近的单条镜像裁决", actor="user"
                    )
                decision = resolution
                obj = current
                if resolution == "accept_remote" and note.content != current.content:
                    if view["needs_approval"]:
                        self._request(row, note)
                        decision = "request_approval"
                    else:
                        obj = self._import(kind, key, note, "obsidian_sync")
                conn.execute(
                    """INSERT INTO vault_resolution_history
                    (id,sync_id,local_revision,label,local_body,reviewed_body,mirror_body,comparison,decision,decided_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (
                        str(uuid.uuid4()),
                        sync_id,
                        record.current_revision,
                        record.title or "未命名笔记",
                        record.content,
                        note.content,
                        note.text,
                        comparison,
                        decision,
                        _stamp(),
                    ),
                )
                self.owner._audit.record_in_tx(
                    conn,
                    actor="user",
                    action="vault.resolve",
                    target_type=kind,
                    target_id=key,
                    details={
                        "decision": decision,
                        "base": row["base_revision"],
                        "rev": record.current_revision,
                    },
                )
                if decision != "request_approval":
                    # Mark only this observed file as eligible for replacement. A subsequent
                    # edit becomes a new conflict, including across a process restart.
                    self._save(conn, rel, kind, key, note, obj, "pending")
                return decision, obj

            decision, updated = self.db.atomic(choose)
            if decision == "request_approval":
                return {"decision": decision, "conflicts_detected": 1}
            writer = self.owner.write_memory_note if kind == "memory" else self.owner.write_knowledge_note
            if not writer(updated):
                raise ValidationError("文件又有改动，两份记录仍在，请重新核对")
            return {"decision": decision, "conflicts_detected": 0}
