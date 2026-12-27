"""工作台的本机确认框。保留 QMessageBox 身份，锁定时能由宿主统一撤销。"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPainter, QPen, QTextBlockFormat, QTextCharFormat, QTextOption
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QMessageBox, QTextEdit,
    QToolButton, QVBoxLayout, QWidget,
)

from app.desktop.icons import load_brand_pixmap

_Button = QMessageBox.StandardButton
_YES = _Button.Yes
_CANCEL = _Button.Cancel
_LABELS = {
    _Button.Ok: "确定", _YES: "是", _Button.No: "否", _CANCEL: "取消", _Button.Close: "关闭",
    _Button.Abort: "中止", _Button.Retry: "重试", _Button.Ignore: "忽略", _Button.Save: "保存",
    _Button.Discard: "放弃", _Button.Open: "打开", _Button.Apply: "应用", _Button.Help: "帮助",
    _Button.Reset: "重置", _Button.RestoreDefaults: "恢复默认", _Button.SaveAll: "全部保存",
    _Button.YesToAll: "全部同意", _Button.NoToAll: "全部拒绝",
}
_DISMISS_KEYS = (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape)

_STYLE = """
QMessageBox#nightDialog, QWidget#nightContent, QDialogButtonBox, QLabel, QTextEdit {
    background: transparent; border: none; color: #b1c0d6;
}
QLabel#brand { color: #c9d9ef; font-weight: 600; }
QLabel#context { color: #8fa3bf; }
QLabel#context[severity="warning"] { color: #e8b86a; }
QLabel#context[severity="critical"] { color: #ff9a90; }
QFrame#divider { background: #1b2c47; border: none; }
QToolButton { background: transparent; color: #9daec7; font-size: 21px; border: none; border-radius: 6px; }
QToolButton:hover, QToolButton:focus { background: #182a45; color: #f4f7ff; }
QTextEdit { padding: 0; selection-background-color: #244878; selection-color: #f4f7ff; }
QScrollBar:vertical { width: 8px; border: 0; background: transparent; }
QScrollBar::handle:vertical { min-height: 28px; border-radius: 4px; background: #385071; }
QScrollBar::handle:vertical:hover { background: #6589b7; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QPushButton {
    min-height: 36px; min-width: 52px; padding: 0 17px; border-radius: 7px;
    font-size: 14px; font-weight: 500; color: #d3dfef; background: #101e32; border: 1px solid #304866;
}
QPushButton:hover { color: #f4f7ff; background: #182c48; }
QPushButton:focus { border-color: #78baff; }
QPushButton:pressed { background: #0a1525; }
QPushButton#confirm { background: #78baff; color: #061523; border-color: #78baff; font-weight: 600; }
QPushButton#confirm:hover { background: #99ccff; }
QPushButton#confirm:pressed { background: #61a6ee; }
QPushButton#danger { background: #ff9398; color: #320d17; border-color: #ff9398; font-weight: 600; }
QPushButton#danger:hover { background: #ffb1b5; }
QPushButton#danger:pressed { background: #ed7980; }
QPushButton#confirm:focus, QPushButton#danger:focus { border-color: #f4f7ff; }
"""


_BODY = ["Noto Sans SC", "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "Segoe UI Emoji"]
_SONG = ["Noto Serif SC", "Source Han Serif SC", "STZhongsong", "SimSun", *_BODY]
_FACES: dict[str, list[str]] = {}


def register_workbench_fonts() -> None:
    """只向当前进程注册随包字体。缺字体的独立工具窗口沿用系统字库。"""
    for role, file_name in (("display", "SmileySans-Oblique.ttf"), ("latin", "SpaceGrotesk.ttf")):
        if role not in _FACES:
            handle = QFontDatabase.addApplicationFont(":/workbench/" + file_name)
            if handle >= 0:
                # 可变字体也会列出多个字重别名，只需主族，余下字形按中英文回退。
                _FACES[role] = QFontDatabase.applicationFontFamilies(handle)[:1]


def _font(pixels: int, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QFont()
    font.setFamilies([*_FACES.get("latin", []), *_BODY])
    font.setPixelSize(pixels)
    font.setWeight(weight)
    # Windows 上的 Noto Sans SC 可能只安装了可变字体，显式指定字重轴以免回落到 Thin。
    font.setVariableAxis(QFont.Tag("wght"), 550 if weight == QFont.Weight.DemiBold else 420)
    return font


def _display_font(pixels: int) -> QFont:
    """得意黑自带倾斜和字重，只在回退到宋体时加粗。"""
    display = _FACES.get("display")
    if display:
        font = QFont()
        font.setFamilies([*display, *_SONG])
        font.setPixelSize(pixels + 1)
    else:
        font = _font(pixels, QFont.Weight.DemiBold)
        font.setFamilies(_SONG)
        font.setVariableAxis(QFont.Tag("wght"), 660)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, pixels * .035)
    return font


def _mono_font(pixels: int) -> QFont:
    font = _font(pixels)
    font.setFamilies(["Consolas", "Cascadia Mono", *_BODY])
    return font


def _dialog_size(available: QSize) -> QSize:
    # 使用 Qt 逻辑像素。在较小工作区保留边距，长标题和正文一起纵向滚动。
    width = min(580, max(1, available.width() - 32))
    return QSize(width, min(270, max(1, available.height() - 32), max(1, round(width * .74))))


class NightMessageBox(QMessageBox):
    """原生模态对话框。只有明确选择肯定按钮才把 Yes 交给调用方。"""

    def __init__(self, parent: QWidget | None = None, *, danger: bool = False,
                 buttons: _Button = _YES | _CANCEL, severity: str = "question"):
        super().__init__(parent)
        self.setOption(QMessageBox.Option.DontUseNativeDialog)
        self.setObjectName("nightDialog")
        self.setWindowTitle("本人确认 · 记忆工坊")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWindowModality(Qt.WindowModality.WindowModal if parent else Qt.WindowModality.ApplicationModal)
        # QMessageBox 切换模态范围时会恢复系统标题栏，须在之后设置窗口外观。
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFont(_font(14))
        self._title = self._summary = self._detail = ""
        self._danger = danger

        # 使用 Qt 自己的标准按钮和返回码，仅替换消息框的内容排版。
        super().setStandardButtons(buttons or _Button.Ok)
        self._buttons = self.findChild(QDialogButtonBox)
        self.layout().setEnabled(False)
        for widget in self.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if widget is not self._buttons:
                widget.hide()
        self._panel = QWidget(self)
        self._panel.setObjectName("nightContent")
        self._column = QVBoxLayout(self._panel)
        self._column.setSpacing(0)
        identity = QHBoxLayout()
        identity.setSpacing(10)
        self._icon = QLabel()
        identity.addWidget(self._icon)
        brand = QLabel("记忆工坊")
        brand.setObjectName("brand")
        identity.addWidget(brand)
        separator = QFrame()
        separator.setObjectName("divider")
        separator.setFixedSize(1, 14)
        identity.addWidget(separator)
        caption = {"information": "操作结果", "critical": "操作失败", "warning": "提示"}
        context = QLabel("重要操作" if danger else caption.get(severity, "本人确认"))
        context.setObjectName("context")
        context.setProperty("severity", severity)
        context.setFont(_font(13))
        identity.addWidget(context)
        identity.addStretch()
        close = QToolButton()
        close.setText("×")
        close.setAccessibleName("关闭")
        close.setObjectName("closeDialog")
        close.setFixedSize(30, 30)
        close.clicked.connect(self.reject)
        identity.addWidget(close)
        self._column.addLayout(identity)

        self._body = QTextEdit()
        self._body.setObjectName("dialogBody")
        self._body.setReadOnly(True)
        self._body.setAcceptRichText(False)
        self._body.setFrameShape(QFrame.Shape.NoFrame)
        self._body.document().setDocumentMargin(0)
        self._body.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self._body.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._body.setMinimumSize(1, 1)
        self._column.addWidget(self._body, 1)
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.addStretch()
        self._buttons.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self._buttons.layout().setSpacing(12)
        actions.addWidget(self._buttons, 0, Qt.AlignmentFlag.AlignRight)
        self._column.addLayout(actions)
        self._configure_buttons()
        self.setStyleSheet(_STYLE)
        for control in (self._body, close):
            control.installEventFilter(self)

    def _configure_buttons(self):
        roles = self.standardButtons()
        # 有取消时一定默认取消。只有“是/否”的问题以“否”退出，单纯通知则返回 Ok。
        self._dismiss = next((role for role in (_CANCEL, _Button.No, _Button.Close, _Button.Abort)
                              if role & roles), _Button.Ok if roles == _Button.Ok else _Button.NoButton)
        for button in self.buttons():
            role = self.standardButton(button)
            active = role in (_YES, _Button.Ok, _Button.Save, _Button.Retry, _Button.Open)
            button.setObjectName(("danger" if self._danger else "confirm") if active else "cancel")
            button.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            button.setText("确认" if role == _YES and not roles & _Button.No else _LABELS.get(role, button.text()))
            button.setAutoDefault(False)
            button.installEventFilter(self)
        if self._dismiss:
            self.setDefaultButton(self._dismiss)
            self.setEscapeButton(self._dismiss)

    def setStandardButtons(self, buttons):
        if buttons != super().standardButtons():
            super().setStandardButtons(buttons or _Button.Ok)
            self._configure_buttons()

    def setText(self, text: str):
        self._title = text
        self.setAccessibleName(text)

    def text(self) -> str:
        return self._title

    def setInformativeText(self, text: str):
        self._summary = text

    def informativeText(self) -> str:
        return self._summary

    def setDetailedText(self, text: str):
        self._detail = text

    def detailedText(self) -> str:
        return self._detail

    def _compose(self):
        # 内容可能是用户名、路径或待核对的 JSON。逐段插入纯文本，不解析 HTML 和外部链接。
        body = self._body
        body.clear()
        cursor = body.textCursor()
        detail = self._detail or self._summary
        if self._detail and self._summary and not self._detail.startswith(self._summary):
            detail = self._summary + "\n\n" + self._detail
        for index, text in enumerate((self._title, detail)):
            if not text:
                continue
            block = QTextBlockFormat()
            block.setLineHeight(110, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            if index and self._title:
                block.setTopMargin(9)
                cursor.insertBlock(block)
            else:
                cursor.setBlockFormat(block)
            style = QTextCharFormat()
            style.setFont(_font(15) if index else _display_font(21))
            style.setForeground(QColor("#b1c0d6" if index else "#f4f7ff"))
            cursor.insertText(text, style)
        body.verticalScrollBar().setValue(0)

    def showEvent(self, event):
        QDialog.showEvent(self, event)
        owner = self.parentWidget().window() if self.parentWidget() else None
        screen = (owner or self).screen().availableGeometry()
        size = _dialog_size(screen.size())
        compact = size.width() < 430 or size.height() < 240
        if compact:
            self._buttons.setStyleSheet("QPushButton { min-width: 34px; padding: 0 9px; }")
        self._column.setContentsMargins(*((16, 10, 16, 14) if compact else (28, 18, 28, 23)))
        # 预留三行确认正文的高度，避免高缩放下只多出几像素的滚动条。
        self._column.setSpacing(8 if compact else 11)
        self.setFixedSize(size)
        self._panel.setGeometry(self.rect())
        center = owner.geometry().center() if owner and owner.isVisible() else screen.center()
        point = center - self.rect().center()
        self.move(QPoint(
            max(screen.left(), min(point.x(), screen.right() - size.width() + 1)),
            max(screen.top(), min(point.y(), screen.bottom() - size.height() + 1)),
        ))
        self._icon.setPixmap(load_brand_pixmap(26, self.devicePixelRatioF()))
        self._compose()
        if self.defaultButton():
            self.defaultButton().setFocus(Qt.FocusReason.OtherFocusReason)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#1b2c47"), 1))
        painter.setBrush(QColor("#0a1220"))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 12, 12)
        painter.end()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress and event.key() in _DISMISS_KEYS:
            self.reject()
            return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if event.key() in _DISMISS_KEYS:
            self.reject()
            return
        super().keyPressEvent(event)

    def reject(self):
        QDialog.done(self, int(self._dismiss))

    def exec(self) -> _Button:
        try:
            answer = _Button(super().exec())
            return answer if answer & self.standardButtons() else self._dismiss
        finally:
            # 模态框只服务一次确认，避免名字、详情和临时文本滞留在父窗口的隐藏子控件中。
            self.deleteLater()

    @classmethod
    def _message(cls, parent, title, text, buttons, default_button, severity):
        # 只调用本实例的 exec，不能转回框架的静态方法，否则会创建第二个系统弹窗。
        box = cls(parent, buttons=buttons, severity=severity)
        box.setWindowTitle(title)
        box.setText(title)
        box.setInformativeText(text)
        if default_button and default_button & buttons and not box._dismiss:
            box.setDefaultButton(default_button)
        return box.exec()

    @classmethod
    def information(cls, parent, title, text, buttons=_Button.Ok, defaultButton=_Button.NoButton):
        return cls._message(parent, title, text, buttons, defaultButton, "information")

    @classmethod
    def warning(cls, parent, title, text, buttons=_Button.Ok, defaultButton=_Button.NoButton):
        return cls._message(parent, title, text, buttons, defaultButton, "warning")

    @classmethod
    def critical(cls, parent, title, text, buttons=_Button.Ok, defaultButton=_Button.NoButton):
        return cls._message(parent, title, text, buttons, defaultButton, "critical")

    @classmethod
    def question(cls, parent, title, text, buttons=_YES | _Button.No, defaultButton=_Button.NoButton):
        return cls._message(parent, title, text, buttons, defaultButton, "question")


def night_confirm(parent: QWidget | None, title: str, detail: str, *, accept: str = "确认", danger: bool = False) -> bool:
    """让用户在当前应用窗口内核对操作，关闭、取消和按 Esc 都视为拒绝。"""
    box = NightMessageBox(parent, danger=danger)
    box.setText(title)
    box.setInformativeText(detail)
    box.button(_YES).setText(accept)
    return box.exec() == _YES
