"""统一业务分类（Facet/Scope）、AI 精简检索与 MCP 只读资源专项测试。"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app.core.facets import AssetFacet, AssetScope, classify_asset_facet, compute_asset_taxonomy
from app.core.models import AssetType, ImportMode, ProjectOrigin, ValidationStatus
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.views.assets import AssetsView
from app.mcp.permissions import MCPPermissionLevel
from app.mcp.server import create_mcp_server
from app.mcp.tools import PMOSMCPTools
from app.memory.models import MemoryCategory, MemoryVerificationStatus


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _seed_diverse_assets(runtime, tmp_path: Path) -> dict[str, str]:
    """构造覆盖核心精选与大宗 PPT 索引库的测试数据集。"""
    p_core = runtime.projects.create_project(
        name="自建三维与科研视觉",
        description="核心视觉与技能项目",
        project_type="visual_assets",
        origin=ProjectOrigin.LOCAL,
    )
    p_bulk = runtime.projects.create_project(
        name="百度网盘PPT素材",
        description="大宗外部模板归档",
        project_type="visual_assets",
        origin=ProjectOrigin.LOCAL,
    )

    f_svg_mis = tmp_path / "wrongly_typed.svg"
    f_svg_mis.write_text("<svg xmlns='http://www.w3.org/2000/svg'><circle r='5'/></svg>", encoding="utf-8")
    a_svg = runtime.assets.import_file(
        f_svg_mis,
        project_id=p_core.id,
        asset_type=AssetType.IMAGE,  # 故意错标为 image，验证自动纠偏为 svg
        description="错标为 image 的 SVG 矢量图标，用于测试自动纠偏。",
        usage_instructions="直接引用 SVG 路径",
        tags=["矢量图标", "UI素材"],
        import_mode=ImportMode.MANAGED_COPY,
        validation_status=ValidationStatus.VERIFIED,
        reusability_score=92.0,
    ).asset

    f_paper = tmp_path / "scatter_legend.png"
    f_paper.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    a_paper = runtime.assets.import_file(
        f_paper,
        project_id=p_core.id,
        asset_type=AssetType.IMAGE,
        description="多指标散点回归科研论文图例模板。",
        usage_instructions="按数据选图参考",
        tags=["论文图例库", "散点与回归"],
        import_mode=ImportMode.MANAGED_COPY,
        validation_status=ValidationStatus.VERIFIED,
        reusability_score=88.0,
    ).asset

    f_skill = tmp_path / "SKILL.md"
    f_skill.write_text("# My Skill\n解决自动化排版问题\n", encoding="utf-8")
    a_skill = runtime.assets.import_file(
        f_skill,
        project_id=p_core.id,
        asset_type=AssetType.AGENT_WORKFLOW,
        description="自动化排版与论文图例生成技能。",
        usage_instructions="在对话中触发 SKILL.md",
        tags=["自建Skill", "论文排版"],
        import_mode=ImportMode.MANAGED_COPY,
        validation_status=ValidationStatus.VERIFIED,
        reusability_score=95.0,
    ).asset

    f_ppt = tmp_path / "国潮商务汇报.pptx"
    f_ppt.write_bytes(b"PK\x03\x04ppt_mock_content")
    a_ppt = runtime.assets.import_file(
        f_ppt,
        project_id=p_bulk.id,
        asset_type=AssetType.DOCUMENT,
        description="国潮鎏金风商务汇报 PPT 模板，包含目录与时间轴页面。",
        usage_instructions="仅在需要 PPT 模板时按 scope=ppt_library 检索",
        tags=["百度网盘PPT素材", "国潮风PPT", "PPT模板"],
        import_mode=ImportMode.MANAGED_COPY,
        validation_status=ValidationStatus.CANDIDATE,
        reusability_score=65.0,
    ).asset

    # 额外写入一条合法 user_stated 记忆与一条含明文密钥特征拦截测试数据
    runtime.memories.create_memory(
        title="审美与交互偏好",
        content="偏爱清爽浅底与自然中文表达，避免无意义长篇大论。",
        category=MemoryCategory.PREFERENCES,
        verification_status=MemoryVerificationStatus.USER_STATED,
        explicit_user_confirmation=True,
    )

    return {
        "core_project_id": p_core.id,
        "bulk_project_id": p_bulk.id,
        "svg_id": a_svg.id,
        "paper_id": a_paper.id,
        "skill_id": a_skill.id,
        "ppt_id": a_ppt.id,
    }


def test_facet_classification_and_taxonomy_split(runtime, tmp_path: Path) -> None:
    ids = _seed_diverse_assets(runtime, tmp_path)

    # 1. 验证 SVG 错标纠偏与论文图例独立拆分
    assert classify_asset_facet(AssetType.IMAGE, "wrongly_typed.svg", "", []) == AssetFacet.SVG
    assert classify_asset_facet(AssetType.IMAGE, "scatter_legend.png", "", ["论文图例库"]) == AssetFacet.PAPER_CHART
    assert classify_asset_facet(AssetType.AGENT_WORKFLOW, "SKILL.md", "", []) == AssetFacet.SKILL_CODE

    tax = compute_asset_taxonomy(runtime.db, scope=AssetScope.ALL)
    assert tax["total_assets"] == 4
    assert tax["scope_counts"] == {"curated": 3, "ppt_library": 1, "all": 4}
    assert tax["facets_by_scope"]["curated"]["svg"] == 1
    assert tax["facets_by_scope"]["curated"]["paper_chart"] == 1
    assert tax["facets_by_scope"]["curated"]["skill_code"] == 1
    assert tax["facets_by_scope"]["ppt_library"]["slides"] == 1
    assert ids["ppt_id"]


def test_mcp_search_views_scope_hint_and_resources(runtime, tmp_path: Path) -> None:
    ids = _seed_diverse_assets(runtime, tmp_path)
    tools = PMOSMCPTools(
        runtime,
        permission_level=MCPPermissionLevel.METADATA_UPDATE,
        client_name="ai_caller",
    )

    # 1. 默认 scope='curated' + view='index' 不会混入大宗 PPT 模板，且大幅精简字段
    curated_res = tools.search_assets(limit=20)
    assert curated_res["view"] == "index"
    assert curated_res["scope"] == "curated"
    assert curated_res["total_count"] == 3
    curated_ids = {item["asset_id"] for item in curated_res["items"]}
    assert ids["ppt_id"] not in curated_ids
    assert ids["svg_id"] in curated_ids

    # 2. curated 查不到 PPT 模板时，智能 hint 主动提示 ppt_library 命中数
    miss_res = tools.search_assets(query="国潮鎏金风")
    assert miss_res["total_count"] == 0
    assert "ppt_library" in miss_res["hint"]

    # 3. 显式 scope='ppt_library' 可精准命中，且 index 模式体积显著低于 full
    ppt_index = tools.search_assets(query="国潮", scope="ppt_library", view="index", limit=10)
    ppt_full = tools.search_assets(query="国潮", scope="ppt_library", view="full", limit=10)
    assert ppt_index["total_count"] == 1
    assert ppt_index["items"][0]["asset_id"] == ids["ppt_id"]
    assert len(json.dumps(ppt_index["items"], ensure_ascii=False)) < len(
        json.dumps(ppt_full["items"], ensure_ascii=False)
    )

    # 4. view='counts' 不返回 items，仅返回分面计数
    counts_res = tools.search_assets(scope="all", view="counts")
    assert counts_res["total_count"] == 4
    assert counts_res["items"] == []
    assert counts_res["facet_counts"]["svg"] == 1

    # 5. exact_id 自动穿透 scope='curated' 命中 ppt_library 资产
    exact_res = tools.search_assets(exact_id=ids["ppt_id"])
    assert exact_res["total_count"] == 1
    assert exact_res["scope"] == "all"

    # 6. 验证 FastMCP 5 类只读 Resources 可正常读取，且 READ 权限不再暴露写工具（仅 20 个只读工具）
    mcp_server, _ = create_mcp_server(runtime, permission_level=MCPPermissionLevel.READ)
    registered_tools = asyncio.run(mcp_server.list_tools())
    assert len(registered_tools) == 20
    assert all(t.name not in {"register_asset", "scan_source", "sync_notion", "memory_create"} for t in registered_tools)
    admin_server, _ = create_mcp_server(runtime, permission_level=MCPPermissionLevel.ADMIN)
    assert len(asyncio.run(admin_server.list_tools())) == 39

    resources = asyncio.run(mcp_server.list_resources())
    uris = {str(r.uri) for r in resources}
    assert uris == {
        "pmos://guide",
        "pmos://taxonomy",
        "pmos://profile/brief",
        "pmos://projects/active",
        "pmos://skills",
    }

    guide_content = asyncio.run(mcp_server.read_resource("pmos://guide"))
    assert "AI_AGENT_PLAYBOOK" in guide_content[0].content or "Project Memory OS" in guide_content[0].content

    taxonomy_content = asyncio.run(mcp_server.read_resource("pmos://taxonomy"))
    taxonomy_json = json.loads(taxonomy_content[0].content)
    assert taxonomy_json["total_assets"] == 4

    profile_content = asyncio.run(mcp_server.read_resource("pmos://profile/brief"))
    profile_json = json.loads(profile_content[0].content)
    assert profile_json["total_confirmed_memories"] == 1


def test_desktop_assets_view_scoped_facets_and_pagination(runtime, tmp_path: Path, qapp) -> None:
    ids = _seed_diverse_assets(runtime, tmp_path)
    bridge = DesktopServiceBridge(runtime)
    view = AssetsView(bridge)
    view.refresh_data()
    qapp.processEvents()

    # 默认聚焦核心精选（3 条），左侧分类列表包含「全部大类」+ 9 大分类 = 10 项
    assert view.assets_table.rowCount() == 3
    assert view.facet_list.count() == 10
    assert "核心精选 (3)" in view.btn_scope_curated.text()
    assert "PPT 索引库" in view.btn_scope_ppt.text()

    # 切换到 PPT 索引库
    view.btn_scope_ppt.click()
    qapp.processEvents()
    assert view.assets_table.rowCount() == 1
    assert view.assets_table.item(0, 0).text() == "国潮商务汇报.pptx"

    # 切回全部，并点击左侧「科研与论文图例」大类
    view.btn_scope_all.click()
    qapp.processEvents()
    assert view.assets_table.rowCount() == 4

    for idx in range(view.facet_list.count()):
        item = view.facet_list.item(idx)
        if item and item.data(Qt.ItemDataRole.UserRole) == "paper_chart":
            view._on_facet_item_clicked(item)
            break
    qapp.processEvents()
    assert view.assets_table.rowCount() == 1
    assert view.assets_table.item(0, 0).text() == "scatter_legend.png"

    # 复制给 AI 引用按钮可用并输出标准引用串
    assert view.btn_copy_ai_ref.isEnabled()
    view._copy_ai_reference()
    clip_text = qapp.clipboard().text()
    assert ids["paper_id"] in clip_text
    assert "科研与论文图例" in clip_text
