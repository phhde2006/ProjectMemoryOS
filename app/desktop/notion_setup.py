"""工作台的 Notion 本机接入。凭据、父页输入和服务异常均不经网页转发。"""

from __future__ import annotations

import json
import re
from urllib.parse import parse_qsl, unquote, urlsplit
from uuid import UUID

from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox

from app.desktop.api_credentials import _CredentialPrompt, configure_credential
from app.desktop.night_dialog import night_confirm
from app.notion.schemas import NotionEntityType

_PAGE = re.compile(r"(?:[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})", re.I)
_DOMAIN = re.compile(r"(?:[a-z0-9-]+\.)*(?:notion\.so|notion\.site|notion\.com)", re.I | re.ASCII)
_YES = QMessageBox.StandardButton.Yes


def _parent_id(value: str) -> str:
    """只提取页面路径末端的编号。绝不打开或转发粘贴的网址、查询串或锚点。"""
    value = value.strip()
    if not value or len(value) > 4096 or "\\" in value or any(ord(c) < 32 for c in value):
        return ""
    if not _PAGE.fullmatch(value):
        try:
            link = urlsplit(value)
            if link.scheme != "https" or not _DOMAIN.fullmatch(link.netloc):
                return ""
            # 数据库视图或内嵌页面链接可能带有另一份目标，须改用父页自身的链接。
            if any(k in {"p", "v"} for k, _ in parse_qsl(link.query, keep_blank_values=True, max_num_fields=50)):
                return ""
            segment = unquote(link.path.rstrip("/").rsplit("/", 1)[-1], errors="strict")
        except (ValueError, UnicodeError):
            return ""
        match = re.search(r"(?:^|-)(" + _PAGE.pattern + r")\Z", segment, re.I)
        if not match or "/" in segment or "\\" in segment:
            return ""
        value = match[1]
    page = UUID(value)
    return page.hex if page.int else ""


def notion_allowed(pipe) -> bool:
    """配置入口同样受备份渠道的启用范围限制，自动计划无需开启。"""
    try:
        return bool(
            not pipe.closed and pipe.host.state.valid and not getattr(pipe, "has_draft", False)
            and any(rule.rule_id == "rule-notion-sync" and rule.config.get("desktop_added") is True
                    for rule in pipe.window.runtime.automation.list_rules())
        )
    except Exception:
        # 陌生的宿主、配置损坏或状态读取失败时均不能退回通用凭据入口。
        return False


def _notice(pipe, message: str, failed: bool = False) -> None:
    pipe.changed.emit(json.dumps({"credential_notice": message, "failed": failed}, ensure_ascii=False))


def _missing(databases):
    return tuple(kind for kind in NotionEntityType if not databases.get(kind))


class _ParentPrompt(_CredentialPrompt):
    """沿用本机夜间输入框的焦点、取消、回车防误触和关闭时清空逻辑。"""

    def __init__(self, parent):
        super().__init__(parent, "notion")
        self.setWindowTitle("选择 Notion 父页 · 记忆工坊")
        self.setText("选择 Notion 私有父页")
        self.setInformativeText("请先将父页连接到对应的 Notion 集成，无需公开分享。粘贴父页链接或 32 位页面 ID。")
        self.field.setObjectName("notionParentInput")
        self.field.setAccessibleName("Notion 父页链接或页面 ID")
        self.field.setEchoMode(QLineEdit.EchoMode.Normal)
        self.field.setPlaceholderText("https://www.notion.so/… 或页面 ID")
        self.field.setMaxLength(4097)
        self._validate()

    def _validate(self):
        value = self.field.text().strip()
        valid = bool(_parent_id(value))
        self.button(_YES).setEnabled(valid)
        self.button(_YES).setText("核对父页" if valid or not value else "格式有误")


class _Initialization(QObject):
    """只在工作线程调用现有建库服务。完成后回到发起者的 Qt 线程解除占用。"""

    finished = Signal(str, bool)

    def __init__(self, pipe):
        super().__init__(pipe if isinstance(pipe, QObject) else None)
        self.pipe = pipe
        self.runtime = pipe.window.runtime
        self.state = pipe.host.state
        self.generation = pipe.generation
        self.finished.connect(self._finish)

    def _active(self):
        pipe = self.pipe
        return (not pipe.closed and pipe.generation == self.generation and pipe.host.state is self.state
                and pipe.window.runtime is self.runtime and notion_allowed(pipe))

    @Slot(str, bool)
    def _finish(self, message, failed):
        if self.pipe._notion_setup is self:
            self.pipe._notion_setup = None
            if message and self._active():
                _notice(self.pipe, message, failed)
        self.deleteLater()

    def _run(self, page_id, missing):
        try:
            if not self._active():
                self.finished.emit("", True)
                return
            rt = self.runtime
            if (not rt.credentials.has_credential("notion")
                    or _missing(rt.notion_sync.get_registered_databases()) != missing):
                self.finished.emit("Notion 授权或已登记的库有变化，请重新核对。", True)
                return
            if not self._active():
                self.finished.emit("", True)
                return
            result = rt.notion_sync.setup_databases(parent_page_id=page_id, actor="desktop_ui")
            if _missing(result):
                self.finished.emit("Notion 仍有未登记的库，请检查父页权限后再试。", True)
                return
        except Exception:
            # 建库可能已部分成功，错误正文也可能含页面编号或网络请求信息。
            self.finished.emit("未能确认全部 Notion 数据库。请检查集成权限和已登记的库，再补建缺少的库。", True)
            return
        self.finished.emit("Notion 的 6 个数据库已登记。尚未启动同步。", False)

    def start(self):
        pipe, rt = self.pipe, self.runtime
        if not rt.credentials.has_credential("notion"):
            self._finish("请先配置 Notion 集成令牌。", True)
            return
        missing = _missing(rt.notion_sync.get_registered_databases())
        if not missing:
            self._finish("Notion 的 6 个数据库均已登记，无需再次创建。", False)
            return
        if not self._active():
            self._finish("", False)
            return
        page_id = _parent_id(_ParentPrompt(pipe.window).read_once())
        if not page_id or not self._active():
            self._finish("", False)
            return
        if not night_confirm(
            pipe.window, "在 Notion 父页下创建数据库？",
            f"父页编号末 8 位为 {page_id[-8:]}。本次将通过 Notion 集成在此页创建缺少的 {len(missing)} 个数据库，"
            f"保留已有的 {len(NotionEntityType) - len(missing)} 个库。只创建空库并在本机登记，不上传项目内容或启动同步。",
            accept="确认创建",
        ) or not self._active():
            self._finish("", False)
            return
        _notice(pipe, "正在创建并登记缺少的 Notion 数据库。")
        pipe.pool.submit(self._run, page_id, missing)


def handle_notion_setup(pipe, action: str) -> bool:
    """仅接受两条固定命令。页面不提供凭据、网址、父页编号或可执行参数。"""
    if action not in ("credential:notion", "notion-initialize"):
        return False
    if (not notion_allowed(pipe) or QApplication.activeModalWidget() is not None
            or getattr(pipe, "_notion_setup", None) is not None):
        return True
    if action == "credential:notion":
        configure_credential(pipe, "notion")
        return True
    setup = _Initialization(pipe)
    pipe._notion_setup = setup
    try:
        setup.start()
    except Exception:
        setup._finish("暂时无法开始 Notion 初始化，请检查本机配置后重试。", True)
    return True
