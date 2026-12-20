"""Project Memory OS 2.0 Phase 4 测试：Notion 受控双向同步与 PySide6 2.0 桌面工作台。"""

from __future__ import annotations

import json
import os
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import httpx
import pytest
from PySide6.QtWidgets import QApplication

from app.classification.knowledge_manager import KnowledgeRelationType
from app.core.container import MemoryOSRuntime
from app.desktop.main_window import ProjectMemoryMainWindow
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.views.agent_mcp import AgentMCPCenterView
from app.desktop.views.knowledge_graph import KnowledgeGraphView
from app.desktop.views.memories import PersonalMemoryView
from app.memory.models import MemoryCategory, MemoryVerificationStatus
from app.notion.client import NotionAPIClient
from app.notion.schemas import NotionEntityType
from app.notion.sync_engine import NotionSyncEngine


class _BidirectionalNotionMock:
    """支持 database query + page CRUD 的进程内模拟 Notion API v1 服务端。"""

    def __init__(self) -> None:
        self.db_counter = 0
        self.page_counter = 0
        self.databases: dict[str, dict[str, Any]] = {}
        self.pages: dict[str, dict[str, Any]] = {}
        self.pages_by_db: dict[str, list[str]] = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        if not request.headers.get("Authorization", "").startswith("Bearer ntn_"):
            return httpx.Response(401, json={"message": "Unauthorized"})
        path = request.url.path
        body = json.loads(request.content.decode("utf-8")) if request.content else {}

        if request.method == "POST" and path.endswith("/databases"):
            self.db_counter += 1
            db_id = f"db-bi-{self.db_counter:04d}"
            self.databases[db_id] = {"id": db_id, "object": "database"}
            self.pages_by_db[db_id] = []
            return httpx.Response(200, json=self.databases[db_id])

        if request.method == "POST" and path.endswith("/query"):
            db_id = path.split("/databases/", 1)[1].split("/query", 1)[0]
            results = [self.pages[pid] for pid in self.pages_by_db.get(db_id, []) if pid in self.pages]
            return httpx.Response(200, json={"results": results, "has_more": False})

        if request.method == "POST" and path.endswith("/pages"):
            self.page_counter += 1
            pid = f"page-bi-{self.page_counter:04d}"
            db_id = str((body.get("parent") or {}).get("database_id") or "")
            page = {
                "id": pid,
                "object": "page",
                "parent": body.get("parent", {}),
                "properties": body.get("properties", {}),
                "last_edited_time": f"2026-12-16T10:00:{self.page_counter:02d}.000Z",
            }
            self.pages[pid] = page
            self.pages_by_db.setdefault(db_id, []).append(pid)
            return httpx.Response(200, json=page)

        if request.method == "GET" and "/pages/" in path:
            pid = path.rsplit("/pages/", 1)[-1]
            return httpx.Response(200, json=self.pages[pid]) if pid in self.pages else httpx.Response(404, json={})

        if request.method == "PATCH" and "/pages/" in path:
            pid = path.rsplit("/pages/", 1)[-1]
            page = self.pages.get(pid)
            if page is None:
                return httpx.Response(404, json={})
            page["properties"] = body.get("properties", {})
            page["last_edited_time"] = "2026-12-16T12:00:00.000Z"
            return httpx.Response(200, json=page)

        return httpx.Response(404, json={"message": f"Unhandled {request.method} {path}"})


def test_notion_bidirectional_pull_conflict_detection_and_resolution(runtime: MemoryOSRuntime) -> None:
    """验证 Notion 双向拉取、冲突检测（不覆写本地权威）与人工裁决。"""
    runtime.credentials.set_credential("notion", "ntn_" "test_bidirectional_token_001")
    fake = _BidirectionalNotionMock()
    http_client = httpx.Client(transport=httpx.MockTransport(fake.handler))
    notion_client = NotionAPIClient(
        runtime.credentials,
        config=runtime.config.settings.notion,
        http_client=http_client,
        retry_backoff_seconds=0.01,
    )
    engine = NotionSyncEngine(
        runtime.db,
        notion_client,
        runtime.screener,
        runtime.audit,
        config=runtime.config.settings.notion,
    )

    proj = runtime.projects.create_project(name="双向同步验证项目", description="初始本地描述")
    know = runtime.knowledge.create_knowledge(
        title="Notion 双向同步原则",
        content="本地 SQLite 为权威源，远端仅在无冲突时合入。",
    )

    # 1. 首次推送建立 6 库与映射
    push_rep = engine.sync_all(parent_page_id="root-page-001")
    assert push_rep.synced_count >= 2

    # 2. 模拟用户在 Notion 远端编辑知识正文（本地未动） -> 应安全拉取合入 SQLite
    k_map = engine.list_mappings(entity_type=NotionEntityType.KNOWLEDGE)[0]
    remote_k_page = fake.pages[k_map.remote_page_id]
    remote_k_page["properties"]["Content"] = {
        "rich_text": [{"type": "text", "text": {"content": "在 Notion 远端补充了实践说明。"}, "plain_text": "在 Notion 远端补充了实践说明。"}]
    }
    remote_k_page["last_edited_time"] = "2026-12-16T11:15:00.000Z"

    pull1 = engine.pull_remote_changes()
    assert pull1.pulled_updated == 1
    assert pull1.conflicts_detected == 0
    refreshed_k = runtime.knowledge.get_knowledge(know.id)
    assert refreshed_k is not None and "远端补充了实践说明" in refreshed_k.content

    # 3. 模拟本地与远端同时修改项目描述 -> 必须标记 conflict 且保留本地权威数据
    runtime.projects.update_project(proj.id, description="本地最新权威描述")
    p_map = engine.list_mappings(entity_type=NotionEntityType.PROJECTS)[0]
    remote_p_page = fake.pages[p_map.remote_page_id]
    remote_p_page["properties"]["Description"] = {
        "rich_text": [{"type": "text", "text": {"content": "远端冲突描述"}, "plain_text": "远端冲突描述"}]
    }
    remote_p_page["last_edited_time"] = "2026-12-16T11:45:00.000Z"

    pull2 = engine.pull_remote_changes()
    assert pull2.conflicts_detected == 1
    assert runtime.projects.get_project(proj.id).description == "本地最新权威描述"  # type: ignore[union-attr]

    # 4. 人工裁决 keep_local -> 强制将本地权威推回远端并解除冲突
    resolved = engine.resolve_conflict(
        entity_type=NotionEntityType.PROJECTS,
        entity_id=proj.id,
        resolution="keep_local",
    )
    assert resolved["resolution"] == "keep_local"
    assert engine.list_mappings(entity_type=NotionEntityType.PROJECTS, sync_status="conflict") == []
    # Single-page resolution never touches the other database.
    assert remote_k_page["last_edited_time"] == "2026-12-16T11:15:00.000Z"
    assert refreshed_k.current_revision == 2

    from app.workbench.api import Host
    runtime.notion_sync = engine
    host = Host(runtime, debug_errors=True)
    host.call("open_session", body={"protocol": 1, "build": "test"})
    runtime.projects.update_project(proj.id, description="本机新版本")
    remote_p_page["properties"]["Description"] = {
        "rich_text": [{"type": "text", "text": {"content": "已核对的描述"}, "plain_text": "已核对的描述"}]
    }
    remote_p_page["last_edited_time"] = "2026-12-16T12:20:00.000Z"
    assert engine.pull_remote_changes().conflicts_detected == 1
    # An automatic second pull must retain the pending conflict.
    assert engine.pull_remote_changes().conflicts_detected == 1
    comparison = host.call("mirror_conflicts", q={"provider":"notion"})["data"]["items"][0]
    assert comparison["can_accept_remote"]
    assert comparison["changes"][0]["before"] == "本机新版本"
    action = dict(path={"conflict_id":comparison["id"]},rev=comparison["rev"],body={"resolution":"accept_remote"})
    assert host.call("resolve_mirror",**action)["status"] == 403
    ticket = host.call("resolve_mirror",approved=True,**action)
    assert ticket["status"] == 202
    job = runtime.jobs.run_job_now(ticket["data"]["job_id"])
    assert job.status == "completed",job.error_message
    assert runtime.projects.get_project(proj.id).description == "已核对的描述"
    assert remote_k_page["last_edited_time"] == "2026-12-16T11:15:00.000Z"


def test_desktop_v2_new_views_memories_graph_and_agent_mcp(runtime: MemoryOSRuntime) -> None:
    """验证 PySide6 2.0 新增的「个人记忆中心」「知识图谱」「Agent 与 MCP」与日志面板渲染运作。"""
    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)

    bridge = DesktopServiceBridge(runtime)
    bridge.create_memory(
        title="长期认知目标",
        content="建立跨 GPT 与 Gemini 的个人认知操作系统。",
        category=MemoryCategory.GOALS,
        verification_status=MemoryVerificationStatus.USER_STATED,
        confidence=0.98,
    )
    k1 = runtime.knowledge.create_knowledge(title="图谱节点 A", content="核心概念 A")
    k2 = runtime.knowledge.create_knowledge(title="图谱节点 B", content="核心概念 B")
    runtime.knowledge.link_knowledge(
        source_knowledge_id=k1.id,
        target_knowledge_id=k2.id,
        relation_type=KnowledgeRelationType.SUPPORTS,
        evidence="节点 A 为节点 B 提供实验支撑",
    )
    bridge.generate_daily_summary()

    window = ProjectMemoryMainWindow(bridge, enable_auto_refresh=False)
    window.show()
    app.processEvents()
    try:
        # 1. 个人记忆中心
        window.navigate_to("memories")
        app.processEvents()
        mem_view = window.views["memories"]
        assert isinstance(mem_view, PersonalMemoryView)
        assert mem_view.memory_table.rowCount() >= 1

        # 2. 交互式知识图谱画布
        window.navigate_to("graph")
        app.processEvents()
        g_view = window.views["graph"]
        assert isinstance(g_view, KnowledgeGraphView)
        assert g_view.edges_table.rowCount() >= 1
        assert len(g_view.scene.items()) > 0

        # 3. Agent · MCP · Vault · 复盘 · 自动化中心
        window.navigate_to("agents")
        app.processEvents()
        ag_view = window.views["agents"]
        assert isinstance(ag_view, AgentMCPCenterView)
        assert ag_view.mcp_tools_table.rowCount() == 39
        assert ag_view.reviews_table.rowCount() >= 1
        assert ag_view.rules_table.rowCount() >= 5
    finally:
        window.close()
