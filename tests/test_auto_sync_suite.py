"""三端自动同步与灾备组件测试（Obsidian Vault + Notion 云端镜像 + D 盘加密备份）。"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from app.core.container import MemoryOSRuntime
from app.core.exceptions import ValidationError
from app.desktop.main_window import ProjectMemoryMainWindow
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.views.dashboard import DashboardView
from app.desktop.widgets_autosync import AutoSyncBackupWidget


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_auto_sync_suite_schedule_dedup_and_job_callback(runtime: MemoryOSRuntime) -> None:
    """验证三端规则持久化修改、非法间隔拦截、防重入排队与后台任务完成后状态回写。"""
    suite = runtime.automation.get_sync_backup_suite()
    ids = [it["rule_id"] for it in suite["items"]]
    assert ids == ["rule-vault-sync", "rule-notion-sync", "rule-encrypted-backup"]

    # 1. 非法周期必须被拦截
    with pytest.raises(ValidationError):
        runtime.automation.update_rule_schedule("rule-vault-sync", interval_minutes=2)

    # 2. 更新开关与周期并持久化
    updated = runtime.automation.update_rule_schedule(
        "rule-vault-sync", enabled=True, interval_minutes=45
    )
    assert updated.enabled is True
    assert updated.interval_minutes == 45

    paused = runtime.automation.update_rule_schedule("rule-notion-sync", enabled=False)
    assert paused.enabled is False

    # 3. 一键提交 Obsidian + Notion(无Token跳过) + 备份任务
    run_res = runtime.automation.run_sync_backup_suite(
        include_obsidian=True,
        include_notion=True,
        include_backup=True,
        via_job_queue=True,
        actor="test",
    )
    assert run_res["errors"] == {}
    vault_job_id = run_res["results"]["rule-vault-sync"]["job_id"]
    backup_job_id = run_res["results"]["rule-encrypted-backup"]["job_id"]
    assert run_res["results"]["rule-notion-sync"]["status"] == "skipped_no_token"

    # 4. 重复提交时必须防重入（检测到已有 pending/running 同类任务）
    dup_res = runtime.automation.run_sync_backup_suite(
        include_obsidian=True,
        include_notion=False,
        include_backup=True,
        via_job_queue=True,
        actor="test",
    )
    assert dup_res["results"]["rule-vault-sync"]["status"] == "already_running"
    assert dup_res["results"]["rule-encrypted-backup"]["status"] == "already_running"

    # 5. 真正运行后台任务后，automation_rules 状态自动回写 ok
    runtime.jobs.run_job_now(vault_job_id)
    runtime.jobs.run_job_now(backup_job_id)

    after = {it["rule_id"]: it for it in runtime.automation.get_sync_backup_suite()["items"]}
    assert after["rule-vault-sync"]["last_status"] == "ok"
    assert after["rule-encrypted-backup"]["last_status"] == "ok"
    assert after["rule-vault-sync"]["is_due"] is False

    # 6. 未到期规则轮询时应全部跳过
    tick = runtime.automation.poll_due_sync_and_backup(actor="test_poll")
    assert tick.executed_rules == []
    assert "rule-vault-sync" in tick.skipped_rules
    assert "rule-encrypted-backup" in tick.skipped_rules


def test_auto_sync_widget_embedded_in_dashboard_offscreen(
    qapp: QApplication,
    runtime: MemoryOSRuntime,
) -> None:
    """验证 AutoSyncBackupWidget 嵌入 B1 仪表盘后离屏渲染、开关切换与一键触发正常运作。"""
    bridge = DesktopServiceBridge(runtime)
    window = ProjectMemoryMainWindow(bridge, enable_auto_refresh=False)
    window.show()
    qapp.processEvents()
    try:
        dash = window.views["dashboard"]
        assert isinstance(dash, DashboardView)
        widget = dash.auto_sync_widget
        assert isinstance(widget, AutoSyncBackupWidget)

        # 切换 Obsidian 自动同步开关应立即持久化
        chk_vault = widget._rows["rule-vault-sync"]["chk"]
        orig = chk_vault.isChecked()
        chk_vault.setChecked(not orig)
        qapp.processEvents()
        suite_after = {it["rule_id"]: it for it in bridge.get_auto_sync_suite()["items"]}
        assert suite_after["rule-vault-sync"]["enabled"] is (not orig)

        # 触发一键全同步不抛异常且无错误横幅
        widget.run_all_now()
        qapp.processEvents()
        assert not window.error_banner.isVisible()
    finally:
        window.close()
