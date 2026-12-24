"""测试多维资产标签分类、手动贴删标签交互与 PMOS 服务端内置 Skill Hub。"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PySide6.QtWidgets import QApplication

from app.api.server import create_app
from app.core.exceptions import SecurityPolicyError
from app.core.models import AssetType, ImportMode, SearchQuery
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.views.assets import AssetsView
from app.mcp.permissions import MCPPermissionLevel
from app.mcp.server import create_mcp_server


@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    return app


def test_asset_categorized_tags_crud_search_and_catalog(runtime, tmp_path: Path) -> None:
    """验证资产多维分类标签解析、增删改、目录统计与精准检索。"""
    src = tmp_path / "fix_sqlite_lock.py"
    src.write_text("print('wal retry fix')\n", encoding="utf-8")

    imp = runtime.assets.import_file(
        src,
        asset_type=AssetType.SCRIPT,
        import_mode=ImportMode.MANAGED_COPY,
        description="SQLite 锁表修复脚本",
        tags=[
            "项目:ProjectMemoryOS",
            "类型:bug",
            "问题:SQLite锁表",
            "解法:WAL模式与重试",
            "主题:SQLite",
            "主力脚本",
        ],
    )
    aid = imp.asset.id
    tag_map = {(t.category, t.tag) for t in imp.asset.tags}
    assert ("project", "ProjectMemoryOS") in tag_map
    assert ("type", "bug") in tag_map
    assert ("issue", "SQLite锁表") in tag_map
    assert ("solution", "WAL模式与重试") in tag_map
    assert ("topic", "SQLite") in tag_map
    assert ("general", "主力脚本") in tag_map

    # 检索同时支持纯标签名与带分类精准筛选
    res_cat = runtime.search.search(
        SearchQuery(tags=["项目:ProjectMemoryOS", "类型:bug", "问题:SQLite锁表"])
    )
    assert res_cat.total_count == 1
    assert res_cat.items[0].asset_id == aid

    res_wrong_cat = runtime.search.search(SearchQuery(tags=["解法:SQLite锁表"]))
    assert res_wrong_cat.total_count == 0

    res_plain = runtime.search.search(SearchQuery(tags=["SQLite锁表"]))
    assert res_plain.total_count == 1

    # 增量移除与替换标签 + 审计追踪
    after_remove = runtime.assets.remove_tags(aid, ["问题:SQLite锁表", "主力脚本"], actor="tester")
    remaining = {(t.category, t.tag) for t in after_remove}
    assert ("issue", "SQLite锁表") not in remaining
    assert ("general", "主力脚本") not in remaining
    assert ("solution", "WAL模式与重试") in remaining

    catalog = runtime.assets.list_tag_catalog(category="solution")
    assert any(item["tag"] == "WAL模式与重试" and item["count"] == 1 for item in catalog)

    after_replace = runtime.assets.set_tags(
        aid,
        ["项目:ProjectMemoryOS", "type:排障"],
        actor="tester",
    )
    assert {(t.category, t.tag) for t in after_replace} == {
        ("project", "ProjectMemoryOS"),
        ("type", "排障"),
    }

    logs = runtime.audit.list_logs(target_id=aid, limit=20)
    actions = {log.action for log in logs}
    assert "asset.tags_remove" in actions
    assert "asset.tags_replace" in actions


def test_mcp_builtin_skills_prompts_and_tagging_protocol(runtime, tmp_path: Path) -> None:
    """验证 PMOS 服务端内置 Skill Hub（Resources + Prompts + instructions）及写入打标协议。"""
    mcp_server, tools = create_mcp_server(
        runtime,
        permission_level=MCPPermissionLevel.ADMIN,
        client_name="claude",
    )

    # 严格保持 39 工具契约
    assert len(asyncio.run(mcp_server.list_tools())) == 39

    # Server instructions 自动携带内置 Skill 与多维打标指引
    assert "pmos://skills" in (mcp_server.instructions or "")
    assert "类型:bug" in (mcp_server.instructions or "")

    # 静态资源含 pmos://skills，模板资源支持 pmos://skills/{skill_name}
    res_uris = {str(r.uri) for r in asyncio.run(mcp_server.list_resources())}
    assert "pmos://skills" in res_uris

    skills_idx = json.loads(asyncio.run(mcp_server.read_resource("pmos://skills"))[0].content)
    assert skills_idx["total_skills"] == 4
    skill_names = {s["name"] for s in skills_idx["skills"]}
    assert skill_names == {
        "tagging-and-writing",
        "asset-retrieval",
        "inbox-curator",
        "memory-steward",
    }

    tagging_md = asyncio.run(
        mcp_server.read_resource("pmos://skills/tagging-and-writing")
    )[0].content
    assert "项目:" in tagging_md and "解法:" in tagging_md

    # 原生 MCP Prompts（3 个）可正常列出与渲染
    prompts = asyncio.run(mcp_server.list_prompts())
    prompt_names = {p.name for p in prompts}
    assert prompt_names == {"pmos_log_bug_fix", "pmos_curate_inbox", "pmos_memory_review"}

    rendered = asyncio.run(
        mcp_server.get_prompt(
            "pmos_log_bug_fix",
            {"project_name": "ProjectMemoryOS", "bug_name": "锁表", "solution_name": "WAL重试"},
        )
    )
    assert "项目:ProjectMemoryOS" in rendered.messages[0].content.text
    assert "问题:锁表" in rendered.messages[0].content.text
    assert "解法:WAL重试" in rendered.messages[0].content.text

    # register_asset 无标签时返回 tagging_hint
    reg = tools.register_asset(
        name="no_tag_script.py",
        asset_type="script",
        content="print('hello')\n",
        source_location="scripts/no_tag_script.py",
    )
    assert "tagging_hint" in reg
    aid = reg["asset"]["id"]

    # update_asset_metadata 增量增删标签不覆盖已有标签，且敏感标签拦截
    upd1 = tools.update_asset_metadata(
        asset_id=aid,
        add_tags=["项目:ProjectMemoryOS", "类型:bug", "问题:字体缺失", "解法:回退微软雅黑"],
    )
    assert len(upd1["tags"]) == 4

    upd2 = tools.update_asset_metadata(
        asset_id=aid,
        add_tags=["主题:PySide6"],
        remove_tags=["问题:字体缺失"],
    )
    tag_pairs = {(t["category"], t["tag"]) for t in upd2["tags"]}
    assert ("topic", "PySide6") in tag_pairs
    assert ("solution", "回退微软雅黑") in tag_pairs
    assert ("issue", "字体缺失") not in tag_pairs

    with pytest.raises(SecurityPolicyError):
        fake_secret = "sk-ant-" + "api03-1234567890abcdef1234567890abcdef"
        tools.update_asset_metadata(
            asset_id=aid,
            add_tags=[fake_secret],
        )

    # knowledge_create 支持 tags 并合并进 core_concepts，空标签给提示
    k_empty = tools.knowledge_create(
        title="无标签排错",
        content="原始事实：现象记录",
        knowledge_type="troubleshooting",
        source_citations=["logs/app.log"],
    )
    assert "tagging_hint" in k_empty

    k_tagged = tools.knowledge_create(
        title="PMOS：SQLite 锁表排查与 WAL 重试",
        content="原始事实：并发写入触发 database is locked；解决方法：启用 WAL 与忙等待。",
        knowledge_type="troubleshooting",
        tags=["项目:ProjectMemoryOS", "类型:bug", "问题:SQLite锁表", "解法:WAL重试"],
        source_citations=["app/storage/database.py"],
    )
    assert "tagging_hint" not in k_tagged
    assert "项目:ProjectMemoryOS" in k_tagged["core_concepts"]
    assert "问题/Bug:SQLite锁表" in k_tagged["core_concepts"]
    assert "解决方法:WAL重试" in k_tagged["core_concepts"]

    # pmos://taxonomy 附带 tag_categories 与 tag_catalog
    tax = json.loads(asyncio.run(mcp_server.read_resource("pmos://taxonomy"))[0].content)
    assert "tag_categories" in tax and "tag_catalog" in tax
    assert any(t["tag"] == "ProjectMemoryOS" for t in tax["tag_catalog"]["project"])


def test_rest_api_and_desktop_manual_tagging(runtime, tmp_path: Path, qapp) -> None:
    """验证 REST API 标签端点与桌面端 AssetsView 手动贴标/快捷贴标/删除交互。"""
    src = tmp_path / "ui_demo.py"
    src.write_text("# ui demo\n", encoding="utf-8")
    aid = runtime.assets.import_file(
        src,
        asset_type=AssetType.SCRIPT,
        import_mode=ImportMode.MANAGED_COPY,
        description="桌面端标签交互测试",
    ).asset.id

    # 1. REST API 贴标、删标与标签目录查询
    app = create_app(runtime, require_auth=False)
    client = TestClient(app)
    r_add = client.post(
        f"/api/v1/assets/{aid}/tags",
        json={"add_tags": ["项目:DemoApp", "类型:bug", "问题:频谱卡顿", "解法:降频节流"]},
    )
    assert r_add.status_code == 200
    assert len(r_add.json()["tags"]) == 4

    r_cat = client.get("/api/v1/tags/catalog", params={"category": "issue"})
    assert r_cat.status_code == 200
    assert any(x["tag"] == "频谱卡顿" for x in r_cat.json()["items"])

    r_rm = client.post(
        f"/api/v1/assets/{aid}/tags",
        json={"remove_tags": ["问题:频谱卡顿"]},
    )
    assert r_rm.status_code == 200
    assert all(t["tag"] != "频谱卡顿" for t in r_rm.json()["tags"])

    # 2. PySide6 桌面端手动贴标、快捷贴标与删除标签
    bridge = DesktopServiceBridge(runtime)
    view = AssetsView(bridge)
    view.refresh_data()
    view.select_asset_by_id(aid)
    qapp.processEvents()

    view.inp_new_tag.setText("问题:首屏白屏，解法:延后初始化")
    view._add_tags_action()
    qapp.processEvents()

    after_add = runtime.assets.get_asset(aid)
    assert after_add is not None
    pairs = {(t.category, t.tag) for t in after_add.tags}
    assert ("issue", "首屏白屏") in pairs
    assert ("solution", "延后初始化") in pairs
    assert view._tag_chips_layout.count() == len(after_add.tags)

    # 快捷一键贴标
    view._quick_add_tag("主力模板", "type")
    qapp.processEvents()
    after_quick = runtime.assets.get_asset(aid)
    assert after_quick is not None
    assert ("type", "主力模板") in {(t.category, t.tag) for t in after_quick.tags}

    # 删除单个标签
    view._remove_tag_action("主力模板", "type")
    qapp.processEvents()
    after_del = runtime.assets.get_asset(aid)
    assert after_del is not None
    assert ("type", "主力模板") not in {(t.category, t.tag) for t in after_del.tags}
