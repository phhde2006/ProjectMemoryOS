"""用合成输入、内存服务和隔离临时库测试工作台凭据入口，不访问用户的凭据库。"""

import json
import re
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QTextEdit, QWidget,
)

from app.desktop.api_credentials import configure_credential
from app.desktop.night_dialog import NightMessageBox
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.views.settings import SystemSettingsView

YES = QMessageBox.StandardButton.Yes
CANCEL = QMessageBox.StandardButton.Cancel


@pytest.fixture(scope="module")
def app():
    qt = QApplication.instance() or QApplication(["credentials-test", "-platform", "offscreen"])
    assert qt.platformName() == "offscreen"
    return qt


class _Vault:
    """记录写入路径与校验结果，禁止默认读取凭据、删除旧值或记录字段原文。"""

    def __init__(self):
        self.sample = "test-only-" + uuid4().hex
        self.writes = []
        self.failure = False
        self.old_available = True

    def set_credential(self, provider, value):
        valid = bool(re.fullmatch(r"pmos_[A-Za-z0-9_-]{43}", value)) if provider == "local_api" else value == self.sample
        self.writes.append((provider, valid))
        if self.failure:
            raise OSError(self.sample)
        self.old_available = False

    def get_status(self, provider):
        return {"provider": provider, "masked_preview": "SYNTHETIC_MASK", "configured": True}

    def delete_credential(self, provider):
        self.old_available = False
        raise AssertionError("凭据轮换不应预先删除旧令牌")


@pytest.fixture
def pipe(app):
    window = QWidget()
    window.resize(980, 700)
    window.runtime = SimpleNamespace(credentials=_Vault(), audit=Mock())
    window.show()
    notices = []
    channel = SimpleNamespace(
        window=window, host=SimpleNamespace(state=SimpleNamespace(valid=True)),
        generation=3, closed=False, changed=SimpleNamespace(emit=notices.append), notices=notices,
    )
    yield channel
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _exercise(app, pipe, provider, interact):
    errors = []
    seen = []

    def respond():
        box = app.activeModalWidget()
        try:
            assert isinstance(box, NightMessageBox) and box.parentWidget() is pipe.window
            assert box.isModal() and box.defaultButton() == box.button(CANCEL)
            seen.append(True)
            interact(box)
        except Exception as exc:
            errors.append(exc)
        finally:
            if box and box.isVisible():
                errors.append(AssertionError("对话框未按预期关闭"))
                box.reject()

    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(respond)
    timer.start(25)
    configure_credential(pipe, provider)
    timer.stop()
    if errors:
        raise errors[0]
    assert seen == [True]
    for field in pipe.window.findChildren(QLineEdit):
        assert not field.text() and not field.isUndoAvailable()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not pipe.window.findChildren(QDialog)
    forwarded = "".join(pipe.notices) + str(pipe.window.runtime.audit.mock_calls)
    assert pipe.window.runtime.credentials.sample not in forwarded
    assert "SYNTHETIC_MASK" not in forwarded
    assert "pmos_" not in forwarded


@pytest.mark.parametrize("provider,brand", [("openai", "OpenAI"), ("gemini", "Gemini"), ("github", "GitHub")])
def test_password_is_entered_only_in_the_native_window_and_saved_once(app, pipe, provider, brand):
    vault = pipe.window.runtime.credentials

    def submit(box):
        assert box.windowFlags() & Qt.WindowType.FramelessWindowHint
        assert box.width() > box.height()
        field = box.findChild(QLineEdit, "credentialInput")
        # 离屏平台首个活动窗口的激活通知可能晚于定时回调，核对对话框实际指定的焦点控件。
        assert box.focusWidget() is field and field.echoMode() == QLineEdit.EchoMode.Password
        assert not field.text() and not box.button(YES).isEnabled()
        assert brand in box.text()
        field.setText("   ")
        assert not box.button(YES).isEnabled()
        field.setText("  " + vault.sample + "  ")
        assert vault.sample not in field.displayText()
        assert vault.sample not in box.findChild(QTextEdit).toPlainText()
        assert box.button(YES).isEnabled()
        QTest.keyClick(field, Qt.Key.Key_Return)
        assert box.isVisible() and not vault.writes
        configure_credential(pipe, "local_api")
        assert app.activeModalWidget() == box
        QTest.mouseClick(box.button(YES), Qt.MouseButton.LeftButton)

    _exercise(app, pipe, provider, submit)
    assert vault.writes == [(provider, True)]
    pipe.window.runtime.audit.record.assert_called_once_with(
        actor="desktop_ui", action="credential.updated", target_type="provider",
        target_id=provider, details={"storage": "windows_dpapi"},
    )
    assert len(pipe.notices) == 1
    notice = json.loads(pipe.notices[0])
    assert set(notice) == {"credential_notice", "failed"}
    assert brand in notice["credential_notice"] and notice["failed"] is False


@pytest.mark.parametrize("provider", ["local_api", "github"])
@pytest.mark.parametrize("action", ["cancel", "escape", "close", "lock", "expired", "generation", "new_state", "shutdown"])
def test_cancel_or_session_change_cannot_write_or_notify(app, pipe, provider, action):
    vault = pipe.window.runtime.credentials

    def interrupt(box):
        field = box.findChild(QLineEdit)
        if field:
            field.setText(vault.sample)
        if action == "cancel":
            box.button(CANCEL).click()
        elif action == "escape":
            QTest.keyClick(field or box, Qt.Key.Key_Escape)
        elif action == "close":
            box.close()
        elif action == "lock":
            pipe.generation += 1
            pipe.host.state.valid = False
            for child in pipe.window.findChildren(QDialog):
                if child.isVisible():
                    child.reject()
        else:
            if action == "expired":
                pipe.host.state.valid = False
            elif action == "generation":
                pipe.generation += 1
            elif action == "new_state":
                pipe.host.state = SimpleNamespace(valid=True)
            else:
                pipe.closed = True
            box.button(YES).click()

    _exercise(app, pipe, provider, interrupt)
    assert not vault.writes and not pipe.notices
    assert vault.old_available
    pipe.window.runtime.audit.record.assert_not_called()


@pytest.mark.parametrize("provider", ["", "OpenAI", " openai", "local_api ", "notion", "xxx", "openai:token", None, ["github"]])
def test_unknown_provider_is_not_an_entry_point(pipe, provider, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("非法服务或锁定状态不能创建凭据对话框")

    monkeypatch.setattr(NightMessageBox, "exec", unexpected)
    configure_credential(pipe, provider)
    pipe.host.state.valid = False
    configure_credential(pipe, "gemini")
    pipe.closed = True
    pipe.host.state.valid = True
    configure_credential(pipe, "local_api")
    assert not pipe.notices and not pipe.window.runtime.credentials.writes


@pytest.mark.parametrize("provider", ["github", "local_api"])
def test_error_from_storage_never_reaches_the_page(app, pipe, provider):
    vault = pipe.window.runtime.credentials
    vault.failure = True

    def submit(box):
        field = box.findChild(QLineEdit)
        if field:
            field.setText(vault.sample)
        box.button(YES).click()

    _exercise(app, pipe, provider, submit)
    assert vault.writes == [(provider, True)] and vault.old_available
    assert len(pipe.notices) == 1 and json.loads(pipe.notices[0])["failed"] is True
    pipe.window.runtime.audit.record.assert_not_called()


def test_local_rotation_requires_explicit_consent_and_never_sends_a_token(app, pipe):
    def submit(box):
        assert not box.findChildren(QLineEdit)
        assert "失效" in box.informativeText()
        assert box.button(YES).objectName() == "danger"
        box.button(YES).click()

    _exercise(app, pipe, "local_api", submit)
    assert pipe.window.runtime.credentials.writes == [("local_api", True)]
    assert json.loads(pipe.notices[0])["failed"] is False
    pipe.window.runtime.audit.record.assert_called_once_with(
        actor="desktop_ui", action="local_api_token.rotated", target_type="credential",
        target_id="local_api", details={"storage": "windows_dpapi"},
    )


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows DPAPI")
@pytest.mark.parametrize("phase", ["protect", "replace"])
def test_rotation_keeps_existing_encrypted_file_on_write_failure(tmp_path, monkeypatch, phase):
    from pathlib import Path

    from app.security import credentials

    def fail(*args):
        raise OSError("模拟凭据保存中断")

    # 强制使用独立的空目录并禁用环境变量回退，不读取机器已有的凭据。
    with TemporaryDirectory(dir=tmp_path) as temp:
        path = Path(temp) / "synthetic.dpapi.json"
        vault = credentials.CredentialManager(path, env={}, allow_env_fallback=False)
        runtime = SimpleNamespace(credentials=vault, audit=Mock())
        bridge = DesktopServiceBridge(runtime)
        initial = "test-only-" + uuid4().hex
        vault.set_credential("local_api", initial)
        original = path.read_bytes()
        assert initial.encode() not in original
        with monkeypatch.context() as patch:
            if phase == "protect":
                patch.setattr(credentials, "_dpapi_protect", fail)
            else:
                patch.setattr(credentials, "os", SimpleNamespace(name="nt", replace=fail))
            with pytest.raises(OSError, match="模拟凭据保存中断"):
                bridge.generate_local_api_token()
        assert path.read_bytes() == original
        runtime.audit.record.assert_not_called()
        assert vault.get_credential("local_api") == initial
        status = bridge.generate_local_api_token()
        assert status["configured"] and status["source"] == "dpapi_vault"
        assert path.read_bytes() != original and vault.get_credential("local_api") != initial
        runtime.audit.record.assert_called_once()


def test_notification_is_suppressed_if_channel_closes_while_saving(app, pipe, monkeypatch):
    def save(*args):
        pipe.closed = True

    monkeypatch.setattr(DesktopServiceBridge, "generate_local_api_token", save)
    _exercise(app, pipe, "local_api", lambda box: box.button(YES).click())
    assert not pipe.notices


def test_settings_only_offers_rotation_and_mask_in_classic_mode(app):
    bridge = Mock()
    bridge.get_system_settings_snapshot.return_value = SimpleNamespace(
        app_name="测试", version="1", environment="test", db_path="虚构路径", applied_migrations=[],
        cas_dir="临时", logs_dir="临时", suggested_non_system_dir="临时", job_worker_running=False,
        file_monitor_running=False, api_host="localhost", api_port=1111, api_require_auth=True,
        api_token_status={"masked_preview": "SYNTHETIC_MASK", "source": "test"}, audit_logs=[],
    )
    bridge.read_recent_runtime_logs.return_value = []
    for embedded in (True, False):
        view = SystemSettingsView(bridge, embedded=True) if embedded else SystemSettingsView(bridge)
        view.refresh_data()
        buttons = [button.text() for button in view.findChildren(QPushButton)]
        labels = "".join(label.text() for label in view.findChildren(QLabel))
        assert any("轮换本地 API" in text for text in buttons) == (not embedded)
        assert ("SYNTHETIC_MASK" in labels) == (not embedded)
        assert "后台任务调度器" in labels
        view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
