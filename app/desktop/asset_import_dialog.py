"""灯箱的原生文件选择和逐项收据，保持选择列表直到本人关闭。"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import json
from pathlib import Path
import threading

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget,
)

from app.desktop.asset_import import ImportReceipt, import_one
from app.workbench.common import safe

_STYLE = """
QDialog#assetImport {background:#070d19;color:#f4f7ff;}
QDialog#assetImport QWidget {color:#f4f7ff;border:0;background:transparent;}
QDialog#assetImport QLabel {font-size:14px;}
QDialog#assetImport QLabel#heading {font-size:23px;font-weight:600;}
QDialog#assetImport QLabel#hint,QDialog#assetImport QLabel#counts {color:#b1c0d6;font-size:13px;}
QDialog#assetImport QScrollArea {border:1px solid #1b2c47;border-radius:6px;background:#0a1220;}
QDialog#assetImport QFrame#file {border-bottom:1px solid #1b2c47;}
QDialog#assetImport QLabel#name {font-size:13px;}
QDialog#assetImport QLabel[state="failure"] {color:#ff9a90;}
QDialog#assetImport QLabel[state="success"] {color:#6ed6a0;}
QDialog#assetImport QLabel[state="pending"] {color:#b1c0d6;}
QDialog#assetImport QPushButton {border:1px solid #2a4166;border-radius:5px;padding:7px 12px;font-size:14px;}
QDialog#assetImport QPushButton:hover {background:#0e1829;border-color:#78baff;}
QDialog#assetImport QPushButton:focus {border:2px solid #a7dbff;padding:6px 11px;}
QDialog#assetImport QPushButton#start {background:#78baff;color:#06152b;font-weight:600;border-color:#78baff;}
QDialog#assetImport QPushButton#start:hover {background:#93c8ff;}
QDialog#assetImport QPushButton:disabled, QDialog#assetImport QPushButton#start:disabled {color:#8190a8;background:#16243a;border-color:#1b2c47;}
QDialog#assetImport QScrollBar:vertical {width:10px;background:#0a1220;}
QDialog#assetImport QScrollBar::handle:vertical {background:#2a4166;min-height:30px;border-radius:4px;}
QDialog#assetImport QScrollBar::add-line:vertical,QDialog#assetImport QScrollBar::sub-line:vertical {height:0;}
"""


def _label(text, name):
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setObjectName(name)
    label.setWordWrap(True)
    label.setText(text)
    return label


def _button(text, name, action):
    button = QPushButton(text)
    button.setObjectName(name)
    button.setAutoDefault(False)
    button.clicked.connect(action)
    return button


@dataclass
class _Row:
    path: Path
    name: QLabel
    status: QLabel
    retry: QPushButton
    reselect: QPushButton
    state: str = "pending"

    def update(self, state, message):
        self.state = state
        self.status.setText(message)
        self.status.setProperty("state", state)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        for button in (self.retry, self.reselect):
            button.setVisible(state == "failure")


class AssetImportDialog(QDialog):
    def __init__(self, channel):
        super().__init__(channel.window)
        self.setObjectName("assetImport")
        self.setWindowTitle("上传素材 · 记忆工坊")
        self.resize(760, 504)
        self.setMinimumSize(530, 350)
        # 与夜间工作台的正文字族一致；缺少首选字形时由本机 Qt 回退。
        body = self.font()
        body.setFamilies(["Noto Sans SC", "Microsoft YaHei UI", body.family()])
        self.setFont(body)
        self.setStyleSheet(_STYLE)
        self.channel = channel
        self.generation = channel.generation
        self.stopped = threading.Event()
        self.rows: list[_Row] = []
        self.queue: deque[_Row] = deque()
        self.running = None
        self.future = None
        self.changed = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)
        layout.addWidget(_label("上传素材", "heading"))
        layout.addWidget(_label("选择一个或多个本机文件。只在本机登记引用和校验值，不复制、不执行、不修改原件。", "hint"))
        pick_bar = QHBoxLayout()
        self.pick = _button("选择本机文件…", "choose", self.choose)
        pick_bar.addWidget(self.pick)
        pick_bar.addStretch(1)
        layout.addLayout(pick_bar)

        self.list = QScrollArea(self)
        self.list.setObjectName("files")
        self.list.setWidgetResizable(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.items = QWidget()
        self.stack = QVBoxLayout(self.items)
        self.stack.setContentsMargins(12, 4, 12, 4)
        self.stack.setSpacing(0)
        self.empty = _label("尚未选择文件", "hint")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setMinimumHeight(126)
        self.stack.addWidget(self.empty)
        self.stack.addStretch(1)
        self.list.setWidget(self.items)
        layout.addWidget(self.list, 1)
        self.counts = _label("支持本机图片、文档、设计稿、视频和静态文本。每个文件最大 256 MB。", "counts")
        layout.addWidget(self.counts)

        controls = QHBoxLayout()
        controls.addStretch(1)
        self.cancel = _button("取消", "close", self.reject)
        self.start = _button("确认只读导入", "start", self.begin)
        self.start.setEnabled(False)
        controls.addWidget(self.cancel)
        controls.addWidget(self.start)
        layout.addLayout(controls)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(80)
        self.finished.connect(self.cleanup)

    def active(self):
        return (not self.stopped.is_set() and not self.channel.closed
                and self.generation == self.channel.generation and self.channel.host.state.valid)

    def _name(self, row):
        # 不显示完整位置；长英文名也可以逐段换行，不会挤掉重试按钮。
        value = safe(self.channel.host.state.rt, row.path.name)
        row.name.setAccessibleName(value)
        row.name.setText("\u200b".join(value[i:i + 12] for i in range(0, len(value), 12)))

    def choose(self):
        if not self.active() or self.future:
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择要只读导入的本机文件", "", "所有文件 (*)",
            options=QFileDialog.Option.DontResolveSymlinks,
        )
        if not paths or not self.active():
            return
        known = {row.path for row in self.rows}
        for name in paths:
            path = Path(name)
            if path in known:
                continue
            known.add(path)
            self.add_item(path)
        self.refresh()

    def add_item(self, path):
        frame = QFrame()
        frame.setObjectName("file")
        line = QHBoxLayout(frame)
        line.setContentsMargins(2, 10, 2, 10)
        line.setSpacing(8)
        name = _label("", "name")
        mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        mono.setFamilies(["Cascadia Mono", "Consolas", "Noto Sans SC", mono.family()])
        name.setFont(mono)
        name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        status = _label("", "status")
        status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        retry = _button("重试", "retry", lambda: self.retry(row))
        reselect = _button("改选", "reselect", lambda: self.reselect(row))
        row = _Row(path, name, status, retry, reselect)
        self._name(row)
        row.update("pending", "等待确认")
        self.rows.append(row)
        self.empty.hide()
        line.addWidget(name, 5)
        line.addWidget(status, 4)
        line.addWidget(retry)
        line.addWidget(reselect)
        self.stack.insertWidget(self.stack.count() - 1, frame)

    def reselect(self, row):
        if self.future or row.state != "failure" or not self.active():
            return
        name, _ = QFileDialog.getOpenFileName(
            self, "重新选择这一项", "", "所有文件 (*)", options=QFileDialog.Option.DontResolveSymlinks,
        )
        if not name or not self.active():
            return
        path = Path(name)
        if any(r is not row and r.path == path for r in self.rows):
            row.update("failure", "失败：这份文件已在列表中")
            return
        row.path = path
        self._name(row)
        row.update("pending", "等待确认")
        self.refresh()

    def refresh(self):
        busy = self.future is not None
        counts = {s: sum(row.state == s for row in self.rows) for s in ("success", "failure", "pending")}
        self.pick.setEnabled(not busy)
        self.start.setEnabled(not busy and counts["pending"] > 0)
        self.cancel.setText("取消未完成项" if busy else "关闭" if self.rows else "取消")
        for row in self.rows:
            row.retry.setEnabled(not busy)
            row.reselect.setEnabled(not busy)
        if self.rows:
            self.counts.setText(
                f"共 {len(self.rows)} 项　已登记 {counts['success']} 项　失败 {counts['failure']} 项　"
                f"待处理 {counts['pending']} 项" + ("　正在校验…" if busy else "")
            )

    def begin(self):
        if self.future or not self.active():
            return
        self.queue.extend(r for r in self.rows if r.state == "pending")
        self.advance()

    def retry(self, row):
        if self.future or row.state != "failure" or not self.active():
            return
        self.queue.append(row)
        self.advance()

    def advance(self):
        if not self.active():
            self.reject()
            return
        if not self.queue:
            self.refresh()
            self.notify()
            return
        self.running = self.queue.popleft()
        self.running.update("running", "正在校验…")
        try:
            # 每次只派发一个任务，不在 GUI 线程读取文件或等待 Future。
            self.future = self.channel.pool.submit(import_one, self.channel.host.state.rt, self.running.path, self.active)
        except RuntimeError:
            self.running.update("failure", "失败：服务暂不可用")
            self.queue.clear()
        self.refresh()

    def poll(self):
        if not self.active():
            self.reject()
            return
        if not self.future or not self.future.done():
            return
        try:
            receipt = self.future.result()
        except Exception:
            receipt = ImportReceipt(False, "失败：未能完成本机导入")
        self.running.update("success" if receipt.success else "failure", receipt.message)
        self.changed |= receipt.success
        self.running = self.future = None
        self.advance()

    def notify(self):
        if self.changed and self.active():
            self.changed = False
            self.channel.changed.emit(json.dumps(["asset"]))

    def cleanup(self):
        self.timer.stop()
        self.notify()
        self.stopped.set()
        self.queue.clear()
        if self.future:
            self.future.cancel()


def show_import_dialog(channel):
    if channel.closed or not channel.host.state.valid:
        return
    existing = channel.window.findChild(AssetImportDialog, "assetImport")
    if existing is not None and existing.isVisible():
        existing.raise_()
        return
    dialog = AssetImportDialog(channel)
    try:
        dialog.exec()
    finally:
        dialog.cleanup()
        dialog.deleteLater()
