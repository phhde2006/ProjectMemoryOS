"""Milestone 6 测试：PySide6 Windows 桌面端客户端验收测试（规范第 14、18 节）。

使用 Qt offscreen 渲染模式验证：
1. 架构隔离红线：UI 视图层严禁直接操作 SQLite 表。
2. 应用可靠启动与全部 11 大导航页面完整渲染无报错。
3. 核心功能（项目、资产预览/验证、知识库、智能检索、任务中心、备份热备）通过 UI 端到端运作。
4. 安全红线：界面绝不展示任何完整 API Key，仅显示脱敏掩码。
5. 错误可见性：发生异常时主窗口显式展示可见错误横幅（Errors are visible）。
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QTableWidget

from app.classification.validation_manager import ValidationEvidenceType, ValidationOutcome
from app.core.container import MemoryOSRuntime
from app.core.models import AssetType, ImportMode
from app.desktop.main_window import NAV_ITEMS, ProjectMemoryMainWindow
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.views.assets import AssetsView
from app.desktop.views.search import IntelligentSearchView
from tests.conftest import PROJECT_ROOT


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_desktop_views_never_directly_touch_sqlite() -> None:
    """规范第 14 节强制约束：桌面 UI 视图层必须经由服务桥接，严禁直接编写 SQL 或导入 sqlite3。"""
    views_dir = PROJECT_ROOT / "app" / "desktop" / "views"
    checked_files = list(views_dir.glob("*.py")) + [PROJECT_ROOT / "app" / "desktop" / "main_window.py"]
    assert len(checked_files) >= 12

    forbidden_snippets = ("import sqlite3", "from sqlite3", "runtime.db", "INSERT INTO", "UPDATE ", "DELETE FROM")
    for fpath in checked_files:
        text = fpath.read_text(encoding="utf-8")
        for bad in forbidden_snippets:
            assert bad not in text, f"UI 视图 {fpath.name} 违反分层原则，包含禁止片段: {bad!r}"


def test_desktop_mainwindow_launches_all_11_views_and_core_workflows(
    qapp: QApplication,
    runtime: MemoryOSRuntime,
    sample_workspace: dict[str, Path],
) -> None:
    """验证主窗口可靠启动、11 大导航全部正常刷新，以及核心功能通过 UI 正常运作。"""
    # 预置真实业务数据（项目、SVG 与代码资产、知识、数据源）
    bridge = DesktopServiceBridge(runtime)
    proj = bridge.create_project(
        name="桌面端视觉验证项目",
        description="检验 PySide6 桌面端全流程",
        project_type="visual_app",
        tech_stack=["Python", "PySide6", "SVG"],
    )
    svg_file = sample_workspace["root"] / "风物插画_测试矢量徽章.svg"
    svg_file.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="120">'
        '<rect width="120" height="120" fill="#2563EB"/>'
        '<circle cx="60" cy="60" r="36" fill="#F8FAFC"/></svg>',
        encoding="utf-8",
    )
    asset = bridge.import_asset_file(
        str(svg_file),
        project_id=proj.id,
        asset_type=AssetType.SVG,
        description="用于测试 SVG 实时渲染预览与中文检索",
        usage_instructions="直接拖入 PPT 或网页作为徽章",
        tags=["插画", "SVG"],
        import_mode=ImportMode.MANAGED_COPY,
    )
    bridge.record_validation(
        asset_id=asset.id,
        validation_type=ValidationEvidenceType.RENDERED_IMAGE,
        result=ValidationOutcome.PASSED,
        details="QtSvg 离屏渲染通过",
    )
    bridge.create_knowledge(
        title="PySide6 离屏测试要点",
        content="设置 QT_QPA_PLATFORM=offscreen 可在无头 CI 稳定验证全部界面。",
        source_project_id=proj.id,
        applicable_conditions="Windows 11 / pytest",
    )
    bridge.register_local_directory(str(sample_workspace["root"]))

    # 触发一次真实在线热备份并同步跑完，验证备份中心展示恢复点与校验 ok
    bk_job = bridge.trigger_backup_job()
    runtime.jobs.run_job_now(bk_job.id)

    window = ProjectMemoryMainWindow(bridge, enable_auto_refresh=False)
    window.show()
    qapp.processEvents()
    try:
        assert window.nav_list.count() == 15
        assert len(NAV_ITEMS) == 15

        # 依次遍历并刷新全部 14 大页面，确保零崩溃且无错误横幅
        for key, _title, _desc in NAV_ITEMS:
            window.navigate_to(key)
            qapp.processEvents()
            assert not window.error_banner.isVisible(), f"页面 {key} 刷新出现意外错误: {window.lbl_error.text()}"

        # 验证智能检索视图执行中文组合词检索并渲染命中结果
        window.navigate_to("search")
        search_view = window.views["search"]
        assert isinstance(search_view, IntelligentSearchView)
        search_view.inp_query.setText("风物徽章")
        search_view.run_search()
        assert search_view.table.rowCount() >= 1
        assert "风物插画" in search_view.table.item(0, 0).text()

        # 验证从搜索跳转至资产库、切换下拉类型筛选并加载 SVG 预览、版本历史与验证记录
        window.open_asset_in_library(asset.id)
        assets_view = window.views["assets"]
        assert isinstance(assets_view, AssetsView)
        for i in range(assets_view.cmb_type.count()):
            if assets_view.cmb_type.itemData(i) == AssetType.SVG.value:
                assets_view.cmb_type.setCurrentIndex(i)
                break
        qapp.processEvents()
        assert assets_view.assets_table.rowCount() >= 1
        assert assets_view.versions_table.rowCount() == 1
        assert assets_view.validations_table.rowCount() == 1
        assert not assets_view.preview.image_label.pixmap().isNull()

        # 验证备份中心展示可用恢复点、支持自定义目录按钮且校验 ok
        window.navigate_to("backups")
        backups_view = window.views["backups"]
        assert backups_view.points_table.rowCount() >= 1
        assert "校验通过" in backups_view.points_table.item(0, 3).text()
        assert backups_view.btn_change_dir.text() == "更改默认位置..."
        assert backups_view.btn_backup_to.text() == "备份到指定位置..."

        # 验证定向自定义位置备份任务也可通过桌面桥接端到端执行并出现在恢复点清单中
        custom_bk_dir = sample_workspace["root"] / "custom_desktop_backup"
        custom_job = bridge.trigger_backup_job(target_dir=str(custom_bk_dir))
        runtime.jobs.run_job_now(custom_job.id)
        backups_view.refresh_data()
        assert any(
            str(custom_bk_dir.resolve()).lower() in backups_view.points_table.item(r, 4).text().lower()
            for r in range(backups_view.points_table.rowCount())
        )
    finally:
        window.close()


def test_desktop_never_displays_full_api_keys_and_errors_are_visible(
    qapp: QApplication,
    runtime: MemoryOSRuntime,
) -> None:
    """安全与可观测性红线：界面绝不展示完整 API Key，且错误必须清晰可见。"""
    bridge = DesktopServiceBridge(runtime)
    raw_openai_secret = "sk-proj-" "UltraSecretKeyNeverShowInUI99999"
    raw_notion_secret = "ntn_" "VerySecretNotionTokenNeverDisplay88888"

    bridge.save_provider_credential("openai", raw_openai_secret)
    bridge.save_provider_credential("notion", raw_notion_secret)

    window = ProjectMemoryMainWindow(bridge, enable_auto_refresh=False)
    window.show()
    qapp.processEvents()
    try:
        # 切换至 AI 管理页、Notion 页与系统设置页，扫描全部可见控件文本
        for key in ("ai", "notion", "settings"):
            window.navigate_to(key)
            qapp.processEvents()
            for lbl in window.findChildren(QLabel):
                assert raw_openai_secret not in lbl.text()
                assert raw_notion_secret not in lbl.text()
            for tbl in window.findChildren(QTableWidget):
                for r in range(tbl.rowCount()):
                    for c in range(tbl.columnCount()):
                        item = tbl.item(r, c)
                        if item is not None:
                            assert raw_openai_secret not in item.text()
                            assert raw_notion_secret not in item.text()

        # AI 页必须显示脱敏掩码（如 sk-***9999）
        window.navigate_to("ai")
        ai_table = window.views["ai"].providers_table
        masked_cell = ai_table.item(0, 4).text()
        assert "***" in masked_cell
        assert masked_cell.endswith("9999")

        # 触发错误可见性验证（Errors are visible）
        window.show_visible_error("模拟测试错误：网络连接超时")
        assert window.error_banner.isVisible()
        assert "模拟测试错误" in window.lbl_error.text()
    finally:
        window.close()
