"""LLM Wiki 自动知识整理流水线（LLMWikiEngine，规范第 4.2 & 4.3 节）。

完整 9 步处理链路：
1. 输入材料（文本 / 本地文件 PDF·DOCX·PPTX·XLSX·MD / 网页 / 聊天记录 / Inbox / 历史项目）
2. 内容识别与双层敏感内容硬拦截
3. 原始材料保存（写入 `source_materials` + 生成 `01-Sources/` 索引页，原文件只读不动）
4. AI 理解（已配 GPT/Gemini Key 时经 AIGateway 深度解析；未配 Key 时显式走确定性结构提取并如实标注）
5. 知识提取（核心概念、重要事实、关键方法、前置知识、相关知识、适用场景、潜在矛盾、未决问题；保留来源引用；禁止将 AI 推测伪装成原始事实）
6. 现有知识检索（FTS5 + 中文词元召回候选相关知识）
7. 有依据的关系识别（7 类关系，必须附带可解释依据，禁止为美观乱连边）
8. 冲突检测（发现矛盾写入 `knowledge_conflicts` 与 `CONTRADICTS` 边，绝不静默覆盖旧知识）
9. Markdown 生成与知识图谱更新（写入 `02-Knowledge/`、`07-Relations/Knowledge-Map.md`、`Homepage.md`）
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.ai_gateway.gateway import AIGateway
from app.ai_gateway.schemas import WikiKnowledgeExtractionOutput
from app.classification.knowledge_manager import (
    KnowledgeConflictRecord,
    KnowledgeManager,
    KnowledgeRecord,
    KnowledgeRelationRecord,
    KnowledgeRelationType,
)
from app.core.audit import AuditManager
from app.core.exceptions import SecurityPolicyError, ValidationError
from app.core.models import ValidationStatus
from app.ingestion.chat_importer import ChatImporter
from app.ingestion.document_parser import DocumentParser, ParsedDocument
from app.ingestion.project_importer import HistoricalProjectImporter
from app.ingestion.web_clipper import WebClipper
from app.memory.memory_manager import MemoryManager
from app.memory.models import (
    MemoryCategory,
    MemoryVerificationStatus,
    PersonalMemoryRecord,
)
from app.security.screening import SensitiveContentScreener
from app.storage.database import DatabaseManager
from app.vault.vault_manager import VaultManager

_CONCEPT_RE = re.compile(r"(?:`([^`]{2,40})`|\*\*([^*]{2,40})\*\*|\[\[([^\]]{2,60})\]\])")
_HEADING_RE = re.compile(r"^#{1,4}\s+(.+)$", re.MULTILINE)
_QUESTION_RE = re.compile(r"[^\n。！？!?]{4,120}[?？]")
_NEG_PAIRS: tuple[tuple[str, str], ...] = (
    ("禁止", "推荐"),
    ("不要使用", "必须使用"),
    ("弃用", "默认采用"),
    ("不支持", "完全支持"),
    ("deprecated", "recommended"),
    ("never use", "always use"),
)


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _run_coro_sync(coro: Any) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


class SourceMaterialRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    source_type: str
    title: str
    origin_uri: str = ""
    content_hash: str = ""
    mime_type: str = "text/plain"
    raw_excerpt: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
    vault_source_path: str = ""
    linked_asset_id: str | None = None
    linked_project_id: str | None = None
    status: str = "processed"
    error_message: str = ""
    created_at: str
    updated_at: str


class WikiIngestResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_material: SourceMaterialRecord
    knowledge: KnowledgeRecord
    extraction_mode: str
    relations_created: list[KnowledgeRelationRecord] = Field(default_factory=list)
    conflicts_detected: list[KnowledgeConflictRecord] = Field(default_factory=list)
    candidate_memories: list[PersonalMemoryRecord] = Field(default_factory=list)
    vault_note_path: str = ""
    deduplicated_source: bool = False


class LLMWikiEngine:
    """实现完整 9 步自动知识整理流水线与 Inbox 批处理。"""

    def __init__(
        self,
        db: DatabaseManager,
        ai_gateway: AIGateway,
        knowledge: KnowledgeManager,
        memories: MemoryManager,
        vault: VaultManager,
        screener: SensitiveContentScreener,
        project_importer: HistoricalProjectImporter,
        audit: AuditManager,
        *,
        web_clipper: WebClipper | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._ai = ai_gateway
        self._knowledge = knowledge
        self._memories = memories
        self._vault = vault
        self._screener = screener
        self._project_importer = project_importer
        self._audit = audit
        self._web_clipper = web_clipper or WebClipper()
        self._logger = logger or logging.getLogger("pmos.wiki")

    # ------------------------------------------------------------------
    # 原始材料保存与检索
    # ------------------------------------------------------------------
    @staticmethod
    def _row_to_source(row: sqlite3.Row) -> SourceMaterialRecord:
        return SourceMaterialRecord(
            id=row["id"],
            source_type=row["source_type"],
            title=row["title"],
            origin_uri=row["origin_uri"] or "",
            content_hash=row["content_hash"] or "",
            mime_type=row["mime_type"] or "text/plain",
            raw_excerpt=row["raw_excerpt"] or "",
            metadata=json.loads(row["metadata_json"] or "{}"),
            vault_source_path=row["vault_source_path"] or "",
            linked_asset_id=row["linked_asset_id"],
            linked_project_id=row["linked_project_id"],
            status=row["status"],
            error_message=row["error_message"] or "",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list_source_materials(
        self, *, status: str | None = None, limit: int = 100
    ) -> list[SourceMaterialRecord]:
        if status:
            rows = self._db.query_all(
                "SELECT * FROM source_materials WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                (status, limit),
            )
        else:
            rows = self._db.query_all(
                "SELECT * FROM source_materials ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
        return [self._row_to_source(r) for r in rows]

    def _save_source_material(
        self,
        doc: ParsedDocument,
        *,
        project_id: str | None = None,
        asset_id: str | None = None,
    ) -> tuple[SourceMaterialRecord, bool]:
        existing = self._db.query_one(
            "SELECT * FROM source_materials WHERE content_hash = ? ORDER BY created_at DESC LIMIT 1",
            (doc.content_hash,),
        )
        if existing is not None:
            return self._row_to_source(existing), True

        sid = str(uuid.uuid4())
        now = _utc_iso()
        vault_src_path = self._vault.write_source_note(
            source_id=sid,
            title=doc.title,
            source_type=doc.source_type,
            origin_uri=doc.origin_uri,
            content_hash=doc.content_hash,
            excerpt=doc.text[:12000],
            metadata=doc.metadata,
        )

        def _insert(conn: sqlite3.Connection) -> SourceMaterialRecord:
            conn.execute(
                """
                INSERT INTO source_materials (
                    id, source_type, title, origin_uri, content_hash, mime_type,
                    raw_excerpt, metadata_json, vault_source_path, linked_asset_id,
                    linked_project_id, status, error_message, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'processed', '', ?, ?)
                """,
                (
                    sid,
                    doc.source_type,
                    doc.title,
                    doc.origin_uri,
                    doc.content_hash,
                    doc.mime_type,
                    doc.text[:20000],
                    json.dumps(doc.metadata, ensure_ascii=False, default=str),
                    vault_src_path,
                    asset_id,
                    project_id,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM source_materials WHERE id = ?", (sid,)).fetchone()
            assert row is not None
            return self._row_to_source(row)

        return self._db.write_transaction(_insert), False

    # ------------------------------------------------------------------
    # 步骤 4-5：AI 理解 或 确定性结构化离线提取
    # ------------------------------------------------------------------
    @staticmethod
    def _deterministic_extract(
        doc: ParsedDocument, source_note_path: str
    ) -> WikiKnowledgeExtractionOutput:
        text = doc.text
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        headings = [h.strip() for h in _HEADING_RE.findall(text) if h.strip()][:10]

        concepts: list[str] = []
        for h in headings:
            if h != doc.title and len(h) <= 40:
                concepts.append(h)
        for m in _CONCEPT_RE.finditer(text):
            tok = (m.group(1) or m.group(2) or m.group(3) or "").strip()
            if tok and tok not in concepts:
                concepts.append(tok)
            if len(concepts) >= 12:
                break

        facts: list[str] = []
        methods: list[str] = []
        prereqs: list[str] = []
        contradictions: list[str] = []
        for ln in lines:
            clean = ln.lstrip("-*0123456789. ").strip()
            if len(clean) < 6 or clean.startswith("#"):
                continue
            low = clean.lower()
            if any(k in low for k in ("前置", "依赖", "前提", "requires", "prerequisite", "depends on")):
                prereqs.append(clean[:180])
            elif any(k in low for k in ("方法", "步骤", "策略", "做法", "实现", "方案", "workflow", "approach", "method")):
                methods.append(clean[:180])
            elif any(k in low for k in ("矛盾", "冲突", "注意", "禁止", "局限", "caveat", "contradict", "limitation")):
                contradictions.append(clean[:180])
            elif len(facts) < 8:
                facts.append(clean[:180])

        questions = [q.strip() for q in _QUESTION_RE.findall(text)][:8]
        summary = "\n".join(lines[:6])[:1200] or doc.title
        citation = f"[[{source_note_path}]] — {doc.origin_uri or doc.title} (sha256:{doc.content_hash[:12]})"
        return WikiKnowledgeExtractionOutput(
            title=doc.title[:180],
            summary=summary,
            knowledge_type="experience" if doc.source_type == "chat" else "concept",
            core_concepts=list(dict.fromkeys(concepts))[:12],
            key_facts=list(dict.fromkeys(facts))[:10],
            key_methods=list(dict.fromkeys(methods))[:10],
            prerequisites=list(dict.fromkeys(prereqs))[:8],
            related_topics=list(dict.fromkeys(headings))[:8],
            applicable_scenarios=f"源自 {doc.source_type} 原始材料《{doc.title}》",
            limitations="离线结构提取模式生成，未经过外部大模型深度语义综合，需按需复核。",
            potential_contradictions=list(dict.fromkeys(contradictions))[:6],
            open_questions=list(dict.fromkeys(questions))[:6],
            source_citations=[citation],
            ai_inferred_notes=[],
            confidence=0.65,
        )

    # ------------------------------------------------------------------
    # 步骤 6-8：已有知识召回、有依据关系识别与冲突检测
    # ------------------------------------------------------------------
    def _find_evidence_based_relations_offline(
        self,
        *,
        new_knowledge: KnowledgeRecord,
        doc: ParsedDocument,
        candidates: list[KnowledgeRecord],
        source_material_id: str,
        actor: str,
    ) -> tuple[list[KnowledgeRelationRecord], list[KnowledgeConflictRecord]]:
        created_rels: list[KnowledgeRelationRecord] = []
        created_conflicts: list[KnowledgeConflictRecord] = []
        new_concepts = {c.lower() for c in new_knowledge.core_concepts if len(c) >= 2}
        new_prereqs_text = " ".join(new_knowledge.prerequisites).lower()
        new_body_low = f"{new_knowledge.title}\n{new_knowledge.content}".lower()

        for cand in candidates:
            if cand.id == new_knowledge.id:
                continue
            cand_title_low = cand.title.lower()
            cand_concepts = {c.lower() for c in cand.core_concepts if len(c) >= 2}
            shared = sorted(new_concepts & cand_concepts)

            # 1. 冲突检测（仅在共享主题且出现明确相反表述时标记 CONTRADICTS）
            cand_body_low = f"{cand.title}\n{cand.content}".lower()
            conflict_reason = ""
            if shared or (len(cand_title_low) >= 4 and cand_title_low in new_body_low):
                for neg, pos in _NEG_PAIRS:
                    if (neg in new_body_low and pos in cand_body_low) or (
                        pos in new_body_low and neg in cand_body_low
                    ):
                        conflict_reason = (
                            f"围绕共同主题（{', '.join(shared[:3]) or cand.title}）存在相反结论表述（{neg} vs {pos}）"
                        )
                        break

            if conflict_reason:
                rel = self._knowledge.link_knowledge(
                    source_knowledge_id=new_knowledge.id,
                    target_knowledge_id=cand.id,
                    relation_type=KnowledgeRelationType.CONTRADICTS,
                    evidence=conflict_reason,
                    confidence=0.72,
                    source_material_id=source_material_id,
                    actor=actor,
                )
                created_rels.append(rel)
                open_confs = self._knowledge.list_conflicts(status="open", limit=20)
                for cf in open_confs:
                    if {cf.entity_a_id, cf.entity_b_id} == {new_knowledge.id, cand.id}:
                        created_conflicts.append(cf)
                continue

            # 2. 显式前置依赖检测
            if len(cand_title_low) >= 3 and cand_title_low in new_prereqs_text:
                rel = self._knowledge.link_knowledge(
                    source_knowledge_id=new_knowledge.id,
                    target_knowledge_id=cand.id,
                    relation_type=KnowledgeRelationType.DEPENDS_ON,
                    evidence=f"新知识前置条件显式提及既有知识《{cand.title}》",
                    confidence=0.82,
                    source_material_id=source_material_id,
                    actor=actor,
                )
                created_rels.append(rel)
                continue

            # 3. 原文显式引用 [[标题]] 或共享 >=2 核心概念才建立 RELATED_TO
            if f"[[{cand.title}]]" in doc.text:
                rel = self._knowledge.link_knowledge(
                    source_knowledge_id=new_knowledge.id,
                    target_knowledge_id=cand.id,
                    relation_type=KnowledgeRelationType.DERIVED_FROM,
                    evidence=f"原始材料显式双向链接引用 [[{cand.title}]]",
                    confidence=0.88,
                    source_material_id=source_material_id,
                    actor=actor,
                )
                created_rels.append(rel)
            elif len(shared) >= 2:
                rel = self._knowledge.link_knowledge(
                    source_knowledge_id=new_knowledge.id,
                    target_knowledge_id=cand.id,
                    relation_type=KnowledgeRelationType.RELATED_TO,
                    evidence=f"共享核心概念：{', '.join(shared[:5])}",
                    confidence=0.75,
                    source_material_id=source_material_id,
                    actor=actor,
                )
                created_rels.append(rel)

        return created_rels, created_conflicts

    # ------------------------------------------------------------------
    # 主入口：9 步端到端整理
    # ------------------------------------------------------------------
    def ingest_document(
        self,
        doc: ParsedDocument,
        *,
        project_id: str | None = None,
        use_ai: bool = True,
        preferred_provider: str | None = None,
        extract_memories: bool = False,
        actor: str = "llm_wiki",
        observe=None,
        store=None,
    ) -> WikiIngestResult:
        step = observe or (lambda *args, **kwargs: None)
        step(2)
        # 步骤 2：敏感内容硬拦截（绝不将私钥/凭据送入 Wiki 或外部 AI）
        screen = self._screener.screen_text(f"{doc.title}\n{doc.text}")
        if screen.is_blocked:
            self._audit.record(
                actor=actor,
                action="wiki.blocked_sensitive",
                target_type="source_material",
                target_id=doc.origin_uri or doc.title[:80],
                details={"findings": screen.findings},
            )
            raise SecurityPolicyError(
                f"材料检测到敏感凭据或密钥特征，已拒绝进入 LLM Wiki 流水线: {', '.join(screen.findings)}"
            )

        step(3)
        # 步骤 3：保存原始材料与 01-Sources 索引页
        source_rec, dedup = self._save_source_material(doc, project_id=project_id)

        step(4, source=source_rec.id, dedup=dedup)
        # 步骤 4 & 5：AI 理解与知识提取（或透明确定性离线降级）
        ai_active = bool(use_ai and screen.allow_ai_processing and self._ai.has_any_configured_provider())
        extraction_mode = "deterministic_offline"
        is_ai_inferred = False
        extracted: WikiKnowledgeExtractionOutput

        if ai_active:
            try:
                gw_res = _run_coro_sync(
                    self._ai.extract_wiki_knowledge(
                        doc.text,
                        context={
                            "title": doc.title,
                            "source_type": doc.source_type,
                            "origin_uri": doc.origin_uri,
                            "vault_source_path": source_rec.vault_source_path,
                        },
                        preferred_provider=preferred_provider,
                        target_ref=source_rec.id,
                    )
                )
                extracted = gw_res.data
                extraction_mode = f"ai_{gw_res.provider_name}"
                is_ai_inferred = True
            except Exception as exc:  # noqa: BLE001
                self._logger.warning(
                    "外部 AI 提取不可用，安全降级为确定性结构提取",
                    extra={"error": str(exc), "source_id": source_rec.id},
                )
                extracted = self._deterministic_extract(doc, source_rec.vault_source_path)
        else:
            extracted = self._deterministic_extract(doc, source_rec.vault_source_path)

        step(5, mode=extraction_mode, fallback=use_ai and not is_ai_inferred)
        # 强制保留原始来源引用（防止 AI 丢失溯源）
        base_citation = f"[[{source_rec.vault_source_path}]] — {doc.origin_uri or doc.title} (sha256:{doc.content_hash[:12]})"
        citations = list(dict.fromkeys([base_citation, *extracted.source_citations]))

        # 正文明确区分原始事实与 AI 补充推断（严禁伪装成原始事实）
        body_sections = [extracted.summary]
        if extracted.ai_inferred_notes:
            body_sections.append(
                "\n### AI 推断补充（非原始材料直接陈述，待复核）\n"
                + "\n".join(f"- {n}" for n in extracted.ai_inferred_notes)
            )
        final_content = "\n\n".join(s for s in body_sections if s.strip())

        write_record = store or self._knowledge.create_knowledge
        knowledge_rec = write_record(
            title=extracted.title,
            content=final_content,
            knowledge_type=extracted.knowledge_type,
            source_project_id=project_id,
            source_material_id=source_rec.id,
            source_citations=citations,
            core_concepts=extracted.core_concepts,
            key_facts=extracted.key_facts,
            key_methods=extracted.key_methods,
            prerequisites=extracted.prerequisites,
            open_questions=extracted.open_questions,
            potential_contradictions=extracted.potential_contradictions,
            confidence=extracted.confidence,
            validation_status=ValidationStatus.UNVERIFIED,
            applicable_conditions=extracted.applicable_scenarios,
            limitations=extracted.limitations,
            extraction_mode=extraction_mode,
            ai_generated=is_ai_inferred,
            actor=actor,
        )

        step(6)
        # 步骤 6：检索现有相关知识
        search_query = " ".join([extracted.title, *extracted.core_concepts[:5]]).strip()
        existing_candidates = [
            k
            for k in self._knowledge.search_knowledge(search_query, limit=15)
            if k.id != knowledge_rec.id
        ]
        # 若关键词太窄，补充最近知识确保冲突/关联可召回
        if len(existing_candidates) < 5:
            seen_ids = {knowledge_rec.id, *(k.id for k in existing_candidates)}
            for recent in self._knowledge.list_knowledge(limit=15):
                if recent.id not in seen_ids:
                    existing_candidates.append(recent)
                    seen_ids.add(recent.id)

        step(7)
        # 步骤 7 & 8：有依据的关系识别与冲突检测
        relations_created: list[KnowledgeRelationRecord] = []
        conflicts_detected: list[KnowledgeConflictRecord] = []

        if ai_active and is_ai_inferred and existing_candidates:
            cand_payload = [
                {
                    "id": c.id,
                    "title": c.title,
                    "summary": c.content[:400],
                    "core_concepts": c.core_concepts[:8],
                }
                for c in existing_candidates[:10]
            ]
            try:
                rel_res = _run_coro_sync(
                    self._ai.identify_relations(
                        json.dumps(
                            {
                                "new_knowledge": {
                                    "id": knowledge_rec.id,
                                    "title": knowledge_rec.title,
                                    "summary": knowledge_rec.content[:1500],
                                    "core_concepts": knowledge_rec.core_concepts,
                                },
                                "existing_candidates": cand_payload,
                            },
                            ensure_ascii=False,
                        ),
                        preferred_provider=preferred_provider,
                        target_ref=knowledge_rec.id,
                    )
                )
                valid_ids = {c.id for c in existing_candidates}
                for rel_cand in rel_res.data.relations:
                    if rel_cand.target_knowledge_id not in valid_ids:
                        continue
                    rel = self._knowledge.link_knowledge(
                        source_knowledge_id=knowledge_rec.id,
                        target_knowledge_id=rel_cand.target_knowledge_id,
                        relation_type=rel_cand.relation_type,
                        evidence=rel_cand.evidence,
                        confidence=rel_cand.confidence,
                        source_material_id=source_rec.id,
                        actor=actor,
                    )
                    relations_created.append(rel)
            except Exception as exc:  # noqa: BLE001
                self._logger.warning("AI 关系识别失败，切换至确定性规则关联", extra={"error": str(exc)})

            step(8)
            try:
                conf_res = _run_coro_sync(
                    self._ai.detect_conflicts(
                        json.dumps(
                            {
                                "new_knowledge": {
                                    "id": knowledge_rec.id,
                                    "title": knowledge_rec.title,
                                    "content": knowledge_rec.content[:1500],
                                },
                                "existing_candidates": cand_payload,
                            },
                            ensure_ascii=False,
                        ),
                        preferred_provider=preferred_provider,
                        target_ref=knowledge_rec.id,
                    )
                )
                valid_ids = {c.id for c in existing_candidates}
                for cf in conf_res.data.conflicts:
                    if cf.existing_entity_id not in valid_ids:
                        continue
                    rec_cf = self._knowledge.record_conflict(
                        entity_a_type="knowledge",
                        entity_a_id=knowledge_rec.id,
                        entity_b_type=cf.existing_entity_type,
                        entity_b_id=cf.existing_entity_id,
                        conflict_summary=cf.conflict_summary,
                        evidence=cf.evidence,
                        severity=cf.severity,
                        detected_by=actor,
                    )
                    conflicts_detected.append(rec_cf)
            except Exception as exc:  # noqa: BLE001
                self._logger.warning("AI 冲突检测失败", extra={"error": str(exc)})

        if not relations_created and existing_candidates:
            off_rels, off_confs = self._find_evidence_based_relations_offline(
                new_knowledge=knowledge_rec,
                doc=doc,
                candidates=existing_candidates,
                source_material_id=source_rec.id,
                actor=actor,
            )
            relations_created.extend(off_rels)
            conflicts_detected.extend(off_confs)

        step(8)
        # 可选：提取候选个人记忆（强制标记为 C 级 ai_inferred，绝不自动升级为 A 级 user_stated）
        candidate_memories: list[PersonalMemoryRecord] = []
        if extract_memories and ai_active and is_ai_inferred:
            try:
                mem_res = _run_coro_sync(
                    self._ai.extract_memories(
                        doc.text[:8000],
                        context={"source_id": source_rec.id, "title": doc.title},
                        preferred_provider=preferred_provider,
                        target_ref=source_rec.id,
                    )
                )
                for mc in mem_res.data.memories:
                    m_rec = self._memories.create_memory(
                        title=mc.title,
                        content=mc.content,
                        category=MemoryCategory(mc.category),
                        source_id=source_rec.id,
                        confidence=min(mc.confidence, 0.75),
                        verification_status=MemoryVerificationStatus.AI_INFERRED,
                        tags=mc.tags,
                        is_ai_inferred=True,
                        actor=actor,
                    )
                    self._vault.write_memory_note(m_rec)
                    candidate_memories.append(m_rec)
            except Exception as exc:  # noqa: BLE001
                self._logger.warning("AI 候选个人记忆提取失败", extra={"error": str(exc)})

        step(9)
        # 步骤 9：生成 Markdown 笔记并更新知识图谱总览与 Homepage
        refreshed_k = self._knowledge.get_knowledge(knowledge_rec.id) or knowledge_rec
        vault_path = self._vault.write_knowledge_note(refreshed_k, relations=relations_created)
        self._vault.refresh_knowledge_map()
        self._vault.refresh_homepage()
        final_k = self._knowledge.get_knowledge(knowledge_rec.id) or refreshed_k

        return WikiIngestResult(
            source_material=source_rec,
            knowledge=final_k,
            extraction_mode=extraction_mode,
            relations_created=relations_created,
            conflicts_detected=conflicts_detected,
            candidate_memories=candidate_memories,
            vault_note_path=vault_path,
            deduplicated_source=dedup,
        )

    # ------------------------------------------------------------------
    # 便捷多源入口（文本 / 文件 / 网页 / HTML / 聊天记录 / 历史项目 / Inbox）
    # ------------------------------------------------------------------
    def ingest_text(
        self,
        *,
        title: str,
        text: str,
        project_id: str | None = None,
        use_ai: bool = True,
        preferred_provider: str | None = None,
        extract_memories: bool = False,
        actor: str = "llm_wiki",
    ) -> WikiIngestResult:
        doc = DocumentParser.parse_inline_text(title=title, text=text, source_type="manual")
        return self.ingest_document(
            doc,
            project_id=project_id,
            use_ai=use_ai,
            preferred_provider=preferred_provider,
            extract_memories=extract_memories,
            actor=actor,
        )

    def ingest_file(
        self,
        file_path: Path | str,
        *,
        project_id: str | None = None,
        use_ai: bool = True,
        preferred_provider: str | None = None,
        extract_memories: bool = False,
        actor: str = "llm_wiki",
    ) -> WikiIngestResult:
        target = Path(file_path).expanduser().resolve()
        screen = self._screener.screen_file(target)
        if screen.is_blocked:
            raise SecurityPolicyError(f"敏感文件已阻止导入 LLM Wiki: {', '.join(screen.findings)}")
        doc = DocumentParser.parse_file(target)
        return self.ingest_document(
            doc,
            project_id=project_id,
            use_ai=use_ai,
            preferred_provider=preferred_provider,
            extract_memories=extract_memories,
            actor=actor,
        )

    def ingest_url(
        self,
        url: str,
        *,
        project_id: str | None = None,
        use_ai: bool = True,
        preferred_provider: str | None = None,
        extract_memories: bool = False,
        actor: str = "llm_wiki",
    ) -> WikiIngestResult:
        doc = self._web_clipper.fetch_url(url)
        return self.ingest_document(
            doc,
            project_id=project_id,
            use_ai=use_ai,
            preferred_provider=preferred_provider,
            extract_memories=extract_memories,
            actor=actor,
        )

    def ingest_html(
        self,
        html_content: str,
        *,
        url: str = "",
        title: str = "Web Clip",
        project_id: str | None = None,
        use_ai: bool = True,
        preferred_provider: str | None = None,
        extract_memories: bool = False,
        actor: str = "llm_wiki",
    ) -> WikiIngestResult:
        doc = self._web_clipper.parse_html(html_content, url=url, fallback_title=title)
        return self.ingest_document(
            doc,
            project_id=project_id,
            use_ai=use_ai,
            preferred_provider=preferred_provider,
            extract_memories=extract_memories,
            actor=actor,
        )

    def ingest_chat_file(
        self,
        file_path: Path | str,
        *,
        project_id: str | None = None,
        use_ai: bool = True,
        preferred_provider: str | None = None,
        extract_memories: bool = True,
        max_conversations: int = 20,
        actor: str = "llm_wiki",
    ) -> list[WikiIngestResult]:
        docs = ChatImporter.parse_file(file_path, max_conversations=max_conversations)
        if not docs:
            raise ValidationError("聊天记录文件中未提取到有效对话内容")
        results: list[WikiIngestResult] = []
        for doc in docs:
            results.append(
                self.ingest_document(
                    doc,
                    project_id=project_id,
                    use_ai=use_ai,
                    preferred_provider=preferred_provider,
                    extract_memories=extract_memories,
                    actor=actor,
                )
            )
        return results

    def ingest_project_directory(
        self,
        directory: Path | str,
        *,
        project_name: str | None = None,
        use_ai: bool = True,
        preferred_provider: str | None = None,
        actor: str = "llm_wiki",
    ) -> dict[str, Any]:
        imp = self._project_importer.import_project_directory(
            directory, project_name=project_name, actor=actor
        )
        self._vault.write_project_note(imp.project)
        wiki_res = self.ingest_document(
            imp.summary_document,
            project_id=imp.project.id,
            use_ai=use_ai,
            preferred_provider=preferred_provider,
            actor=actor,
        )
        return {
            "project": imp.project.model_dump(),
            "created_new_project": imp.created_new,
            "files_scanned": imp.files_scanned,
            "detected_tech_stack": imp.detected_tech_stack,
            "wiki_result": wiki_res.model_dump(),
        }

    def process_inbox(
        self,
        *,
        use_ai: bool = True,
        preferred_provider: str | None = None,
        actor: str = "inbox_auto",
    ) -> dict[str, Any]:
        """扫描 Obsidian 00-Inbox/ 中全部未处理材料并执行自动知识整理。"""
        self._vault.initialize_vault()
        pending = self._vault.list_inbox_files()
        processed: list[dict[str, Any]] = []
        failed: list[dict[str, str]] = []
        for fpath in pending:
            try:
                res = self.ingest_file(
                    fpath,
                    use_ai=use_ai,
                    preferred_provider=preferred_provider,
                    actor=actor,
                )
                processed.append(
                    {
                        "file": fpath.name,
                        "source_id": res.source_material.id,
                        "knowledge_id": res.knowledge.id,
                        "knowledge_title": res.knowledge.title,
                        "relations": len(res.relations_created),
                        "conflicts": len(res.conflicts_detected),
                    }
                )
            except Exception as exc:  # noqa: BLE001
                failed.append({"file": fpath.name, "error": str(exc)})
                self._logger.warning("Inbox 文件处理失败", extra={"file": str(fpath), "error": str(exc)})
        return {
            "inbox_scanned": len(pending),
            "processed_count": len(processed),
            "failed_count": len(failed),
            "processed": processed,
            "failed": failed,
        }
