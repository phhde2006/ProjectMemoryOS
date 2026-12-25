"""可复用知识库与知识关系管理服务（Knowledge Manager v2.0）。

原则：
- 每条知识记录包含标题、内容、知识类型、来源引用、核心概念、重要事实、关键方法、前置知识、
  适用场景、局限性、潜在矛盾、尚未解决的问题、验证状态与可撤销修订历史。
- 严禁将 AI 推测性结论直接标记为已验证技术事实或伪装为原始材料事实：AI 抽取的知识默认标记为 unverified。
- 知识关系严格限定 7 种强类型（RELATED_TO / DEPENDS_ON / PART_OF / CONTRADICTS / SUPPORTS /
  DERIVED_FROM / APPLIED_IN），且每条关系必须具备非空依据说明（evidence）。
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.audit import AuditManager
from app.core.exceptions import EntityNotFoundError, ValidationError
from app.core.models import ValidationStatus
from app.storage.database import DatabaseManager

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+")


class KnowledgeRelationType(StrEnum):
    RELATED_TO = "RELATED_TO"
    DEPENDS_ON = "DEPENDS_ON"
    PART_OF = "PART_OF"
    CONTRADICTS = "CONTRADICTS"
    SUPPORTS = "SUPPORTS"
    DERIVED_FROM = "DERIVED_FROM"
    APPLIED_IN = "APPLIED_IN"


def normalize_relation_type(raw: str | KnowledgeRelationType) -> KnowledgeRelationType:
    if isinstance(raw, KnowledgeRelationType):
        return raw
    cleaned = raw.strip().upper()
    try:
        return KnowledgeRelationType(cleaned)
    except ValueError as exc:
        valid = ", ".join(m.value for m in KnowledgeRelationType)
        raise ValidationError(f"无效的知识关系类型 {raw!r}，允许值: {valid}") from exc


def _parse_json_list(raw: Any) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    try:
        loaded = json.loads(str(raw))
        if isinstance(loaded, list):
            return [str(x).strip() for x in loaded if str(x).strip()]
    except json.JSONDecodeError:
        pass
    return []


class KnowledgeRelationRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    source_knowledge_id: str
    target_knowledge_id: str
    relation_type: KnowledgeRelationType
    evidence: str = ""
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    source_material_id: str | None = None
    created_by: str = "system"
    created_at: str = ""


class KnowledgeRevisionRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    knowledge_id: str
    revision_number: int = Field(ge=1)
    operation: str
    snapshot: dict[str, Any] = Field(default_factory=dict)
    change_reason: str = ""
    actor: str = "system"
    created_at: str


class KnowledgeConflictRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    entity_a_type: str
    entity_a_id: str
    entity_b_type: str
    entity_b_id: str
    conflict_summary: str
    evidence: str = ""
    severity: str = "medium"
    status: str = "open"
    resolution_note: str = ""
    detected_by: str = "system"
    created_at: str
    resolved_at: str | None = None


class KnowledgeRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    title: str
    content: str
    knowledge_type: str = "concept"
    source_project_id: str | None = None
    source_material_id: str | None = None
    source_asset_ids: list[str] = Field(default_factory=list)
    source_citations: list[str] = Field(default_factory=list)
    related_knowledge_ids: list[str] = Field(default_factory=list)
    core_concepts: list[str] = Field(default_factory=list)
    key_facts: list[str] = Field(default_factory=list)
    key_methods: list[str] = Field(default_factory=list)
    prerequisites: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    potential_contradictions: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    validation_status: ValidationStatus = ValidationStatus.UNVERIFIED
    applicable_conditions: str = ""
    limitations: str = ""
    extraction_mode: str = "manual"
    is_ai_inferred: bool = False
    vault_note_path: str = ""
    vault_checksum: str = ""
    current_revision: int = 1
    created_at: str
    updated_at: str


class KnowledgeManager:
    """负责结构化可复用技术知识的录入、版本回滚、有依据图谱关联、冲突管理与全文检索。"""

    def __init__(
        self,
        db: DatabaseManager,
        audit: AuditManager,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._audit = audit
        self._logger = logger or logging.getLogger("pmos.knowledge")

    @staticmethod
    def _has_v2_columns(row: sqlite3.Row) -> bool:
        return "knowledge_type" in set(row.keys())

    def _hydrate(self, conn: sqlite3.Connection, row: sqlite3.Row) -> KnowledgeRecord:
        kid = row["id"]
        asset_rows = conn.execute(
            "SELECT asset_id FROM knowledge_assets WHERE knowledge_id = ?",
            (kid,),
        ).fetchall()
        rel_rows = conn.execute(
            """
            SELECT target_knowledge_id AS rid FROM knowledge_relations WHERE source_knowledge_id = ?
            UNION
            SELECT source_knowledge_id AS rid FROM knowledge_relations WHERE target_knowledge_id = ?
            """,
            (kid, kid),
        ).fetchall()
        v2 = self._has_v2_columns(row)
        return KnowledgeRecord(
            id=kid,
            title=row["title"],
            content=row["content"],
            knowledge_type=row["knowledge_type"] if v2 else "concept",
            source_project_id=row["source_project_id"],
            source_material_id=row["source_material_id"] if v2 else None,
            source_asset_ids=[r["asset_id"] for r in asset_rows],
            source_citations=_parse_json_list(row["source_citations"]) if v2 else [],
            related_knowledge_ids=[r["rid"] for r in rel_rows],
            core_concepts=_parse_json_list(row["core_concepts"]) if v2 else [],
            key_facts=_parse_json_list(row["key_facts"]) if v2 else [],
            key_methods=_parse_json_list(row["key_methods"]) if v2 else [],
            prerequisites=_parse_json_list(row["prerequisites"]) if v2 else [],
            open_questions=_parse_json_list(row["open_questions"]) if v2 else [],
            potential_contradictions=_parse_json_list(row["potential_contradictions"]) if v2 else [],
            confidence=float(row["confidence"]),
            validation_status=ValidationStatus(row["validation_status"]),
            applicable_conditions=row["applicable_conditions"],
            limitations=row["limitations"],
            extraction_mode=row["extraction_mode"] if v2 else "manual",
            is_ai_inferred=bool(row["is_ai_inferred"]) if v2 else False,
            vault_note_path=row["vault_note_path"] if v2 else "",
            vault_checksum=row["vault_checksum"] if v2 else "",
            current_revision=int(row["current_revision"]) if v2 else 1,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
        r = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (table_name,),
        ).fetchone()
        return r is not None

    def _sync_fts_in_tx(
        self,
        conn: sqlite3.Connection,
        *,
        kid: str,
        title: str,
        content: str,
        applicable_conditions: str,
        limitations: str,
        extra_terms: list[str] | None = None,
    ) -> None:
        conn.execute("DELETE FROM knowledge_fts WHERE knowledge_id = ?", (kid,))
        combined_content = content
        if extra_terms:
            combined_content = f"{content}\n{' '.join(extra_terms)}"
        conn.execute(
            """
            INSERT INTO knowledge_fts (
                knowledge_id, title, content, applicable_conditions, limitations
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (kid, title, combined_content, applicable_conditions, limitations),
        )

    def _record_revision_in_tx(
        self,
        conn: sqlite3.Connection,
        *,
        record: KnowledgeRecord,
        operation: str,
        change_reason: str,
        actor: str,
        now: str,
    ) -> None:
        if not self._table_exists(conn, "knowledge_revisions"):
            return
        conn.execute(
            """
            INSERT OR REPLACE INTO knowledge_revisions (
                id, knowledge_id, revision_number, operation, snapshot_json,
                change_reason, actor, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid.uuid4()),
                record.id,
                record.current_revision,
                operation,
                json.dumps(record.model_dump(), ensure_ascii=False),
                change_reason[:500],
                actor,
                now,
            ),
        )

    def create_knowledge(
        self,
        *,
        title: str,
        content: str,
        knowledge_type: str = "concept",
        source_project_id: str | None = None,
        source_material_id: str | None = None,
        source_asset_ids: list[str] | None = None,
        source_citations: list[str] | None = None,
        core_concepts: list[str] | None = None,
        key_facts: list[str] | None = None,
        key_methods: list[str] | None = None,
        prerequisites: list[str] | None = None,
        open_questions: list[str] | None = None,
        potential_contradictions: list[str] | None = None,
        confidence: float = 0.5,
        validation_status: ValidationStatus = ValidationStatus.UNVERIFIED,
        applicable_conditions: str = "",
        limitations: str = "",
        extraction_mode: str = "manual",
        ai_generated: bool = False,
        vault_note_path: str = "",
        vault_checksum: str = "",
        actor: str = "system",
    ) -> KnowledgeRecord:
        cleaned_title = title.strip()
        cleaned_content = content.strip()
        if not cleaned_title or not cleaned_content:
            raise ValidationError("知识标题与正文均不能为空")
        if not (0.0 <= confidence <= 1.0):
            raise ValidationError("confidence 必须在 0.0 到 1.0 之间")

        # 强制保护：AI 抽取的推测性知识绝不可直接标为 verified
        effective_status = (
            ValidationStatus.UNVERIFIED
            if (ai_generated and validation_status == ValidationStatus.VERIFIED)
            else validation_status
        )
        effective_mode = extraction_mode.strip() or ("ai_inferred" if ai_generated else "manual")
        citations = [c.strip() for c in (source_citations or []) if c and c.strip()]
        concepts = [c.strip() for c in (core_concepts or []) if c and c.strip()]
        facts = [c.strip() for c in (key_facts or []) if c and c.strip()]
        methods = [c.strip() for c in (key_methods or []) if c and c.strip()]
        prereqs = [c.strip() for c in (prerequisites or []) if c and c.strip()]
        questions = [c.strip() for c in (open_questions or []) if c and c.strip()]
        contradictions = [c.strip() for c in (potential_contradictions or []) if c and c.strip()]

        kid = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()

        def _insert(conn: sqlite3.Connection) -> KnowledgeRecord:
            if source_project_id is not None:
                if (
                    conn.execute(
                        "SELECT id FROM projects WHERE id = ?", (source_project_id,)
                    ).fetchone()
                    is None
                ):
                    raise EntityNotFoundError(f"关联项目不存在: {source_project_id}")

            cols = {r["name"] for r in conn.execute("PRAGMA table_info(knowledge)").fetchall()}
            if "knowledge_type" in cols:
                conn.execute(
                    """
                    INSERT INTO knowledge (
                        id, title, content, source_project_id, confidence,
                        validation_status, applicable_conditions, limitations,
                        knowledge_type, source_material_id, source_citations,
                        core_concepts, key_facts, key_methods, prerequisites,
                        open_questions, potential_contradictions, extraction_mode,
                        is_ai_inferred, vault_note_path, vault_checksum, current_revision,
                        created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        kid,
                        cleaned_title,
                        cleaned_content,
                        source_project_id,
                        float(confidence),
                        effective_status.value,
                        applicable_conditions.strip(),
                        limitations.strip(),
                        knowledge_type.strip() or "concept",
                        source_material_id,
                        json.dumps(citations, ensure_ascii=False),
                        json.dumps(concepts, ensure_ascii=False),
                        json.dumps(facts, ensure_ascii=False),
                        json.dumps(methods, ensure_ascii=False),
                        json.dumps(prereqs, ensure_ascii=False),
                        json.dumps(questions, ensure_ascii=False),
                        json.dumps(contradictions, ensure_ascii=False),
                        effective_mode,
                        1 if ai_generated else 0,
                        vault_note_path.strip(),
                        vault_checksum.strip(),
                        now,
                        now,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO knowledge (
                        id, title, content, source_project_id, confidence,
                        validation_status, applicable_conditions, limitations,
                        created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        kid,
                        cleaned_title,
                        cleaned_content,
                        source_project_id,
                        float(confidence),
                        effective_status.value,
                        applicable_conditions.strip(),
                        limitations.strip(),
                        now,
                        now,
                    ),
                )
            for aid in source_asset_ids or []:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO knowledge_assets (id, knowledge_id, asset_id)
                    VALUES (?, ?, ?)
                    """,
                    (str(uuid.uuid4()), kid, aid),
                )
            self._sync_fts_in_tx(
                conn,
                kid=kid,
                title=cleaned_title,
                content=cleaned_content,
                applicable_conditions=applicable_conditions.strip(),
                limitations=limitations.strip(),
                extra_terms=concepts + methods + prereqs,
            )
            row = conn.execute("SELECT * FROM knowledge WHERE id = ?", (kid,)).fetchone()
            assert row is not None
            rec = self._hydrate(conn, row)
            self._record_revision_in_tx(
                conn,
                record=rec,
                operation="create",
                change_reason=f"初始创建 ({effective_mode})",
                actor=actor,
                now=now,
            )
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="knowledge.create",
                target_type="knowledge",
                target_id=kid,
                details={
                    "title": cleaned_title,
                    "knowledge_type": rec.knowledge_type,
                    "ai_generated": ai_generated,
                    "extraction_mode": effective_mode,
                    "validation_status": effective_status.value,
                },
            )
            return rec

        return self._db.write_transaction(_insert)

    def update_knowledge(
        self,
        knowledge_id: str,
        *,
        title: str | None = None,
        content: str | None = None,
        knowledge_type: str | None = None,
        source_citations: list[str] | None = None,
        core_concepts: list[str] | None = None,
        key_facts: list[str] | None = None,
        key_methods: list[str] | None = None,
        prerequisites: list[str] | None = None,
        open_questions: list[str] | None = None,
        potential_contradictions: list[str] | None = None,
        confidence: float | None = None,
        validation_status: ValidationStatus | None = None,
        applicable_conditions: str | None = None,
        limitations: str | None = None,
        vault_note_path: str | None = None,
        vault_checksum: str | None = None,
        change_reason: str = "更新知识笔记",
        actor: str = "system",
        operation: str = "update",
    ) -> KnowledgeRecord:
        if confidence is not None and not (0.0 <= confidence <= 1.0):
            raise ValidationError("confidence 必须在 0.0 到 1.0 之间")
        now = datetime.now(timezone.utc).isoformat()

        def _update(conn: sqlite3.Connection) -> KnowledgeRecord:
            row = conn.execute("SELECT * FROM knowledge WHERE id = ?", (knowledge_id,)).fetchone()
            if row is None:
                raise EntityNotFoundError(f"知识条目不存在: {knowledge_id}")
            current = self._hydrate(conn, row)

            new_title = current.title if title is None else title.strip()
            new_content = current.content if content is None else content.strip()
            if not new_title or not new_content:
                raise ValidationError("知识标题与正文均不能为空")

            new_ktype = current.knowledge_type if knowledge_type is None else (knowledge_type.strip() or "concept")
            new_citations = current.source_citations if source_citations is None else [c.strip() for c in source_citations if c.strip()]
            new_concepts = current.core_concepts if core_concepts is None else [c.strip() for c in core_concepts if c.strip()]
            new_facts = current.key_facts if key_facts is None else [c.strip() for c in key_facts if c.strip()]
            new_methods = current.key_methods if key_methods is None else [c.strip() for c in key_methods if c.strip()]
            new_prereqs = current.prerequisites if prerequisites is None else [c.strip() for c in prerequisites if c.strip()]
            new_questions = current.open_questions if open_questions is None else [c.strip() for c in open_questions if c.strip()]
            new_contradictions = current.potential_contradictions if potential_contradictions is None else [c.strip() for c in potential_contradictions if c.strip()]
            new_conf = current.confidence if confidence is None else float(confidence)
            new_status = current.validation_status if validation_status is None else validation_status
            new_cond = current.applicable_conditions if applicable_conditions is None else applicable_conditions.strip()
            new_lim = current.limitations if limitations is None else limitations.strip()
            new_vpath = current.vault_note_path if vault_note_path is None else vault_note_path.strip()
            new_vsum = current.vault_checksum if vault_checksum is None else vault_checksum.strip()
            next_rev = current.current_revision + 1

            conn.execute(
                """
                UPDATE knowledge
                SET title = ?, content = ?, knowledge_type = ?, source_citations = ?,
                    core_concepts = ?, key_facts = ?, key_methods = ?, prerequisites = ?,
                    open_questions = ?, potential_contradictions = ?, confidence = ?,
                    validation_status = ?, applicable_conditions = ?, limitations = ?,
                    vault_note_path = ?, vault_checksum = ?, current_revision = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    new_title,
                    new_content,
                    new_ktype,
                    json.dumps(new_citations, ensure_ascii=False),
                    json.dumps(new_concepts, ensure_ascii=False),
                    json.dumps(new_facts, ensure_ascii=False),
                    json.dumps(new_methods, ensure_ascii=False),
                    json.dumps(new_prereqs, ensure_ascii=False),
                    json.dumps(new_questions, ensure_ascii=False),
                    json.dumps(new_contradictions, ensure_ascii=False),
                    new_conf,
                    new_status.value,
                    new_cond,
                    new_lim,
                    new_vpath,
                    new_vsum,
                    next_rev,
                    now,
                    knowledge_id,
                ),
            )
            self._sync_fts_in_tx(
                conn,
                kid=knowledge_id,
                title=new_title,
                content=new_content,
                applicable_conditions=new_cond,
                limitations=new_lim,
                extra_terms=new_concepts + new_methods + new_prereqs,
            )
            updated_row = conn.execute("SELECT * FROM knowledge WHERE id = ?", (knowledge_id,)).fetchone()
            assert updated_row is not None
            updated = self._hydrate(conn, updated_row)
            self._record_revision_in_tx(
                conn,
                record=updated,
                operation=operation,
                change_reason=change_reason,
                actor=actor,
                now=now,
            )
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action=f"knowledge.{operation}",
                target_type="knowledge",
                target_id=knowledge_id,
                details={"revision": next_rev, "reason": change_reason[:200]},
            )
            return updated

        return self._db.write_transaction(_update)

    def rollback_knowledge(
        self,
        knowledge_id: str,
        target_revision: int,
        *,
        actor: str = "user",
    ) -> KnowledgeRecord:
        rev_row = self._db.query_one(
            """
            SELECT snapshot_json FROM knowledge_revisions
            WHERE knowledge_id = ? AND revision_number = ?
            """,
            (knowledge_id, target_revision),
        )
        if rev_row is None:
            raise EntityNotFoundError(f"未找到知识 {knowledge_id} 的第 {target_revision} 版历史快照")
        snap = json.loads(rev_row["snapshot_json"])
        return self.update_knowledge(
            knowledge_id,
            title=snap.get("title"),
            content=snap.get("content"),
            knowledge_type=snap.get("knowledge_type"),
            source_citations=snap.get("source_citations"),
            core_concepts=snap.get("core_concepts"),
            key_facts=snap.get("key_facts"),
            key_methods=snap.get("key_methods"),
            prerequisites=snap.get("prerequisites"),
            open_questions=snap.get("open_questions"),
            potential_contradictions=snap.get("potential_contradictions"),
            confidence=snap.get("confidence"),
            validation_status=ValidationStatus(snap["validation_status"]) if snap.get("validation_status") else None,
            applicable_conditions=snap.get("applicable_conditions"),
            limitations=snap.get("limitations"),
            change_reason=f"回滚至修订版本 v{target_revision}",
            actor=actor,
            operation="rollback",
        )

    def get_revision(self, knowledge_id: str, revision_number: int) -> KnowledgeRevisionRecord | None:
        """按精确修订号直接查库读取历史快照（不受 list_revisions 默认 50 条窗口限制）。"""
        with self._db.read_connection() as conn:
            if not self._table_exists(conn, "knowledge_revisions"):
                return None
            r = conn.execute(
                """
                SELECT * FROM knowledge_revisions
                WHERE knowledge_id = ? AND revision_number = ?
                """,
                (knowledge_id, int(revision_number)),
            ).fetchone()
        if r is None:
            return None
        return KnowledgeRevisionRecord(
            id=r["id"],
            knowledge_id=r["knowledge_id"],
            revision_number=int(r["revision_number"]),
            operation=r["operation"],
            snapshot=json.loads(r["snapshot_json"] or "{}"),
            change_reason=r["change_reason"],
            actor=r["actor"],
            created_at=r["created_at"],
        )

    def list_revisions(self, knowledge_id: str, *, limit: int = 50) -> list[KnowledgeRevisionRecord]:
        with self._db.read_connection() as conn:
            if not self._table_exists(conn, "knowledge_revisions"):
                return []
            rows = conn.execute(
                """
                SELECT * FROM knowledge_revisions
                WHERE knowledge_id = ?
                ORDER BY revision_number DESC
                LIMIT ?
                """,
                (knowledge_id, limit),
            ).fetchall()
        return [
            KnowledgeRevisionRecord(
                id=r["id"],
                knowledge_id=r["knowledge_id"],
                revision_number=int(r["revision_number"]),
                operation=r["operation"],
                snapshot=json.loads(r["snapshot_json"] or "{}"),
                change_reason=r["change_reason"],
                actor=r["actor"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def get_knowledge(self, knowledge_id: str) -> KnowledgeRecord | None:
        with self._db.read_connection() as conn:
            row = conn.execute("SELECT * FROM knowledge WHERE id = ?", (knowledge_id,)).fetchone()
            return self._hydrate(conn, row) if row is not None else None

    def list_knowledge(
        self,
        *,
        source_project_id: str | None = None,
        knowledge_type: str | None = None,
        validation_status: ValidationStatus | None = None,
        limit: int = 100,
    ) -> list[KnowledgeRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if source_project_id is not None:
            clauses.append("source_project_id = ?")
            params.append(source_project_id)
        if knowledge_type is not None and knowledge_type.strip():
            clauses.append("knowledge_type = ?")
            params.append(knowledge_type.strip())
        if validation_status is not None:
            clauses.append("validation_status = ?")
            params.append(validation_status.value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._db.read_connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM knowledge {where} ORDER BY updated_at DESC LIMIT ?",
                tuple(params),
            ).fetchall()
            return [self._hydrate(conn, r) for r in rows]

    def link_knowledge(
        self,
        *,
        source_knowledge_id: str,
        target_knowledge_id: str,
        relation_type: str | KnowledgeRelationType,
        evidence: str,
        confidence: float = 0.7,
        source_material_id: str | None = None,
        actor: str = "system",
    ) -> KnowledgeRelationRecord:
        """建立强类型、有明确依据的知识关联（禁止为了图谱美观无依据连边）。"""
        if source_knowledge_id == target_knowledge_id:
            raise ValidationError("禁止将知识条目关联到自身")
        parsed_rel = normalize_relation_type(relation_type)
        cleaned_evidence = evidence.strip()
        if len(cleaned_evidence) < 4:
            raise ValidationError("建立知识关联必须提供清晰的关联依据（evidence 至少 4 个字符）")
        if not (0.0 <= confidence <= 1.0):
            raise ValidationError("confidence 必须在 0.0 到 1.0 之间")

        now = datetime.now(timezone.utc).isoformat()
        rel_id = str(uuid.uuid4())

        def _insert(conn: sqlite3.Connection) -> KnowledgeRelationRecord:
            src_row = conn.execute("SELECT id, title FROM knowledge WHERE id = ?", (source_knowledge_id,)).fetchone()
            tgt_row = conn.execute("SELECT id, title FROM knowledge WHERE id = ?", (target_knowledge_id,)).fetchone()
            if src_row is None:
                raise EntityNotFoundError(f"源知识条目不存在: {source_knowledge_id}")
            if tgt_row is None:
                raise EntityNotFoundError(f"目标知识条目不存在: {target_knowledge_id}")

            existing = conn.execute(
                """
                SELECT * FROM knowledge_relations
                WHERE source_knowledge_id = ? AND target_knowledge_id = ? AND relation_type = ?
                """,
                (source_knowledge_id, target_knowledge_id, parsed_rel.value),
            ).fetchone()
            if existing is not None:
                conn.execute(
                    """
                    UPDATE knowledge_relations
                    SET evidence = ?, confidence = ?, source_material_id = COALESCE(?, source_material_id)
                    WHERE id = ?
                    """,
                    (cleaned_evidence, float(confidence), source_material_id, existing["id"]),
                )
                row = conn.execute("SELECT * FROM knowledge_relations WHERE id = ?", (existing["id"],)).fetchone()
            else:
                conn.execute(
                    """
                    INSERT INTO knowledge_relations (
                        id, source_knowledge_id, target_knowledge_id, relation_type,
                        evidence, confidence, source_material_id, created_by, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rel_id,
                        source_knowledge_id,
                        target_knowledge_id,
                        parsed_rel.value,
                        cleaned_evidence,
                        float(confidence),
                        source_material_id,
                        actor,
                        now,
                    ),
                )
                row = conn.execute("SELECT * FROM knowledge_relations WHERE id = ?", (rel_id,)).fetchone()

            if parsed_rel == KnowledgeRelationType.CONTRADICTS and self._table_exists(conn, "knowledge_conflicts"):
                dup = conn.execute(
                    """
                    SELECT id FROM knowledge_conflicts
                    WHERE status = 'open'
                      AND ((entity_a_id = ? AND entity_b_id = ?) OR (entity_a_id = ? AND entity_b_id = ?))
                    """,
                    (source_knowledge_id, target_knowledge_id, target_knowledge_id, source_knowledge_id),
                ).fetchone()
                if dup is None:
                    conn.execute(
                        """
                        INSERT INTO knowledge_conflicts (
                            id, entity_a_type, entity_a_id, entity_b_type, entity_b_id,
                            conflict_summary, evidence, severity, status, detected_by, created_at
                        )
                        VALUES (?, 'knowledge', ?, 'knowledge', ?, ?, ?, 'medium', 'open', ?, ?)
                        """,
                        (
                            str(uuid.uuid4()),
                            source_knowledge_id,
                            target_knowledge_id,
                            f"知识《{src_row['title']}》与《{tgt_row['title']}》存在矛盾",
                            cleaned_evidence,
                            actor,
                            now,
                        ),
                    )

            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="knowledge.link",
                target_type="knowledge",
                target_id=source_knowledge_id,
                details={
                    "target_knowledge_id": target_knowledge_id,
                    "relation_type": parsed_rel.value,
                    "evidence": cleaned_evidence[:200],
                },
            )
            assert row is not None
            return self._row_to_relation(row)

        return self._db.write_transaction(_insert)

    @staticmethod
    def _row_to_relation(row: sqlite3.Row) -> KnowledgeRelationRecord:
        keys = set(row.keys())
        raw_rel = str(row["relation_type"] or "RELATED_TO").upper()
        try:
            parsed = KnowledgeRelationType(raw_rel)
        except ValueError:
            parsed = KnowledgeRelationType.RELATED_TO
        return KnowledgeRelationRecord(
            id=row["id"],
            source_knowledge_id=row["source_knowledge_id"],
            target_knowledge_id=row["target_knowledge_id"],
            relation_type=parsed,
            evidence=row["evidence"] if "evidence" in keys else "",
            confidence=float(row["confidence"]) if "confidence" in keys else 0.7,
            source_material_id=row["source_material_id"] if "source_material_id" in keys else None,
            created_by=row["created_by"] if "created_by" in keys else "system",
            created_at=row["created_at"] if "created_at" in keys else "",
        )

    def list_relations(
        self,
        *,
        knowledge_id: str | None = None,
        relation_type: str | KnowledgeRelationType | None = None,
        limit: int = 500,
    ) -> list[KnowledgeRelationRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if knowledge_id is not None:
            clauses.append("(source_knowledge_id = ? OR target_knowledge_id = ?)")
            params.extend([knowledge_id, knowledge_id])
        if relation_type is not None:
            parsed = normalize_relation_type(relation_type)
            clauses.append("UPPER(relation_type) = ?")
            params.append(parsed.value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        rows = self._db.query_all(
            f"SELECT * FROM knowledge_relations {where} LIMIT ?",
            tuple(params),
        )
        return [self._row_to_relation(r) for r in rows]

    def link_related_knowledge(self, source_id: str, target_id: str) -> None:
        """向后兼容 v1.0 快捷关联方法。"""
        self.link_knowledge(
            source_knowledge_id=source_id,
            target_knowledge_id=target_id,
            relation_type=KnowledgeRelationType.RELATED_TO,
            evidence="手动显式建立的相关知识关联",
            actor="legacy_link",
        )

    # ------------------------------------------------------------------
    # 冲突管理
    # ------------------------------------------------------------------
    def record_conflict(
        self,
        *,
        entity_a_type: str,
        entity_a_id: str,
        entity_b_type: str,
        entity_b_id: str,
        conflict_summary: str,
        evidence: str = "",
        severity: str = "medium",
        detected_by: str = "system",
    ) -> KnowledgeConflictRecord:
        if severity not in {"low", "medium", "high"}:
            raise ValidationError("severity 必须为 low / medium / high")
        cid = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()

        def _insert(conn: sqlite3.Connection) -> KnowledgeConflictRecord:
            conn.execute(
                """
                INSERT INTO knowledge_conflicts (
                    id, entity_a_type, entity_a_id, entity_b_type, entity_b_id,
                    conflict_summary, evidence, severity, status, detected_by, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)
                """,
                (
                    cid,
                    entity_a_type,
                    entity_a_id,
                    entity_b_type,
                    entity_b_id,
                    conflict_summary.strip(),
                    evidence.strip(),
                    severity,
                    detected_by,
                    now,
                ),
            )
            self._audit.record_in_tx(
                conn,
                actor=detected_by,
                action="conflict.detected",
                target_type=entity_a_type,
                target_id=entity_a_id,
                details={"conflict_id": cid, "other_id": entity_b_id, "severity": severity},
            )
            row = conn.execute("SELECT * FROM knowledge_conflicts WHERE id = ?", (cid,)).fetchone()
            assert row is not None
            return self._row_to_conflict(row)

        return self._db.write_transaction(_insert)

    @staticmethod
    def _row_to_conflict(row: sqlite3.Row) -> KnowledgeConflictRecord:
        return KnowledgeConflictRecord(
            id=row["id"],
            entity_a_type=row["entity_a_type"],
            entity_a_id=row["entity_a_id"],
            entity_b_type=row["entity_b_type"],
            entity_b_id=row["entity_b_id"],
            conflict_summary=row["conflict_summary"],
            evidence=row["evidence"],
            severity=row["severity"],
            status=row["status"],
            resolution_note=row["resolution_note"],
            detected_by=row["detected_by"],
            created_at=row["created_at"],
            resolved_at=row["resolved_at"],
        )

    def list_conflicts(self, *, status: str | None = None, limit: int = 100) -> list[KnowledgeConflictRecord]:
        with self._db.read_connection() as conn:
            if not self._table_exists(conn, "knowledge_conflicts"):
                return []
            if status:
                rows = conn.execute(
                    "SELECT * FROM knowledge_conflicts WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM knowledge_conflicts ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._row_to_conflict(r) for r in rows]

    def resolve_conflict(
        self,
        conflict_id: str,
        *,
        resolution_note: str,
        status: str = "resolved",
        actor: str = "user",
    ) -> KnowledgeConflictRecord:
        if status not in {"resolved", "dismissed"}:
            raise ValidationError("冲突处理状态必须为 resolved 或 dismissed")
        now = datetime.now(timezone.utc).isoformat()

        def _update(conn: sqlite3.Connection) -> KnowledgeConflictRecord:
            row = conn.execute("SELECT * FROM knowledge_conflicts WHERE id = ?", (conflict_id,)).fetchone()
            if row is None:
                raise EntityNotFoundError(f"冲突记录不存在: {conflict_id}")
            conn.execute(
                """
                UPDATE knowledge_conflicts
                SET status = ?, resolution_note = ?, resolved_at = ?
                WHERE id = ?
                """,
                (status, resolution_note.strip(), now, conflict_id),
            )
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="conflict.resolved",
                target_type="knowledge_conflict",
                target_id=conflict_id,
                details={"status": status, "resolution_note": resolution_note[:200]},
            )
            updated = conn.execute("SELECT * FROM knowledge_conflicts WHERE id = ?", (conflict_id,)).fetchone()
            assert updated is not None
            return self._row_to_conflict(updated)

        return self._db.write_transaction(_update)

    def search_knowledge(
        self,
        query: str,
        *,
        source_project_id: str | None = None,
        knowledge_type: str | None = None,
        validation_status: ValidationStatus | None = None,
        limit: int = 50,
    ) -> list[KnowledgeRecord]:
        cleaned = query.strip()
        if not cleaned:
            return self.list_knowledge(
                source_project_id=source_project_id,
                knowledge_type=knowledge_type,
                validation_status=validation_status,
                limit=limit,
            )

        filter_clauses: list[str] = []
        filter_params: list[Any] = []
        if source_project_id:
            filter_clauses.append("k.source_project_id = ?")
            filter_params.append(source_project_id)
        if knowledge_type and knowledge_type.strip():
            filter_clauses.append("k.knowledge_type = ?")
            filter_params.append(knowledge_type.strip())
        if validation_status is not None:
            filter_clauses.append("k.validation_status = ?")
            filter_params.append(validation_status.value)
        filter_sql = (" AND " + " AND ".join(filter_clauses)) if filter_clauses else ""

        tokens = _TOKEN_RE.findall(cleaned)
        matched_ids: list[str] = []
        with self._db.read_connection() as conn:
            if tokens:
                expr = " OR ".join(f'"{t}"*' for t in tokens[:12])
                try:
                    rows = conn.execute(
                        f"""
                        SELECT f.knowledge_id
                        FROM knowledge_fts f
                        JOIN knowledge k ON k.id = f.knowledge_id
                        WHERE knowledge_fts MATCH ?{filter_sql}
                        ORDER BY bm25(knowledge_fts) ASC
                        LIMIT ?
                        """,
                        (expr, *filter_params, limit),
                    ).fetchall()
                    matched_ids.extend(r["knowledge_id"] for r in rows)
                except sqlite3.OperationalError:
                    pass

            like_param = f"%{cleaned}%"
            like_rows = conn.execute(
                f"""
                SELECT k.id
                FROM knowledge k
                WHERE (k.title LIKE ? OR k.content LIKE ? OR k.applicable_conditions LIKE ? OR k.limitations LIKE ?){filter_sql}
                ORDER BY k.updated_at DESC
                LIMIT ?
                """,
                (like_param, like_param, like_param, like_param, *filter_params, limit),
            ).fetchall()
            for r in like_rows:
                if r["id"] not in matched_ids:
                    matched_ids.append(r["id"])

            if not matched_ids:
                return []
            placeholders = ",".join("?" for _ in matched_ids[:limit])
            rows = conn.execute(
                f"SELECT * FROM knowledge WHERE id IN ({placeholders})",
                tuple(matched_ids[:limit]),
            ).fetchall()
            by_id = {r["id"]: self._hydrate(conn, r) for r in rows}
            return [by_id[kid] for kid in matched_ids[:limit] if kid in by_id]
