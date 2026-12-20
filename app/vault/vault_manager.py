"""Obsidian Vault 9 目录管理、Markdown 渲染与受控双向同步引擎（VaultManager）。

严格遵循规范第 4.1 节与核心原则：
- SQLite 是结构化权威来源；原始文件是原始证据；Obsidian Markdown 是知识表达与可视化编辑层。
- 映射标准 9 目录结构（默认位于 `<data_dir>/vault/`，可通过配置或 `PMOS_VAULT_DIR` 指向自定义目录，
  绝不破坏既有资产或项目目录）：
  00-Inbox/ 01-Sources/ 02-Knowledge/ 03-Projects/ 04-People/
  05-Goals/ 06-Experiences/ 07-Relations/ 99-System/
- 自动生成兼容 Obsidian Homepage 插件的 `Homepage.md` 与 `07-Relations/Knowledge-Map.md`。
- 支持 `sync_from_vault()` 检测用户在 Obsidian 中的手动编辑并安全同步回 SQLite（生成修订快照并防双向冲突覆写）。
"""

from __future__ import annotations

import logging
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.classification.knowledge_manager import (
    KnowledgeManager,
    KnowledgeRecord,
    KnowledgeRelationRecord,
)
from app.core.audit import AuditManager
from app.core.models import Project
from app.core.project_manager import ProjectManager
from app.graph.knowledge_graph import KnowledgeGraphEngine
from app.memory.memory_manager import MemoryManager
from app.memory.people_manager import PeopleManager, PersonRecord
from app.memory.models import (
    MemoryCategory,
    PersonalMemoryRecord,
    ReviewReportRecord,
    VERIFICATION_GRADE_MAP,
)
from app.storage.database import DatabaseManager
from app.vault.markdown_io import (
    compute_body_checksum,
    parse_markdown_note,
    render_markdown_note,
    safe_filename_slug,
)

VAULT_DIRECTORIES: tuple[str, ...] = (
    "00-Inbox",
    "01-Sources",
    "02-Knowledge",
    "03-Projects",
    "04-People",
    "05-Goals",
    "06-Experiences",
    "07-Relations",
    "99-System",
)


class VaultStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    vault_dir: str
    initialized: bool
    missing_directories: list[str] = Field(default_factory=list)
    note_counts_by_dir: dict[str, int] = Field(default_factory=dict)
    total_markdown_notes: int = 0
    inbox_pending_files: list[str] = Field(default_factory=list)
    homepage_exists: bool = False
    knowledge_map_exists: bool = False
    sync_conflicts: int = 0


class VaultSyncReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    exported_knowledge: int = 0
    exported_memories: int = 0
    exported_projects: int = 0
    exported_people: int = 0
    exported_reviews: int = 0
    imported_from_vault: int = 0
    conflicts_detected: int = 0
    conflict_paths: list[str] = Field(default_factory=list)
    homepage_updated: bool = False
    knowledge_map_updated: bool = False


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class VaultManager:
    """管理 Obsidian Vault 9 目录布局、Homepage、Knowledge Map 与受控双向同步。"""

    def __init__(
        self,
        vault_dir: Path | str,
        db: DatabaseManager,
        knowledge: KnowledgeManager,
        memories: MemoryManager,
        projects: ProjectManager,
        graph: KnowledgeGraphEngine,
        audit: AuditManager,
        people: PeopleManager | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._vault_dir = Path(vault_dir).expanduser().resolve()
        self._db = db
        self._knowledge = knowledge
        self._memories = memories
        self._projects = projects
        self._graph = graph
        self._audit = audit
        self._people = people
        self._logger = logger or logging.getLogger("pmos.vault")

    @property
    def vault_dir(self) -> Path:
        return self._vault_dir

    # ------------------------------------------------------------------
    # 9 目录初始化与模板生成
    # ------------------------------------------------------------------
    def initialize_vault(self) -> VaultStatus:
        self._vault_dir.mkdir(parents=True, exist_ok=True)
        for rel in VAULT_DIRECTORIES:
            (self._vault_dir / rel).mkdir(parents=True, exist_ok=True)

        templates_dir = self._vault_dir / "99-System" / "Templates"
        templates_dir.mkdir(parents=True, exist_ok=True)

        default_files: dict[Path, str] = {
            templates_dir / "Knowledge-Template.md": (
                "---\npmos_entity: knowledge\nknowledge_type: concept\n"
                "validation_status: unverified\nconfidence: 0.6\ntags: [knowledge]\n---\n\n"
                "# {{title}}\n\n## 核心内容与摘要\n\n## 核心概念\n- \n\n## 重要事实\n- \n\n"
                "## 关键方法\n- \n\n## 前置知识与适用场景\n\n## 已知局限与潜在矛盾\n\n"
                "## 尚未解决的问题\n- \n\n## 关联知识\n- \n\n## 来源引用\n- \n"
            ),
            templates_dir / "Memory-Template.md": (
                "---\npmos_entity: memory\ncategory: experiences\n"
                "verification_status: user_stated\nexpiration_status: active\n"
                "confidence: 0.9\n---\n\n# {{title}}\n\n"
            ),
            templates_dir / "Project-Template.md": (
                "---\npmos_entity: project\nstatus: active\ntags: [project]\n---\n\n"
                "# {{title}}\n\n## 项目目标\n\n## 计划与进展\n\n## 技术方案\n\n## 复盘总结\n"
            ),
            self._vault_dir / "99-System" / "Vault-Rules.md": (
                "# Project Memory OS 2.0 Obsidian Vault 协作规则\n\n"
                "1. **单一权威原则**：SQLite 负责结构化权威状态与可信度；原始文件保留于原始路径/CAS；"
                "本 Vault 负责人类可读的知识网络与图谱可视化。\n"
                "2. **收件箱工作流**：将新文章、网页剪藏（如 Obsidian Web Clipper）或文档放入 `00-Inbox/`，"
                "系统将自动解析、归档原始索引至 `01-Sources/`，并在 `02-Knowledge/` 生成结构化知识笔记。\n"
                "3. **人工编辑安全**：在 Obsidian 中编辑由 PMOS 同步生成的笔记后，执行「同步 Vault」即可安全回写至 SQLite，"
                "自动保留历史版本并检测双向冲突。\n"
                "4. **禁止无依据关联**：所有知识关联均须标明关系类型与理由（7 类标准关系）。\n"
            ),
        }
        for path, content in default_files.items():
            if not path.exists():
                _atomic_write_text(path, content)

        if not (self._vault_dir / "Homepage.md").exists():
            self.refresh_homepage()
        if not (self._vault_dir / "07-Relations" / "Knowledge-Map.md").exists():
            self.refresh_knowledge_map()

        return self.get_vault_status()

    def get_vault_status(self) -> VaultStatus:
        missing = [d for d in VAULT_DIRECTORIES if not (self._vault_dir / d).is_dir()]
        counts: dict[str, int] = {}
        total_md = 0
        for d in VAULT_DIRECTORIES:
            folder = self._vault_dir / d
            if folder.is_dir():
                c = sum(1 for p in folder.rglob("*.md") if p.is_file())
                counts[d] = c
                total_md += c
            else:
                counts[d] = 0

        inbox_files = self.list_inbox_files()
        conflict_cnt = 0
        with self._db.read_connection() as conn:
            tbl = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='vault_sync_state'"
            ).fetchone()
            if tbl is not None:
                row = conn.execute(
                    "SELECT COUNT(*) AS c FROM vault_sync_state WHERE sync_status = 'conflict'"
                ).fetchone()
                conflict_cnt = int(row["c"]) if row else 0

        return VaultStatus(
            vault_dir=str(self._vault_dir),
            initialized=(len(missing) == 0),
            missing_directories=missing,
            note_counts_by_dir=counts,
            total_markdown_notes=total_md,
            inbox_pending_files=[str(p.relative_to(self._vault_dir).as_posix()) for p in inbox_files],
            homepage_exists=(self._vault_dir / "Homepage.md").is_file(),
            knowledge_map_exists=(self._vault_dir / "07-Relations" / "Knowledge-Map.md").is_file(),
            sync_conflicts=conflict_cnt,
        )

    def list_inbox_files(self) -> list[Path]:
        inbox = self._vault_dir / "00-Inbox"
        if not inbox.is_dir():
            return []
        processed_uris: set[str] = set()
        with self._db.read_connection() as conn:
            tbl = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='source_materials'"
            ).fetchone()
            if tbl is not None:
                for r in conn.execute(
                    "SELECT origin_uri FROM source_materials WHERE status = 'processed'"
                ).fetchall():
                    if r["origin_uri"]:
                        processed_uris.add(str(Path(r["origin_uri"]).resolve()) if os.path.exists(r["origin_uri"]) else r["origin_uri"])
        pending: list[Path] = []
        for p in sorted(inbox.rglob("*")):
            if not p.is_file() or p.name.startswith(".") or p.suffix.lower() == ".tmp":
                continue
            if str(p.resolve()) not in processed_uris:
                pending.append(p)
        return pending

    # ------------------------------------------------------------------
    # 同步状态登记
    # ------------------------------------------------------------------
    def _record_sync_state(
        self,
        *,
        relative_path: str,
        entity_type: str,
        entity_id: str,
        file_checksum: str,
        db_checksum: str,
        sync_status: str = "synced",
        conflict_note: str = "",
    ) -> None:
        now = _utc_iso()

        def _upsert(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT INTO vault_sync_state (
                    id, relative_path, entity_type, entity_id,
                    file_checksum, db_checksum, last_synced_at, sync_status, conflict_note
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(relative_path) DO UPDATE SET
                    entity_type = excluded.entity_type,
                    entity_id = excluded.entity_id,
                    file_checksum = excluded.file_checksum,
                    db_checksum = excluded.db_checksum,
                    last_synced_at = excluded.last_synced_at,
                    sync_status = excluded.sync_status,
                    conflict_note = excluded.conflict_note
                """,
                (
                    str(uuid.uuid4()),
                    relative_path,
                    entity_type,
                    entity_id,
                    file_checksum,
                    db_checksum,
                    now,
                    sync_status,
                    conflict_note[:500],
                ),
            )

        self._db.write_transaction(_upsert)

    # ------------------------------------------------------------------
    # 各实体 -> Obsidian Markdown 渲染写入
    # ------------------------------------------------------------------
    def _write_managed(self, rel, fm, text):
        path = self._vault_dir / rel
        if not path.resolve().is_relative_to(self._vault_dir.resolve()) or any(
            p.is_symlink() or getattr(p,"is_junction",lambda:False)() for p in [path, *path.parents]
        ):
            raise FileExistsError("镜像目标不安全")
        row = self._db.query_one("SELECT * FROM vault_sync_state WHERE relative_path=?", (rel,))
        if row and row["sync_status"] == "conflict":
            return False
        if path.exists():
            old = parse_markdown_note(path.read_text(encoding="utf-8"))
            if (not row or old.body_checksum != row["file_checksum"] or
                    old.frontmatter.get("pmos_id") != fm["pmos_id"] or
                    row["entity_id"] != fm["pmos_id"]):
                if row:
                    self._db.write_transaction(lambda db: db.execute(
                        "UPDATE vault_sync_state SET sync_status='conflict' WHERE relative_path=?", (rel,)))
                return False
        _atomic_write_text(path, text)
        return True

    def write_source_note(
        self,
        *,
        source_id: str,
        title: str,
        source_type: str,
        origin_uri: str,
        content_hash: str,
        excerpt: str,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        self.initialize_vault()
        slug = safe_filename_slug(title, suffix=source_id[:8])
        rel_path = f"01-Sources/{slug}.md"
        fm = {
            "pmos_entity": "source",
            "pmos_id": source_id,
            "title": title,
            "source_type": source_type,
            "origin_uri": origin_uri,
            "content_hash": content_hash,
            "created_at": _utc_iso(),
            "tags": ["source", source_type],
        }
        body_lines = [
            f"# {title}",
            "",
            f"- **来源类型**：`{source_type}`",
            f"- **原始位置**：`{origin_uri or 'inline'}`",
            f"- **SHA-256**：`{content_hash}`",
        ]
        if metadata:
            body_lines.append(f"- **附加元信息**：`{metadata}`")
        body_lines.extend(["", "## 原始内容摘录", "", excerpt[:12000]])
        body = "\n".join(body_lines)
        full_md = render_markdown_note(fm, body)
        if not self._write_managed(rel_path, fm, full_md):
            return ""
        csum = compute_body_checksum(body)
        self._record_sync_state(
            relative_path=rel_path,
            entity_type="source",
            entity_id=source_id,
            file_checksum=csum,
            db_checksum=csum,
        )
        return rel_path

    def write_knowledge_note(
        self,
        record: KnowledgeRecord,
        *,
        relations: list[KnowledgeRelationRecord] | None = None,
        title_lookup: dict[str, str] | None = None,
    ) -> str:
        self.initialize_vault()
        rel_path = record.vault_note_path or f"02-Knowledge/{safe_filename_slug(record.title, suffix=record.id[:8])}.md"
        rels = relations if relations is not None else self._knowledge.list_relations(knowledge_id=record.id)
        titles = title_lookup or {}
        if not titles and rels:
            for r in rels:
                other_id = r.target_knowledge_id if r.source_knowledge_id == record.id else r.source_knowledge_id
                if other_id not in titles:
                    other = self._knowledge.get_knowledge(other_id)
                    if other:
                        titles[other_id] = other.title

        body_lines = [
            f"# {record.title}",
            "",
            "## 核心内容与摘要",
            "",
            record.content,
            "",
        ]
        if record.core_concepts:
            body_lines.extend(["## 核心概念", *[f"- {c}" for c in record.core_concepts], ""])
        if record.key_facts:
            body_lines.extend(["## 重要事实（源材料支撑）", *[f"- {f}" for f in record.key_facts], ""])
        if record.key_methods:
            body_lines.extend(["## 关键方法", *[f"- {m}" for m in record.key_methods], ""])
        if record.prerequisites or record.applicable_conditions:
            body_lines.append("## 前置知识与适用场景")
            for p in record.prerequisites:
                body_lines.append(f"- 前置知识：{p}")
            if record.applicable_conditions:
                body_lines.append(f"- 适用场景：{record.applicable_conditions}")
            body_lines.append("")
        if record.limitations or record.potential_contradictions:
            body_lines.append("## 已知局限与潜在矛盾")
            if record.limitations:
                body_lines.append(f"- 局限性：{record.limitations}")
            for c in record.potential_contradictions:
                body_lines.append(f"- 潜在矛盾：{c}")
            body_lines.append("")
        if record.open_questions:
            body_lines.extend(["## 尚未解决的问题", *[f"- {q}" for q in record.open_questions], ""])
        if rels:
            body_lines.append("## 关联知识（有依据关系）")
            for r in rels:
                direction = "→" if r.source_knowledge_id == record.id else "←"
                other_id = r.target_knowledge_id if r.source_knowledge_id == record.id else r.source_knowledge_id
                other_title = titles.get(other_id, other_id[:8])
                body_lines.append(
                    f"- `{r.relation_type.value}` {direction} [[{other_title}]]（依据：{r.evidence or '无'}，置信度 {r.confidence:.2f}）"
                )
            body_lines.append("")

        if record.source_project_id:
            src_proj = self._projects.get_project(record.source_project_id)
            if src_proj is not None:
                body_lines.extend(["## 所属项目", f"- [[{src_proj.name}]] (`{src_proj.project_type}`)", ""])

        body_lines.append("## 来源引用")
        if record.source_citations:
            for cite in record.source_citations:
                body_lines.append(f"- {cite}")
        elif record.source_material_id:
            body_lines.append(f"- 原始材料 ID：`{record.source_material_id}`")
        else:
            body_lines.append(f"- 录入方式：`{record.extraction_mode}`（人工/项目沉淀）")
        if record.is_ai_inferred:
            body_lines.append(
                "\n> [!NOTE] 本笔记包含 AI 辅助提取内容，当前验证状态为 "
                f"`{record.validation_status.value}`，AI 推测内容已与原始事实区分，待人工复核。"
            )

        body = "\n".join(body_lines)
        csum = compute_body_checksum(body)
        fm = {
            "pmos_entity": "knowledge",
            "pmos_id": record.id,
            "title": record.title,
            "aliases": [record.title],
            "knowledge_type": record.knowledge_type,
            "validation_status": record.validation_status.value,
            "extraction_mode": record.extraction_mode,
            "is_ai_inferred": record.is_ai_inferred,
            "confidence": round(record.confidence, 4),
            "source_material_id": record.source_material_id or "",
            "source_project_id": record.source_project_id or "",
            "source_citations": record.source_citations,
            "tags": ["knowledge", record.knowledge_type, *record.core_concepts[:6]],
            "created_at": record.created_at,
            "updated_at": record.updated_at,
            "revision": record.current_revision,
            "pmos_checksum": csum,
        }
        if not self._write_managed(rel_path, fm, render_markdown_note(fm, body)):
            return ""
        # 更新知识表中的 vault_note_path 与 checksum（不递增版本号）
        self._db.write_transaction(
            lambda conn: conn.execute(
                "UPDATE knowledge SET vault_note_path = ?, vault_checksum = ? WHERE id = ?",
                (rel_path, csum, record.id),
            )
        )
        self._record_sync_state(
            relative_path=rel_path,
            entity_type="knowledge",
            entity_id=record.id,
            file_checksum=csum,
            db_checksum=csum,
        )
        return rel_path

    def write_memory_note(self, memory: PersonalMemoryRecord) -> str:
        self.initialize_vault()
        folder_map = {
            MemoryCategory.GOALS: "05-Goals",
            MemoryCategory.EXPERIENCES: "06-Experiences",
            MemoryCategory.DECISIONS: "06-Experiences",
            MemoryCategory.IDENTITY: "99-System",
            MemoryCategory.PREFERENCES: "99-System",
        }
        folder = folder_map[memory.category]
        rel_path = (
            memory.vault_note_path
            or f"{folder}/{safe_filename_slug(memory.title or memory.category.value, suffix=memory.memory_id[:8])}.md"
        )
        grade = VERIFICATION_GRADE_MAP.get(memory.verification_status, "D")
        body_lines = [
            f"# {memory.title or memory.category.value}",
            "",
            memory.content,
            "",
            "## 记忆元数据与来源追溯",
            f"- **模块分类**：`{memory.category.value}`",
            f"- **可信度等级**：`{grade}` (`{memory.verification_status.value}`) · 置信度 `{memory.confidence:.2f}`",
            f"- **生命周期状态**：`{memory.expiration_status.value}`",
            f"- **来源标识 (`source_id`)**：`{memory.source_id or 'user_direct'}`",
        ]
        if memory.related_memory_ids:
            linked_items: list[str] = []
            for rid in memory.related_memory_ids:
                other_mem = self._memories.get_memory(rid)
                if other_mem and other_mem.title:
                    linked_items.append(f"[[{other_mem.title}]]")
                else:
                    linked_items.append(f"`{rid}`")
            body_lines.append(f"- **关联记忆**：{', '.join(linked_items)}")
        body = "\n".join(body_lines)
        csum = compute_body_checksum(body)
        fm = {
            "pmos_entity": "memory",
            "pmos_id": memory.memory_id,
            "title": memory.title,
            "aliases": [memory.title] if memory.title else [],
            "category": memory.category.value,
            "verification_status": memory.verification_status.value,
            "verification_grade": grade,
            "expiration_status": memory.expiration_status.value,
            "confidence": round(memory.confidence, 4),
            "source_id": memory.source_id,
            "related_memory_ids": memory.related_memory_ids,
            "tags": ["memory", memory.category.value, *memory.tags[:8]],
            "created_at": memory.created_at,
            "updated_at": memory.updated_at,
            "revision": memory.current_revision,
            "pmos_checksum": csum,
        }
        if not self._write_managed(rel_path, fm, render_markdown_note(fm, body)):
            return ""
        self._db.write_transaction(
            lambda conn: conn.execute(
                "UPDATE personal_memories SET vault_note_path = ?, vault_checksum = ? WHERE memory_id = ?",
                (rel_path, csum, memory.memory_id),
            )
        )
        self._record_sync_state(
            relative_path=rel_path,
            entity_type="memory",
            entity_id=memory.memory_id,
            file_checksum=csum,
            db_checksum=csum,
        )
        return rel_path

    def write_project_note(self, project: Project) -> str:
        self.initialize_vault()
        rel_path = (
            project.vault_note_path
            or f"03-Projects/{safe_filename_slug(project.name, suffix=project.id[:8])}.md"
        )
        related_knowledge = self._knowledge.list_knowledge(source_project_id=project.id, limit=30)
        body_lines = [
            f"# {project.name}",
            "",
            f"- **类型**：`{project.project_type}` | **状态**：`{project.status.value}` | **来源**：`{project.origin.value}`",
            f"- **技术栈**：{', '.join(project.tech_stack) if project.tech_stack else '未填写'}",
            "",
            "## 项目简介",
            project.description or "（暂无简介）",
            "",
            "## 目标与计划",
            project.goals or "（待补充项目目标）",
            "",
            project.plan_summary or "",
            "",
            "## 当前进展",
            project.progress_summary or "（待更新进展）",
            "",
            "## 技术方案与复盘",
            project.technical_notes or "（暂无技术方案说明）",
            "",
            project.retrospective or "",
        ]
        if related_knowledge:
            body_lines.extend(["", "## 沉淀知识笔记"])
            for k in related_knowledge:
                body_lines.append(f"- [[{k.title}]] (`{k.validation_status.value}`)")
        body = "\n".join(body_lines)
        csum = compute_body_checksum(body)
        fm = {
            "pmos_entity": "project",
            "pmos_id": project.id,
            "name": project.name,
            "aliases": [project.name],
            "status": project.status.value,
            "project_type": project.project_type,
            "tech_stack": project.tech_stack,
            "tags": ["project", project.project_type],
            "created_at": project.created_at,
            "updated_at": project.updated_at,
            "pmos_checksum": csum,
        }
        if not self._write_managed(rel_path, fm, render_markdown_note(fm, body)):
            return ""
        self._db.write_transaction(
            lambda conn: conn.execute(
                "UPDATE projects SET vault_note_path = ? WHERE id = ?",
                (rel_path, project.id),
            )
        )
        self._record_sync_state(
            relative_path=rel_path,
            entity_type="project",
            entity_id=project.id,
            file_checksum=csum,
            db_checksum=csum,
        )
        return rel_path

    def write_person_note(self, person: PersonRecord) -> str:
        """将单个人物档案渲染至 Obsidian 04-People/ 目录（含 aliases 与项目/记忆双链）。"""
        self.initialize_vault()
        rel_path = (
            person.vault_note_path
            or f"04-People/{safe_filename_slug(person.name, suffix=person.id[:8])}.md"
        )
        stars = "★" * person.closeness + "☆" * (5 - person.closeness)
        meta_lines = [
            f"- **关系圈子**：`{person.relationship_label}`"
            + (f"（{person.relationship}）" if person.relationship else ""),
            f"- **亲密度**：{stars} ({person.closeness}/5) | **状态**：`{person.status.value}`",
        ]
        if person.organization or person.role:
            org_role = " · ".join(x for x in (person.organization, person.role) if x)
            meta_lines.append(f"- **单位 / 角色**：{org_role}")
        if person.how_met or person.first_met_date:
            met = " · ".join(x for x in (person.first_met_date, person.how_met) if x)
            meta_lines.append(f"- **初识**：{met}")
        if person.last_contact_date:
            meta_lines.append(f"- **最近联系**：`{person.last_contact_date}`")
        if person.birthday:
            meta_lines.append(f"- **生日**：{person.birthday}")
        if person.contact_info:
            meta_lines.append(f"- **联系备注 / 城市**：{person.contact_info}")

        body_lines = [
            f"# {person.display_name}",
            "",
            *meta_lines,
            "",
            "## 喜欢什么 / 兴趣爱好",
            person.likes or "（待补充）",
            "",
            "## 雷区 / 忌讳",
            person.dislikes or "（待补充）",
            "",
            "## 性格与个人特点",
            person.traits or "（待补充）",
            "",
            "## 工作与协作偏好",
            person.work_preferences or "（待补充）",
            "",
            "## 沟通风格与相处建议",
            person.communication_style or "（待补充）",
        ]

        if person.related_project_ids:
            proj_links: list[str] = []
            for pid in person.related_project_ids:
                proj = self._projects.get_project(pid)
                if proj is not None:
                    proj_links.append(f"- [[{proj.name}]]")
            if proj_links:
                body_lines.extend(["", "## 关联项目", *proj_links])

        if person.related_memory_ids:
            mem_links: list[str] = []
            for mid in person.related_memory_ids:
                mem = self._memories.get_memory(mid)
                if mem is not None:
                    mem_links.append(f"- [[{mem.title or mem.category.value}]]")
            if mem_links:
                body_lines.extend(["", "## 关联个人记忆", *mem_links])

        if self._people is not None:
            interactions = self._people.list_interactions(person.id, limit=50)
            if interactions:
                body_lines.extend(["", "## 互动记录时间线"])
                for it in interactions:
                    line = f"- **{it.interaction_date}** [{it.channel}] {it.summary}"
                    if it.follow_up:
                        line += f"（后续：{it.follow_up}）"
                    body_lines.append(line)

        if person.notes:
            body_lines.extend(["", "## 补充备注", person.notes])

        aliases = [person.name]
        if person.nickname and person.nickname.strip() and person.nickname.strip() not in aliases:
            aliases.append(person.nickname.strip())

        body = "\n".join(body_lines)
        csum = compute_body_checksum(body)
        fm = {
            "pmos_entity": "person",
            "pmos_id": person.id,
            "name": person.name,
            "nickname": person.nickname,
            "aliases": aliases,
            "relationship_type": person.relationship_type.value,
            "closeness": person.closeness,
            "status": person.status.value,
            "tags": ["person", person.relationship_type.value, *person.tags],
            "created_at": person.created_at,
            "updated_at": person.updated_at,
            "pmos_checksum": csum,
        }
        if not self._write_managed(rel_path, fm, render_markdown_note(fm, body)):
            return ""
        self._db.write_transaction(
            lambda conn: conn.execute(
                "UPDATE people_entities SET vault_note_path = ?, vault_checksum = ? WHERE id = ?",
                (rel_path, csum, person.id),
            )
        )
        self._record_sync_state(
            relative_path=rel_path,
            entity_type="person",
            entity_id=person.id,
            file_checksum=csum,
            db_checksum=csum,
        )
        return rel_path

    def write_review_note(self, report: ReviewReportRecord) -> str:
        self.initialize_vault()
        prefix = "Daily" if report.review_type == "daily" else "Weekly"
        rel_path = f"06-Experiences/{prefix}-{safe_filename_slug(report.period_end, suffix=report.id[:6])}.md"
        fm = {
            "pmos_entity": "review",
            "pmos_id": report.id,
            "review_type": report.review_type,
            "period_start": report.period_start,
            "period_end": report.period_end,
            "tags": ["review", report.review_type],
            "created_at": report.created_at,
        }
        _atomic_write_text(self._vault_dir / rel_path, render_markdown_note(fm, report.summary_markdown))
        self._db.write_transaction(
            lambda conn: conn.execute(
                "UPDATE review_reports SET vault_note_path = ? WHERE id = ?",
                (rel_path, report.id),
            )
        )
        return rel_path

    def refresh_knowledge_map(self) -> str:
        """更新 07-Relations/Knowledge-Map.md 跨领域知识关系总览与冲突索引。"""
        snap = self._graph.build_graph(include_projects=True, include_memories=True, include_sources=False)
        conflicts = self._knowledge.list_conflicts(status="open", limit=30)
        rel_path = "07-Relations/Knowledge-Map.md"
        id_to_label = {n.id: n.label for n in snap.nodes}
        lines = [
            "# 个人知识网络总地图（Knowledge Map）",
            "",
            f"- 更新时间：`{_utc_iso()}`",
            f"- 节点总数：{snap.health.total_nodes}（按类型：`{snap.health.nodes_by_type}`）",
            f"- 关系边总数：{snap.health.total_edges}（按类型：`{snap.health.edges_by_type}`）",
            f"- 孤立知识节点数：{len(snap.health.isolated_knowledge_ids)} | 未决知识矛盾：{snap.health.open_conflict_count}",
            "",
            "## 核心枢纽节点（Top Hubs）",
        ]
        if snap.health.top_hubs:
            for hub in snap.health.top_hubs:
                lines.append(f"- [[{hub['label']}]] (`{hub['entity_type']}` · 连接度 {hub['degree']})")
        else:
            lines.append("- 暂无连接关系，整理新材料后将自动构建知识关联。")

        lines.extend(["", "## 显式有依据关系清单"])
        if snap.edges:
            for e in snap.edges[:80]:
                s_lbl = id_to_label.get(e.source_id, e.source_id[:8])
                t_lbl = id_to_label.get(e.target_id, e.target_id[:8])
                lines.append(f"- [[{s_lbl}]] —`{e.relation_type}`→ [[{t_lbl}]]：{e.evidence or '（系统关联）'}")
        else:
            lines.append("- 暂无关系边。")

        cluster_links = self._refresh_topic_clusters()
        lines.extend(["", "## 主题星团导航（3D 星图聚类入口）"])
        for c_title, c_desc in cluster_links:
            lines.append(f"- [[{c_title}]] — {c_desc}")

        lines.extend(["", "## 未决冲突看板（Open Conflicts）"])
        if conflicts:
            for c in conflicts:
                lines.append(f"- **[{c.severity.upper()}]** {c.conflict_summary}（依据：{c.evidence or '待复核'}）")
        else:
            lines.append("- 当前无未决冲突。")

        if snap.nodes:
            lines.extend(["", "## Mermaid 关系拓扑预览", "", "```mermaid", self._graph.render_mermaid(snap), "```"])

        fm = {
            "pmos_entity": "system",
            "title": "Knowledge Map",
            "updated_at": _utc_iso(),
            "tags": ["moc", "knowledge-map"],
        }
        _atomic_write_text(self._vault_dir / rel_path, render_markdown_note(fm, "\n".join(lines)))
        return rel_path

    def _refresh_topic_clusters(self) -> list[tuple[str, str]]:
        """基于现有项目、知识与记忆的真实分类与主题，自动维护 07-Relations 下的主题星团索引页（供 3D Galaxy View 聚类）。"""
        projects = self._projects.list_projects(limit=200)
        knowledge_list = self._knowledge.list_knowledge(limit=200)
        memories = self._memories.list_memories(limit=200)

        cluster_defs: list[tuple[str, str, str, tuple[str, ...], tuple[str, ...]]] = [
            (
                "星团-AI工程与系统架构",
                "串联 Project Memory OS、自建 AI 技能、全栈/客户端工程项目与 AI 协作准则",
                "cluster-ai-engineering",
                ("ai_infrastructure", "ai_skills", "software", "web", "mobile", "backend", "github_repo"),
                ("pmos", "memory", "mcp", "skill", "技能", "webview", "ai", "agent", "沟通", "交接", "架构", "工程", "开发", "自动化", "工作流", "api"),
            ),
            (
                "星团-视觉创意与3D资产",
                "串联 3D 场景、品牌视觉、PPT 模板、概念艺术、短片与 UI/动效审美偏好",
                "cluster-visual-3d",
                ("visual_assets", "design", "3d"),
                ("视觉", "3d", "三维", "海报", "ppt", "矢量", "立绘", "手办", "短片", "品牌", "审美", "ui", "动效", "材质", "缩略图", "设计", "svg"),
            ),
            (
                "星团-学术研究与知识学习",
                "串联课程实验、学术论文、算法笔记、数据建模、研究综述与汇报复盘",
                "cluster-study-research",
                ("academic", "course", "research"),
                ("学习", "研究", "实验", "课程", "大作业", "建模", "算法", "论文", "综述", "笔记", "复盘", "分析", "科研", "案例"),
            ),
        ]

        results: list[tuple[str, str]] = []
        for title, desc, tag_slug, proj_types, keywords in cluster_defs:
            matched_projects: list[str] = []
            for p in projects:
                hay = f"{p.name} {p.description} {p.project_type} {' '.join(p.tech_stack)}".lower()
                if p.project_type in proj_types or any(kw in hay for kw in keywords):
                    matched_projects.append(p.name)

            matched_knowledge: list[str] = []
            for k in knowledge_list:
                hay = f"{k.title} {k.knowledge_type} {' '.join(k.core_concepts)}".lower()
                if any(kw in hay for kw in keywords):
                    matched_knowledge.append(k.title)

            matched_memories: list[str] = []
            for m in memories:
                hay = f"{m.title} {m.category.value} {' '.join(m.tags)}".lower()
                if any(kw in hay for kw in keywords):
                    matched_memories.append(m.title or m.category.value)

            if not (matched_projects or matched_knowledge or matched_memories):
                continue

            body_lines = [
                f"# {title}",
                "",
                f"> {desc}（自动生成于 `{_utc_iso()}`，供 Obsidian Graph / Galaxy View 3D 星团聚类）",
                "",
                "## 关联总览",
                "- [[07-Relations/Knowledge-Map|个人知识网络总地图]]",
                "- [[Homepage|个人知识与目标主页]]",
            ]
            if matched_knowledge:
                body_lines.extend(["", f"## 核心知识节点（{len(matched_knowledge)}）"])
                for item in matched_knowledge:
                    body_lines.append(f"- [[{item}]]")
            if matched_projects:
                body_lines.extend(["", f"## 关联项目与专题（{len(matched_projects)}）"])
                for item in matched_projects:
                    body_lines.append(f"- [[{item}]]")
            if matched_memories:
                body_lines.extend(["", f"## 相关个人记忆与偏好（{len(matched_memories)}）"])
                for item in matched_memories:
                    body_lines.append(f"- [[{item}]]")

            fm = {
                "pmos_entity": "cluster",
                "title": title,
                "aliases": [title],
                "updated_at": _utc_iso(),
                "tags": ["moc", "cluster", tag_slug],
            }
            _atomic_write_text(
                self._vault_dir / "07-Relations" / f"{title}.md",
                render_markdown_note(fm, "\n".join(body_lines)),
            )
            results.append((title, desc))

        # 若已录入人物档案，生成人际关系网星团索引（供 Obsidian Galaxy View 聚类）
        if self._people is not None:
            active_people = self._people.list_people(include_archived=False, limit=500)
            if active_people:
                title = "星团-人际关系网"
                desc = "个人遇识人物、喜好特点、协作偏好与互动图谱"
                grouped: dict[str, list[PersonRecord]] = {}
                for person in active_people:
                    grouped.setdefault(person.relationship_label, []).append(person)
                p_lines = [
                    f"# {title}",
                    "",
                    f"> {desc}（自动生成于 `{_utc_iso()}`，供 Obsidian Graph / Galaxy View 3D 星团聚类）",
                    "",
                    "## 关联总览",
                    "- [[07-Relations/Knowledge-Map|个人知识网络总地图]]",
                    "- [[Homepage|个人知识与目标主页]]",
                ]
                for group_label, members in grouped.items():
                    p_lines.extend(["", f"## {group_label}（{len(members)}）"])
                    for m in members:
                        stars = "★" * m.closeness
                        hint = " · ".join(x for x in (m.organization, m.role) if x)
                        suffix = f" — {hint}" if hint else ""
                        p_lines.append(f"- [[{m.name}]] ({stars}){suffix}")
                p_fm = {
                    "pmos_entity": "cluster",
                    "title": title,
                    "aliases": [title],
                    "updated_at": _utc_iso(),
                    "tags": ["moc", "cluster", "people"],
                }
                _atomic_write_text(
                    self._vault_dir / "07-Relations" / f"{title}.md",
                    render_markdown_note(p_fm, "\n".join(p_lines)),
                )
                results.append((title, desc))

        return results

    def refresh_homepage(self) -> str:
        """更新 Vault 根目录 Homepage.md（兼容 Obsidian Homepage 插件）。"""
        goals = self._memories.list_memories(category=MemoryCategory.GOALS, limit=10)
        recent_mems = self._memories.list_memories(limit=10)
        recent_knowledge = self._knowledge.list_knowledge(limit=12)
        active_projects = self._projects.list_projects(limit=12)
        open_conflicts = self._knowledge.list_conflicts(status="open", limit=10)
        inbox = self.list_inbox_files()

        lines = [
            "# Project Memory OS 2.0 — 个人知识与目标主页",
            "",
            f"> 自动更新于 `{_utc_iso()}` · 单一权威存储：SQLite + CAS · 知识表达层：Obsidian Vault",
            "",
            "## 快速导航",
            "- [[07-Relations/Knowledge-Map|知识关系总地图]]",
            "- [[99-System/Vault-Rules|Vault 协作规则]]",
            f"- 待整理收件箱（`00-Inbox/`）：**{len(inbox)}** 份材料",
            f"- 待审阅冲突：**{len(open_conflicts)}** 项",
            "",
            "## 当前活跃目标（05-Goals）",
        ]
        if goals:
            for g in goals:
                lines.append(f"- [[{g.title}]]（`{g.verification_grade}` · 置信度 {g.confidence:.2f}）：{g.content[:90]}")
        else:
            lines.append("- 暂无已登记长期/短期目标，可在桌面端「个人记忆中心」或通过 MCP `memory_create` 添加。")

        lines.extend(["", "## 近期知识沉淀（02-Knowledge）"])
        if recent_knowledge:
            for k in recent_knowledge:
                lines.append(f"- [[{k.title}]] (`{k.knowledge_type}` · `{k.validation_status.value}`)")
        else:
            lines.append("- 暂无知识笔记。")

        lines.extend(["", "## 活跃项目（03-Projects）"])
        for p in active_projects[:10]:
            lines.append(f"- [[{p.name}]] (`{p.status.value}`) — {(p.description or '')[:70]}")

        lines.extend(["", "## 近期个人长期记忆（Personal Knowledge Model）"])
        if recent_mems:
            for m in recent_mems[:8]:
                lines.append(
                    f"- [{m.category.value} / {m.verification_grade}] [[{m.title}]] — {m.content[:80]}"
                )
        else:
            lines.append("- 暂无个人长期记忆。")

        if self._people is not None:
            recent_people = self._people.list_people(include_archived=False, limit=8)
            if recent_people:
                lines.extend(["", "## 核心与近期人际关系（04-People）"])
                for person in recent_people:
                    stars = "★" * person.closeness
                    brief = person.likes[:40] or person.traits[:40] or person.work_preferences[:40]
                    tail = f" — {brief}" if brief else ""
                    lines.append(f"- [{person.relationship_label} · {stars}] [[{person.name}]]{tail}")

        fm = {
            "pmos_entity": "homepage",
            "title": "Personal Memory OS Homepage",
            "updated_at": _utc_iso(),
            "tags": ["homepage", "dashboard"],
        }
        _atomic_write_text(self._vault_dir / "Homepage.md", render_markdown_note(fm, "\n".join(lines)))
        return "Homepage.md"

    # ------------------------------------------------------------------
    # 全量导出与受控反向同步（Obsidian 编辑 -> SQLite）
    # ------------------------------------------------------------------
    def sync_all_to_vault(self) -> VaultSyncReport:
        self.initialize_vault()
        k_items = self._knowledge.list_knowledge(limit=1000)
        title_map = {k.id: k.title for k in k_items}
        for k in k_items:
            self.write_knowledge_note(k, title_lookup=title_map)

        m_items = self._memories.list_memories(include_inactive=False, limit=1000)
        for m in m_items:
            self.write_memory_note(m)

        p_items = self._projects.list_projects(limit=500)
        for p in p_items:
            self.write_project_note(p)

        people_count = 0
        if self._people is not None:
            people_items = self._people.list_people(include_archived=False, limit=500)
            for person in people_items:
                self.write_person_note(person)
            people_count = len(people_items)

        self.refresh_knowledge_map()
        self.refresh_homepage()
        return VaultSyncReport(
            exported_knowledge=len(k_items),
            exported_memories=len(m_items),
            exported_projects=len(p_items),
            exported_people=people_count,
            homepage_updated=True,
            knowledge_map_updated=True,
        )

    def sync_from_vault(self, *, actor: str = "obsidian_user") -> VaultSyncReport:
        """检测用户在 Obsidian 中对知识/记忆笔记的手动编辑，安全同步回 SQLite 并防止双向冲突覆盖。"""
        self.initialize_vault()
        imported = 0
        conflict_paths: list[str] = []

        for folder in ("02-Knowledge", "05-Goals", "06-Experiences", "99-System"):
            base = self._vault_dir / folder
            if not base.is_dir():
                continue
            for md_file in sorted(base.glob("*.md")):
                rel = md_file.relative_to(self._vault_dir).as_posix()
                if (not md_file.resolve().is_relative_to(self._vault_dir.resolve())
                        or md_file.is_symlink() or base.is_symlink() or getattr(base,"is_junction",lambda:False)()):
                    continue
                parsed = parse_markdown_note(md_file.read_text(encoding="utf-8", errors="replace"))
                entity = str(parsed.frontmatter.get("pmos_entity") or "").strip().lower()
                pmos_id = str(parsed.frontmatter.get("pmos_id") or "").strip()
                if not entity or not pmos_id:
                    continue

                state_row = self._db.query_one(
                    "SELECT * FROM vault_sync_state WHERE relative_path = ?", (rel,)
                )
                if (not state_row or state_row["entity_id"] != pmos_id or state_row["entity_type"] != entity
                        or state_row["sync_status"] == "conflict" or md_file.is_symlink()):
                    conflict_paths.append(rel)
                    continue
                last_file_csum = state_row["file_checksum"] if state_row is not None else ""
                last_db_csum = state_row["db_checksum"] if state_row is not None else ""
                if parsed.body_checksum == last_file_csum:
                    continue

                if entity == "knowledge":
                    rec = self._knowledge.get_knowledge(pmos_id)
                    if rec is None:
                        continue
                    # 若数据库端自上次同步后也被改动，则报冲突不覆盖
                    if last_db_csum and rec.vault_checksum and rec.vault_checksum != last_db_csum:
                        conflict_paths.append(rel)
                        self._record_sync_state(
                            relative_path=rel,
                            entity_type="knowledge",
                            entity_id=pmos_id,
                            file_checksum=parsed.body_checksum,
                            db_checksum=rec.vault_checksum,
                            sync_status="conflict",
                            conflict_note="SQLite 与 Obsidian 文件双向均已修改，已保留双方版本待人工裁决",
                        )
                        continue
                    new_title = str(parsed.frontmatter.get("title") or rec.title).strip()
                    self._knowledge.update_knowledge(
                        pmos_id,
                        title=new_title,
                        content=parsed.body,
                        vault_note_path=rel,
                        vault_checksum=parsed.body_checksum,
                        change_reason=f"同步自 Obsidian 手动编辑 ({rel})",
                        actor=actor,
                        operation="vault_sync",
                    )
                    self._record_sync_state(
                        relative_path=rel,
                        entity_type="knowledge",
                        entity_id=pmos_id,
                        file_checksum=parsed.body_checksum,
                        db_checksum=parsed.body_checksum,
                        sync_status="synced",
                    )
                    imported += 1

                elif entity == "memory":
                    mem = self._memories.get_memory(pmos_id)
                    if mem is None:
                        continue
                    if last_db_csum and mem.vault_checksum and mem.vault_checksum != last_db_csum:
                        conflict_paths.append(rel)
                        self._record_sync_state(
                            relative_path=rel,
                            entity_type="memory",
                            entity_id=pmos_id,
                            file_checksum=parsed.body_checksum,
                            db_checksum=mem.vault_checksum,
                            sync_status="conflict",
                            conflict_note="SQLite 记忆与 Obsidian 文件双向均已修改，拒绝静默覆盖",
                        )
                        continue
                    # 提取正文第一段（去掉末尾“## 记忆元数据与来源追溯”）
                    clean_body = parsed.body.split("## 记忆元数据与来源追溯")[0].strip()
                    lines = clean_body.splitlines()
                    if lines and lines[0].startswith("# "):
                        clean_body = "\n".join(lines[1:]).strip()
                    if clean_body and mem.verification_grade == "A":
                        self._memories.create_pending_approval(
                            action_type="memory_update_user_stated", target_type="personal_memory",
                            target_id=pmos_id, summary="Obsidian 提议修改已确认记忆",
                            payload={"memory_id":pmos_id,"content":clean_body,"change_reason":"镜像编辑"},
                            requested_by="obsidian_sync",
                        )
                        self._db.write_transaction(lambda db: db.execute(
                            "UPDATE vault_sync_state SET sync_status='conflict' WHERE relative_path=?", (rel,)))
                        conflict_paths.append(rel)
                        continue
                    if clean_body:
                        self._memories.update_memory(
                            pmos_id,
                            content=clean_body,
                            vault_note_path=rel,
                            vault_checksum=parsed.body_checksum,
                            change_reason=f"同步自 Obsidian 手动编辑 ({rel})",
                            explicit_user_confirmation=False,
                            actor="obsidian_sync",
                            operation="update",
                        )
                        self._record_sync_state(
                            relative_path=rel,
                            entity_type="memory",
                            entity_id=pmos_id,
                            file_checksum=parsed.body_checksum,
                            db_checksum=parsed.body_checksum,
                            sync_status="synced",
                        )
                        imported += 1

        return VaultSyncReport(
            imported_from_vault=imported,
            conflicts_detected=len(conflict_paths),
            conflict_paths=conflict_paths,
        )
