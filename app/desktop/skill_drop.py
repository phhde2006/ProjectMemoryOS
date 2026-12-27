"""只从原生拖放数据接收一个来源，不给网页开放任意路径读取接口。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl
from PySide6.QtWidgets import QApplication, QWidget

from app.workbench.skill_sources import SkillSourceError, source_label

DRAG_EVENTS = (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.DragLeave, QEvent.Type.Drop)


def dropped_source(mime) -> str | Path | None:
    urls = mime.urls() if mime.hasUrls() else []
    if len(urls) > 1:
        return None
    if urls:
        url = QUrl(urls[0])
    else:
        text = mime.text().strip() if mime.hasText() else ""
        if not text.lower().startswith("https://") or len(text) > 2048 or len(text.splitlines()) != 1:
            return None
        url = QUrl(text, QUrl.ParsingMode.StrictMode)
    if url.isLocalFile() and not url.host():
        path = Path(url.toLocalFile())
        if path.is_absolute() and not str(path).startswith(("\\\\", "//")) and ".." not in path.parts:
            return path
        return None
    if not url.isValid() or url.scheme() != "https" or url.userInfo():
        return None
    # 浏览器带来的跟踪参数、片段和凭据不进入弹窗或下载请求。
    url.setQuery(None)
    url.setFragment(None)
    value = url.toString(QUrl.ComponentFormattingOption.FullyEncoded)
    try:
        source_label(value)
        return value
    except SkillSourceError:
        return None


def _available(channel):
    return (not channel.closed and channel.skill_drop_enabled and channel.host.state.valid
            and not channel.has_draft and channel.window.tool_panel is None
            and QApplication.activeModalWidget() is None)


def show_selector(channel, source=None):
    if _available(channel):
        from app.desktop.skill_dialog import open_skill_dialog

        open_skill_dialog(channel, source)


def handle_drag(window, receiver, event) -> bool:
    channel = window.pipe
    if (not channel.skill_drop_enabled or not isinstance(receiver, QWidget)
            or (receiver is not window.view and not window.view.isAncestorOf(receiver))):
        return False
    kind = event.type()
    if kind in (QEvent.Type.DragLeave, QEvent.Type.Drop):
        channel.changed.emit("skill-drag-end")
    if kind == QEvent.Type.DragLeave:
        return False
    if event.source() is not None or not _available(channel):
        return False
    if not event.possibleActions() & Qt.DropAction.CopyAction:
        return False
    value = dropped_source(event.mimeData())
    if value is None:
        # 外部文件或链接不得触发 Chromium 默认导航，普通表单文字仍可正常拖动。
        if not event.mimeData().hasUrls():
            return False
        event.ignore()
        return True
    event.setDropAction(Qt.DropAction.CopyAction)
    event.accept()
    if kind == QEvent.Type.DragEnter:
        channel.changed.emit("skill-drag-start")
    elif kind == QEvent.Type.Drop:
        generation = channel.generation

        def open_after_drop():
            if generation == channel.generation:
                show_selector(channel, value)

        QTimer.singleShot(0, open_after_drop)
    return True
