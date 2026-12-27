"""本机身份资料对话框。Web 侧仅可发起预定义操作，不能传入或接收任何个人字段。"""

from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QVBoxLayout,
)

from app.desktop.night_dialog import NightMessageBox, _display_font, night_confirm
from app.desktop.workbench_tools import style_tool_dialog
from app.security.private_identity import FIELD_LABELS, PrivateIdentity, ProfileError, validate_fields
from app.security.windows_account import AccountCheck, verify_windows_account

_ACTIONS = {"private-identity:view": "查看", "private-identity:edit": "修改", "private-identity:restore": "恢复"}


class IdentityDialog(QDialog):
    def __init__(self, parent, fields, editing, active):
        super().__init__(parent)
        self.active = active
        self.setWindowTitle("修改个人资料" if editing else "查看个人资料")
        self.setModal(True)
        style_tool_dialog(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(14)
        title = QLabel("关于我  /  加密个人资料")
        title.setObjectName("ToolTitle")
        title.setFont(_display_font(21))
        layout.addWidget(title)
        tip = QLabel("已通过 Windows 验证。切换应用或 2 分钟无操作后自动关闭。")
        tip.setObjectName("MutedText")
        tip.setWordWrap(True)
        layout.addWidget(tip)
        form = QFormLayout()
        form.setHorizontalSpacing(20)
        form.setVerticalSpacing(9)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.inputs = {}
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(120_000)
        self.timer.timeout.connect(self.reject)
        for key, label in FIELD_LABELS.items():
            field = QLineEdit()
            field.setAccessibleName(label)
            field.setMaxLength(128)
            field.setInputMethodHints(Qt.InputMethodHint.ImhSensitiveData | Qt.InputMethodHint.ImhNoPredictiveText)
            field.setReadOnly(not editing)
            field.setText(fields.get(key, ""))
            field.setCursorPosition(0)
            field.textEdited.connect(lambda _value: self.timer.start())
            form.addRow(label, field)
            self.inputs[key] = field
        layout.addLayout(form)
        actions = QHBoxLayout()
        self.error = QLabel()
        self.error.setObjectName("WarnText")
        self.error.setWordWrap(True)
        actions.addWidget(self.error, 1)
        cancel = QPushButton("取消" if editing else "关闭")
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        if editing:
            save = QPushButton("保存修改")
            save.setProperty("primary", True)
            save.clicked.connect(self._accept_valid)
            save.setDefault(True)
            actions.addWidget(save)
        layout.addLayout(actions)
        self.resize(min(720, max(530, parent.width() - 48)), 416)
        self.timer.start()

    def values(self):
        return validate_fields({k: field.text() for k, field in self.inputs.items()})

    def _accept_valid(self):
        if not self.active():
            self.reject()
            return
        try:
            self.values()
        except ProfileError as exc:
            self.error.setText(str(exc))
            return
        self.accept()

    def event(self, event):
        if event.type() == QEvent.Type.WindowDeactivate and self.isVisible():
            self.reject()
            return True
        return super().event(event)

    def clear_fields(self):
        self.timer.stop()
        for field in self.inputs.values():
            field.setText("")
        self.deleteLater()


def handle_private_identity(pipe, action):
    if action not in _ACTIONS or getattr(pipe, "_private_open", False):
        return
    state, generation = pipe.host.state, pipe.generation

    def active():
        return (not pipe.closed and not pipe.has_draft and pipe.generation == generation
                and pipe.host.state is state and state.valid)

    if not active() or QApplication.activeModalWidget() is not None:
        return
    window = pipe.window
    rt = window.runtime
    store = PrivateIdentity(rt.config.data_dir)
    pipe._private_open = True
    try:
        purpose = _ACTIONS[action]
        if purpose == "恢复":
            file, _ = QFileDialog.getOpenFileName(
                window, "选择已下载到本机的加密备份", str(rt.backups.get_default_backup_dir()),
                "记忆工坊加密备份 (*.pmosbak.enc)",
            )
            if not file or not active():
                return
            if not night_confirm(window, "只恢复加密个人资料",
                                 "用本机密钥校验并还原五项个人资料，替换当前资料。项目、普通记忆和本机 AI 授权保持不变。",
                                 accept="验证并恢复", danger=True):
                return
        if not active():
            return
        check = verify_windows_account(int(window.winId()), purpose)
        if not active() or check == AccountCheck.CANCELLED:
            return
        if check != AccountCheck.VERIFIED:
            NightMessageBox.warning(window, "未打开个人资料", "未通过当前 Windows 账户验证。请选择密码方式，或稍后重试。")
            return
        try:
            fields, revision = store.for_desktop() if store.path.exists() else ({}, "")
        except (ProfileError, OSError):
            if active():
                NightMessageBox.warning(
                    window, "当前加密资料无法读取",
                    "原件已保留。请先核对 Windows 账户。如需恢复，请按恢复指南将备份还原到空目录，核对后再处理原件。",
                )
            return
        if purpose == "恢复":
            fields = rt.backups.private_fields_for_restore(Path(file))
        else:
            if not fields and purpose == "查看":
                NightMessageBox.information(window, "尚未填写个人资料", "可通过「修改」填写，或从本机加密备份恢复。")
                return
            dialog = IdentityDialog(window, fields, purpose == "修改", active)
            try:
                if dialog.exec() != QDialog.DialogCode.Accepted or purpose != "修改" or not active():
                    return
                fields = dialog.values()
            finally:
                dialog.clear_fields()
        if not active():
            return
        if revision:
            store.update(fields, revision)
        else:
            store.initialize(fields)
        if active():
            NightMessageBox.information(window, "个人资料", f"个人资料已{purpose}，已在本机加密保存。")
    except Exception:
        if active():
            NightMessageBox.warning(window, "个人资料操作未完成", "请核对本机资料、Windows 账户或所选备份及密钥。")
    finally:
        pipe._private_open = False
