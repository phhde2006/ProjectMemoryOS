"""新版工作台采用单行顶栏，保留 Windows 窗口身份和原生缩放、拖动。"""

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QToolButton, QWidget

# 与 workbench/src/ui.css 里的 --bg-rail 和 --text 一致。
RAIL_COLOR = "#050a15"
TEXT_COLOR = "#f4f7ff"

_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_BORDER_COLOR = 34
_DWMWA_CAPTION_COLOR = 35
_DWMWA_TEXT_COLOR = 36
_DWMWA_COLOR_DEFAULT = 0xFFFFFFFF
_SPI_GETHIGHCONTRAST = 0x0042
_HCF_HIGHCONTRASTON = 0x0001


class _HighContrast(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("lpszDefaultScheme", ctypes.c_wchar_p),
    ]


def _colorref(color: str) -> int:
    # Windows COLORREF 用 0x00BBGGRR 表示，和 CSS 的 RGB 顺序相反。
    return int.from_bytes(bytes.fromhex(color[1:]), "little")


def _frame_colors(high_contrast: bool) -> tuple[tuple[int, int], ...]:
    background = _DWMWA_COLOR_DEFAULT if high_contrast else _colorref(RAIL_COLOR)
    text = _DWMWA_COLOR_DEFAULT if high_contrast else _colorref(TEXT_COLOR)
    return (
        (_DWMWA_USE_IMMERSIVE_DARK_MODE, int(not high_contrast)),
        (_DWMWA_BORDER_COLOR, background),
        (_DWMWA_CAPTION_COLOR, background),
        (_DWMWA_TEXT_COLOR, text),
    )


def apply_workbench_frame(hwnd: int) -> bool:
    """只设置这一个窗口。高对比度下交还系统配色，旧系统保留原生边框。"""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        contrast = _HighContrast()
        contrast.cbSize = ctypes.sizeof(contrast)
        if not ctypes.windll.user32.SystemParametersInfoW(
            _SPI_GETHIGHCONTRAST, contrast.cbSize, ctypes.byref(contrast), 0
        ):
            return False

        set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
        applied = False
        for attribute, value in _frame_colors(bool(contrast.dwFlags & _HCF_HIGHCONTRASTON)):
            color = ctypes.c_uint32(value)
            result = set_attribute(
                ctypes.c_void_p(hwnd), attribute, ctypes.byref(color), ctypes.sizeof(color)
            )
            if attribute == _DWMWA_CAPTION_COLOR:
                applied = result == 0
        return applied
    except (AttributeError, OSError):
        # 桌面合成服务不可用时仍可使用 Windows 默认的窗口控制。
        return False

# 移走系统标题行，保留 WS_CAPTION/WS_THICKFRAME，以便 Windows 继续管理贴靠、阴影和系统菜单。
_WM_NCCALCSIZE = 0x0083
_WM_NCHITTEST = 0x0084
_HTCLIENT, _HTCAPTION = 1, 2
_HTLEFT, _HTRIGHT, _HTTOP, _HTTOPLEFT, _HTTOPRIGHT = 10, 11, 12, 13, 14
_HTBOTTOM, _HTBOTTOMLEFT, _HTBOTTOMRIGHT = 15, 16, 17


def _hit_test(x, y, width, height, edge, drag_start, drag_end, bar_height):
    if edge:
        left, right = x < edge, x >= width - edge
        if y < edge:
            return _HTTOPLEFT if left else _HTTOPRIGHT if right else _HTTOP
        if y >= height - edge:
            return _HTBOTTOMLEFT if left else _HTBOTTOMRIGHT if right else _HTBOTTOM
        if left or right:
            return _HTLEFT if left else _HTRIGHT
    if 0 <= y < bar_height and drag_start <= x < drag_end:
        return _HTCAPTION
    return _HTCLIENT


class WindowControls(QWidget):
    """三个系统操作独立于网页，锁定、加载期间以及弹出抽屉时仍可使用。"""

    BUTTON_WIDTH = 46
    BAR_HEIGHT = 55

    def __init__(self, window):
        super().__init__(window)
        self.owner = window
        self.drag_span = (0, 0)
        self.setObjectName("WindowControls")
        self.setFixedSize(self.BUTTON_WIDTH * 3, self.BAR_HEIGHT)
        self.setStyleSheet("""
            QWidget#WindowControls { background: #050a15; }
            QToolButton { border: 0; padding: 0; background: transparent; color: #b1c0d6; }
            QToolButton:hover { background: #14233b; color: #f4f7ff; }
            QToolButton:pressed { background: #1b2c47; color: #ffffff; }
            QToolButton#closeButton:hover { background: #c42b3d; color: white; }
            QToolButton#closeButton:pressed { background: #961f31; color: white; }
        """)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        glyphs = QFont()
        glyphs.setFamilies(["Segoe Fluent Icons", "Segoe MDL2 Assets"])
        glyphs.setPixelSize(12)
        for name, label, glyph, action in (
            ("minimizeButton", "最小化", "\ue921", window.showMinimized),
            ("maximizeButton", "最大化", "\ue922", self.toggle_maximized),
            ("closeButton", "关闭", "\ue8bb", window.close),
        ):
            button = QToolButton(self)
            button.setObjectName(name)
            button.setText(glyph)
            button.setFont(glyphs)
            button.setToolTip(label)
            button.setAccessibleName(label)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setFixedSize(self.BUTTON_WIDTH, self.BAR_HEIGHT)
            button.clicked.connect(action)
            row.addWidget(button)
            if name == "maximizeButton":
                self.max_button = button
        self.reposition()

    def toggle_maximized(self):
        if self.owner.isMaximized():
            self.owner.showNormal()
        else:
            self.owner.showMaximized()

    def reposition(self):
        self.move(self.owner.width() - self.width(), 0)
        self.raise_()
        maximized = self.owner.isMaximized()
        self.max_button.setText("\ue923" if maximized else "\ue922")
        label = "还原" if maximized else "最大化"
        self.max_button.setToolTip(label)
        self.max_button.setAccessibleName(label)

    def native_result(self, msg):
        """非客户区按真实屏幕像素计算，网页提交的拖动范围只占导航栏的非按钮部分。"""
        if msg.message not in (_WM_NCCALCSIZE, _WM_NCHITTEST):
            return None
        hwnd = wintypes.HWND(msg.hWnd)
        user = ctypes.windll.user32
        maximized = user.IsZoomed(hwnd)
        if msg.message == _WM_NCCALCSIZE:
            if maximized and msg.lParam:
                # 最大化外框伸出工作区，必须扣掉这段不可见的边，否则会裁掉四周内容。
                rect = wintypes.RECT.from_address(msg.lParam)
                dpi = user.GetDpiForWindow(hwnd)
                border = user.GetSystemMetricsForDpi(32, dpi) + user.GetSystemMetricsForDpi(92, dpi)
                rect.left += border
                rect.top += border
                rect.right -= border
                rect.bottom -= border
            return 0
        point = wintypes.POINT(ctypes.c_short(msg.lParam).value, ctypes.c_short(msg.lParam >> 16).value)
        rect = wintypes.RECT()
        if not user.ScreenToClient(hwnd, ctypes.byref(point)) or not user.GetClientRect(hwnd, ctypes.byref(rect)):
            return None
        scale = self.owner.devicePixelRatioF()
        start, end = self.drag_span
        return _hit_test(
            point.x, point.y, rect.right, rect.bottom, 0 if maximized else round(6 * scale),
            round(start * scale), round(min(end, self.x()) * scale), round(self.BAR_HEIGHT * scale),
        )
