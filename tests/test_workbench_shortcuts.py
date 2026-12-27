"""只用合成拖放和模拟授权，测试窗口快捷入口的权限与参数边界。"""
import ctypes
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QMimeData, QUrl
from PySide6.QtWidgets import QApplication

from app.desktop.skill_drop import dropped_source
from app.desktop import terminal_window as terminal


def test_folder_or_https_target_only(tmp_path):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(tmp_path))])
    assert dropped_source(mime) == tmp_path
    mime.setUrls([QUrl("file://untrusted/share/skill")])
    assert dropped_source(mime) is None
    mime.setUrls([QUrl("https://github.com/one/repo"), QUrl("https://github.com/two/repo")])
    assert dropped_source(mime) is None
    mime.setUrls([QUrl("https://skills.sh/one/repo/skill?irrelevant=value#tab")])
    assert dropped_source(mime) == "https://skills.sh/one/repo/skill"
    mime = QMimeData()
    mime.setText("https://github.com/one/repo/tree/main/skills/doc")
    assert dropped_source(mime) == mime.text()
    for text in [str(tmp_path), "file:///C:/foo", "http://github.com/one/repo",
                 "https://github.com.evil.test/one/repo", "https://hello@github.com/one/repo",
                 "https://github.com/x/y\nhttps://github.com/y/z", "javascript:alert(1)"]:
        mime.setText(text)
        assert dropped_source(mime) is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 系统授权入口")
def test_terminal_only_for_explicit_choice(monkeypatch):
    _app = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])
    opened = Mock(return_value=42)
    monkeypatch.setattr(terminal, "_open_window", opened)
    monkeypatch.setattr(ctypes.windll.shell32, "IsUserAnAdmin", lambda: 0)
    window = SimpleNamespace(isActiveWindow=lambda:True)
    channel = SimpleNamespace(window=window, host=SimpleNamespace(state=SimpleNamespace(valid=True)),
                              closed=False, changed=Mock())
    for text in ["terminal:admin:cmd exit", "terminal:admin:cmd /c echo", "terminal:admin", "terminal:user:pwsh"]:
        terminal.launch_terminal(channel, text)
    opened.assert_not_called()
    for action, (shell, elevated) in terminal.TERMINAL_ACTIONS.items():
        terminal.launch_terminal(channel, action)
        _, path, args, flag = opened.call_args.args
        assert path.name == "pythonw.exe" and path.is_absolute() and flag is elevated
        assert args[-3:] == ["--workshop-terminal", shell, "admin" if elevated else "user"]
        assert args[:2] == ["-I", "-B"] and Path(args[2]).name == "run_terminal.py" and len(args) == 6
    assert opened.call_count == 4
    opened.reset_mock()
    channel.host.state.valid = False
    terminal.launch_terminal(channel, "terminal:user:cmd")
    opened.assert_not_called()
    channel.host.state.valid = True
    opened.return_value = 5
    terminal.launch_terminal(channel, "terminal:admin:powershell")
    channel.changed.emit.assert_called_once_with("terminal-cancelled")
    assert opened.call_count == 1
    assert terminal.run_terminal(["--workshop-terminal", "powershell", "admin"]) == 3
    assert terminal.run_terminal(["--workshop-terminal", "cmd", "admin", "text"]) == 2


def test_launch_spec_frozen(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    path, args = terminal.launch_spec("cmd", False)
    assert path.name == "ProjectMemoryOS.Desktop.exe" and path.is_absolute()
    assert args == ["--workshop-terminal", "cmd", "user"]
    with pytest.raises(ValueError):
        terminal.launch_spec("cmd.exe /c echo", False)


@pytest.mark.skipif(sys.platform != "win32", reason="仅模拟系统动词，不发出 UAC")
def test_runas_separate_from_normal(monkeypatch):
    invoke = Mock(return_value=45)
    monkeypatch.setattr(ctypes.windll.shell32, "ShellExecuteW", invoke)
    parent = SimpleNamespace(winId=lambda:1)
    for admin in (True, False):
        exe, args = terminal.launch_spec("powershell", admin)
        assert terminal._open_window(parent, exe, args, admin) == 45
        assert invoke.call_args.args[1] == ("runas" if admin else "open")
        assert invoke.call_args.args[-1] == 3


def test_custom_window_layout_and_lifecycle(monkeypatch):
    _app = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])
    from app.desktop.terminal_widget import TerminalWidget
    started = []
    monkeypatch.setattr(TerminalWidget, "start", lambda self, shell: started.append(shell))
    for shell, admin in (("cmd",False), ("powershell",True)):
        panel = terminal.TerminalWindow(shell, admin)
        panel.resize(708, 420)
        panel.show()
        _app.processEvents()
        assert started[-1] == shell
        assert panel.terminal.isVisible() and panel.terminal.width() == panel.width()
        assert panel.controls[-1].geometry().right() <= panel.width()-149
        panel.terminal.exited.emit(0)
        assert not panel.controls[1].isEnabled() and "退出码 0" in panel.status.text()
        panel.close()
        panel.deleteLater()
        _app.processEvents()
