"""本机交互终端。仅接收当前控件的键盘、输入法与经确认的粘贴操作。"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from pathlib import Path
import queue
import threading

import pyte
from PySide6.QtCore import QEvent, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import QApplication, QMessageBox, QScrollBar, QWidget
from wcwidth import wcswidth


_BG = QColor("#070e19")
_FG = QColor("#e0ebff")
_ACCENT = QColor("#83c8ff")
_SELECT = QColor("#254977")
_NAMES = ("black", "red", "green", "brown", "blue", "magenta", "cyan", "white")
_COLORS = {
    name: QColor(value) for name, value in zip(
        _NAMES + tuple("bright" + name for name in _NAMES),
        ("#111a2c", "#ff7e8b", "#61dcb1", "#e7c37b", "#72a4ff", "#cfa1fd", "#70d5f5", "#d8e6fa",
         "#7c90ae", "#ffa3a9", "#84f0c4", "#ffe198", "#a3c5ff", "#e6bdff", "#97ebff", "#ffffff"),
    )
}
_COLORS["bfightmagenta"] = _COLORS["brightmagenta"]
_START_ERROR = "无法启动系统终端，请检查 Windows 伪控制台支持。"
_IO_ERROR = "终端连接已中断，请重新打开终端。"
_INVALID = "请选择 CMD 或 PowerShell。"
_SHELLS = {
    "cmd": ("cmd.exe", " /d"),
    "powershell": ("WindowsPowerShell/v1.0/powershell.exe", " -NoLogo -NoProfile"),
}


def _shell_path(shell):
    # 不从 PATH、环境变量或调用方取可执行程序和命令行。
    system = ctypes.create_unicode_buffer(32768)
    n = ctypes.windll.kernel32.GetSystemDirectoryW(system, len(system))
    if not 0 < n < len(system):
        raise OSError
    relative, args = _SHELLS[shell]
    return str(Path(system.value) / relative), args


def _close_pty(pty):
    # 使用 ConPTY 已持有的子进程句柄，不能按名称或可重用的 PID 查杀进程。
    kernel = ctypes.windll.kernel32
    handle = wintypes.HANDLE(pty.fd)
    if pty.pid and kernel.GetProcessId(handle) == pty.pid and kernel.WaitForSingleObject(handle, 0) == 258:
        kernel.TerminateProcess(handle, 1)
        kernel.WaitForSingleObject(handle, 1000)
    pty.cancel_io()


class _Session(threading.Thread):
    """由单个线程持有原生 PTY，避开高层 PtyProcess 的本机网络转发。"""

    def __init__(self, shell, size):
        super().__init__(name="pmos-conpty", daemon=False)
        self.shell = shell
        self.size = size
        self.pid = None
        self.incoming = queue.Queue(maxsize=256)
        self.outgoing = queue.Queue(maxsize=256)
        self.closing = threading.Event()
        self.wake = threading.Event()
        self.code = None
        self.error = None

    def stop(self, *_):
        self.closing.set()
        self.wake.set()

    def run(self):
        pty = None
        try:
            from winpty import PTY, Backend

            exe, args = _shell_path(self.shell)
            size = self.size
            pty = PTY(*size, backend=Backend.ConPTY)
            if self.closing.is_set():
                return
            if not pty.spawn(exe, cmdline=args, cwd=str(Path.home())):
                raise OSError
            self.pid = pty.pid
            while not self.closing.is_set():
                if self.size != size:
                    size = self.size
                    pty.set_size(*size)
                if not self.outgoing.empty():
                    pty.write(self.outgoing.get_nowait())
                try:
                    text = pty.read(blocking=False)
                except Exception:
                    if pty.isalive():
                        raise
                    text = ""
                if text:
                    while not self.closing.is_set():
                        try:
                            self.incoming.put(text, timeout=.05)
                            break
                        except queue.Full:
                            continue
                elif not pty.isalive():
                    self.code = ctypes.c_int32(pty.get_exitstatus() or 0).value
                    break
                elif self.outgoing.empty():
                    self.wake.wait(.012)
                    self.wake.clear()
        except Exception:
            if not self.closing.is_set():
                self.error = _IO_ERROR if self.pid else _START_ERROR
        finally:
            if pty is not None and self.pid and self.code is None:
                try:
                    _close_pty(pty)
                except Exception:
                    self.error = _IO_ERROR


def _color(name, default):
    if name == "default":
        return default
    if name in _COLORS:
        return _COLORS[name]
    return QColor("#" + name) if len(name) == 6 else default


_K = Qt.Key
_M = Qt.KeyboardModifier
_KEYS = {
    _K.Key_Return: "\r", _K.Key_Enter: "\r", _K.Key_Backspace: "\x7f",
    _K.Key_Tab: "\t", _K.Key_Backtab: "\x1b[Z", _K.Key_Escape: "\x1b",
    _K.Key_Insert: "\x1b[2~", _K.Key_Delete: "\x1b[3~",
    _K.Key_PageUp: "\x1b[5~", _K.Key_PageDown: "\x1b[6~",
    **{_K.Key_F1 + i: "\x1bO" + letter for i, letter in enumerate("PQRS")},
    **{_K.Key_F5 + i: f"\x1b[{code}~" for i, code in enumerate((15, 17, 18, 19, 20, 21, 23, 24))},
}
_ARROWS = {_K.Key_Up: "A", _K.Key_Down: "B", _K.Key_Right: "C", _K.Key_Left: "D",
           _K.Key_Home: "H", _K.Key_End: "F"}


class _TerminalScreen(pyte.HistoryScreen):
    """清屏后把当前输入行移到首行，并换算 ConPTY 回显中的绝对行号。"""

    shell = None

    def reset(self):
        self._origin = 0
        self._after_cls = False
        self._drawing = False
        super().reset()

    def clear_to_prompt(self, live):
        # 直接保留终端回显的字符格，包括当前目录、颜色、宽字符和未提交的输入。
        # 不猜测工作目录，也不向可能正在运行其他程序的会话注入命令。
        first = last = self.cursor.y
        while first and getattr(self.buffer[first - 1], "wrapped", False):
            first -= 1
        while last + 1 < self.lines and getattr(self.buffer[last], "wrapped", False):
            last += 1
        keep = [self.buffer[row] for row in range(first, last + 1)] if live else []
        self._origin = self._origin + first if live else 0
        self.buffer.clear()
        self.buffer.update(enumerate(keep))
        self.history.top.clear()
        self.history.bottom.clear()
        self.cursor.y -= first
        if not live:
            self.cursor.x = 0
        self.dirty.update(range(self.lines))

    def _logical_row(self, line):
        # 光标显式回到已清空的区域（例如 cls 的 Home）时，重新对齐两个屏幕。
        row = line or 1
        if row <= self._origin:
            self._origin = 0
        return row - self._origin

    def cursor_position(self, line=None, column=None):
        super().cursor_position(self._logical_row(line), column)

    def cursor_to_line(self, line=None):
        super().cursor_to_line(self._logical_row(line))

    def draw(self, data):
        self._after_cls = False
        self._drawing = True
        try:
            super().draw(data)
        finally:
            self._drawing = False

    def index(self):
        if self._after_cls:
            # CMD 在清屏并归位后先发一次空换行，PowerShell 则直接写入提示符。
            self._after_cls = False
            if self.cursor.y == self.cursor.x == 0:
                self._origin = 1
                return
        self.buffer[self.cursor.y].wrapped = self._drawing
        if self._origin and self.cursor.y + self._origin >= self.lines - 1:
            # 后端已经触底，前端还有空行。每次滚动消耗一行偏移，直到重新同步。
            self._origin -= 1
        super().index()

    def erase_in_display(self, how=0, *args, **kwargs):
        super().erase_in_display(how, *args, **kwargs)
        if how in (2, 3):
            self._after_cls = how == 3 and self.shell == "cmd" and self.cursor.y == self.cursor.x == 0
            for line in self.buffer.values():
                line.wrapped = False

    def resize(self, lines=None, columns=None):
        origin = self._origin
        if lines and lines < self.lines and not self.margins:
            # 即使光标本来就在第一行，也应先裁掉下方空行。绘制会创建空的字符行，
            # 不能仅根据 buffer 中是否存在该行来判断，否则缩窗会把提示符移走。
            minimum = max(lines, self.cursor.y + 1)
            while self.lines > minimum:
                tail = self.buffer.get(self.lines - 1)
                if tail and any(cell != self.default_char for cell in tail.values()):
                    break
                self.lines -= 1
                self.buffer.pop(self.lines, None)
        old_columns = self.columns
        super().resize(lines, columns)
        self.ensure_vbounds()
        if self.columns != old_columns:
            self.ensure_hbounds()
        self._origin = min(origin, self.lines - 1 - self.cursor.y)


class TerminalWidget(QWidget):
    exited = Signal(int)
    failed = Signal(str)
    _pad = 10

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAccessibleName("交互终端")
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self._session = None
        self._screen = _TerminalScreen(80, 24, history=3000)
        self._stream = pyte.Stream(self._screen)
        self._anchor = self._end = None
        self._preedit = ""
        self._scroll = QScrollBar(Qt.Orientation.Vertical, self)
        self._scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._scroll.setCursor(Qt.CursorShape.ArrowCursor)
        self._scroll.setStyleSheet("""
            QScrollBar:vertical {background:#070e19;width:10px;border:none;}
            QScrollBar::handle:vertical {background:#29425f;min-height:28px;border-radius:4px;}
            QScrollBar::handle:vertical:hover {background:#4976a6;}
            QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
            QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent;}
        """)
        self._scroll.valueChanged.connect(self.update)
        self._timer = QTimer(self, interval=16)
        self._timer.timeout.connect(self._poll)
        self._set_font(16)

    def start(self, shell: str):
        if not isinstance(shell, str) or shell not in _SHELLS:
            self.failed.emit(_INVALID)
            return
        if self._session is not None:
            return
        self._screen.shell = shell
        self._screen.reset()
        self._stream = pyte.Stream(self._screen)
        self._layout_grid()
        session = self._session = _Session(shell, (self._screen.columns, self._screen.lines))
        self.destroyed.connect(session.stop)
        QApplication.instance().aboutToQuit.connect(session.stop)
        session.start()
        self._timer.start()
        self.setFocus()

    def stop(self):
        self._timer.stop()
        session, self._session = self._session, None
        if session is not None:
            session.stop()
        self.update()

    def closeEvent(self, event):
        self.stop()
        super().closeEvent(event)

    def _poll(self):
        session = self._session
        if session is None:
            return
        chunks, length = [], 0
        while length < 8192:
            try:
                text = session.incoming.get_nowait()
            except queue.Empty:
                break
            chunks.append(text)
            length += len(text)
        if chunks:
            try:
                self._stream.feed("".join(chunks))
            except (ValueError, TypeError, KeyError, IndexError, UnboundLocalError):
                # 不支持的终端控制序列不能打断后续用户输入。
                self._stream = pyte.Stream(self._screen)
            self._sync_scroll()
            QGuiApplication.inputMethod().update(Qt.InputMethodQuery.ImCursorRectangle)
        if not session.is_alive() and session.incoming.empty():
            self.stop()
            if session.error:
                self.failed.emit(session.error)
            else:
                self.exited.emit(session.code or 0)

    def _set_font(self, size):
        self._font_size = max(11, min(36, size))
        self._font = QFont()
        self._font.setFamilies(["Consolas", "NSimSun", "SimSun", "Cascadia Mono"])
        self._font.setPixelSize(self._font_size)
        metrics = QFontMetrics(self._font)
        self._cw = max(1, metrics.horizontalAdvance("M"))
        self._ch = metrics.height() + 3
        self._baseline = metrics.ascent() + 1
        self._layout_grid()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_grid()

    def _layout_grid(self):
        self._scroll.setGeometry(self.width() - 11, 4, 10, max(1, self.height() - 8))
        cols = max(10, min(512, (self.width() - self._pad * 2 - 11) // self._cw))
        rows = max(2, min(256, (self.height() - self._pad * 2) // self._ch))
        self._screen.resize(lines=rows, columns=cols)
        self._anchor = self._end = None
        self._scroll.setPageStep(rows)
        if self._session:
            self._session.size = (cols, rows)
            self._session.wake.set()
        self._sync_scroll()

    def _sync_scroll(self):
        pin = self._scroll.value() == self._scroll.maximum()
        self._scroll.setRange(0, len(self._screen.history.top))
        self._scroll.setVisible(self._scroll.maximum() > 0)
        if pin:
            self._scroll.setValue(self._scroll.maximum())
        self.update()

    def clear_view(self):
        self._screen.clear_to_prompt(self._session is not None)
        self._anchor = self._end = None
        self._sync_scroll()
        QGuiApplication.inputMethod().update(Qt.InputMethodQuery.ImCursorRectangle)

    def _line(self, index):
        history = self._screen.history.top
        return history[index] if index < len(history) else self._screen.buffer[index - len(history)]

    def _selection(self):
        if self._anchor is None or self._anchor == self._end:
            return None
        return sorted((self._anchor, self._end))

    def copy_selection(self):
        selected = self._selection()
        if not selected:
            return
        (start, left), (end, right) = selected
        lines = []
        for y in range(start, end + 1):
            line = self._line(y)
            lo = left if y == start else 0
            hi = right if y == end else self._screen.columns
            if lo and not line[lo].data:
                lo -= 1
            lines.append("".join(line[x].data for x in range(lo, hi)).rstrip())
        QApplication.clipboard().setText("\n".join(lines))

    def paste_clipboard(self):
        self._insert(QApplication.clipboard().text())

    def _insert(self, text):
        if not self._session:
            return
        session = self._session
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = text.replace("\u2028", "\n").replace("\u2029", "\n").replace("\x85", "\n")
        if not text or len(text) > 32768 or any(
                (ord(c) < 32 and c not in "\t\n") or 127 <= ord(c) <= 159 for c in text):
            QApplication.beep()
            return
        if "\n" in text:
            answer = QMessageBox.question(
                self, "确认粘贴", "文字中含有换行，粘贴后可能立即执行命令。确定继续吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        if session is self._session:
            self._send(text.replace("\n", "\r"))

    def _send(self, text):
        if not self._session or not text:
            return
        # 只有界面线程生产输入。检查整段容量后再分批写，避免只发送半条命令。
        outgoing = self._session.outgoing
        if outgoing.qsize() + (len(text) + 255) // 256 > outgoing.maxsize:
            QApplication.beep()
            return
        for i in range(0, len(text), 256):
            outgoing.put_nowait(text[i:i+256])
        self._session.wake.set()
        self._anchor = self._end = None
        self._scroll.setValue(self._scroll.maximum())
        self.update()

    def event(self, event):
        if event.type() == QEvent.Type.KeyPress and event.key() in (_K.Key_Tab, _K.Key_Backtab):
            self.keyPressEvent(event)
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        key, mods = event.key(), event.modifiers()
        ctrl, shift, alt = (bool(mods & flag) for flag in (_M.ControlModifier, _M.ShiftModifier, _M.AltModifier))
        if ctrl and key == _K.Key_C and (shift or self._selection()):
            self.copy_selection()
            return
        if (ctrl and key == _K.Key_V) or (shift and key == _K.Key_Insert):
            self.paste_clipboard()
            return
        if ctrl and key in (_K.Key_Equal, _K.Key_Plus, _K.Key_Minus, _K.Key_0):
            self._set_font(16 if key == _K.Key_0 else self._font_size + (-1 if key == _K.Key_Minus else 1))
            return
        if shift and key in (_K.Key_PageUp, _K.Key_PageDown):
            step = -1 if key == _K.Key_PageUp else 1
            self._scroll.setValue(self._scroll.value() + step * self._screen.lines)
            return
        if key in _ARROWS:
            n = 1 + shift + 2 * alt + 4 * ctrl
            text = "\x1b[" + (f"1;{n}" if n > 1 else "") + _ARROWS[key]
        elif ctrl and not alt and _K.Key_A <= key <= _K.Key_Z:
            text = chr(key - _K.Key_A + 1)
        else:
            text = _KEYS.get(key, event.text())
            if alt and not ctrl and text:
                text = "\x1b" + text
        self._send(text)

    def _cursor_rect(self):
        cursor = self._screen.cursor
        row = cursor.y + self._scroll.maximum() - self._scroll.value()
        return QRect(self._pad + cursor.x * self._cw, self._pad + row * self._ch, self._cw, self._ch)

    def inputMethodQuery(self, query):
        if query == Qt.InputMethodQuery.ImCursorRectangle:
            return self._cursor_rect()
        if query == Qt.InputMethodQuery.ImFont:
            return self._font
        return super().inputMethodQuery(query)

    def inputMethodEvent(self, event):
        self._preedit = event.preeditString()
        if event.commitString():
            self._insert(event.commitString())
        self.update()
        event.accept()

    def _point(self, event):
        pos = event.position()
        row = min(self._screen.lines - 1, max(0, int((pos.y() - self._pad) // self._ch)))
        col = min(self._screen.columns, max(0, round((pos.x() - self._pad) / self._cw)))
        return row + self._scroll.value(), col

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setFocus()
            self._anchor = self._end = self._point(event)
            self.update()

    def mouseMoveEvent(self, event):
        if self._anchor is not None and event.buttons() & Qt.MouseButton.LeftButton:
            if event.position().y() < 0 or event.position().y() > self.height():
                self._scroll.setValue(self._scroll.value() + (-1 if event.position().y() < 0 else 1))
            self._end = self._point(event)
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._anchor is not None:
            self._end = self._point(event)
            self.update()

    def wheelEvent(self, event):
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if delta:
            step = 1 if delta > 0 else -1
            if event.modifiers() & _M.ControlModifier:
                self._set_font(self._font_size + step)
            else:
                self._scroll.setValue(self._scroll.value() - step * 3)
        event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), _BG)
        painter.setFont(self._font)
        selected = self._selection()
        top = self._scroll.value()
        for row in range(self._screen.lines):
            y = self._pad + row * self._ch
            index = row + top
            line = self._line(index)
            if selected and selected[0][0] <= index <= selected[1][0]:
                left = selected[0][1] if index == selected[0][0] else 0
                right = selected[1][1] if index == selected[1][0] else self._screen.columns
                painter.fillRect(self._pad + left * self._cw, y, (right-left) * self._cw, self._ch, _SELECT)
            for col, cell in line.items():
                if col >= self._screen.columns or not cell.data:
                    continue
                if cell.data == " " and not cell.underscore and cell.bg == "default" and not cell.reverse:
                    continue
                fg = _color(cell.fg, _FG)
                bg = _color(cell.bg, _BG)
                if cell.reverse:
                    fg, bg = bg, fg
                x = self._pad + col * self._cw
                width = self._cw * (2 if wcswidth(cell.data) > 1 else 1)
                if selected and selected[0] <= (index, col) < selected[1]:
                    fg, bg = _FG, _SELECT
                if bg != _BG:
                    painter.fillRect(x, y, width, self._ch, bg)
                if cell.data != " " or cell.underscore:
                    painter.setPen(fg.lighter(115) if cell.bold else fg)
                    painter.drawText(x, y + self._baseline, cell.data)
                    if cell.underscore:
                        painter.drawLine(x, y + self._baseline + 1, x + width, y + self._baseline + 1)
        rect = self._cursor_rect()
        if self._session and not self._screen.cursor.hidden and self.hasFocus():
            painter.fillRect(rect.x(), rect.y() + 1, 2, rect.height() - 2, _ACCENT)
        if self._preedit:
            rect.setWidth(max(self._cw, wcswidth(self._preedit) * self._cw))
            painter.fillRect(rect, _SELECT)
            painter.setPen(_FG)
            painter.drawText(rect.x(), rect.y() + self._baseline, self._preedit)
        painter.end()
