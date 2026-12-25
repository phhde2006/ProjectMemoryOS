"""Milestone 5 测试：MCP Server 协议、4 级权限与双独立客户端并发验收（规范第 12、18 节）。"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.core.config import ConfigManager
from app.core.container import MemoryOSRuntime
from app.core.exceptions import PermissionDeniedError, SecurityPolicyError
from app.mcp.permissions import (
    FORBIDDEN_DESTRUCTIVE_KEYWORDS,
    MCPPermissionLevel,
    TOOL_REQUIRED_PERMISSION,
)
from app.mcp.server import create_mcp_server
from app.mcp.tools import PMOSMCPTools
from tests.conftest import PROJECT_ROOT


def test_mcp_exposes_all_19_tools_and_no_destructive_operations(runtime: MemoryOSRuntime) -> None:
    """校验 FastMCP 注册的全部 19 个规范工具与 Schema 完整性，并确保无破坏性删除工具。"""
    mcp_server, _ = create_mcp_server(runtime, permission_level=MCPPermissionLevel.ADMIN)
    registered = asyncio.run(mcp_server.list_tools())
    names = {tool.name for tool in registered}

    assert names == set(TOOL_REQUIRED_PERMISSION.keys())
    assert len(names) == 39

    for tool in registered:
        lower_name = tool.name.lower()
        for forbidden in FORBIDDEN_DESTRUCTIVE_KEYWORDS:
            assert forbidden not in lower_name, f"禁止暴露破坏性 MCP 工具: {tool.name}"
        assert tool.inputSchema is not None
        assert tool.description


def test_mcp_four_tier_permission_enforcement(
    runtime: MemoryOSRuntime, sample_workspace: dict[str, Path]
) -> None:
    """验证 Read / Candidate Submission / Metadata Update / Admin 四级显式权限边界。"""
    src = runtime.sources.register_directory(sample_workspace["root"])

    read_client = PMOSMCPTools(runtime, permission_level="read", client_name="readonly_agent")
    submit_client = PMOSMCPTools(runtime, permission_level="candidate_submission", client_name="codex")
    meta_client = PMOSMCPTools(runtime, permission_level="metadata_update", client_name="opencode")
    admin_client = PMOSMCPTools(runtime, permission_level="admin", client_name="antigravity")

    # 1. Read 客户端：允许检索，拒绝提交、元数据修改与扫描
    assert read_client.list_registered_sources()["total_count"] == 1
    with pytest.raises(PermissionDeniedError):
        read_client.register_asset(name="test.py", content="print(1)")
    with pytest.raises(PermissionDeniedError):
        read_client.scan_source(source_id=src.id)

    # 2. Candidate Submission 客户端：允许提交候选资产与验证，拒绝修改元数据与触发扫描
    reg = submit_client.register_asset(
        name="helper_retry.py",
        content="def retry(): return True\n",
        asset_type="reusable_component",
        description="指数退避重试工具",
        reusability_score=85.0,
        tags=["retry", "python"],
    )
    asset_id = reg["asset"]["id"]
    assert reg["asset"]["validation_status"] == "candidate"  # 绝不自封 verified
    with pytest.raises(PermissionDeniedError):
        submit_client.update_asset_metadata(asset_id=asset_id, description="试图越权修改")
    with pytest.raises(PermissionDeniedError):
        submit_client.scan_source(source_id=src.id)

    # 3. Metadata Update 客户端：允许修改元数据，拒绝触发后台扫描
    updated = meta_client.update_asset_metadata(
        asset_id=asset_id,
        usage_instructions="from helper_retry import retry",
        add_tags=["stable"],
    )
    assert updated["usage_instructions"] == "from helper_retry import retry"
    with pytest.raises(PermissionDeniedError):
        meta_client.scan_source(source_id=src.id)

    # 4. Admin 客户端：允许异步触发扫描并立即返回 job_id
    scan_res = admin_client.scan_source(source_id=src.id, incremental=False)
    assert "job_id" in scan_res
    job_info = read_client.get_job_status(job_id=scan_res["job_id"])
    assert job_info["id"] == scan_res["job_id"]

    # 审计日志应完整记录越权拦截事件
    denied_logs = runtime.audit.list_logs(action="mcp.permission_denied")
    assert len(denied_logs) >= 4


def test_mcp_blocks_sensitive_content_and_keeps_ai_knowledge_unverified(
    runtime: MemoryOSRuntime,
) -> None:
    """验证 MCP 提交入口同样执行敏感密钥拦截，且 AI 知识绝不自动标为 verified。"""
    client = PMOSMCPTools(runtime, permission_level="candidate_submission", client_name="codex")

    with pytest.raises(SecurityPolicyError):
        client.register_asset(
            name="aws_key.txt",
            content="AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE\n",
        )

    with pytest.raises(SecurityPolicyError):
        client.register_knowledge(
            title="泄露的私钥笔记",
            content="-----BEGIN " "RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA...",
        )

    know = client.register_knowledge(
        title="SQLite WAL 跨进程写入经验",
        content="使用 BEGIN IMMEDIATE 搭配 busy_timeout 可显著降低多进程写锁冲突。",
        applicable_conditions="Windows 11 本地多客户端共享 SQLite",
        limitations="不适用于跨网络共享文件系统（SMB/NFS）",
    )
    assert know["validation_status"] == "unverified"


def test_two_independent_clients_shared_db_submission_and_retrieval(
    isolated_env: dict[str, str],
) -> None:
    """Milestone 5 核心验收：
    1) 两个独立客户端实例（Codex + Gemini）共享同一本地 SQLite 与 CAS 数据库；
    2) 客户端 A（Codex）提交候选资产、验证证据与知识；
    3) 客户端 B（Gemini）立即检索、读取详情、复用指南与项目上下文；
    4) 并发读写压测不破坏数据库完整性。
    """
    cfg_a = ConfigManager.load(project_root=PROJECT_ROOT, env=isolated_env)
    cfg_b = ConfigManager.load(project_root=PROJECT_ROOT, env=isolated_env)

    with (
        MemoryOSRuntime(cfg_a, logger_name=f"pmos.codex.{uuid.uuid4().hex[:6]}") as rt_codex,
        MemoryOSRuntime(cfg_b, logger_name=f"pmos.gemini.{uuid.uuid4().hex[:6]}") as rt_gemini,
    ):
        codex = PMOSMCPTools(rt_codex, permission_level="metadata_update", client_name="codex")
        gemini = PMOSMCPTools(rt_gemini, permission_level="candidate_submission", client_name="gemini")

        # Codex 创建项目上下文并提交候选资产
        proj_ctx = codex.create_project_context(
            project_name="跨客户端共享视觉工坊",
            description="测试 Codex 与 Gemini 协同沉淀资产",
            project_type="visual_pipeline",
            tech_stack=["Python", "Blender", "SVG"],
        )
        project_id = proj_ctx["project"]["id"]
        assert proj_ctx["created_new_project"] is True
        assert proj_ctx["session_id"]

        reg = codex.register_asset(
            name="高质量国风渐变SVG模板.svg",
            asset_type="svg",
            project_id=project_id,
            content='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><circle cx="50" cy="50" r="40"/></svg>',
            description="可直接复用的非遗海报矢量渐变装饰模板",
            usage_instructions="直接嵌入 HTML 或 PPT 封面作为矢量背景图层",
            tags=["svg", "国风", "海报模板"],
            reusability_score=88.0,
        )
        asset_id = reg["asset"]["id"]
        version_id = reg["version"]["id"]

        # Codex 给自己刚提交的版本提交 passed 仅记为受限报告（防自证），不能直接自封 verified
        self_val = codex.record_validation(
            asset_id=asset_id,
            asset_version_id=version_id,
            expected_content_hash=reg["version"]["content_hash"],
            validation_type="rendered_image",
            result="passed",
            details="自测提交记录",
        )
        assert self_val["self_attestation_restricted"] is True
        assert self_val["computed_status"] == "partially_verified"

        # 独立验证客户端 Gemini 绑定精确版本与内容哈希独立复验后，方升格为 verified
        val = gemini.record_validation(
            asset_id=asset_id,
            asset_version_id=version_id,
            expected_content_hash=reg["version"]["content_hash"],
            validation_type="rendered_image",
            result="passed",
            details="已在 Chromium 与 PowerPoint 中无锯齿矢量渲染通过",
        )
        assert val["self_attestation_restricted"] is False
        assert val["computed_status"] == "verified"

        codex.register_knowledge(
            title="SVG 导入 PPT 清晰度最佳实践",
            content="避免使用非标准 CSS filter，使用纯 linearGradient 可确保 Office 矢量保真。",
            source_project_id=project_id,
            source_asset_ids=[asset_id],
            applicable_conditions="PowerPoint 2019+ 与 WPS",
        )

        # Gemini 独立实例立刻检索并完整取回 Codex 提交的资产、复用指南与知识上下文
        found = gemini.search_assets(query="国风渐变", validation_status="verified")
        assert found["total_count"] == 1
        assert found["items"][0]["asset_id"] == asset_id

        reusable = gemini.find_reusable_components(
            query="海报矢量", min_reusability_score=80.0, verified_only=True
        )
        assert reusable["total_count"] == 1
        assert reusable["items"][0]["asset_id"] == asset_id

        guide = gemini.get_asset_usage_guide(asset_id=asset_id)
        assert guide["validation_status"] == "verified"
        assert len(guide["validation_evidences"]) == 2
        assert len(guide["linked_knowledge"]) == 1

        kctx = gemini.get_knowledge_context(topic="PPT", project_id=project_id)
        assert kctx["total_count"] == 1
        assert kctx["referenced_assets"][0]["asset_id"] == asset_id

        g_proj_ctx = gemini.get_project_context(project_id=project_id)
        assert g_proj_ctx["verified_asset_count"] == 1

        # 双客户端多线程并发混合读写压测（各提交 10 条资产 + 并发检索，确保无锁崩与零损坏）
        def _worker_submit(client_tools: PMOSMCPTools, prefix: str, idx: int) -> str:
            res = client_tools.register_asset(
                name=f"{prefix}_concurrent_asset_{idx}.py",
                asset_type="script",
                project_id=project_id,
                content=f"# concurrent payload {prefix}-{idx}\nVALUE = {idx}\n",
                description=f"并发写入校验资产 {prefix}-{idx}",
                tags=["concurrent", prefix],
            )
            # 穿插读取验证 WAL 并发读写安全
            _ = client_tools.list_recent_assets(limit=5, project_id=project_id)
            return res["asset"]["id"]

        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = []
            for i in range(10):
                futures.append(pool.submit(_worker_submit, codex, "codex", i))
                futures.append(pool.submit(_worker_submit, gemini, "gemini", i))
            created_ids = [f.result() for f in futures]

        assert len(set(created_ids)) == 20
        all_assets = rt_gemini.assets.list_assets(project_id=project_id, limit=100)
        assert len(all_assets) == 21  # 1 + 20

        # 校验 SQLite 物理数据库完整性
        integrity = rt_codex.db.query_one("PRAGMA integrity_check")
        assert integrity is not None and integrity[0] == "ok"


def test_real_stdio_mcp_subprocess_handshake_and_tool_call(
    isolated_env: dict[str, str],
) -> None:
    """端到端协议实测：使用官方 MCP stdio 客户端真正拉起 scripts/run_mcp.py 子进程通信。"""

    async def _run_stdio_session() -> None:
        env = dict(os.environ)
        env.update(isolated_env)
        env["PYTHONIOENCODING"] = "utf-8"

        server_params = StdioServerParameters(
            command=sys.executable,
            args=[
                str(PROJECT_ROOT / "scripts" / "run_mcp.py"),
                "--transport",
                "stdio",
                "--client-name",
                "stdio_e2e_client",
                "--permission-level",
                "candidate_submission",
            ],
            env=env,
        )

        async with stdio_client(server_params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()

                tools_resp = await session.list_tools()
                tool_names = {t.name for t in tools_resp.tools}
                # P1-05：candidate_submission 权限真实过滤暴露列表（仅 31 个可用工具，不暴露 admin/metadata_update 写入口）
                assert len(tool_names) == 31
                assert "register_asset" in tool_names
                assert "search_assets" in tool_names
                assert "memory_search" in tool_names
                assert "memory_create" in tool_names
                assert "weekly_review" in tool_names
                assert "scan_source" not in tool_names
                assert "sync_notion" not in tool_names

                # 通过真实 JSON-RPC 调用 register_asset 提交资产
                reg_call = await session.call_tool(
                    "register_asset",
                    arguments={
                        "name": "stdio协议实测资产.md",
                        "asset_type": "document",
                        "content": "# MCP Stdio E2E\n通过真实子进程 JSON-RPC 写入并落库。",
                        "description": "MCP stdio 真实通信验收样例",
                        "tags": ["mcp", "stdio"],
                    },
                )
                assert not reg_call.isError
                reg_payload = json.loads(reg_call.content[0].text)
                asset_id = reg_payload["asset"]["id"]

                # 再通过真实 JSON-RPC 调用 search_assets 召回
                search_call = await session.call_tool(
                    "search_assets",
                    arguments={"query": "stdio 真实通信"},
                )
                assert not search_call.isError
                search_payload = json.loads(search_call.content[0].text)
                assert search_payload["total_count"] >= 1
                assert search_payload["items"][0]["asset_id"] == asset_id

                # 越权调用 admin 工具 scan_source 必须返回 isError=True
                denied_call = await session.call_tool("scan_source", arguments={})
                assert denied_call.isError

    asyncio.run(_run_stdio_session())
