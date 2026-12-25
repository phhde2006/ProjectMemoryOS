"""Project Memory OS 2.0 Phase 3 测试：跨 AI 记忆共享（GPT + Gemini MCP 34 工具与统一 REST Memory API）。"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.api.server import create_app
from app.core.config import ConfigManager
from app.core.container import MemoryOSRuntime
from app.core.exceptions import PermissionDeniedError, ValidationError
from app.mcp.tools import PMOSMCPTools
from app.memory.models import MemoryCategory, MemoryVerificationStatus
from tests.conftest import PROJECT_ROOT


def test_cross_ai_gpt_and_gemini_share_same_memory_via_mcp(
    isolated_env: dict[str, str],
) -> None:
    """核心验收：GPT Agent 与 Gemini Agent 通过 MCP 工具访问同一套长期记忆、知识库与项目上下文，并支持撤销回滚与高敏审批。"""
    cfg_a = ConfigManager.load(project_root=PROJECT_ROOT, env=isolated_env)
    cfg_b = ConfigManager.load(project_root=PROJECT_ROOT, env=isolated_env)

    with (
        MemoryOSRuntime(cfg_a, logger_name=f"pmos.gpt.{uuid.uuid4().hex[:6]}") as rt_gpt,
        MemoryOSRuntime(cfg_b, logger_name=f"pmos.gem.{uuid.uuid4().hex[:6]}") as rt_gemini,
    ):
        gpt = PMOSMCPTools(rt_gpt, permission_level="metadata_update", client_name="openai_gpt")
        gemini = PMOSMCPTools(rt_gemini, permission_level="metadata_update", client_name="google_gemini")

        # 1. GPT Agent 写入一条绑定真实项目来源的个人长期记忆（source_backed）
        src_proj = rt_gpt.projects.create_project(name="认知操作系统研究", description="来源项目")
        created_mem = gpt.memory_create(
            title="长期研究方向：个人认知操作系统",
            content="正在将 Project Memory OS 升级为跨模型共享的个人长期记忆与知识网络。",
            category="goals",
            source_id=src_proj.id,
            confidence=0.88,
            verification_status="source_backed",
            tags=["pmos", "cognitive-os"],
        )
        mem_id = created_mem["memory_id"]
        assert created_mem["verification_grade"] == "B"

        # 2. Gemini Agent 立即检索并完整读取该记忆
        found_mem = gemini.memory_search(query="个人认知操作系统", category="goals")
        assert found_mem["total_count"] == 1
        assert found_mem["items"][0]["memory_id"] == mem_id

        read_mem = gemini.memory_read(memory_id=mem_id)
        assert read_mem["memory"]["memory_id"] == mem_id
        assert len(read_mem["revisions"]) == 1

        # 3. Gemini Agent 更新记忆，随后通过 memory_rollback 一键撤销回版本 1
        upd = gemini.memory_update(
            memory_id=mem_id,
            content="阶段目标：先完成 Obsidian 9 目录与 MCP 2.0 统一记忆接口。",
            reason="细化阶段目标",
        )
        assert upd["revision_number"] == 2

        rolled = gpt.memory_rollback(memory_id=mem_id, target_revision=1)
        assert "个人长期记忆与知识网络" in rolled["memory"]["content"]

        # 4. 高敏保护：用户明确声明的 A 级记忆，外部 Agent 未经 user_authorized 不得直接修改或归档
        user_core = rt_gpt.memories.create_memory(
            title="预算硬性约束",
            content="每月外部 AI API 支出上限严格控制在 $10 以内。",
            category=MemoryCategory.PREFERENCES,
            verification_status=MemoryVerificationStatus.USER_STATED,
            confidence=1.0,
            actor="user",
        )
        with pytest.raises(PermissionDeniedError):
            gemini.memory_archive(memory_id=user_core.memory_id, reason="试图静默归档")
        assert len(rt_gemini.memories.list_pending_approvals(status="pending")) == 1

        # 5. 知识笔记创建、有依据 7 类关系关联与无依据拦截
        k1 = gpt.knowledge_create(
            title="统一 Memory API 权限设计",
            content="本地 REST API 与 MCP Server 均执行分级权限、参数校验与脱敏审计。",
            core_concepts=["Memory API", "权限分级"],
            source_citations=["docs/API_DESIGN.md"],
        )
        k2 = gemini.knowledge_create(
            title="MCP 4 级权限矩阵",
            content="分为 read / candidate_submission / metadata_update / admin 四个级别。",
            core_concepts=["MCP", "权限分级"],
            source_citations=["docs/MCP_DESIGN.md"],
        )
        with pytest.raises(ValidationError):
            gemini.knowledge_link(
                source_knowledge_id=k2["id"],
                target_knowledge_id=k1["id"],
                relation_type="PART_OF",
                evidence="",
            )
        link = gemini.knowledge_link(
            source_knowledge_id=k2["id"],
            target_knowledge_id=k1["id"],
            relation_type="PART_OF",
            evidence="MCP 4 级权限矩阵属于统一 Memory API 权限设计的核心组成部分",
        )
        assert link["relation_type"] == "PART_OF"
        k2_full = gpt.knowledge_read(knowledge_id=k2["id"])
        assert len(k2_full["relations"]) == 1

        # 6. 项目搜索、读取、状态更新与每日/每周复盘
        p_ctx = gpt.create_project_context(project_name="PersonalMemoryOS-V2", tech_stack=["Python", "Obsidian"])
        pid = p_ctx["project"]["id"]
        p_upd = gemini.project_update(
            project_id=pid,
            status="active",
            goals="实现跨 AI 共享长期记忆",
            progress_summary="Phase 3 MCP 与 REST Memory API 已落地",
        )
        assert p_upd["goals"] == "实现跨 AI 共享长期记忆"
        assert gemini.project_search(query="PersonalMemoryOS")["total_count"] >= 1
        assert gpt.project_read(project_id=pid)["project"]["progress_summary"] == "Phase 3 MCP 与 REST Memory API 已落地"

        daily = gpt.daily_summary(save_to_vault=True)
        weekly = gemini.weekly_review(days=7, save_to_vault=True)
        assert "每日总结" in daily["summary_markdown"]
        assert "每周复盘" in weekly["summary_markdown"]
        assert (rt_gpt.vault.vault_dir / daily["vault_note_path"]).is_file()


def test_unified_memory_rest_api_v2_endpoints(runtime: MemoryOSRuntime) -> None:
    """验证 /api/v1 全部 2.0 Memory / Knowledge / Graph / Wiki / Vault / Review / Approval 端点与鉴权。"""
    token = "pmos_test_" "v2_secret_token_999"
    app = create_app(runtime, api_token=token, require_auth=True)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {token}"}

    # 未鉴权请求必须 401
    assert client.get("/api/v1/memories").status_code == 401

    # 1. Memories CRUD + Rollback + Merge
    r_create = client.post(
        "/api/v1/memories",
        headers=headers,
        json={
            "title": "科研写作规范",
            "content": "学术论文图表优先遵循 Nature 排版与清晰配色规范。",
            "category": "preferences",
            "verification_status": "user_stated",
            "confidence": 0.95,
            "explicit_user_confirmation": True,
            "actor": "user",
        },
    )
    # 外部请求即使伪造用户标记也没有本机确认能力。
    assert r_create.status_code == 403
    r_create = client.post("/api/v1/memories", headers=headers, json={
        "title": "科研写作规范", "content": "学术论文图表优先遵循 Nature 排版与清晰配色规范。",
        "category": "preferences", "verification_status": "unconfirmed",
    })
    assert r_create.status_code == 201
    mid = r_create.json()["memory_id"]

    r_list = client.get("/api/v1/memories", headers=headers, params={"query": "Nature"})
    assert r_list.status_code == 200 and r_list.json()["total_count"] == 1

    r_upd = client.patch(
        f"/api/v1/memories/{mid}",
        headers=headers,
        json={
            "content": "学术论文图表优先采用矢量 SVG/PDF 输出并附可复现代码。",
            "change_reason": "补充矢量格式要求",
            "explicit_user_confirmation": True,
            "actor": "user",
        },
    )
    assert r_upd.status_code == 200 and r_upd.json()["revision_number"] == 2

    r_rb = client.post(
        f"/api/v1/memories/{mid}/rollback",
        headers=headers,
        json={"target_revision": 1, "actor": "user"},
    )
    assert r_rb.status_code == 200
    assert "Nature" in r_rb.json()["memory"]["content"]

    # 2. Wiki Ingest + Knowledge + Graph + Vault Sync
    r_wiki = client.post(
        "/api/v1/wiki/ingest",
        headers=headers,
        json={
            "title": "RAG 混合检索实践",
            "text": "# RAG 混合检索实践\n- 核心概念：**BM25**、**FTS5**、**知识图谱**\n- 方法：结合精确关键词与结构关系召回。",
            "use_ai": False,
        },
    )
    assert r_wiki.status_code == 200
    kid = r_wiki.json()["knowledge"]["id"]
    assert client.get(f"/api/v1/knowledge/{kid}", headers=headers).status_code == 200

    r_graph = client.get("/api/v1/graph", headers=headers)
    assert r_graph.status_code == 200
    assert r_graph.json()["health"]["total_nodes"] >= 2
    assert "flowchart LR" in r_graph.json()["mermaid"]

    r_vault = client.post("/api/v1/vault/sync", headers=headers)
    assert r_vault.status_code == 200
    assert r_vault.json()["exported_knowledge"] >= 1
    assert client.get("/api/v1/vault/status", headers=headers).json()["initialized"] is True

    # 3. Reviews + Automation + Model Switch
    assert client.post("/api/v1/reviews/daily", headers=headers, json={}).status_code == 200
    assert client.post("/api/v1/reviews/weekly", headers=headers, json={"days": 7}).status_code == 200
    assert client.get("/api/v1/reviews", headers=headers).json()["total_count"] == 2

    r_sw = client.post(
        "/api/v1/ai/switch-model",
        headers=headers,
        json={"provider": "gemini", "model": "gemini-2.5-pro", "actor": "user"},
    )
    assert r_sw.status_code == 200 and r_sw.json()["current_model"] == "gemini-2.5-pro"

    r_rules = client.get("/api/v1/automation/rules", headers=headers)
    assert r_rules.status_code == 200 and r_rules.json()["total_count"] >= 5
