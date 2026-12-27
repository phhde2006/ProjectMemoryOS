"""独立离屏进程中的交互终端检查。只使用固定测试文本，不输出终端内容。"""

import ctypes
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest


@pytest.mark.parametrize("case", ["widget", "cmd", "powershell", "stop", "clear-cmd", "clear-powershell",
                                  "window-cmd", "window-powershell", "window-close"])
def test_terminal_offscreen(case, tmp_path):
    if sys.platform != "win32":
        pytest.skip("ConPTY 仅适用于 Windows")
    if ctypes.windll.shell32.IsUserAnAdmin():
        pytest.skip("仅在普通用户会话测试")
    # 只继承系统启动所需的环境。隔离主目录、命令历史、临时文件和 PowerShell 模块。
    system = Path(os.environ["SystemRoot"]) / "System32"
    powershell = system / "WindowsPowerShell/v1.0"
    env = {key: os.environ[key] for key in ("SystemRoot", "SystemDrive", "WINDIR") if key in os.environ}
    env.update(QT_QPA_PLATFORM="offscreen", APPDATA=str(tmp_path), LOCALAPPDATA=str(tmp_path),
               USERPROFILE=str(tmp_path), HOME=str(tmp_path), TEMP=str(tmp_path), TMP=str(tmp_path),
               COMSPEC=str(system / "cmd.exe"), PATH=os.pathsep.join(map(str, (system, powershell))),
               PSModulePath=str(powershell / "Modules"))
    run = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), case],
        env=env, cwd=tmp_path, timeout=35, creationflags=subprocess.CREATE_NO_WINDOW,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
    )
    # 仅返回阶段号，不把被测终端的文本、提示符或路径带入测试日志。
    assert run.returncode == 0, f"终端测试未通过，检查阶段 {run.returncode}"


def _windows():
    from ctypes import wintypes
    user = ctypes.windll.user32
    windows = set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def inspect(hwnd, _):
        handle = wintypes.HWND(hwnd)
        if user.IsWindowVisible(handle):
            name = ctypes.create_unicode_buffer(128)
            user.GetClassNameW(handle, name, len(name))
            pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(handle, ctypes.byref(pid))
            windows.add((hwnd, pid.value, name.value))
        return True

    if not user.EnumWindows(inspect, 0):
        raise RuntimeError
    return windows


def _window_test(app, shell):
    """新窗口首次启动、正常退出、再开并在运行中关闭。测试进程只返回阶段码。"""
    global stage
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from app.desktop.terminal_window import TerminalWindow

    assert app.platformName() == "offscreen" and Path.home() == Path.cwd()
    app.setQuitOnLastWindowClosed(False)
    baseline = _windows()
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = ctypes.c_void_p
    if shell == "close":
        stage = 51
        window = TerminalWindow("cmd", False)
        window.showMaximized()
        window.close()
        QTest.qWait(100)
        session = window.terminal._session
        if session is not None:
            window.terminal.stop()
            session.join(2)
            raise AssertionError
        return

    def wait(condition, seconds=6):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            app.processEvents()
            for _, pid, name in _windows() - baseline:
                if pid in (os.getpid(), getattr(session, "pid", None)) or name in {
                        "ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"}:
                    raise AssertionError
            if errors:
                raise AssertionError
            if condition():
                return
            time.sleep(.012)
        raise TimeoutError

    def enter(text):
        QTest.keyClicks(widget, text)
        QTest.keyClick(widget, Qt.Key.Key_Return)

    for reopen in (False, True):
        stage = 52 if not reopen else 60
        window = TerminalWindow(shell, False)
        widget = window.terminal
        errors, codes = [], []
        widget.failed.connect(errors.append)
        widget.exited.connect(codes.append)
        session = handle = None
        try:
            window.showMaximized()
            wait(lambda: widget._session is not None)
            session = widget._session
            stage += 1
            wait(lambda: session.pid is not None)
            handle = ctypes.c_void_p(kernel.OpenProcess(0x00100000, False, session.pid))
            assert handle.value
            assert window.controls[1].isEnabled() and window.status.text().endswith("本机终端")
            stage += 1
            wait(lambda: ">" in "".join(widget._screen.display))
            enter("echo PMOS_TERMINAL_WINDOW_OK")
            wait(lambda: any(line.strip() == "PMOS_TERMINAL_WINDOW_OK" for line in widget._screen.display))
            wait(lambda: widget._screen.display[widget._screen.cursor.y].rstrip().endswith(">"))
            prompt = ("" if shell == "cmd" else "PS ") + str(Path.cwd()) + ">"
            QTest.mouseClick(window.controls[2], Qt.MouseButton.LeftButton)
            # 离屏桌面较窄，长工作路径可能换成多行。提示符首字符须在左上角。
            assert "".join(widget._screen.display).rstrip() == prompt
            assert widget._scroll.maximum() == 0 and widget._screen.display[widget._screen.cursor.y].rstrip().endswith(">")
            stage += 1
            if not reopen:
                enter("exit 7")
                wait(lambda: codes)
                assert codes == [7] and "退出码 7" in window.status.text()
                assert not window.controls[1].isEnabled() and "关闭窗口" in window.hint.text()
                assert window.controls[0].isEnabled() and window.controls[2].isEnabled()
            window.close()
            stage += 1
            wait(lambda: not session.is_alive())
            assert not window.isVisible() and session.error is None and widget._session is None
            assert not widget._timer.isActive() and kernel.WaitForSingleObject(handle, 1000) == 0
        finally:
            window.close()
            if session is not None:
                session.stop()
                session.join(2)
            if handle:
                kernel.CloseHandle(handle)
            window.deleteLater()
            QTest.qWait(30)


def _run(case):
    global stage
    stage = 2
    if ctypes.windll.shell32.IsUserAnAdmin():
        raise RuntimeError
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from PySide6.QtCore import Qt, QPoint
    from PySide6.QtGui import QInputMethodEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMessageBox
    from app.desktop.terminal_widget import TerminalWidget, _Session

    stage = 3
    app = QApplication([])
    if case.startswith("window-"):
        return _window_test(app, case[7:])
    w = TerminalWidget()
    # 按实际字体与临时目录长度留够一行；跨行编辑另用固定网格验证。
    width = w._cw * (len(str(Path.cwd())) + 80) + 40 if case.startswith("clear-") else 940
    w.resize(width, 520)
    w.show()
    app.processEvents()
    errors, codes = [], []
    w.failed.connect(errors.append)
    w.exited.connect(codes.append)
    key, mod = Qt.Key, Qt.KeyboardModifier

    def commit(text):
        event = QInputMethodEvent()
        event.setCommitString(text)
        app.sendEvent(w, event)

    def enter(text):
        commit(text)
        QTest.keyClick(w, key.Key_Return)

    if case == "widget":
        stage = 4
        w.start("cmd /c echo")
        assert len(errors) == 1 and w._session is None
        fake = w._session = _Session("cmd", (80, 25))
        w._stream.feed("\x1b[31m中文\x1b[0m test")
        assert w._screen.buffer[0][0].fg == "red"
        assert not w.grab().isNull()
        start = QPoint(w._pad, w._pad + 1)
        end = start + QPoint(w._cw * 4, 0)
        QTest.mousePress(w, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseRelease(w, Qt.MouseButton.LeftButton, pos=end)
        QTest.keyClick(w, key.Key_C, mod.ControlModifier)
        assert app.clipboard().text() == "中文" and fake.outgoing.empty()
        stage = 5
        w.clear_view()
        QTest.keyClick(w, key.Key_C, mod.ControlModifier)
        QTest.keyClick(w, key.Key_Left)
        QTest.keyClick(w, key.Key_Tab)
        assert [fake.outgoing.get_nowait() for _ in range(3)] == ["\x03", "\x1b[D", "\t"]
        app.sendEvent(w, QInputMethodEvent("zhong", []))
        assert w._preedit == "zhong" and fake.outgoing.empty() and not w.grab().isNull()
        commit("输入")
        assert fake.outgoing.get_nowait() == "输入"
        stage = 6
        app.clipboard().setText("一\n二")
        QMessageBox.question = lambda *args: QMessageBox.StandardButton.No
        QTest.keyClick(w, key.Key_V, mod.ControlModifier | mod.ShiftModifier)
        commit("一\u2028二")
        commit("\x1b[31m")
        assert fake.outgoing.empty()
        QMessageBox.question = lambda *args: QMessageBox.StandardButton.Yes
        w.paste_clipboard()
        assert fake.outgoing.get_nowait() == "一\r二"
        commit("长" * 300)
        assert fake.outgoing.get_nowait() + fake.outgoing.get_nowait() == "长" * 300
        stage = 7
        w._stream.feed("line\r\n" * 100)
        w._sync_scroll()
        assert w._scroll.maximum() > 0 and w._scroll.isVisible()
        QTest.keyClick(w, key.Key_PageUp, mod.ShiftModifier)
        assert w._scroll.value() < w._scroll.maximum()
        width = w._screen.columns
        QTest.keyClick(w, key.Key_Plus, mod.ControlModifier)
        assert w._font_size == 17
        w.resize(600, 400)
        app.processEvents()
        assert w._screen.columns < width and fake.size == (w._screen.columns, w._screen.lines)
        w.clear_view()
        assert w._scroll.maximum() == 0 and not "".join(w._screen.display).strip()
        stage = 17
        assert w._screen.cursor.y == 0 and w._cursor_rect().top() == w._pad
        w._stream.feed("prev\r\n" * 60 + "\x1b[32mC:\\目录>\x1b[0mecho first")
        w._sync_scroll()
        last = w._screen.lines
        column = w._screen.cursor.x
        w._scroll.setValue(0)
        w._anchor, w._end = (0, 0), (1, 5)
        w.clear_view()
        assert w._screen.cursor.y == 0 and w._screen.cursor.x == column
        assert w._selection() is None and w._scroll.maximum() == 0 and not w._scroll.isVisible()
        assert w._screen.display[0].rstrip() == "C:\\目录>echo first"
        assert w._screen.buffer[0][0].fg == "green" and fake.outgoing.empty()
        assert not "".join(w._screen.display[1:]).strip()
        # ConPTY 回显使用绝对行号，复现刚清屏后按键又跳到底部的情形。
        w._stream.feed(f"\x1b[{last};{column + 1}H!\r\nfirst!\r\nC:\\目录>")
        w._stream.feed(f"\x1b[{last};9H")
        assert w._screen.cursor.y == 2
        assert w._screen.display[0].rstrip().endswith("first!") and w._screen.display[1].strip() == "first!"
        assert w._screen.display[2].rstrip() == "C:\\目录>"
        w.clear_view()
        w.clear_view()
        assert w._screen.display[0].rstrip() == "C:\\目录>" and w._screen.cursor.y == 0
        w._stream.feed("x\r\n" * (last + 3))
        w._sync_scroll()
        assert len(w._screen.history.top) == w._scroll.maximum() == 4
        assert w._screen.cursor.y == last - 1
        stage = 18
        w._stream.feed("C:\\projects>" + "x" * w._screen.columns)
        w.clear_view()
        assert w._screen.cursor.y == 1 and w._screen.cursor.x == len("C:\\projects>")
        assert "".join(w._screen.display[:2]).rstrip() == "C:\\projects>" + "x" * w._screen.columns
        assert not w._screen.history.top and fake.outgoing.empty()
        w.resize(600, 300)
        app.processEvents()
        assert w._screen.display[0].startswith("C:\\projects>") and w._screen.cursor.y == 1
        w._stream.feed("\x1b[H\x1b[2J\x1b[3Jnew")
        assert w._screen.display[0].rstrip() == "new" and w._screen.cursor.y == 0
        stage = 19
        w._stream.feed("\x1b[H\x1b[2J\x1b[3JPS C:\\projects> ")
        w.clear_view()
        assert not w.grab().isNull()
        w.resize(600, 225)
        app.processEvents()
        assert w._screen.display[0].rstrip() == "PS C:\\projects>" and w._screen.cursor.y == 0
        w.stop()
        w.clear_view()
        assert w._screen.cursor.x == w._screen.cursor.y == 0 and not "".join(w._screen.display).strip()
        w.stop()
        return

    stage = 8
    baseline = _windows()
    w.start("cmd" if case == "stop" else case.removeprefix("clear-"))
    session = w._session
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = None

    def wait(condition, seconds=7):
        global stage
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            app.processEvents()
            for _, pid, name in _windows() - baseline:
                if pid == session.pid or name in {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"}:
                    stage = 25
                    raise RuntimeError
            if errors:
                stage += 30
                raise RuntimeError
            if condition():
                return
            time.sleep(.012)
        raise TimeoutError

    try:
        stage = 9
        wait(lambda: session.pid is not None)
        handle = ctypes.c_void_p(kernel.OpenProcess(0x00100000, False, session.pid))
        assert handle.value
        stage = 10
        wait(lambda: ">" in "".join(w._screen.display))
        if case == "stop":
            stage = 11
            w.stop()
            w.stop()
            wait(lambda: not session.is_alive())
            assert session.error is None
        elif case.startswith("clear-"):
            stage = 71
            cmd = case == "clear-cmd"
            # 更换目录，确保清屏沿用真实提示符，不从父进程的当前目录拼接。
            target = Path.cwd() / "work"
            target.mkdir()
            enter("cd work")
            prompt = ("" if cmd else "PS ") + str(target) + ">"
            wait(lambda: w._screen.display[w._screen.cursor.y].rstrip() == prompt)
            stage = 72
            enter("for /L %i in (1,1,75) do @echo %i" if cmd else "1..75")
            wait(lambda: w._scroll.maximum() > 0 and w._screen.display[-1].rstrip() == prompt)
            stage = 77
            commit("echo PMOS_KEEP")
            wait(lambda: w._screen.display[-1].rstrip().endswith("echo PMOS_KEEP"))
            stage = 73
            before = w._screen.display[-1]
            column = w._screen.cursor.x
            w._scroll.setValue(0)
            w.clear_view()
            assert w._screen.display[0] == before and w._screen.cursor.y == 0
            assert w._cursor_rect().top() == w._pad and w._screen.cursor.x == column
            assert w._scroll.maximum() == 0 and not "".join(w._screen.display[1:]).strip()
            stage = 74
            commit("_OK")
            wait(lambda: w._screen.display[0].rstrip().endswith("PMOS_KEEP_OK"))
            assert w._screen.cursor.y == 0
            QTest.keyClick(w, key.Key_Return)
            wait(lambda: w._screen.display[1].strip() == "PMOS_KEEP_OK"
                 and w._screen.display[w._screen.cursor.y].rstrip() == prompt)
            assert 1 < w._screen.cursor.y <= 3 and w._scroll.maximum() == 0
            stage = 75
            w.clear_view()
            w.clear_view()
            assert w._screen.display[0].rstrip() == prompt and w._screen.cursor.y == 0
            enter("echo PMOS_AFTER")
            wait(lambda: w._screen.display[1].strip() == "PMOS_AFTER"
                 and w._screen.display[w._screen.cursor.y].rstrip() == prompt)
            stage = 76
            enter("cls")
            wait(lambda: w._screen.cursor.y == 0 and w._screen.display[0].rstrip() == prompt)
            assert not "".join(w._screen.display[1:]).strip() and w._scroll.maximum() == 0
            enter("echo PMOS_CLS")
            wait(lambda: w._screen.display[1].strip() == "PMOS_CLS"
                 and w._screen.display[w._screen.cursor.y].rstrip() == prompt)
            stage = 78
            w.clear_view()
            w.resize(w.width(), 360)
            QTest.qWait(120)
            assert w._screen.display[0].rstrip() == prompt
            enter("echo PMOS_RESIZED")
            wait(lambda: w._screen.display[1].strip() == "PMOS_RESIZED"
                 and w._screen.display[w._screen.cursor.y].rstrip() == prompt)
            stage = 79
            suffix = "q" * w._screen.columns
            commit("echo " + suffix)
            wait(lambda: "".join(w._screen.display).rstrip().endswith(suffix))
            w.clear_view()
            assert w._screen.cursor.y == 1 and w._screen.display[0].startswith(prompt)
            assert "".join(w._screen.display[:2]).rstrip().endswith(suffix)
            QTest.keyClick(w, key.Key_Backspace)
            wait(lambda: "".join(w._screen.display[:2]).rstrip().endswith("echo " + suffix[:-1]))
            QTest.keyClick(w, key.Key_Return)
            wait(lambda: w._screen.display[2].rstrip() == suffix[:-1]
                 and w._screen.display[w._screen.cursor.y].rstrip() == prompt)
            assert w._session is session
            enter("exit 7")
            wait(lambda: codes)
            assert codes == [7]
        else:
            stage = 12
            w.resize(880, 460)
            app.processEvents()
            enter("echo PMOS_TERMINAL_OK")
            wait(lambda: any(line.strip() == "PMOS_TERMINAL_OK" for line in w._screen.display))
            stage = 13
            if case == "powershell":
                enter("Write-Host '中文测试' -ForegroundColor Green")
            else:
                enter("echo 中文测试")
            wait(lambda: any(line.strip() == "中文测试" for line in w._screen.display))
            if case == "powershell":
                stage = 14
                row = next(i for i, line in enumerate(w._screen.display) if line.strip() == "中文测试")
                assert w._screen.buffer[row][0].fg != "default"
            stage = 15
            enter("exit 7")
            wait(lambda: codes)
            assert codes == [7]
        stage = 16
        assert kernel.WaitForSingleObject(handle, 1000) == 0
        assert not session.is_alive()
    finally:
        w.stop()
        session.stop()
        session.join(2)
        if handle:
            kernel.CloseHandle(handle)
        w.close()


if __name__ == "__main__":
    stage = 1
    try:
        _run(sys.argv[1])
    except Exception:
        sys.exit(stage)
