"""资产权重评分（1~5 星）与态度评语端到端专项测试。"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from fastapi.testclient import TestClient
from PySide6.QtWidgets import QApplication

from app.api.server import create_app
from app.core.exceptions import PermissionDeniedError, SecurityPolicyError, ValidationError
from app.core.models import AssetType, ImportMode, ProjectOrigin, SearchQuery, ValidationStatus
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.views.assets import AssetsView
from app.mcp.permissions import MCPPermissionLevel
from app.mcp.server import create_mcp_server
from app.mcp.tools import PMOSMCPTools


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _seed_rated_assets(runtime, tmp_path: Path) -> dict[str, str]:
    proj = runtime.projects.create_project(
        name="视觉海报与模板项目",
        description="用于测试用户主观权重评分与态度评语",
        project_type="visual_assets",
        origin=ProjectOrigin.LOCAL,
    )

    items = [
        ("a1", "poster_legacy.png", 1, "配色太土且排版凌乱，绝对避雷不要复用"),
        ("a2", "poster_rough.png", 2, "勉强能参考版式，但细节粗糙慎用"),
        ("a3", "poster_plain.png", None, ""),
        ("a4", "poster_good.png", 4, "色调克制耐看，推荐日常复用"),
        ("a5", "poster_hero.png", 5, "压箱底主力封面模板，强烈首选"),
    ]
    ids: dict[str, str] = {"project_id": proj.id}
    for key, fname, rating, note in items:
        fpath = tmp_path / fname
        fpath.write_bytes(b"\x89PNG\r\n\x1a\n" + key.encode("utf-8") * 8)
        asset = runtime.assets.import_file(
            fpath,
            project_id=proj.id,
            asset_type=AssetType.IMAGE,
            description="活动宣传海报设计源文件，支持直接替换标题文字。",
            usage_instructions="打开原图按参考比例调整",
            tags=["宣传海报", "品牌视觉"],
            import_mode=ImportMode.MANAGED_COPY,
            validation_status=ValidationStatus.VERIFIED,
            reusability_score=80.0,
            user_rating=rating,
            user_attitude_note=note,
        ).asset
        ids[key] = asset.id
    return ids


def test_asset_rating_crud_validation_and_audit(runtime, tmp_path: Path) -> None:
    """验证 015 迁移、评分/评语增改清、非法分值拦截与审计日志。"""
    f = tmp_path / "demo_chart.svg"
    f.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    asset = runtime.assets.import_file(
        f,
        asset_type=AssetType.SVG,
        description="科研矢量图模板",
        import_mode=ImportMode.MANAGED_COPY,
    ).asset
    assert asset.user_rating is None
    assert asset.user_attitude_note == ""
    assert asset.rated_at is None

    # 非法评分必须拦截
    with pytest.raises(ValidationError):
        runtime.assets.rate_asset(asset.id, user_rating=0)
    with pytest.raises(ValidationError):
        runtime.assets.rate_asset(asset.id, user_rating=6)
    with pytest.raises(ValidationError):
        runtime.assets.rate_asset(asset.id, user_rating=True)  # type: ignore[arg-type]

    # 正常打分与写评语
    rated = runtime.assets.rate_asset(
        asset.id,
        user_rating=5,
        user_attitude_note="主力矢量图，线条干净直接复用",
        actor="tester",
    )
    assert rated.user_rating == 5
    assert rated.user_attitude_note == "主力矢量图，线条干净直接复用"
    assert rated.rated_at is not None

    # 验证审计日志记录 asset.rate
    logs = runtime.audit.list_logs(target_id=asset.id, action="asset.rate", limit=10)
    assert any(log.action == "asset.rate" and log.target_id == asset.id for log in logs)

    # 清空评分但可保留或同时清空评语
    cleared = runtime.assets.rate_asset(
        asset.id,
        user_attitude_note="",
        clear_rating=True,
        actor="tester",
    )
    assert cleared.user_rating is None
    assert cleared.user_attitude_note == ""
    assert cleared.rated_at is None


def test_search_engine_rating_weighting_caution_and_note_search(runtime, tmp_path: Path) -> None:
    """验证权重加权排序（5★>4★>未评>2★>1★）、1★ 不隐藏且带避雷标记、以及态度评语可被搜索。"""
    ids = _seed_rated_assets(runtime, tmp_path)

    # 1. 默认相关性排序：同文本、同验证、同复用分下严格按权重高低排布，1★ 垫底但仍可查到
    resp = runtime.search.search(SearchQuery(text="宣传海报", scope="curated", limit=10))
    ordered_ids = [it.asset_id for it in resp.items]
    assert ordered_ids == [ids["a5"], ids["a4"], ids["a3"], ids["a2"], ids["a1"]]
    assert "user_preferred" in resp.items[0].match_reasons
    assert "user_caution_avoid" in resp.items[-1].match_reasons
    assert resp.items[-1].user_rating == 1
    assert "避雷" in resp.items[-1].user_attitude_note

    # 2. 按我的评分筛选与排序
    pref = runtime.search.search(
        SearchQuery(min_user_rating=4, only_rated=True, sort_by="rating", scope="curated")
    )
    assert [it.asset_id for it in pref.items] == [ids["a5"], ids["a4"]]

    only_rated = runtime.search.search(
        SearchQuery(only_rated=True, sort_by="rating", scope="curated")
    )
    assert [it.asset_id for it in only_rated.items] == [ids["a5"], ids["a4"], ids["a2"], ids["a1"]]

    # 3. 态度评语参与全文与子串检索
    by_note = runtime.search.search(SearchQuery(text="配色太土", scope="curated"))
    assert len(by_note.items) == 1
    assert by_note.items[0].asset_id == ids["a1"]

    by_hero = runtime.search.search(SearchQuery(text="压箱底主力", scope="curated"))
    assert len(by_hero.items) == 1
    assert by_hero.items[0].asset_id == ids["a5"]


def test_mcp_and_rest_api_rating_workflow(runtime, tmp_path: Path) -> None:
    """验证 MCP（保持 39 工具数）与 REST API 读写评分、1★ 避雷警示与敏感评语拦截。"""
    ids = _seed_rated_assets(runtime, tmp_path)
    mcp_server, tools = create_mcp_server(
        runtime,
        permission_level=MCPPermissionLevel.METADATA_UPDATE,
        client_name="test_agent",
    )
    # 按权限过滤工具：METADATA_UPDATE 不暴露 admin 运维工具，ADMIN 完整保留 39 工具
    listed = asyncio.run(mcp_server.list_tools())
    assert len(listed) == 37
    admin_server, _ = create_mcp_server(
        runtime,
        permission_level=MCPPermissionLevel.ADMIN,
        client_name="test_admin",
    )
    assert len(asyncio.run(admin_server.list_tools())) == 39

    # 1. MCP search_assets 精简索引视图透出评分、评语与 1★ 避雷警示
    idx_res = tools.search_assets(query="宣传海报", scope="curated", view="index", limit=10)
    assert [it["asset_id"] for it in idx_res["items"]] == [
        ids["a5"],
        ids["a4"],
        ids["a3"],
        ids["a2"],
        ids["a1"],
    ]
    assert idx_res["items"][0]["user_rating"] == 5
    assert idx_res["items"][0]["user_rating_label"] == "主力首选"
    assert "attitude_warning" not in idx_res["items"][0]
    assert "user_rating" not in idx_res["items"][2]  # 未评分不占额外 Token
    assert idx_res["items"][-1]["user_rating"] == 1
    assert "避雷警示" in idx_res["items"][-1]["attitude_warning"]

    # 2. MCP get_asset & get_asset_usage_guide 含 user_attitude 结构化区块
    detail = tools.get_asset(asset_id=ids["a1"])
    assert detail["user_attitude"]["user_rating"] == 1
    assert "避雷警示" in detail["user_attitude"]["caution"]

    guide = tools.get_asset_usage_guide(asset_id=ids["a5"])
    assert guide["user_attitude"]["user_rating"] == 5
    assert guide["user_attitude"]["stars"] == "★★★★★"

    # 3. MCP find_reusable_components 默认过滤 1★ 避雷资产，显式 include_caution=True 才带警示返回
    reusable_default = tools.find_reusable_components(query="宣传海报", min_reusability_score=50.0)
    assert reusable_default["items"][0]["asset_id"] == ids["a5"]
    assert all(it["asset_id"] != ids["a1"] for it in reusable_default["items"])

    reusable_all = tools.find_reusable_components(
        query="宣传海报", min_reusability_score=50.0, include_caution=True
    )
    assert reusable_all["items"][0]["asset_id"] == ids["a5"]
    assert reusable_all["items"][-1]["asset_id"] == ids["a1"]
    assert "避雷警示" in reusable_all["items"][-1]["attitude_warning"]

    # 4. P0-02 & P1-07 安全护栏：外部 MCP 禁止直接修改/清空用户主观星级与个人态度评语
    with pytest.raises(PermissionDeniedError):
        tools.update_asset_metadata(
            asset_id=ids["a3"],
            user_rating=4,
            user_attitude_note="外部尝试直接打分",
        )
    with pytest.raises(PermissionDeniedError):
        tools.update_asset_metadata(asset_id=ids["a5"], clear_user_rating=True)
    with pytest.raises(PermissionDeniedError):
        tools.update_asset_metadata(
            asset_id=ids["a3"],
            user_attitude_note="外部试图覆写个人态度评语",
        )

    # 5. REST API 专属评分端点与敏感评语拦截
    api_app = create_app(runtime, require_auth=False)
    client = TestClient(api_app)
    fake_secret = "sk-" + "A1B2C3D4E5F6G7H8I9J0K1L2M3N4O5P6"
    r_sec = client.post(
        f"/api/v1/assets/{ids['a3']}/rating",
        json={"user_rating": 3, "user_attitude_note": f"密码是 {fake_secret}"},
    )
    assert r_sec.status_code == 403
    r_post = client.post(
        f"/api/v1/assets/{ids['a3']}/rating",
        json={"user_rating": 2, "user_attitude_note": "新版替代后降为慎用"},
    )
    assert r_post.status_code == 200
    assert r_post.json()["user_rating"] == 2
    assert r_post.json()["user_attitude_note"] == "新版替代后降为慎用"

    r_clear = client.post(
        f"/api/v1/assets/{ids['a3']}/rating",
        json={"clear_rating": True, "user_attitude_note": ""},
    )
    assert r_clear.status_code == 200
    assert r_clear.json()["user_rating"] is None


def test_desktop_assets_view_inline_rating_and_filters(qapp, runtime, tmp_path: Path) -> None:
    """验证 PySide6 桌面端内联打分、态度评语保存、AI 引用串标记与 4★+ 快捷筛选。"""
    ids = _seed_rated_assets(runtime, tmp_path)
    bridge = DesktopServiceBridge(runtime)
    view = AssetsView(bridge)
    view.refresh_data()

    # 选中未评分资产 a3，在右侧内联面板打 5★ 并写评语
    view.select_asset_by_id(ids["a3"])
    assert view._selected_rating_value is None
    assert view.inp_attitude_note.text() == ""

    view._rating_buttons[5].click()
    view.inp_attitude_note.setText("桌面端实测打 5 星，作为主力模板")
    view._save_rating_action()

    reloaded = runtime.assets.get_asset(ids["a3"])
    assert reloaded is not None
    assert reloaded.user_rating == 5
    assert reloaded.user_attitude_note == "桌面端实测打 5 星，作为主力模板"
    assert "5★主力首选" in view._current_ai_ref
    assert "5★ 主力首选" in view.badge_rating.text()

    # 点击「4★+ 优选」快捷集合，只应出现 a5、a4、a3 三条
    view.btn_smart_preferred.click()
    assert set(view._asset_ids) == {ids["a5"], ids["a4"], ids["a3"]}

    # 清空 a3 评分并验证退出 4★+ 集合
    view.select_asset_by_id(ids["a3"])
    view._clear_rating_action()
    assert ids["a3"] not in view._asset_ids
    cleared = runtime.assets.get_asset(ids["a3"])
    assert cleared is not None and cleared.user_rating is None
    view.close()
