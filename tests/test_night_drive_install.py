"""离线验证组件安装与原生确认，所有安装目录、安装包和服务均为测试专用。"""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Event, get_ident
from time import monotonic
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile

import httpx
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWidget

from app.backup import drive_workflow, google_drive as drive
from app.desktop import drive_install as installer, drive_link
from app.desktop.night_dialog import NightMessageBox


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "本机"))
    monkeypatch.setattr(drive, "_bundled_executable", lambda: tmp_path / "项目组件" / "rclone.exe")
    assert drive._executable().is_relative_to(tmp_path)
    prohibited = Mock(side_effect=AssertionError("测试不得访问网络、账户或传输任务"))
    for module, names in (
        (installer.httpx, ("stream",)), (drive, ("_vault", "authorize", "upload_verified", "disconnect")),
        (drive_workflow, ("submit", "submit_due", "configure")), (drive_link, ("_open_login",)),
    ):
        for name in names:
            monkeypatch.setattr(module, name, prohibited)
    yield
    prohibited.assert_not_called()


@pytest.fixture
def package(tmp_path, monkeypatch):
    data = b"TEST ONLY - not an executable" * 15000
    archive = tmp_path / "本机安装包.zip"
    with ZipFile(archive, "w") as out:
        out.writestr(f"{installer._BUNDLE}/rclone.exe", data)
        out.writestr("../unexpected.txt", "ignored")
        out.writestr("other/rclone.exe", b"ignored")
    monkeypatch.setattr(drive, "_EXE_SHA256", hashlib.sha256(data).hexdigest())
    monkeypatch.setattr(installer, "_ARCHIVE_SHA256", hashlib.sha256(archive.read_bytes()).hexdigest())
    return SimpleNamespace(data=data, archive=archive)


def test_hashes_and_url_match_the_pinned_script():
    script = (Path(__file__).parents[1] / "scripts" / "install_google_drive.ps1").read_text(encoding="utf-8-sig")
    assert f'$Version = "{drive._VERSION}"' in script
    assert f'$ArchiveHash = "{installer._ARCHIVE_SHA256.upper()}"' in script
    assert f'$ProgramHash = "{drive._EXE_SHA256.upper()}"' in script
    assert installer._URL == f"https://downloads.rclone.org/{drive._VERSION}/rclone-{drive._VERSION}-windows-amd64.zip"


@pytest.mark.parametrize("destination", ["new", "repair", "bundled"])
def test_offline_double_check_and_exact_entry(package, monkeypatch, destination):
    if destination == "bundled":
        monkeypatch.delenv("LOCALAPPDATA")
    target = drive._executable()
    if destination == "repair":
        target.parent.mkdir(parents=True)
        target.write_bytes(b"bad old program")
    installer.install_component(Event(), archive_path=package.archive)
    assert target.read_bytes() == package.data
    assert drive._verified_executable() == str(target)
    assert list(target.parent.iterdir()) == [target]
    # 已校验的组件不应再次下载，也无需读取账号。
    installer.install_component(Event())


@pytest.mark.parametrize("fault", ["zip_hash", "exe_hash", "entry", "zip_limit", "exe_limit", "cancel", "write"])
def test_failure_keeps_previous_file_and_cleans_staging(package, monkeypatch, fault):
    target = drive._executable()
    target.parent.mkdir(parents=True)
    target.write_bytes(b"prior program")
    cancel = Event()
    if fault == "zip_hash":
        package.archive.write_bytes(b"corrupted archive")
    elif fault == "exe_hash":
        monkeypatch.setattr(drive, "_EXE_SHA256", "0" * 64)
    elif fault == "entry":
        with ZipFile(package.archive, "w") as out:
            out.writestr("rclone.exe", package.data)
        monkeypatch.setattr(installer, "_ARCHIVE_SHA256", hashlib.sha256(package.archive.read_bytes()).hexdigest())
    elif fault in ("zip_limit", "exe_limit"):
        monkeypatch.setattr(installer, "_MAX_ZIP" if fault == "zip_limit" else "_MAX_EXE", 5)
    elif fault == "cancel":
        original = installer._stage

        def before_replace(path, *args):
            original(path, *args)
            if path.suffix == ".exe":
                cancel.set()

        monkeypatch.setattr(installer, "_stage", before_replace)
    elif fault == "write":
        monkeypatch.setattr(installer, "os", SimpleNamespace(replace=Mock(side_effect=OSError("PRIVATE-PATH"))))
    with pytest.raises(drive.DriveError) as exc:
        installer.install_component(cancel, archive_path=package.archive)
    assert "PRIVATE-PATH" not in str(exc.value)
    assert target.read_bytes() == b"prior program"
    assert list(target.parent.iterdir()) == [target]


@pytest.mark.parametrize("status", [200, 302, 404, 500])
def test_fixed_http_source_does_not_follow_redirects(package, monkeypatch, status):
    seen = []

    @contextmanager
    def stream(method, url, **kwargs):
        seen.append((method, url, kwargs))
        response = httpx.Response(
            status, request=httpx.Request(method, url), stream=httpx.ByteStream(package.archive.read_bytes()),
            headers={"Location": "https://example.invalid/other"},
        )
        try:
            yield response
        finally:
            response.close()

    monkeypatch.setattr(installer.httpx, "stream", stream)
    target = drive._executable()
    if status == 200:
        installer.install_component(Event())
        assert target.read_bytes() == package.data
    else:
        with pytest.raises(drive.DriveError, match="下载失败"):
            installer.install_component(Event())
        assert not target.exists() and not list(target.parent.iterdir())
    assert len(seen) == 1 and seen[0][:2] == ("GET", installer._URL)
    assert seen[0][2]["follow_redirects"] is False and 0 < seen[0][2]["timeout"] <= 10


def test_cancel_during_stream_closes_response_and_discards_partial_data(monkeypatch):
    cancel, closed = Event(), Event()

    def chunks():
        yield b"partial"
        cancel.set()
        yield b"ignored"

    @contextmanager
    def stream(*args, **kwargs):
        try:
            yield SimpleNamespace(raise_for_status=lambda: None, iter_raw=chunks)
        finally:
            closed.set()

    monkeypatch.setattr(installer.httpx, "stream", stream)
    with pytest.raises(drive.DriveError, match="取消安装"):
        installer.install_component(cancel)
    assert closed.is_set() and not list(drive._executable().parent.iterdir())


def test_cancellation_before_worker_starts_does_not_prepare_any_files():
    cancel = Event()
    cancel.set()
    with pytest.raises(drive.DriveError, match="取消安装"):
        installer.install_component(cancel)
    assert not drive._executable().parent.exists()


class _Pipe(QObject):
    changed = Signal(str)


@pytest.fixture(scope="module")
def app():
    qt = QApplication.instance() or QApplication(["drive-install-test", "-platform", "offscreen"])
    assert qt.platformName() == "offscreen"
    return qt


@pytest.fixture
def pipe(app):
    window = QWidget()
    window.runtime = SimpleNamespace()
    window.resize(980, 700)
    window.show()
    channel = _Pipe(window)
    channel.window = window
    channel.host = SimpleNamespace(state=SimpleNamespace(valid=True))
    channel.closed = channel.has_draft = False
    channel.generation = 1
    channel.notices = []
    channel.changed.connect(lambda notice: channel.notices.append(json.loads(notice)))
    with ThreadPoolExecutor(max_workers=2) as pool:
        channel.pool = pool
        channel.link = drive_link.DriveLink(channel)
        yield channel
        channel.link.cancel()
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _wait_for(test):
    deadline = monotonic() + 4
    while not test() and monotonic() < deadline:
        QTest.qWait(10)
    assert test()


def _answer(pipe, action, key):
    seen, errors = [], []

    def respond():
        box = QApplication.activeModalWidget()
        try:
            assert isinstance(box, NightMessageBox) and box.parentWidget() is pipe.window
            assert box.defaultButton() == box.button(QMessageBox.StandardButton.Cancel)
            seen.append(box.button(QMessageBox.StandardButton.Yes).text())
            if key == "confirm":
                QTest.mouseClick(box.button(QMessageBox.StandardButton.Yes), Qt.MouseButton.LeftButton)
            elif key == "close":
                box.close()
            else:
                QTest.keyClick(box, key)
        except Exception as exc:
            errors.append(exc)
        finally:
            if box and box.isVisible():
                box.reject()

    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(respond)
    timer.start(20)
    pipe.link.handle(action)
    timer.stop()
    if errors:
        raise errors[0]
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert len(seen) == 1 and not pipe.window.findChildren(QDialog)
    return seen[0]


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Escape, "close"])
def test_native_install_dialog_safe_dismissal(pipe, monkeypatch, key):
    install = Mock()
    monkeypatch.setattr(installer, "install_component", install)
    assert _answer(pipe, "drive-install", key) == "安装网盘组件"
    assert not pipe.notices and not pipe.link.pending
    install.assert_not_called()


@pytest.mark.parametrize("action", ["drive-install", "drive-connect"])
def test_install_uses_worker_and_requires_new_confirmation_for_auth(pipe, package, monkeypatch, action):
    calls = []
    install = installer.install_component

    def offline(token):
        calls.append(get_ident())
        install(token, archive_path=package.archive)

    monkeypatch.setattr(installer, "install_component", offline)
    assert _answer(pipe, action, "confirm") == "安装网盘组件"
    _wait_for(lambda: pipe.link.pending is None)
    assert len(calls) == 1 and calls[0] != get_ident()
    assert [notice["installing"] for notice in pipe.notices] == [True, False]
    assert all(not notice["authorizing"] and not notice["failed"] for notice in pipe.notices)
    assert "通过校验" in pipe.notices[-1]["drive_notice"]
    monkeypatch.setattr(drive, "_connection", lambda rt: None)
    assert _answer(pipe, "drive-connect", Qt.Key.Key_Escape) == "打开浏览器"
    assert len(pipe.notices) == 2 and not pipe.link.pending


@pytest.mark.parametrize("state", ["draft", "locked", "closed", "stale", "lock_during_dialog"])
def test_invalid_session_never_starts_install(pipe, monkeypatch, state):
    install = Mock()
    monkeypatch.setattr(installer, "install_component", install)
    pipe.closed = state == "closed"
    pipe.has_draft = state == "draft"
    pipe.host.state.valid = state != "locked"

    def confirm(*args, **kwargs):
        if state == "stale":
            pipe.generation += 1
        elif state == "lock_during_dialog":
            pipe.host.state.valid = False
        else:
            pytest.fail("失效会话不应弹出对话框")
        return True

    monkeypatch.setattr(drive_link, "night_confirm", confirm)
    pipe.link.handle("drive-install")
    assert not pipe.notices and not pipe.link.pending
    install.assert_not_called()


@pytest.mark.parametrize("action", ["drive-cancel", "lock"])
def test_cancel_or_lock_discards_late_result_and_reentrant_clicks(pipe, monkeypatch, action):
    started, done = Event(), Event()
    calls = []

    def controlled(token):
        calls.append(token)
        started.set()
        token.wait(3)
        done.set()

    def confirm(*args, **kwargs):
        pipe.link.handle("drive-install")
        return True

    monkeypatch.setattr(drive_link, "night_confirm", confirm)
    monkeypatch.setattr(installer, "install_component", controlled)
    pipe.link.handle("drive-install")
    _wait_for(started.is_set)
    for duplicate in ("drive-connect", "drive-install", "drive-disconnect"):
        pipe.link.handle(duplicate)
    assert calls == [pipe.link.pending]
    if action == "lock":
        pipe.generation += 1
        pipe.host.state.valid = False
        pipe.link.cancel()
    else:
        pipe.link.handle(action)
        assert "取消安装" in pipe.notices[-1]["drive_notice"]
    _wait_for(done.is_set)
    assert calls[0].is_set() and not pipe.link.pending and not pipe.link.installing
    assert all(not n["authorizing"] and "通过校验" not in n["drive_notice"] for n in pipe.notices)
    count = len(pipe.notices)
    pipe.link.finished.emit(calls[0], 1, "延迟消息", False)
    assert len(pipe.notices) == count


def test_worker_error_is_sanitized_and_resets_install_state(pipe, monkeypatch):
    monkeypatch.setattr(drive_link, "night_confirm", lambda *args, **kwargs: True)
    monkeypatch.setattr(installer, "install_component", Mock(side_effect=OSError("PRIVATE-PATH")))
    pipe.link.handle("drive-install")
    _wait_for(lambda: pipe.link.pending is None)
    assert len(pipe.notices) == 2 and pipe.notices[1]["failed"] is True
    assert not pipe.notices[1]["installing"] and not pipe.notices[1]["authorizing"]
    assert "PRIVATE-PATH" not in str(pipe.notices)
