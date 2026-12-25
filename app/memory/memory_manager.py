"""Personal Knowledge Model 个人长期记忆核心服务（MemoryManager）。

严格实现规范第 5 节全部能力与安全约束：
1. 五大子模块：Identity / Goals / Preferences / Experiences / Decisions。
2. 四级可信度区分：A(user_stated) / B(source_backed) / C(ai_inferred) / D(unconfirmed)。
   **硬性红线**：严禁 AI 或系统将 ai_inferred 自动升级为 user_stated；仅用户显式确认方可升级。
3. 完整记忆纠错：修改、合并重复、标记过期、撤销错误、历史版本回滚、来源追溯。
4. 纠正联动检查：纠正事实时自动检索受影响的既有知识条目与关联记忆。
5. 高风险保护门禁：非用户操作试图修改或归档 user_stated 核心记忆且未获显式授权时，
   自动转入 pending_approvals 审批队列并拒绝静默改动。
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from app.core.audit import AuditManager
from app.core.exceptions import (
    EntityNotFoundError,
    PermissionDeniedError,
    SecurityPolicyError,
    ValidationError,
)
from app.memory.models import (
    MemoryCategory,
    MemoryCorrectionImpact,
    MemoryExpirationStatus,
    MemoryProvenanceBundle,
    MemoryRevisionRecord,
    MemoryUpdateResult,
    MemoryVerificationStatus,
    PendingApprovalRecord,
    PersonalMemoryRecord,
)
from app.security.screening import SensitiveContentScreener
from app.storage.database import DatabaseManager

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]{2,}|[\u4e00-\u9fff]{2,}")
_AUTOMATED_ACTOR_PREFIXES = ("ai", "llm", "auto", "mcp:", "job_", "wiki", "api_", "obsidian", "agent")


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_automated_actor(actor: str) -> bool:
    low = (actor or "").strip().lower()
    return any(low.startswith(p) for p in _AUTOMATED_ACTOR_PREFIXES)


def _extract_keywords(text: str, limit: int = 8) -> list[str]:
    tokens = _TOKEN_RE.findall(text or "")
    seen: list[str] = []
    for tok in tokens:
        t = tok.strip()
        if len(t) >= 2 and t not in seen:
            seen.append(t)
        if len(seen) >= limit:
            break
    return seen


class MemoryManager:
    """个人长期记忆存储、检索、纠错、回滚、来源追溯与高敏审批门禁管理器。"""

    def __init__(
        self,
        db: DatabaseManager,
        audit: AuditManager,
        screener: SensitiveContentScreener,
        *,
        require_confirmation_for_user_stated: bool = True,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._audit = audit
        self._screener = screener
        self._require_confirm_user_stated = require_confirmation_for_user_stated
        self._logger = logger or logging.getLogger("pmos.memory")
        self.check_mirror_proposal: Callable[[str, str], bool] | None = None

    @staticmethod
    def _row_to_memory(row: sqlite3.Row) -> PersonalMemoryRecord:
        return PersonalMemoryRecord(
            memory_id=row["memory_id"],
            title=row["title"] or "",
            content=row["content"],
            category=MemoryCategory(row["category"]),
            source_id=row["source_id"] or "",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            confidence=float(row["confidence"]),
            verification_status=MemoryVerificationStatus(row["verification_status"]),
            expiration_status=MemoryExpirationStatus(row["expiration_status"]),
            related_memory_ids=json.loads(row["related_memory_ids"] or "[]"),
            tags=json.loads(row["tags"] or "[]"),
            merged_into_id=row["merged_into_id"],
            expires_at=row["expires_at"],
            vault_note_path=row["vault_note_path"] or "",
            vault_checksum=row["vault_checksum"] or "",
            current_revision=int(row["current_revision"]),
            actor=row["actor"] or "system",
        )

    @staticmethod
    def _sync_fts_in_tx(conn: sqlite3.Connection, rec: PersonalMemoryRecord) -> None:
        conn.execute("DELETE FROM personal_memories_fts WHERE memory_id = ?", (rec.memory_id,))
        conn.execute(
            """
            INSERT INTO personal_memories_fts (memory_id, title, content, category, tags)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                rec.memory_id,
                rec.title,
                rec.content,
                rec.category.value,
                " ".join(rec.tags),
            ),
        )

    @staticmethod
    def _write_revision_in_tx(
        conn: sqlite3.Connection,
        *,
        rec: PersonalMemoryRecord,
        operation: str,
        change_reason: str,
        actor: str,
        now: str,
    ) -> None:
        conn.execute(
            """
            INSERT OR REPLACE INTO memory_revisions (
                id, memory_id, revision_number, operation, snapshot_json,
                change_reason, actor, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid.uuid4()),
                rec.memory_id,
                rec.current_revision,
                operation,
                json.dumps(rec.model_dump(), ensure_ascii=False),
                change_reason[:500],
                actor,
                now,
            ),
        )

    def _screen_memory_text(self, title: str, content: str, actor: str) -> None:
        screen = self._screener.screen_text(f"{title}\n{content}")
        if screen.is_blocked:
            self._audit.record(
                actor=actor,
                action="memory.blocked_sensitive",
                target_type="personal_memory",
                target_id=(title or content)[:60],
                details={"findings": screen.findings},
            )
            raise SecurityPolicyError(
                f"记忆内容检测到敏感凭据或密钥特征，已拒绝写入: {', '.join(screen.findings)}"
            )

    # ------------------------------------------------------------------
    # 创建记忆
    # ------------------------------------------------------------------
    def create_memory(
        self,
        *,
        content: str,
        category: MemoryCategory | str,
        title: str = "",
        source_id: str = "",
        confidence: float = 0.7,
        verification_status: MemoryVerificationStatus | str = MemoryVerificationStatus.UNCONFIRMED,
        expiration_status: MemoryExpirationStatus | str = MemoryExpirationStatus.ACTIVE,
        related_memory_ids: list[str] | None = None,
        tags: list[str] | None = None,
        expires_at: str | None = None,
        is_ai_inferred: bool = False,
        explicit_user_confirmation: bool = False,
        actor: str = "user",
    ) -> PersonalMemoryRecord:
        cleaned_content = content.strip()
        if not cleaned_content:
            raise ValidationError("个人记忆内容不能为空")
        if not (0.0 <= confidence <= 1.0):
            raise ValidationError("confidence 必须在 0.0 到 1.0 之间")

        cat = MemoryCategory(category) if isinstance(category, str) else category
        ver = (
            MemoryVerificationStatus(verification_status)
            if isinstance(verification_status, str)
            else verification_status
        )
        exp = (
            MemoryExpirationStatus(expiration_status)
            if isinstance(expiration_status, str)
            else expiration_status
        )

        # 红线：AI 推断绝不可直接创建为 user_stated；自动化/Agent 无显式用户确认不可伪造 A 级事实
        if is_ai_inferred and ver == MemoryVerificationStatus.USER_STATED:
            raise ValidationError("AI 推断严禁直接标记为用户明确事实 (user_stated)")
        if (
            ver == MemoryVerificationStatus.USER_STATED
            and _is_automated_actor(actor)
        ):
            raise PermissionDeniedError(
                "外部 Agent 或自动化流程未经用户显式确认，不可直接写入 user_stated (A 级) 记忆；"
                "请使用 ai_inferred 或 source_backed"
            )
        # 红线：B 级（source_backed）必须绑定可定位且在库中真实存在的来源引用；
        # 缺失或外部传入无法解析的合成来源 ID 自动退回 ai_inferred（C/D 级）
        clean_source_id = source_id.strip()
        if ver == MemoryVerificationStatus.SOURCE_BACKED:
            if not clean_source_id:
                ver = MemoryVerificationStatus.AI_INFERRED
            elif _is_automated_actor(actor) and not self.is_source_resolvable(clean_source_id):
                ver = MemoryVerificationStatus.AI_INFERRED
        if ver == MemoryVerificationStatus.AI_INFERRED:
            confidence = min(float(confidence), 0.75)

        cleaned_title = title.strip() or cleaned_content.splitlines()[0][:64]
        self._screen_memory_text(cleaned_title, cleaned_content, actor)

        clean_related = list(dict.fromkeys([r.strip() for r in (related_memory_ids or []) if r and r.strip()]))
        clean_tags = list(dict.fromkeys([t.strip() for t in (tags or []) if t and t.strip()]))
        mid = str(uuid.uuid4())
        now = _utc_iso()

        def _insert(conn: sqlite3.Connection) -> PersonalMemoryRecord:
            conn.execute(
                """
                INSERT INTO personal_memories (
                    memory_id, title, content, category, source_id,
                    confidence, verification_status, expiration_status,
                    related_memory_ids, tags, merged_into_id, expires_at,
                    vault_note_path, vault_checksum, current_revision, actor,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, '', '', 1, ?, ?, ?)
                """,
                (
                    mid,
                    cleaned_title,
                    cleaned_content,
                    cat.value,
                    source_id.strip(),
                    float(confidence),
                    ver.value,
                    exp.value,
                    json.dumps(clean_related, ensure_ascii=False),
                    json.dumps(clean_tags, ensure_ascii=False),
                    expires_at,
                    actor,
                    now,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM personal_memories WHERE memory_id = ?", (mid,)
            ).fetchone()
            assert row is not None
            rec = self._row_to_memory(row)
            self._sync_fts_in_tx(conn, rec)
            self._write_revision_in_tx(
                conn,
                rec=rec,
                operation="create",
                change_reason="初始创建个人记忆",
                actor=actor,
                now=now,
            )
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="memory.create",
                target_type="personal_memory",
                target_id=mid,
                details={
                    "category": cat.value,
                    "verification_status": ver.value,
                    "confidence": float(confidence),
                    "source_id": source_id.strip(),
                },
            )
            return rec

        return self._db.write_transaction(_insert)

    # ------------------------------------------------------------------
    # 读取与多维检索
    # ------------------------------------------------------------------
    @staticmethod
    def _is_memory_expired(rec: PersonalMemoryRecord, now_iso: str) -> bool:
        if rec.expiration_status not in (
            MemoryExpirationStatus.ACTIVE,
            MemoryExpirationStatus.EXPIRING_SOON,
        ):
            return True
        if rec.expires_at and rec.expires_at.strip() and rec.expires_at.strip() <= now_iso:
            return True
        return False

    def is_source_resolvable(self, source_id: str) -> bool:
        """校验记忆来源引用是否能在本地权威库中精确解析到真实存在的实体、版本或修订（与 pmos_read 同源）。"""
        raw = (source_id or "").strip()
        if not raw:
            return False

        with self._db.read_connection() as conn:
            if raw.startswith("pmos:"):
                body = raw[len("pmos:") :].strip()
                parts = [p.strip() for p in body.split("/") if p.strip()]
                if len(parts) < 2:
                    return False
                kind, entity_id = parts[0].lower(), parts[1]

                if kind == "knowledge":
                    krow = conn.execute(
                        "SELECT current_revision FROM knowledge WHERE id = ?",
                        (entity_id,),
                    ).fetchone()
                    if krow is None:
                        return False
                    if len(parts) == 2:
                        return True
                    if len(parts) == 4 and parts[2].lower() == "rev":
                        try:
                            rev_num = int(parts[3])
                            if rev_num < 1:
                                return False
                        except ValueError:
                            return False
                        if int(krow["current_revision"] or 0) == rev_num:
                            return True
                        return (
                            conn.execute(
                                "SELECT 1 FROM knowledge_revisions WHERE knowledge_id = ? AND revision_number = ? LIMIT 1",
                                (entity_id, rev_num),
                            ).fetchone()
                            is not None
                        )
                    return False

                if kind == "memory":
                    mrow = conn.execute(
                        "SELECT current_revision FROM personal_memories WHERE memory_id = ?",
                        (entity_id,),
                    ).fetchone()
                    if mrow is None:
                        return False
                    if len(parts) == 2:
                        return True
                    if len(parts) == 4 and parts[2].lower() == "rev":
                        try:
                            rev_num = int(parts[3])
                            if rev_num < 1:
                                return False
                        except ValueError:
                            return False
                        if int(mrow["current_revision"] or 0) == rev_num:
                            return True
                        return (
                            conn.execute(
                                "SELECT 1 FROM memory_revisions WHERE memory_id = ? AND revision_number = ? LIMIT 1",
                                (entity_id, rev_num),
                            ).fetchone()
                            is not None
                        )
                    return False

                if kind == "asset":
                    if len(parts) == 2:
                        return (
                            conn.execute(
                                "SELECT 1 FROM assets WHERE id = ? LIMIT 1",
                                (entity_id,),
                            ).fetchone()
                            is not None
                        )
                    if len(parts) == 4 and parts[2].lower() == "version":
                        ver_id = parts[3]
                        return (
                            conn.execute(
                                "SELECT 1 FROM asset_versions WHERE id = ? AND asset_id = ? LIMIT 1",
                                (ver_id, entity_id),
                            ).fetchone()
                            is not None
                        )
                    return False

                if kind == "project" and len(parts) == 2:
                    return (
                        conn.execute(
                            "SELECT 1 FROM projects WHERE id = ? LIMIT 1",
                            (entity_id,),
                        ).fetchone()
                        is not None
                    )

                return False

            for sql in (
                "SELECT 1 FROM source_materials WHERE id = ? LIMIT 1",
                "SELECT 1 FROM assets WHERE id = ? LIMIT 1",
                "SELECT 1 FROM asset_versions WHERE id = ? LIMIT 1",
                "SELECT 1 FROM projects WHERE id = ? LIMIT 1",
                "SELECT 1 FROM knowledge WHERE id = ? LIMIT 1",
                "SELECT 1 FROM agent_sessions WHERE id = ? LIMIT 1",
                "SELECT 1 FROM review_reports WHERE id = ? LIMIT 1",
            ):
                if conn.execute(sql, (raw,)).fetchone() is not None:
                    return True
        return False

    def get_memory(self, memory_id: str) -> PersonalMemoryRecord | None:
        row = self._db.query_one(
            "SELECT * FROM personal_memories WHERE memory_id = ?", (memory_id,)
        )
        return self._row_to_memory(row) if row is not None else None

    def list_memories(
        self,
        *,
        category: MemoryCategory | str | None = None,
        verification_status: MemoryVerificationStatus | str | None = None,
        expiration_status: MemoryExpirationStatus | str | None = None,
        min_confidence: float | None = None,
        include_inactive: bool = False,
        limit: int = 100,
    ) -> list[PersonalMemoryRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if category is not None and str(category).strip():
            cat = MemoryCategory(category) if isinstance(category, str) else category
            clauses.append("category = ?")
            params.append(cat.value)
        if verification_status is not None and str(verification_status).strip():
            ver = (
                MemoryVerificationStatus(verification_status)
                if isinstance(verification_status, str)
                else verification_status
            )
            clauses.append("verification_status = ?")
            params.append(ver.value)
        if expiration_status is not None and str(expiration_status).strip():
            exp = (
                MemoryExpirationStatus(expiration_status)
                if isinstance(expiration_status, str)
                else expiration_status
            )
            clauses.append("expiration_status = ?")
            params.append(exp.value)
        elif not include_inactive:
            clauses.append("expiration_status IN ('active', 'expiring_soon')")
            clauses.append("(expires_at IS NULL OR expires_at = '' OR expires_at > ?)")
            params.append(_utc_iso())
        if min_confidence is not None:
            clauses.append("confidence >= ?")
            params.append(float(min_confidence))

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        rows = self._db.query_all(
            f"SELECT * FROM personal_memories {where} ORDER BY updated_at DESC LIMIT ?",
            tuple(params),
        )
        return [self._row_to_memory(r) for r in rows]

    def search_memories(
        self,
        *,
        query: str = "",
        category: MemoryCategory | str | None = None,
        verification_status: MemoryVerificationStatus | str | None = None,
        expiration_status: MemoryExpirationStatus | str | None = None,
        min_confidence: float | None = None,
        include_inactive: bool = False,
        limit: int = 50,
    ) -> list[PersonalMemoryRecord]:
        cleaned = (query or "").strip()
        if not cleaned:
            return self.list_memories(
                category=category,
                verification_status=verification_status,
                expiration_status=expiration_status,
                min_confidence=min_confidence,
                include_inactive=include_inactive,
                limit=limit,
            )

        matched_ids: list[str] = []
        tokens = _TOKEN_RE.findall(cleaned)
        with self._db.read_connection() as conn:
            if tokens:
                expr = " OR ".join(f'"{t}"*' for t in tokens[:12])
                try:
                    fts_rows = conn.execute(
                        """
                        SELECT memory_id FROM personal_memories_fts
                        WHERE personal_memories_fts MATCH ?
                        ORDER BY bm25(personal_memories_fts) ASC
                        LIMIT ?
                        """,
                        (expr, limit * 2),
                    ).fetchall()
                    matched_ids.extend(r["memory_id"] for r in fts_rows)
                except sqlite3.OperationalError:
                    pass

            like_param = f"%{cleaned}%"
            like_rows = conn.execute(
                """
                SELECT memory_id FROM personal_memories
                WHERE title LIKE ? OR content LIKE ? OR tags LIKE ?
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (like_param, like_param, like_param, limit * 2),
            ).fetchall()
            for r in like_rows:
                if r["memory_id"] not in matched_ids:
                    matched_ids.append(r["memory_id"])

            if not matched_ids:
                return []
            placeholders = ",".join("?" for _ in matched_ids)
            rows = conn.execute(
                f"SELECT * FROM personal_memories WHERE memory_id IN ({placeholders})",
                tuple(matched_ids),
            ).fetchall()
            by_id = {r["memory_id"]: self._row_to_memory(r) for r in rows}

        cat_val = MemoryCategory(category) if isinstance(category, str) and category.strip() else (category if isinstance(category, MemoryCategory) else None)
        ver_val = (
            MemoryVerificationStatus(verification_status)
            if isinstance(verification_status, str) and verification_status.strip()
            else (verification_status if isinstance(verification_status, MemoryVerificationStatus) else None)
        )
        exp_val = (
            MemoryExpirationStatus(expiration_status)
            if isinstance(expiration_status, str) and expiration_status.strip()
            else (expiration_status if isinstance(expiration_status, MemoryExpirationStatus) else None)
        )

        now_iso = _utc_iso()
        filtered: list[PersonalMemoryRecord] = []
        for mid in matched_ids:
            rec = by_id.get(mid)
            if rec is None:
                continue
            if cat_val is not None and rec.category != cat_val:
                continue
            if ver_val is not None and rec.verification_status != ver_val:
                continue
            if exp_val is not None:
                if rec.expiration_status != exp_val:
                    continue
            elif not include_inactive and self._is_memory_expired(rec, now_iso):
                continue
            if min_confidence is not None and rec.confidence < min_confidence:
                continue
            filtered.append(rec)
            if len(filtered) >= limit:
                break
        return filtered

    # ------------------------------------------------------------------
    # 更新、纠错联动检查与高敏保护门禁
    # ------------------------------------------------------------------
    def check_correction_impact(
        self, memory_id: str, old_content: str, new_content: str
    ) -> MemoryCorrectionImpact:
        """纠正某条个人事实时，自动排查受影响的既有知识条目与关联记忆。"""
        keywords = _extract_keywords(f"{old_content} {new_content}", limit=8)
        impacted_knowledge: list[dict[str, Any]] = []
        impacted_memories: list[dict[str, Any]] = []
        seen_k: set[str] = set()
        seen_m: set[str] = {memory_id}

        with self._db.read_connection() as conn:
            mem_row = conn.execute(
                "SELECT related_memory_ids FROM personal_memories WHERE memory_id = ?",
                (memory_id,),
            ).fetchone()
            if mem_row is not None:
                for rel_id in json.loads(mem_row["related_memory_ids"] or "[]"):
                    if rel_id not in seen_m:
                        r = conn.execute(
                            "SELECT memory_id, title, category, verification_status FROM personal_memories WHERE memory_id = ?",
                            (rel_id,),
                        ).fetchone()
                        if r is not None:
                            seen_m.add(rel_id)
                            impacted_memories.append(dict(r))

            for kw in keywords[:6]:
                like = f"%{kw}%"
                for kr in conn.execute(
                    "SELECT id, title, validation_status, updated_at FROM knowledge WHERE title LIKE ? OR content LIKE ? LIMIT 10",
                    (like, like),
                ).fetchall():
                    if kr["id"] not in seen_k:
                        seen_k.add(kr["id"])
                        impacted_knowledge.append(dict(kr))
                for mr in conn.execute(
                    """
                    SELECT memory_id, title, category, verification_status
                    FROM personal_memories
                    WHERE memory_id <> ? AND expiration_status IN ('active', 'expiring_soon')
                      AND (title LIKE ? OR content LIKE ?)
                    LIMIT 10
                    """,
                    (memory_id, like, like),
                ).fetchall():
                    if mr["memory_id"] not in seen_m:
                        seen_m.add(mr["memory_id"])
                        impacted_memories.append(dict(mr))

        return MemoryCorrectionImpact(
            memory_id=memory_id,
            impacted_knowledge=impacted_knowledge[:20],
            impacted_memories=impacted_memories[:20],
            checked_keywords=keywords,
        )

    def update_memory(
        self,
        memory_id: str,
        *,
        title: str | None = None,
        content: str | None = None,
        category: MemoryCategory | str | None = None,
        source_id: str | None = None,
        confidence: float | None = None,
        verification_status: MemoryVerificationStatus | str | None = None,
        expiration_status: MemoryExpirationStatus | str | None = None,
        related_memory_ids: list[str] | None = None,
        tags: list[str] | None = None,
        expires_at: str | None = None,
        vault_note_path: str | None = None,
        vault_checksum: str | None = None,
        change_reason: str = "更新个人记忆",
        explicit_user_confirmation: bool = False,
        queue_approval_if_protected: bool = False,
        actor: str = "user",
        operation: str = "update",
    ) -> MemoryUpdateResult:
        existing = self.get_memory(memory_id)
        if existing is None:
            raise EntityNotFoundError(f"个人记忆不存在: {memory_id}")

        if confidence is not None and not (0.0 <= confidence <= 1.0):
            raise ValidationError("confidence 必须在 0.0 到 1.0 之间")

        new_cat = (
            MemoryCategory(category)
            if isinstance(category, str)
            else (category or existing.category)
        )
        new_ver = (
            MemoryVerificationStatus(verification_status)
            if isinstance(verification_status, str)
            else (verification_status or existing.verification_status)
        )
        new_exp = (
            MemoryExpirationStatus(expiration_status)
            if isinstance(expiration_status, str)
            else (expiration_status or existing.expiration_status)
        )

        # 红线 1：AI 推断绝不能自动升级为用户明确事实 (user_stated)
        if (
            existing.verification_status != MemoryVerificationStatus.USER_STATED
            and new_ver == MemoryVerificationStatus.USER_STATED
            and (not explicit_user_confirmation or _is_automated_actor(actor))
        ):
            raise ValidationError(
                "AI 推断 (ai_inferred) 不能自动升级为用户明确事实 (user_stated)，必须由用户显式确认"
            )

        # 红线 2：高风险保护 — 自动化/外部 Agent 修改 user_stated 核心记忆需用户显式授权
        is_substantive_edit = (
            (title is not None and title.strip() != existing.title)
            or new_ver != existing.verification_status
            or any(value is not None for value in (confidence, related_memory_ids, tags, source_id))
            or (content is not None and content.strip() != existing.content)
            or (new_exp != existing.expiration_status)
            or (new_cat != existing.category)
        )
        if (
            self._require_confirm_user_stated
            and existing.verification_status == MemoryVerificationStatus.USER_STATED
            and is_substantive_edit
            and _is_automated_actor(actor)
        ):
            if queue_approval_if_protected:
                self._check_sensitive_for_approval(title, content, change_reason)
                if new_ver != existing.verification_status or any(
                    value is not None for value in (related_memory_ids, tags, source_id)
                ):
                    raise PermissionDeniedError("此项更改需本人在桌面端操作")
                approval = self.create_pending_approval(
                    action_type="memory_update_user_stated",
                    target_type="personal_memory",
                    target_id=memory_id,
                    summary=f"{actor} 请求修改用户确认的核心记忆《{existing.title}》: {change_reason}",
                    payload={
                        "memory_id": memory_id,
                        "title": title,
                        "content": content,
                        "category": new_cat.value,
                        "expiration_status": new_exp.value,
                        "confidence": confidence,
                        "change_reason": change_reason,
                    },
                    requested_by=actor,
                )
                raise PermissionDeniedError(
                    f"高风险操作已受保护拦截：修改 user_stated 核心记忆需用户授权，"
                    f"已转入待审批队列 (approval_id={approval.id})"
                )
            raise PermissionDeniedError(
                "修改 user_stated 核心个人记忆属于高风险敏感操作，需要用户显式授权 (explicit_user_confirmation=True)"
            )

        new_title = existing.title if title is None else title.strip()
        new_content = existing.content if content is None else content.strip()
        if not new_content:
            raise ValidationError("个人记忆内容不能为空")
        self._screen_memory_text(new_title, new_content, actor)

        new_source = existing.source_id if source_id is None else source_id.strip()
        new_conf = existing.confidence if confidence is None else float(confidence)
        if new_ver == MemoryVerificationStatus.AI_INFERRED:
            new_conf = min(new_conf, 0.75)
        new_related = (
            existing.related_memory_ids
            if related_memory_ids is None
            else list(dict.fromkeys([r.strip() for r in related_memory_ids if r and r.strip() and r.strip() != memory_id]))
        )
        new_tags = (
            existing.tags
            if tags is None
            else list(dict.fromkeys([t.strip() for t in tags if t and t.strip()]))
        )
        new_expires_at = existing.expires_at if expires_at is None else expires_at
        new_vpath = existing.vault_note_path if vault_note_path is None else vault_note_path.strip()
        new_vsum = existing.vault_checksum if vault_checksum is None else vault_checksum.strip()
        next_rev = existing.current_revision + 1
        now = _utc_iso()

        def _update(conn: sqlite3.Connection) -> PersonalMemoryRecord:
            conn.execute(
                """
                UPDATE personal_memories
                SET title = ?, content = ?, category = ?, source_id = ?,
                    confidence = ?, verification_status = ?, expiration_status = ?,
                    related_memory_ids = ?, tags = ?, expires_at = ?,
                    vault_note_path = ?, vault_checksum = ?, current_revision = ?,
                    actor = ?, updated_at = ?
                WHERE memory_id = ?
                """,
                (
                    new_title,
                    new_content,
                    new_cat.value,
                    new_source,
                    new_conf,
                    new_ver.value,
                    new_exp.value,
                    json.dumps(new_related, ensure_ascii=False),
                    json.dumps(new_tags, ensure_ascii=False),
                    new_expires_at,
                    new_vpath,
                    new_vsum,
                    next_rev,
                    actor,
                    now,
                    memory_id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM personal_memories WHERE memory_id = ?", (memory_id,)
            ).fetchone()
            assert row is not None
            updated = self._row_to_memory(row)
            self._sync_fts_in_tx(conn, updated)
            self._write_revision_in_tx(
                conn,
                rec=updated,
                operation=operation,
                change_reason=change_reason,
                actor=actor,
                now=now,
            )
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action=f"memory.{operation}",
                target_type="personal_memory",
                target_id=memory_id,
                details={
                    "revision": next_rev,
                    "verification_status": new_ver.value,
                    "expiration_status": new_exp.value,
                    "reason": change_reason[:200],
                },
            )
            return updated

        updated_rec = self._db.write_transaction(_update)
        impact: MemoryCorrectionImpact | None = None
        if content is not None and content.strip() != existing.content:
            impact = self.check_correction_impact(memory_id, existing.content, updated_rec.content)
        elif new_exp in (MemoryExpirationStatus.REVOKED, MemoryExpirationStatus.EXPIRED):
            impact = self.check_correction_impact(memory_id, existing.content, existing.content)
        return MemoryUpdateResult(memory=updated_rec, revision_number=next_rev, impact=impact)

    def _check_sensitive_for_approval(self, *fields: str | None) -> None:
        if self._screener.screen_text("\n".join(s for s in fields if s)).is_blocked:
            raise SecurityPolicyError("请求中包含敏感内容")

    def confirm_memory(
        self,
        memory_id: str,
        *,
        confidence: float = 0.95,
        reason: str = "用户显式确认该条记忆为真实事实",
        actor: str = "user",
    ) -> MemoryUpdateResult:
        """仅由用户显式确认，将 AI 推断或待确认记忆升级为 user_stated (A 级)。"""
        if _is_automated_actor(actor):
            raise PermissionDeniedError("严禁由 AI 或自动化进程代为确认用户事实")
        return self.update_memory(
            memory_id,
            verification_status=MemoryVerificationStatus.USER_STATED,
            confidence=confidence,
            change_reason=reason,
            explicit_user_confirmation=True,
            actor=actor,
            operation="confirm",
        )

    def archive_memory(
        self,
        memory_id: str,
        *,
        mode: MemoryExpirationStatus | str = MemoryExpirationStatus.ARCHIVED,
        reason: str = "归档记忆",
        explicit_user_confirmation: bool = False,
        queue_approval_if_protected: bool = False,
        actor: str = "user",
    ) -> MemoryUpdateResult:
        parsed_mode = MemoryExpirationStatus(mode) if isinstance(mode, str) else mode
        if parsed_mode not in (
            MemoryExpirationStatus.ARCHIVED,
            MemoryExpirationStatus.EXPIRED,
            MemoryExpirationStatus.REVOKED,
        ):
            raise ValidationError("archive_memory 仅支持 archived / expired / revoked 三种状态")
        return self.update_memory(
            memory_id,
            expiration_status=parsed_mode,
            change_reason=reason,
            explicit_user_confirmation=explicit_user_confirmation,
            queue_approval_if_protected=queue_approval_if_protected,
            actor=actor,
            operation=parsed_mode.value,
        )

    def merge_memories(
        self,
        *,
        primary_id: str,
        duplicate_ids: list[str],
        merged_content: str | None = None,
        reason: str = "合并重复个人记忆",
        actor: str = "user",
    ) -> MemoryUpdateResult:
        """合并重复记忆：保留主记忆与完整溯源，将被合并项置为 merged 并保留可回滚快照。"""
        primary = self.get_memory(primary_id)
        if primary is None:
            raise EntityNotFoundError(f"主记忆不存在: {primary_id}")
        dup_clean = [d.strip() for d in duplicate_ids if d and d.strip() and d.strip() != primary_id]
        if not dup_clean:
            raise ValidationError("至少需要提供一条待合并的重复记忆 ID")

        dups: list[PersonalMemoryRecord] = []
        for did in dup_clean:
            rec = self.get_memory(did)
            if rec is None:
                raise EntityNotFoundError(f"待合并记忆不存在: {did}")
            dups.append(rec)

        combined_content = (
            merged_content.strip()
            if merged_content and merged_content.strip()
            else "\n".join(dict.fromkeys([primary.content, *[d.content for d in dups]]))
        )
        combined_tags = list(dict.fromkeys([*primary.tags, *(t for d in dups for t in d.tags)]))
        combined_related = list(
            dict.fromkeys(
                [
                    *primary.related_memory_ids,
                    *(r for d in dups for r in d.related_memory_ids),
                    *dup_clean,
                ]
            )
        )
        combined_related = [r for r in combined_related if r != primary_id]
        now = _utc_iso()

        # 更新主记忆
        primary_res = self.update_memory(
            primary_id,
            content=combined_content,
            tags=combined_tags,
            related_memory_ids=combined_related,
            change_reason=f"{reason} (合并自: {', '.join(dup_clean)})",
            explicit_user_confirmation=True,
            actor=actor,
            operation="merge",
        )

        # 标记重复项为 merged 并写入修订快照
        def _mark_dups(conn: sqlite3.Connection) -> None:
            for d in dups:
                next_rev = d.current_revision + 1
                conn.execute(
                    """
                    UPDATE personal_memories
                    SET expiration_status = 'merged', merged_into_id = ?,
                        current_revision = ?, updated_at = ?, actor = ?
                    WHERE memory_id = ?
                    """,
                    (primary_id, next_rev, now, actor, d.memory_id),
                )
                row = conn.execute(
                    "SELECT * FROM personal_memories WHERE memory_id = ?", (d.memory_id,)
                ).fetchone()
                if row is not None:
                    updated_dup = self._row_to_memory(row)
                    self._write_revision_in_tx(
                        conn,
                        rec=updated_dup,
                        operation="merge",
                        change_reason=f"已合并至主记忆 {primary_id}",
                        actor=actor,
                        now=now,
                    )
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="memory.merge",
                target_type="personal_memory",
                target_id=primary_id,
                details={"merged_ids": dup_clean, "reason": reason[:200]},
            )

        self._db.write_transaction(_mark_dups)
        return primary_res

    def rollback_memory(
        self,
        memory_id: str,
        target_revision: int,
        *,
        actor: str = "user",
    ) -> MemoryUpdateResult:
        """将个人记忆恢复到指定历史修订版本，确保所有写入操作均可撤销。"""
        row = self._db.query_one(
            """
            SELECT snapshot_json FROM memory_revisions
            WHERE memory_id = ? AND revision_number = ?
            """,
            (memory_id, target_revision),
        )
        if row is None:
            raise EntityNotFoundError(f"未找到记忆 {memory_id} 的第 {target_revision} 版历史快照")
        snap = json.loads(row["snapshot_json"])
        return self.update_memory(
            memory_id,
            title=snap.get("title"),
            content=snap.get("content"),
            category=MemoryCategory(snap["category"]),
            source_id=snap.get("source_id", ""),
            confidence=float(snap.get("confidence", 0.6)),
            verification_status=MemoryVerificationStatus(snap["verification_status"]),
            expiration_status=MemoryExpirationStatus(snap["expiration_status"]),
            related_memory_ids=snap.get("related_memory_ids", []),
            tags=snap.get("tags", []),
            change_reason=f"回滚至历史版本 v{target_revision}",
            explicit_user_confirmation=True,
            actor=actor,
            operation="rollback",
        )

    def get_revision(self, memory_id: str, revision_number: int) -> MemoryRevisionRecord | None:
        """按精确修订号直接查库读取历史快照（不受 list_revisions 默认 50 条窗口限制）。"""
        row = self._db.query_one(
            """
            SELECT * FROM memory_revisions
            WHERE memory_id = ? AND revision_number = ?
            """,
            (memory_id, int(revision_number)),
        )
        if row is None:
            return None
        return MemoryRevisionRecord(
            id=row["id"],
            memory_id=row["memory_id"],
            revision_number=int(row["revision_number"]),
            operation=row["operation"],
            snapshot=json.loads(row["snapshot_json"] or "{}"),
            change_reason=row["change_reason"],
            actor=row["actor"],
            created_at=row["created_at"],
        )

    def list_revisions(self, memory_id: str, *, limit: int = 50) -> list[MemoryRevisionRecord]:
        rows = self._db.query_all(
            """
            SELECT * FROM memory_revisions
            WHERE memory_id = ?
            ORDER BY revision_number DESC
            LIMIT ?
            """,
            (memory_id, limit),
        )
        return [
            MemoryRevisionRecord(
                id=r["id"],
                memory_id=r["memory_id"],
                revision_number=int(r["revision_number"]),
                operation=r["operation"],
                snapshot=json.loads(r["snapshot_json"] or "{}"),
                change_reason=r["change_reason"],
                actor=r["actor"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def trace_provenance(self, memory_id: str) -> MemoryProvenanceBundle:
        """完整追溯记忆来源、关联记忆、修改历史与潜在关联知识。"""
        mem = self.get_memory(memory_id)
        if mem is None:
            raise EntityNotFoundError(f"个人记忆不存在: {memory_id}")
        source_mat: dict[str, Any] | None = None
        if mem.source_id:
            row = self._db.query_one(
                "SELECT * FROM source_materials WHERE id = ?", (mem.source_id,)
            )
            if row is not None:
                source_mat = dict(row)
        related: list[PersonalMemoryRecord] = []
        for rid in mem.related_memory_ids:
            rel_mem = self.get_memory(rid)
            if rel_mem is not None:
                related.append(rel_mem)
        revs = self.list_revisions(memory_id)
        impact = self.check_correction_impact(memory_id, mem.content, mem.content)
        return MemoryProvenanceBundle(
            memory=mem,
            source_material=source_mat,
            related_memories=related,
            revisions=revs,
            impacted_knowledge=impact.impacted_knowledge,
        )

    # ------------------------------------------------------------------
    # 高风险操作审批队列（pending_approvals）
    # ------------------------------------------------------------------
    def create_pending_approval(
        self,
        *,
        action_type: str,
        target_type: str,
        target_id: str,
        summary: str,
        payload: dict[str, Any] | None = None,
        requested_by: str = "agent",
    ) -> PendingApprovalRecord:
        aid = str(uuid.uuid4())
        now = _utc_iso()
        pjson = json.dumps(payload or {}, ensure_ascii=False, default=str)

        def _insert(conn: sqlite3.Connection) -> PendingApprovalRecord:
            prior = conn.execute(
                """SELECT p.* FROM pending_approvals p JOIN personal_memories m
                   ON m.memory_id=p.target_id AND m.current_revision=p.base_rev
                   WHERE p.target_id=? AND p.action_type=? AND p.status='pending'
                   AND p.payload_json=? AND p.requested_by=?""",
                (target_id, action_type, pjson, requested_by),
            ).fetchone()
            if prior:
                return self._row_to_approval(prior)
            conn.execute(
                """
                INSERT INTO pending_approvals (
                    id, action_type, target_type, target_id, summary,
                    payload_json, requested_by, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (aid, action_type, target_type, target_id, summary[:500], pjson, requested_by, now),
            )
            self._audit.record_in_tx(
                conn,
                actor=requested_by,
                action="approval.requested",
                target_type=target_type,
                target_id=target_id,
                details={"approval_id": aid, "action_type": action_type},
            )
            row = conn.execute("SELECT * FROM pending_approvals WHERE id = ?", (aid,)).fetchone()
            assert row is not None
            return self._row_to_approval(row)

        return self._db.write_transaction(_insert)

    @staticmethod
    def _row_to_approval(row: sqlite3.Row) -> PendingApprovalRecord:
        return PendingApprovalRecord(
            id=row["id"],
            action_type=row["action_type"],
            target_type=row["target_type"],
            target_id=row["target_id"],
            summary=row["summary"],
            payload=json.loads(row["payload_json"] or "{}"),
            requested_by=row["requested_by"],
            status=row["status"],
            decision_note=row["decision_note"] or "",
            created_at=row["created_at"],
            decided_at=row["decided_at"],
        )

    def list_pending_approvals(
        self, *, status: str | None = "pending", limit: int = 100
    ) -> list[PendingApprovalRecord]:
        if status:
            rows = self._db.query_all(
                "SELECT * FROM pending_approvals WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                (status, limit),
            )
        else:
            rows = self._db.query_all(
                "SELECT * FROM pending_approvals ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
        return [self._row_to_approval(r) for r in rows]

    def decide_approval(
        self,
        approval_id: str,
        *,
        decision: str,
        note: str = "",
        actor: str = "user",
    ) -> PendingApprovalRecord:
        return self._db.atomic(lambda _: self._decide(approval_id, decision, note, actor))

    def _decide(self, approval_id: str, decision: str, note: str, actor: str) -> PendingApprovalRecord:
        cleaned_dec = decision.strip().lower()
        if cleaned_dec not in {"approved", "rejected"}:
            raise ValidationError("审批决定必须为 approved 或 rejected")
        if _is_automated_actor(actor):
            raise PermissionDeniedError("高风险审批必须由用户本人确认，禁止自动化流程自批")

        row = self._db.query_one("SELECT * FROM pending_approvals WHERE id = ?", (approval_id,))
        if row is None:
            raise EntityNotFoundError(f"审批记录不存在: {approval_id}")
        rec = self._row_to_approval(row)
        if rec.status != "pending":
            raise ValidationError(f"该审批已处理 ({rec.status})，不可重复操作")

        if cleaned_dec == "approved":
            current = self.get_memory(rec.target_id)
            if (rec.action_type != "memory_update_user_stated" or not current
                    or row["base_rev"] != current.current_revision or rec.payload.get("memory_id") != rec.target_id):
                raise PermissionDeniedError("依据已变化，请重新申请")
            p = rec.payload
            if p.get("file_digest") and (
                not self.check_mirror_proposal
                or not self.check_mirror_proposal(approval_id, p["file_digest"])
            ):
                raise PermissionDeniedError("镜像原稿已变动，请在镜像分歧中重新对照")
            self.update_memory(
                str(p["memory_id"]),
                title=p.get("title"),
                content=p.get("content"),
                category=p.get("category"),
                expiration_status=p.get("expiration_status"),
                confidence=p.get("confidence"),
                change_reason=f"[已获用户批准 {approval_id[:8]}] {p.get('change_reason', '')}",
                explicit_user_confirmation=True,
                actor=actor,
            )

        now = _utc_iso()

        def _update(conn: sqlite3.Connection) -> PendingApprovalRecord:
            conn.execute(
                """
                UPDATE pending_approvals
                SET status = ?, decision_note = ?, decided_at = ?
                WHERE id = ?
                """,
                (cleaned_dec, note.strip(), now, approval_id),
            )
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action=f"approval.{cleaned_dec}",
                target_type=rec.target_type,
                target_id=rec.target_id,
                details={"approval_id": approval_id, "note": note[:200]},
            )
            updated = conn.execute(
                "SELECT * FROM pending_approvals WHERE id = ?", (approval_id,)
            ).fetchone()
            assert updated is not None
            return self._row_to_approval(updated)

        return self._db.write_transaction(_update)
