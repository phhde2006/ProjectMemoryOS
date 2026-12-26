"""Project Memory OS 2.0 Phase 2 核心升级自动化测试套件。

全面覆盖：
1. 多格式文档解析器（DOCX / PPTX / XLSX / PDF / HTML 网页 / ChatGPT JSON 对话 / 历史项目导入）
2. Obsidian Vault 9 目录初始化、Frontmatter 双向同步与双向冲突保护
3. LLM Wiki 9 步流水线（Mock OpenAI/Gemini 真实 REST 协议路径 + 离线确定性提取 + 7 类有依据关系 + 冲突检测 + Inbox 批处理）
4. Personal Knowledge Model（5 子模块 + A/B/C/D 可信度红线 + 高敏审批门禁 + 合并/过期/撤销/回滚/来源追溯/纠错联动）
5. 知识图谱引擎、每日总结/每周复盘与低风险自动化规则执行
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import httpx
import pytest

from app.ai_gateway.gemini_provider import GeminiProvider
from app.ai_gateway.openai_provider import OpenAIProvider
from app.classification.knowledge_manager import KnowledgeRelationType
from app.core.container import MemoryOSRuntime
from app.core.exceptions import PermissionDeniedError, SecurityPolicyError, ValidationError
from app.ingestion.chat_importer import ChatImporter
from app.ingestion.document_parser import DocumentParser
from app.ingestion.web_clipper import WebClipper
from app.memory.models import (
    MemoryCategory,
    MemoryExpirationStatus,
    MemoryVerificationStatus,
)
from app.vault.vault_manager import VAULT_DIRECTORIES


def _create_sample_docx(path: Path) -> None:
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        "<w:p><w:r><w:t>SQLite WAL 架构研究报告</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>核心方法：采用单线程串行写队列配合 BEGIN IMMEDIATE 事务。</w:t></w:r></w:p>"
        "</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", xml)


def _create_sample_pptx(path: Path) -> None:
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        "<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>第一页：Personal Memory OS 2.0 架构演进</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld>"
        "</p:sld>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("ppt/slides/slide1.xml", xml)


def _create_sample_xlsx(path: Path) -> None:
    ss = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<si><t>模型</t></si><si><t>用途</t></si><si><t>Gemini 2.5</t></si><si><t>长文档解析</t></si>"
        "</sst>"
    )
    sheet = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData>'
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2" t="s"><v>3</v></c></row>'
        "</sheetData></worksheet>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/sharedStrings.xml", ss)
        zf.writestr("xl/worksheets/sheet1.xml", sheet)


def _create_sample_pdf(path: Path) -> None:
    pdf_bytes = (
        b"%PDF-1.4\n"
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /Contents 4 0 R >> endobj\n"
        b"4 0 obj << /Length 55 >> stream\n"
        b"BT /F1 12 Tf (Personal Memory OS PDF Knowledge Note) Tj ET\n"
        b"endstream endobj\n%%EOF\n"
    )
    path.write_bytes(pdf_bytes)


def test_l1_multi_format_ingestion_parsers(tmp_path: Path, runtime: MemoryOSRuntime) -> None:
    """验证 DOCX / PPTX / XLSX / PDF / HTML / ChatGPT JSON / 历史项目只读解析。"""
    docx_p = tmp_path / "wal_report.docx"
    pptx_p = tmp_path / "arch_deck.pptx"
    xlsx_p = tmp_path / "models.xlsx"
    pdf_p = tmp_path / "paper.pdf"
    _create_sample_docx(docx_p)
    _create_sample_pptx(pptx_p)
    _create_sample_xlsx(xlsx_p)
    _create_sample_pdf(pdf_p)

    d_docx = DocumentParser.parse_file(docx_p)
    assert "串行写队列" in d_docx.text
    assert d_docx.metadata["format"] == "docx"

    d_pptx = DocumentParser.parse_file(pptx_p)
    assert "Personal Memory OS 2.0" in d_pptx.text
    assert d_pptx.metadata["slide_count"] == 1

    d_xlsx = DocumentParser.parse_file(xlsx_p)
    assert "Gemini 2.5" in d_xlsx.text and "长文档解析" in d_xlsx.text

    d_pdf = DocumentParser.parse_file(pdf_p)
    assert "Personal Memory OS PDF Knowledge Note" in d_pdf.text

    # WebClipper HTML 解析
    web_doc = WebClipper.parse_html(
        "<html><head><title>Obsidian 知识网络</title><meta name='description' content='双链图谱'/></head>"
        "<body><script>alert(1)</script><h1>双向链接</h1><p>确保每条知识保留来源引用。</p></body></html>",
        url="https://example.org/wiki",
    )
    assert web_doc.title == "Obsidian 知识网络"
    assert "alert(1)" not in web_doc.text
    assert "来源引用" in web_doc.text

    # ChatGPT conversations.json 导入
    chat_file = tmp_path / "conversations.json"
    chat_file.write_text(
        json.dumps(
            [
                {
                    "id": "conv-1",
                    "title": "关于 SQLite WAL 锁优化的讨论",
                    "mapping": {
                        "n1": {
                            "message": {
                                "author": {"role": "user"},
                                "create_time": 100.0,
                                "content": {"parts": ["Windows 下多进程写 SQLite 如何避免 database is locked？"]},
                            }
                        },
                        "n2": {
                            "message": {
                                "author": {"role": "assistant"},
                                "create_time": 101.0,
                                "content": {"parts": ["开启 WAL 模式、设置 busy_timeout 并采用串行写队列。"]},
                            }
                        },
                    },
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    chat_docs = ChatImporter.parse_file(chat_file)
    assert len(chat_docs) == 1
    assert "串行写队列" in chat_docs[0].text

    # 历史项目目录导入（严格只读 + 自动识别技术栈）
    hist_dir = tmp_path / "LegacyRAGProject"
    hist_dir.mkdir()
    (hist_dir / "README.md").write_text("# LegacyRAGProject\n个人知识检索与图谱实验工程。", encoding="utf-8")
    (hist_dir / "pyproject.toml").write_text('[project]\nname = "legacy-rag"\n', encoding="utf-8")
    (hist_dir / "main.py").write_text("print('hello')\n", encoding="utf-8")

    imp = runtime.wiki.ingest_project_directory(hist_dir, use_ai=False)
    assert imp["created_new_project"] is True
    assert "Python" in imp["detected_tech_stack"]
    assert (runtime.vault.vault_dir / "03-Projects").is_dir()


def test_obsidian_vault_9_dirs_bidirectional_sync_and_conflict(runtime: MemoryOSRuntime) -> None:
    """验证 Obsidian 9 目录初始化、Markdown 渲染、人工编辑反向同步与双向冲突保护。"""
    status = runtime.vault.initialize_vault()
    assert status.initialized is True
    for d in VAULT_DIRECTORIES:
        assert (runtime.vault.vault_dir / d).is_dir()
    assert status.homepage_exists is True
    assert status.knowledge_map_exists is True

    k = runtime.knowledge.create_knowledge(
        title="Obsidian 双链同步机制",
        content="SQLite 作为结构化权威来源，Markdown 作为知识表达层。",
        core_concepts=["SQLite", "Obsidian", "双链"],
        source_citations=["[[01-Sources/design]]"],
    )
    rel_path = runtime.vault.write_knowledge_note(k)
    note_file = runtime.vault.vault_dir / rel_path
    assert note_file.is_file()
    raw = note_file.read_text(encoding="utf-8")
    assert "pmos_entity: knowledge" in raw
    assert k.id in raw

    # 模拟用户在 Obsidian 中直接编辑笔记内容，执行反向同步回 SQLite
    edited = raw.replace(
        "SQLite 作为结构化权威来源，Markdown 作为知识表达层。",
        "SQLite 作为结构化权威来源，Markdown 作为人类可读的知识表达与可视化编辑层（Obsidian 人工补充）。",
    )
    note_file.write_text(edited, encoding="utf-8")
    sync_back = runtime.vault.sync_from_vault(actor="obsidian_user")
    assert sync_back.imported_from_vault == 1
    assert sync_back.conflicts_detected == 0

    updated_k = runtime.knowledge.get_knowledge(k.id)
    assert updated_k is not None
    assert "Obsidian 人工补充" in updated_k.content
    assert updated_k.current_revision == 2

    # 验证双向同时改动时必须检测冲突而不静默覆盖
    runtime.knowledge.update_knowledge(
        k.id,
        content="数据库端最新并发改动",
        vault_checksum="db-side-new-checksum",
        actor="user",
    )
    note_file.write_text(edited + "\n额外 Obsidian 本地改动\n", encoding="utf-8")
    conflict_sync = runtime.vault.sync_from_vault(actor="obsidian_user")
    assert conflict_sync.conflicts_detected == 1
    assert rel_path in conflict_sync.conflict_paths


def test_llm_wiki_pipeline_offline_and_ai_provider_with_relations_and_conflicts(
    runtime: MemoryOSRuntime,
) -> None:
    """验证完整 9 步 LLM Wiki 流水线：敏感拦截、确定性提取、AI Mock 路径、有依据关系、冲突检测与 Inbox 批处理。"""
    # 1. 敏感内容必须被拦截
    with pytest.raises(SecurityPolicyError):
        runtime.wiki.ingest_text(
            title="泄露的密钥笔记",
            text="OPENAI_API_KEY=sk-proj-" "1234567890abcdef1234567890abcdef",
            use_ai=False,
        )

    # 2. 先录入第一篇基础知识（离线确定性模式）
    r1 = runtime.wiki.ingest_text(
        title="SQLite WAL 写入架构",
        text=(
            "# SQLite WAL 写入架构\n"
            "- 核心概念：`SQLite WAL`、**串行写队列**、**多进程安全**\n"
            "- 关键方法：推荐在 Windows 本地应用默认采用 WAL 模式与串行写队列。\n"
            "- 如何进一步优化大批量写入吞吐？\n"
        ),
        use_ai=False,
    )
    assert r1.extraction_mode == "deterministic_offline"
    assert r1.knowledge.source_material_id == r1.source_material.id
    assert len(r1.knowledge.source_citations) >= 1
    assert (runtime.vault.vault_dir / r1.vault_note_path).is_file()

    # 3. 录入第二篇存在矛盾结论的笔记 -> 应自动识别 CONTRADICTS 并生成冲突告警
    r2 = runtime.wiki.ingest_text(
        title="关于 SQLite WAL 的相反观点",
        text=(
            "# 关于 SQLite WAL 的相反观点\n"
            "- 核心概念：`SQLite WAL`、**串行写队列**\n"
            "- 注意：在网络共享盘场景下禁止启用 WAL 模式，会导致索引损坏。\n"
        ),
        use_ai=False,
    )
    assert any(rel.relation_type == KnowledgeRelationType.CONTRADICTS for rel in r2.relations_created)
    assert len(r2.conflicts_detected) >= 1

    # 4. 禁止无依据创建知识关系
    with pytest.raises(ValidationError):
        runtime.knowledge.link_knowledge(
            source_knowledge_id=r1.knowledge.id,
            target_knowledge_id=r2.knowledge.id,
            relation_type=KnowledgeRelationType.SUPPORTS,
            evidence=" ",
        )

    # 5. 测试运行期切换模型 + Mock OpenAI / Gemini 真实 AI 理解路径
    runtime.credentials.set_credential("openai", "sk-test-" "openai-key-999999")
    runtime.credentials.set_credential("gemini", "AIzaSy" "TestGeminiKey999999999")

    def _mock_ai_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        prompt_text = json.dumps(body, ensure_ascii=False)
        if "wiki_extract" in prompt_text:
            content_json = json.dumps(
                {
                    "schema_version": "2.0",
                    "title": "跨 AI 记忆共享协议设计",
                    "summary": "通过统一 MCP Server 与本地 REST API 让 GPT 与 Gemini 共享同一套权威个人记忆。",
                    "knowledge_type": "architecture",
                    "core_concepts": ["MCP Server", "统一记忆底座", "SQLite WAL"],
                    "key_facts": ["SQLite 保存结构化记忆与版本快照"],
                    "key_methods": ["为所有写入操作保留可撤销修订历史"],
                    "prerequisites": ["SQLite WAL 写入架构"],
                    "related_topics": ["Obsidian Vault"],
                    "applicable_scenarios": "多 AI 客户端协同学习与开发",
                    "limitations": "需确保本地服务仅绑定回环地址",
                    "potential_contradictions": [],
                    "open_questions": ["如何跨设备加密同步 Vault？"],
                    "source_citations": ["原文第 1 段"],
                    "ai_inferred_notes": ["建议搭配定期 3-2-1 加密备份提升安全性"],
                    "confidence": 0.82,
                },
                ensure_ascii=False,
            )
        elif "relation_identify" in prompt_text:
            content_json = json.dumps(
                {
                    "schema_version": "2.0",
                    "relations": [
                        {
                            "target_knowledge_id": r1.knowledge.id,
                            "relation_type": "DEPENDS_ON",
                            "evidence": "跨 AI 并发读写记忆底座依赖于 SQLite WAL 写入架构保障数据一致性",
                            "confidence": 0.9,
                        }
                    ],
                },
                ensure_ascii=False,
            )
        elif "conflict_detect" in prompt_text:
            content_json = json.dumps({"schema_version": "2.0", "conflicts": []})
        else:
            content_json = json.dumps(
                {
                    "schema_version": "2.0",
                    "memories": [
                        {
                            "title": "偏好本地优先记忆架构",
                            "content": "用户重视本地 SQLite 权威数据与多 AI 客户端共享能力。",
                            "category": "preferences",
                            "confidence": 0.7,
                            "evidence_quote": "让 GPT 与 Gemini 共享同一套权威个人记忆",
                            "tags": ["architecture", "local-first"],
                        }
                    ],
                },
                ensure_ascii=False,
            )

        if "googleapis.com" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "candidates": [{"content": {"parts": [{"text": content_json}]}}],
                    "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 80, "totalTokenCount": 200},
                },
            )
        return httpx.Response(
            200,
            json={
                "model": "gpt-4.1",
                "choices": [{"message": {"content": content_json}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 80, "total_tokens": 200},
            },
        )

    transport = httpx.MockTransport(_mock_ai_handler)
    runtime.ai_registry.register(OpenAIProvider(runtime.credentials, transport=transport))
    runtime.ai_registry.register(GeminiProvider(runtime.credentials, transport=transport))
    switched = runtime.ai_gateway.switch_provider_model("openai", "gpt-4.1", actor="user")
    assert switched["current_model"] == "gpt-4.1"

    r3 = runtime.wiki.ingest_text(
        title="多模型记忆共享笔记",
        text="我们希望让 GPT 与 Gemini 通过 MCP Server 共享同一套权威个人记忆，并以 SQLite WAL 写入架构为底座。",
        use_ai=True,
        preferred_provider="gemini",
        extract_memories=True,
    )
    assert r3.extraction_mode == "ai_gemini"
    assert r3.knowledge.is_ai_inferred is True
    assert r3.knowledge.validation_status.value == "unverified"  # AI 知识绝不自封 verified
    assert "AI 推断补充" in r3.knowledge.content
    assert any(rel.relation_type == KnowledgeRelationType.DEPENDS_ON for rel in r3.relations_created)
    assert len(r3.candidate_memories) == 1
    assert r3.candidate_memories[0].verification_status == MemoryVerificationStatus.AI_INFERRED

    # 6. 验证 Inbox 批处理自动化
    inbox_file = runtime.vault.vault_dir / "00-Inbox" / "new_clip.md"
    inbox_file.write_text("# 自动化收件箱测试\n- 核心概念：**Inbox 流水线**\n- 方法：放入即整理。", encoding="utf-8")
    inbox_res = runtime.wiki.process_inbox(use_ai=False)
    assert inbox_res["processed_count"] == 1

    # 7. 验证知识图谱构建与最短路径
    snap = runtime.graph.build_graph(include_projects=True, include_memories=True, include_sources=True)
    assert snap.health.total_nodes >= 4
    assert snap.health.total_edges >= 2
    path = runtime.graph.find_shortest_path(r3.knowledge.id, r1.knowledge.id)
    assert path == [r3.knowledge.id, r1.knowledge.id]


def test_personal_knowledge_model_credibility_correction_approval_and_reviews(
    runtime: MemoryOSRuntime,
) -> None:
    """验证 Personal Knowledge Model 5 子模块、A/B/C/D 不可自动升级红线、纠错回滚、高敏审批与复盘。"""
    # 创建关联知识供纠错联动检查命中
    k_dep = runtime.knowledge.create_knowledge(
        title="个人技术栈与 Python 环境规范",
        content="当前主力开发语言为 Python 3.12 与 PySide6，用于构建本地桌面工作台。",
    )

    # 1. 创建 user_stated 核心记忆与 ai_inferred 推断记忆
    m_user = runtime.memories.create_memory(
        title="核心开发栈偏好",
        content="主力使用 Python 3.12 与 PySide6 构建本地优先工具。",
        category=MemoryCategory.PREFERENCES,
        verification_status=MemoryVerificationStatus.USER_STATED,
        confidence=0.98,
        tags=["python", "pyside6"],
        actor="user",
    )
    assert m_user.verification_grade == "A"

    m_ai = runtime.memories.create_memory(
        title="AI 推测的研究兴趣",
        content="近期持续关注知识图谱与多 Agent 协同记忆。",
        category=MemoryCategory.IDENTITY,
        verification_status=MemoryVerificationStatus.AI_INFERRED,
        confidence=0.95,  # C 级上限自动截断至 0.75
        is_ai_inferred=True,
        actor="llm_wiki",
    )
    assert m_ai.verification_grade == "C"
    assert m_ai.confidence <= 0.75

    # 2. 红线测试：AI 推断绝不能自动升级为 user_stated
    with pytest.raises(ValidationError):
        runtime.memories.update_memory(
            m_ai.memory_id,
            verification_status=MemoryVerificationStatus.USER_STATED,
            actor="mcp:codex",
        )
    with pytest.raises(PermissionDeniedError):
        runtime.memories.create_memory(
            content="试图伪造用户明确声明",
            category=MemoryCategory.DECISIONS,
            verification_status=MemoryVerificationStatus.USER_STATED,
            actor="mcp:gemini",
        )

    # 仅用户显式确认方可升级为 A 级
    confirmed = runtime.memories.confirm_memory(m_ai.memory_id, actor="user")
    assert confirmed.memory.verification_status == MemoryVerificationStatus.USER_STATED

    # 3. 高风险保护：外部 Agent 试图修改 user_stated 核心记忆 -> 转入待审批队列
    with pytest.raises(PermissionDeniedError) as exc_info:
        runtime.memories.update_memory(
            m_user.memory_id,
            content="主力切换为 Java Spring Boot",
            change_reason="Agent 猜测变更",
            queue_approval_if_protected=True,
            actor="mcp:codex",
        )
    assert "待审批队列" in str(exc_info.value)
    approvals = runtime.memories.list_pending_approvals(status="pending")
    assert len(approvals) == 1
    # 用户拒绝该高风险修改 -> 原记忆保持不变
    decided = runtime.memories.decide_approval(
        approvals[0].id, decision="rejected", note="并非事实，保持 Python 栈", actor="user"
    )
    assert decided.status == "rejected"
    assert "Python 3.12" in (runtime.memories.get_memory(m_user.memory_id).content)  # type: ignore[union-attr]

    # 4. 记忆纠错联动检查 + 修订版本回滚
    upd = runtime.memories.update_memory(
        m_user.memory_id,
        content="主力使用 Python 3.12、PySide6 与 Obsidian 构建 Personal Memory OS 2.0。",
        change_reason="补充 Obsidian 知识表达层偏好",
        explicit_user_confirmation=True,
        actor="user",
    )
    assert upd.revision_number == 2
    assert upd.impact is not None
    assert any(item["id"] == k_dep.id for item in upd.impact.impacted_knowledge)

    # 回滚到版本 1
    rolled = runtime.memories.rollback_memory(m_user.memory_id, 1, actor="user")
    assert "Obsidian" not in rolled.memory.content
    assert len(runtime.memories.list_revisions(m_user.memory_id)) == 3

    # 5. 合并重复记忆 + 过期标记 + 追溯来源
    m_dup = runtime.memories.create_memory(
        title="PySide6 桌面偏好副本",
        content="偏好使用 PySide6 作为 Windows 桌面端界面框架。",
        category=MemoryCategory.PREFERENCES,
        verification_status=MemoryVerificationStatus.SOURCE_BACKED,
        source_id="src-manual-01",
        actor="user",
    )
    merged = runtime.memories.merge_memories(
        primary_id=m_user.memory_id,
        duplicate_ids=[m_dup.memory_id],
        actor="user",
    )
    assert m_dup.memory_id in merged.memory.related_memory_ids
    dup_after = runtime.memories.get_memory(m_dup.memory_id)
    assert dup_after is not None and dup_after.expiration_status == MemoryExpirationStatus.MERGED

    prov = runtime.memories.trace_provenance(m_user.memory_id)
    assert len(prov.revisions) >= 4

    # 6. 每日总结 / 每周复盘 + 自动化规则运行
    daily = runtime.reviews.generate_daily_summary(actor="test")
    weekly = runtime.reviews.generate_weekly_review(actor="test")
    assert "每日总结" in daily.summary_markdown
    assert "每周复盘" in weekly.summary_markdown
    vpath = runtime.vault.write_review_note(daily)
    assert (runtime.vault.vault_dir / vpath).is_file()

    tick = runtime.automation.run_due_rules(force_all=False, actor="test_auto")
    assert len(tick.failed_rules) == 0
    assert "rule-vault-sync" in tick.skipped_rules
    assert "rule-vault-sync" not in tick.executed_rules
    # 原有本机接口仍可显式使用，后台巡检不得擅自执行旧镜像计划。
    rule = next(r for r in runtime.automation.list_rules() if r.rule_id == "rule-vault-sync")
    manual = runtime.automation.run_rule(rule, actor="user")
    assert "exported_memories" in manual and "conflicts_detected" in manual
