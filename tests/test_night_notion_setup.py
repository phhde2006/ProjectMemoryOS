"""只在离屏 Qt、合成授权和临时 SQLite 中检查 Notion 接入，不打开网址或访问真实服务。"""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox, QTextEdit, QWidget

from app.desktop import notion_setup as setup
from app.desktop.api_credentials import configure_credential
from app.desktop.night_dialog import NightMessageBox
from app.notion.schemas import NotionEntityType
from app.notion.sync_engine import NotionSyncEngine
from app.storage.database import DatabaseManager
from app.storage.migrations import MigrationRunner

YES = QMessageBox.StandardButton.Yes
CANCEL = QMessageBox.StandardButton.Cancel
PAGE = uuid4()
LINK = f"https://www.notion.so/sandbox/Test-Page-{PAGE.hex}?source=copy_link#ignored"
ALL = {kind: uuid4().hex for kind in NotionEntityType}


@pytest.fixture(scope="module")
def qt():
    app = QApplication.instance() or QApplication(["notion-setup", "-platform", "offscreen"])
    assert app.platformName() == "offscreen"
    return app


@pytest.fixture
def pipe(qt):
    window = QWidget()
    window.resize(980, 700)
    window.show()
    rule = SimpleNamespace(rule_id="rule-notion-sync", enabled=False, config={"desktop_added": True})
    rt = window.runtime = SimpleNamespace(
        automation=SimpleNamespace(list_rules=Mock(return_value=[rule])),
        credentials=SimpleNamespace(has_credential=Mock(return_value=True), set_credential=Mock(),
                                    get_status=Mock(return_value={"configured": True})),
        notion_sync=SimpleNamespace(get_registered_databases=Mock(return_value={}), setup_databases=Mock(return_value=ALL)),
        audit=Mock(),
    )
    notices = []

    def emit(payload):
        data = json.loads(payload)
        assert set(data) == {"credential_notice", "failed"}
        assert isinstance(data["failed"], bool) and isinstance(data["credential_notice"], str)
        assert PAGE.hex not in payload and str(PAGE) not in payload and LINK not in payload
        notices.append(data)

    with ThreadPoolExecutor(max_workers=1) as pool:
        pipe = SimpleNamespace(window=window, host=SimpleNamespace(state=SimpleNamespace(valid=True)),
                               rule=rule, generation=2, has_draft=False, closed=False, pool=pool, rt=rt,
                               changed=SimpleNamespace(emit=emit), notices=notices)
        yield pipe
        pipe.closed = True
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _dialogs(qt, pipe, action, *steps):
    # 每一步只操作当前窗口的模态确认框。异常返回测试线程，避免 Qt 吞掉断言。
    remaining, errors = list(steps), []
    timer = QTimer()
    timer.setSingleShot(True)

    def respond():
        box = qt.activeModalWidget()
        try:
            assert isinstance(box, NightMessageBox) and box.parentWidget() is pipe.window
            assert box.defaultButton() == box.button(CANCEL)
            remaining.pop(0)(box)
            assert not box.isVisible()
        except Exception as exc:
            errors.append(exc)
            if box and box.isVisible():
                box.reject()
        if remaining and not errors:
            timer.start(20)

    timer.timeout.connect(respond)
    timer.start(20)
    try:
        assert setup.handle_notion_setup(pipe, action)
    finally:
        timer.stop()
    assert not errors and not remaining, (errors, len(remaining))


def _done(pipe):
    deadline = time.monotonic() + 4
    while getattr(pipe, "_notion_setup", None) is not None and time.monotonic() < deadline:
        QTest.qWait(10)
    assert pipe._notion_setup is None


@pytest.mark.parametrize("value", [
    str(PAGE), PAGE.hex.upper(), LINK, "  " + PAGE.hex + "\n",
    f"https://notion.so/{PAGE}/", f"https://lab.notion.site/Page-{PAGE.hex}?pvs=4",
    f"https://www.notion.com/notes/%E6%B5%8B%E8%AF%95-{PAGE.hex}",
])
def test_private_parent_only_extracts_page_number(value):
    assert setup._parent_id(value) == PAGE.hex


@pytest.mark.parametrize("value", [
    "", "0" * 32, "g" * 32, "x" + PAGE.hex, f"https://example.org/{PAGE.hex}",
    f"https://www.notion.so.attacker.invalid/{PAGE.hex}", f"https://user@notion.so/{PAGE.hex}",
    f"https://notion.so:443/{PAGE.hex}", f"http://notion.so/{PAGE.hex}", f"file://notion.so/{PAGE.hex}",
    f"https://notion.so/invalid?x={PAGE.hex}", f"https://notion.so/{PAGE.hex}?v={uuid4().hex}",
    f"https://notion.so/page%2F-{PAGE.hex}", f"https://notion.so/some\\page-{PAGE.hex}",
    "https://notion.so/" + "a" * 4096 + "-" + PAGE.hex,
])
def test_wrong_or_ambiguous_page_never_becomes_a_destination(value):
    assert setup._parent_id(value) == ""


def _revoke(pipe, reason):
    if reason == "remove":
        pipe.rule.config.clear()
    elif reason == "wrong_rule":
        pipe.rule.rule_id = "rule-vault-sync"
    elif reason == "non_boolean":
        pipe.rule.config["desktop_added"] = 1
    elif reason == "expired":
        pipe.host.state.valid = False
    elif reason == "closed":
        pipe.closed = True
    elif reason == "generation":
        pipe.generation += 1
    elif reason == "state":
        pipe.host.state = SimpleNamespace(valid=True)
    else:
        assert reason == "draft"
        pipe.has_draft = True


@pytest.mark.parametrize("reason", ["remove", "wrong_rule", "non_boolean", "expired", "closed", "draft"])
def test_removed_or_unavailable_channel_cannot_prompt_or_read_credentials(pipe, monkeypatch, reason):
    _revoke(pipe, reason)
    monkeypatch.setattr(NightMessageBox, "exec", lambda self: pytest.fail("不允许弹窗"))
    assert not setup.handle_notion_setup(pipe, "credential:notion:" + PAGE.hex)
    assert not setup.handle_notion_setup(pipe, "notion-initialize " + LINK)
    assert setup.handle_notion_setup(pipe, "credential:notion")
    assert setup.handle_notion_setup(pipe, "notion-initialize")
    configure_credential(pipe, "notion")
    pipe.rt.credentials.has_credential.assert_not_called()
    pipe.rt.credentials.set_credential.assert_not_called()
    pipe.rt.notion_sync.setup_databases.assert_not_called()
    assert not pipe.notices


@pytest.mark.parametrize("reason", ["save", "cancel", "remove", "expired", "closed", "draft", "state", "generation"])
def test_native_password_field_only_writes_after_explicit_save(qt, pipe, reason):
    sample = "test-only-" + uuid4().hex

    def submit(box):
        field = box.findChild(QLineEdit, "credentialInput")
        assert field.echoMode() == QLineEdit.EchoMode.Password and "Notion" in box.text()
        field.setText(sample)
        assert sample not in field.displayText() and sample not in box.findChild(QTextEdit).toPlainText()
        QTest.keyClick(field, Qt.Key.Key_Return)
        assert box.isVisible()
        if reason not in ("save", "cancel"):
            _revoke(pipe, reason)
        box.button(CANCEL if reason == "cancel" else YES).click()

    _dialogs(qt, pipe, "credential:notion", submit)
    if reason == "save":
        pipe.rt.credentials.set_credential.assert_called_once_with("notion", sample)
        assert len(pipe.notices) == 1 and not pipe.notices[0]["failed"]
        assert sample not in str(pipe.notices) and sample not in str(pipe.rt.audit.record.call_args)
    else:
        pipe.rt.credentials.set_credential.assert_not_called()
        assert not pipe.notices
    pipe.rt.notion_sync.setup_databases.assert_not_called()


def test_missing_authorization_and_existing_six_never_prompt(pipe, monkeypatch):
    monkeypatch.setattr(NightMessageBox, "exec", lambda self: pytest.fail("不应询问父页"))
    pipe.rt.credentials.has_credential.return_value = False
    setup.handle_notion_setup(pipe, "notion-initialize")
    assert pipe.notices[-1]["failed"]
    pipe.rt.notion_sync.get_registered_databases.assert_not_called()
    pipe.rt.credentials.has_credential.return_value = True
    pipe.rt.notion_sync.get_registered_databases.return_value = ALL
    setup.handle_notion_setup(pipe, "notion-initialize")
    assert len(pipe.notices) == 2 and not pipe.notices[-1]["failed"]
    pipe.rt.notion_sync.setup_databases.assert_not_called()
    assert pipe._notion_setup is None


def test_removed_during_registration_read_never_prompts(pipe, monkeypatch):
    def read_registered():
        pipe.rule.config.clear()
        return {}

    pipe.rt.notion_sync.get_registered_databases.side_effect = read_registered
    monkeypatch.setattr(NightMessageBox, "exec", lambda self: pytest.fail("已移除渠道不能询问父页"))
    setup.handle_notion_setup(pipe, "notion-initialize")
    pipe.rt.notion_sync.setup_databases.assert_not_called()
    assert pipe._notion_setup is None and not pipe.notices


def _enter(box):
    field = box.findChild(QLineEdit, "notionParentInput")
    assert field is not None and not box.button(YES).isEnabled()
    field.setText(f"https://example.org/{PAGE.hex}")
    assert not box.button(YES).isEnabled()
    field.setText(LINK)
    assert box.button(YES).isEnabled()
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert box.isVisible()
    box.button(YES).click()


@pytest.mark.parametrize("reason", ["parent", "confirm", "remove", "expired", "closed", "draft", "state", "generation"])
def test_cancel_and_session_changes_prevent_initialization(qt, pipe, reason):
    def finish(box):
        if reason not in ("parent", "confirm"):
            _revoke(pipe, reason)
        box.button(CANCEL if reason in ("parent", "confirm") else YES).click()

    steps = (finish,) if reason == "parent" else (_enter, finish)
    _dialogs(qt, pipe, "notion-initialize", *steps)
    assert pipe._notion_setup is None and not pipe.notices
    pipe.rt.notion_sync.setup_databases.assert_not_called()


@pytest.mark.parametrize("reason", ["remove", "expired", "draft", "state", "closed", "generation",
                                    "no_token", "registered_elsewhere", "failure", "submit_error"])
def test_rechecks_queued_authorization_and_masks_service_failures(qt, pipe, monkeypatch, reason):
    # 先拦下仅在测试内存中的任务，模拟确认后、实际开始前，宿主身份或授权变化。
    queued = []

    def defer(fn, *args):
        if reason == "submit_error":
            raise RuntimeError(LINK)
        queued.append(lambda: fn(*args))

    pipe.pool = SimpleNamespace(submit=defer)
    monkeypatch.setattr(setup._ParentPrompt, "read_once", lambda self: LINK)
    monkeypatch.setattr(setup, "night_confirm", lambda *a, **k: True)
    setup.handle_notion_setup(pipe, "notion-initialize")
    if reason == "submit_error":
        assert not queued and pipe.notices[-1]["failed"] and pipe._notion_setup is None
        return
    assert len(queued) == 1 and len(pipe.notices) == 1
    # 进行中不能再次申请建库或更换本机凭据。
    monkeypatch.setattr(NightMessageBox, "exec", lambda self: pytest.fail("不允许重复弹窗"))
    setup.handle_notion_setup(pipe, "notion-initialize")
    setup.handle_notion_setup(pipe, "credential:notion")
    configure_credential(pipe, "notion")
    assert len(queued) == 1
    if reason == "no_token":
        pipe.rt.credentials.has_credential.return_value = False
    elif reason == "registered_elsewhere":
        pipe.rt.notion_sync.get_registered_databases.return_value = ALL
    elif reason == "failure":
        pipe.rt.notion_sync.setup_databases.side_effect = RuntimeError(LINK)
    else:
        _revoke(pipe, reason)
    queued[0]()
    _done(pipe)
    if reason in ("no_token", "registered_elsewhere", "failure"):
        assert len(pipe.notices) == 2 and pipe.notices[-1]["failed"]
    else:
        assert len(pipe.notices) == 1
    if reason != "failure":
        pipe.rt.notion_sync.setup_databases.assert_not_called()


def test_real_engine_registers_only_missing_databases_in_temporary_library(qt, pipe, tmp_path):
    main_thread = threading.get_ident()
    confirmed = threading.Event()
    started = threading.Event()
    release = threading.Event()
    calls = []

    def create_database(*, parent_page_id, title, properties):
        # 唯一的远端替身只记录表结构，故意等到界面返回才允许服务继续。
        assert confirmed.is_set() and threading.get_ident() != main_thread
        assert parent_page_id == PAGE.hex and title and properties
        calls.append(title)
        started.set()
        assert release.wait(4)
        return {"id": uuid4().hex}

    with DatabaseManager(tmp_path / "only-synthetic.sqlite") as db:
        MigrationRunner(db, Path(__file__).resolve().parents[1] / "migrations").apply_pending()
        service = NotionSyncEngine(db, SimpleNamespace(create_database=create_database), Mock(), pipe.rt.audit)
        pipe.rt.notion_sync = service
        original = dict(list(ALL.items())[:2])
        for kind, database_id in original.items():
            service.register_database_id(kind, database_id)

        def confirm(box):
            assert not calls and not box.findChildren(QLineEdit)
            detail = box.informativeText()
            assert "4 个数据库" in detail and "保留已有的 2 个库" in detail
            assert PAGE.hex[-8:] in detail and PAGE.hex not in detail and LINK not in detail
            assert "不上传" in detail and "同步" in detail
            confirmed.set()
            box.button(YES).click()

        try:
            _dialogs(qt, pipe, "notion-initialize", _enter, confirm)
            assert started.wait(2) and pipe._notion_setup is not None and len(pipe.notices) == 1
        finally:
            release.set()
        _done(pipe)
        assert len(calls) == len(set(calls)) == 4
        registered = service.get_registered_databases()
        assert len(registered) == 6 and all(registered[k] == v for k, v in original.items())
        assert len(pipe.notices) == 2 and not pipe.notices[-1]["failed"]
        assert all(value not in str(pipe.notices) for value in registered.values())
        assert not db.query_one("SELECT 1 FROM jobs") and not db.query_one("SELECT 1 FROM notion_sync_mappings")
        pipe.rt.audit.record.assert_called_once()
        assert pipe.rt.audit.record.call_args.kwargs["actor"] == "desktop_ui"

        # 再点一次仅报告已齐备，不会再次开窗或重复创建。
        setup.handle_notion_setup(pipe, "notion-initialize")
        assert len(calls) == 4 and not pipe.notices[-1]["failed"]
