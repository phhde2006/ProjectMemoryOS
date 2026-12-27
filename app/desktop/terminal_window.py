"""独立工坊终端。命令仅来自原生终端本身，渲染工作台不能向会话注入输入。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import subprocess
import sys

from PySide6.QtCore import QResource, QTimer, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton, QVBoxLayout, QWidget

from app.desktop.icons import RESOURCES_DIR
from app.desktop.night_dialog import NightMessageBox, _font, register_workbench_fonts
from app.desktop.window_frame import WindowControls, apply_workbench_frame

SHELLS = {"cmd": "命令提示符 · CMD", "powershell": "Windows PowerShell"}
TERMINAL_ACTIONS = {
    "terminal:" + mode + ":" + shell: (shell, mode == "admin")
    for mode in ("user", "admin") for shell in SHELLS
}


def launch_spec(shell: str, elevated: bool) -> tuple[Path, list[str]]:
    """参数只来自固定枚举。绝不接受工作目录、启动脚本、命令文本或自定义解释器。"""
    if shell not in SHELLS or type(elevated) is not bool:
        raise ValueError("未知终端类型")
    args = ["--workshop-terminal", shell, "admin" if elevated else "user"]
    if getattr(sys, "frozen", False):
        return Path(sys.executable).with_name("ProjectMemoryOS.Desktop.exe"), args
    root = Path(__file__).resolve().parents[2]
    exe = root / ".venv/Scripts/pythonw.exe"
    if not exe.is_file():
        exe = Path(sys.executable).with_name("pythonw.exe")
    return exe, ["-I", "-B", str(root / "scripts/run_terminal.py"), *args]


def _open_window(parent, exe, args, elevated):
    # 只有显式的管理员项使用系统 runas。提权后的终端不与普通权限的窗口建立控制连接。
    invoke = ctypes.windll.shell32.ShellExecuteW
    invoke.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
                       wintypes.LPCWSTR, ctypes.c_int)
    invoke.restype = ctypes.c_ssize_t
    return invoke(int(parent.winId()), "runas" if elevated else "open", str(exe),
                  subprocess.list2cmdline(args), str(exe.parent), 3)


def launch_terminal(channel, action: str):
    if (action not in TERMINAL_ACTIONS or channel.closed or not channel.host.state.valid
            or not channel.window.isActiveWindow() or QApplication.activeModalWidget() is not None):
        return
    shell, elevated = TERMINAL_ACTIONS[action]
    try:
        exe, args = launch_spec(shell, elevated)
        if sys.platform != "win32" or not exe.is_file():
            raise OSError
        if ctypes.windll.shell32.IsUserAnAdmin() and not elevated:
            NightMessageBox.warning(channel.window, "当前工坊已提升权限",
                "如需普通终端，请以普通权限启动工坊。也可以从菜单明确选择管理员终端。")
            return
        code = _open_window(channel.window, exe, args, elevated)
        if code == 5 and elevated:
            channel.changed.emit("terminal-cancelled")
        elif code <= 32:
            raise OSError
    except OSError:
        NightMessageBox.warning(channel.window, "未能打开终端", "请检查工坊桌面组件和系统权限。")


_STYLE = """
QMainWindow, QWidget#consoleRoot {background:#070e19; color:#dfebff;}
QFrame#titleRow {background:#050a15; border-bottom:1px solid #192b43;}
QLabel {background:transparent;color:#dae8ff;border:0;}
QLabel#identity {color:#7dc6ff;font-weight:600;font-size:16px;}
QLabel#privilege {color:#8da8cb;border:1px solid #253856;border-radius:6px;padding:3px 9px;}
QLabel#privilege[admin=true] {color:#ffcf88;background:#2c2319;border-color:#76582f;}
QPushButton {background:transparent; padding:5px 11px; border:1px solid #263c57; border-radius:6px; color:#c6d9f4;}
QPushButton:hover,QPushButton:focus {background:#162942;border-color:#4a84b9;color:#fff;}
QPushButton:disabled {color:#536580;}
QFrame#statusRow {background:#0a1423;border-top:1px solid #1a2c46;}
QFrame#statusRow QLabel {font-size:12px;color:#91aacc;}
QLabel#live {color:#62dace;}
"""


class TerminalWindow(QMainWindow):
    def __init__(self, shell, elevated):
        super().__init__()
        from app.desktop.terminal_widget import TerminalWidget
        label = SHELLS[shell]
        mode = "管理员" if elevated else "普通权限"
        self.setWindowTitle(f"{label} · {mode} · 记忆工坊")
        self.setWindowIcon(QIcon(str(RESOURCES_DIR / "pmos.ico")))
        self.setFont(_font(14))
        self.setStyleSheet(_STYLE)
        self.setMinimumSize(688, 360)
        self.resize(1100, 720)
        root = QWidget()
        root.setObjectName("consoleRoot")
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        top = QFrame()
        top.setObjectName("titleRow")
        top.setFixedHeight(56)
        bar = QHBoxLayout(top)
        bar.setSpacing(10)
        bar.setContentsMargins(18, 0, 154, 0)
        title = QLabel(">_   " + label)
        title.setObjectName("identity")
        bar.addWidget(title)
        badge = QLabel(mode)
        badge.setObjectName("privilege")
        badge.setProperty("admin", elevated)
        bar.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
        bar.addStretch()
        self.terminal = TerminalWidget()
        self.controls = []
        for text, tip, operation in (
            ("复制", "复制所选内容 · Ctrl+Shift+C", self.terminal.copy_selection),
            ("粘贴", "粘贴 · Ctrl+Shift+V", self.terminal.paste_clipboard),
            ("清屏", "清除历史输出，保留当前提示符与输入", self.terminal.clear_view),
        ):
            btn = QPushButton(text)
            btn.setToolTip(tip)
            btn.clicked.connect(operation)
            btn.clicked.connect(self.terminal.setFocus)
            btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            self.controls.append(btn)
            bar.addWidget(btn)
        layout.addWidget(top)
        layout.addWidget(self.terminal, 1)
        foot = QFrame()
        foot.setObjectName("statusRow")
        foot.setFixedHeight(31)
        line = QHBoxLayout(foot)
        line.setContentsMargins(15, 0, 16, 0)
        self.status = QLabel("●  本机终端")
        self.status.setObjectName("live")
        line.addWidget(self.status)
        line.addStretch()
        self.hint = QLabel("Ctrl+C 中断   ·   Ctrl+Shift+V 粘贴   ·   Ctrl+滚轮 调整字号")
        line.addWidget(self.hint)
        layout.addWidget(foot)
        self.frame = WindowControls(self) if QApplication.platformName() == "windows" else None
        self.terminal.failed.connect(self._ended)
        self.terminal.exited.connect(lambda code: self._ended(f"进程已退出  ·  退出码 {code}"))
        self.terminal.setFocus()
        # 首次布局后再启动。窗口在事件循环开始前关闭时，必须一并取消待启动的会话。
        self._startup = QTimer(self, singleShot=True)
        self._startup.timeout.connect(lambda: self.terminal.start(shell))
        self._startup.start(0)

    def _ended(self, message):
        self.status.setText(message)
        self.controls[1].setEnabled(False)
        self.hint.setText("可复制输出或关闭窗口")

    def _sync_frame(self):
        if self.frame:
            self.frame.reposition()
            self.frame.drag_span = (0, self.controls[0].x() - 6)

    def showEvent(self, event):
        super().showEvent(event)
        if self.frame:
            apply_workbench_frame(int(self.winId()))
            self._sync_frame()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "frame"):
            self._sync_frame()

    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, "frame"):
            self._sync_frame()

    def nativeEvent(self, kind, message):
        if getattr(self, "frame", None):
            result = self.frame.native_result(wintypes.MSG.from_address(int(message)))
            if result is not None:
                return True, result
        return super().nativeEvent(kind, message)

    def closeEvent(self, event):
        self._startup.stop()
        self.terminal.stop()
        super().closeEvent(event)


def run_terminal(args: list[str]) -> int:
    if (len(args) != 3 or args[0] != "--workshop-terminal" or args[1] not in SHELLS
            or args[2] not in ("admin", "user") or sys.platform != "win32"):
        return 2
    elevated = args[2] == "admin"
    if bool(ctypes.windll.shell32.IsUserAnAdmin()) != elevated:
        return 3
    # 仅清理这个独立终端进程的工坊环境，避免令牌或内部会话标识传给 Shell。
    for key in list(os.environ):
        if key.upper().startswith("PMOS_") or key in {"PYTHONHOME", "PYTHONPATH"}:
            os.environ.pop(key, None)
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ProjectMemoryOS.Terminal")
    app = QApplication([sys.argv[0]])
    if QResource.registerResource(str(RESOURCES_DIR / "workbench.rcc")):
        register_workbench_fonts()
    try:
        window = TerminalWindow(args[1], elevated)
    except (ImportError, OSError):
        NightMessageBox.warning(None, "终端组件未就绪", "请修复工作台的 pywinpty 和 pyte 依赖后重试。")
        return 4
    window.showMaximized()
    return app.exec()
