"""仅在用户选择指定服务时，由工作台的本机窗口接收凭据。"""

from __future__ import annotations

import json

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QMessageBox

from app.desktop.night_dialog import NightMessageBox, _font, night_confirm

_SERVICES = {
    "openai": ("OpenAI", "API 密钥", "用于调用 OpenAI 模型，整理材料和生成摘要。"),
    "gemini": ("Google Gemini", "API 密钥", "用于调用 Gemini 模型，分析材料和提取要点。"),
    "github": ("GitHub", "访问令牌", "用于读取你授权的 GitHub 仓库和同步数据源。"),
    "notion": ("Notion", "集成令牌", "仅保存到本机凭据库。请在 Notion 中将私有父页面连接到此集成，建库和同步需另行确认。"),
}
_YES = QMessageBox.StandardButton.Yes


class _CredentialPrompt(NightMessageBox):
    """复用夜间模态框。输入只保留在本机密码控件中，不交给网页或消息框正文。"""

    def __init__(self, parent, provider: str):
        super().__init__(parent)
        name, kind, purpose = _SERVICES[provider]
        self.setWindowTitle(f"配置 {name} · 记忆工坊")
        self.findChild(QLabel, "context").setText("本机配置")
        self.setText(f"配置 {name} {kind}")
        self.setInformativeText(purpose)
        self.button(_YES).setText("保存")
        self.button(_YES).setEnabled(False)
        self.button(_YES).setStyleSheet("""
            QPushButton#confirm:disabled { background: #18283e; color: #7e94b2; border-color: #273b59; }
        """)
        self.field = QLineEdit()
        self.field.setObjectName("credentialInput")
        self.field.setAccessibleName(f"{name} {kind}")
        self.field.setEchoMode(QLineEdit.EchoMode.Password)
        hints = Qt.InputMethodHint
        self.field.setInputMethodHints(
            hints.ImhHiddenText | hints.ImhSensitiveData | hints.ImhNoPredictiveText | hints.ImhNoAutoUppercase
        )
        self.field.setFont(_font(14))
        self.field.setPlaceholderText("粘贴 API 密钥" if kind == "API 密钥" else "粘贴访问令牌")
        self.field.setStyleSheet("""
            QLineEdit { background: #070d19; color: #f4f7ff; border: 1px solid #304866;
                border-radius: 7px; padding: 0 12px; min-height: 38px;
                lineedit-password-character: 8226; lineedit-password-mask-delay: 0;
                selection-background-color: #244878; placeholder-text-color: #8fa3bf; }
            QLineEdit:focus { border-color: #78baff; }
        """)
        self._column.insertWidget(self._column.count() - 1, self.field)
        self.field.textChanged.connect(self._validate)
        self.field.installEventFilter(self)

    def _validate(self):
        self.button(_YES).setEnabled(bool(self.field.text().strip()))

    def showEvent(self, event):
        super().showEvent(event)
        self._column.setSpacing(6)
        self.field.setFocus(Qt.FocusReason.OtherFocusReason)

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.Type.KeyPress and obj is self.field
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)):
            # 粘贴后误按回车不保存，也不丢弃输入。
            return True
        return super().eventFilter(obj, event)

    def read_once(self) -> str:
        try:
            if self.exec() == _YES:
                return self.field.text().strip()
            return ""
        finally:
            # setText 同时丢弃撤销历史，父类的 exec 已安排释放整个临时对话框。
            self.field.setText("")


def configure_credential(pipe, provider: str) -> None:
    """网页只能选择服务，凭据由当前有效会话的本机模态框接收。"""
    if not isinstance(provider, str) or (provider not in _SERVICES and provider != "local_api"):
        return
    state = pipe.host.state
    generation = pipe.generation

    def active():
        if pipe.closed or pipe.generation != generation or pipe.host.state is not state or not state.valid:
            return False
        if provider == "notion":
            from app.desktop.notion_setup import notion_allowed

            return notion_allowed(pipe) and getattr(pipe, "_notion_setup", None) is None
        return True

    if not active() or QApplication.activeModalWidget() is not None:
        return

    from app.desktop.service_bridge import DesktopServiceBridge

    bridge = DesktopServiceBridge(pipe.window.runtime)
    failed = False
    try:
        if provider == "local_api":
            if not night_confirm(
                pipe.window, "生成或更换本机 API 令牌？",
                "已有的本机令牌将立即失效。使用旧令牌的程序需要重新配置。",
                accept="生成新令牌", danger=True,
            ) or not active():
                return
            bridge.generate_local_api_token()
            notice = "已生成并保存本机 API 令牌。"
        else:
            secret = _CredentialPrompt(pipe.window, provider).read_once()
            try:
                if not secret or not active():
                    return
                bridge.save_provider_credential(provider, secret)
            finally:
                del secret
            name, kind, _ = _SERVICES[provider]
            notice = f"已保存 {name} {kind}。"
    except Exception:
        # 凭据库或审计失败时不能转发异常原文，也不能断言写入没有发生。
        failed = True
        notice = "无法确认保存结果，请检查本机凭据状态。"
    if active():
        pipe.changed.emit(json.dumps({"credential_notice": notice, "failed": failed}, ensure_ascii=False))
