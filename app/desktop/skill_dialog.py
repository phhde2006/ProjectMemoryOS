"""灯箱原生技能预览与单次部署。来源、快照和正文不经过网页。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QPushButton, QSizePolicy, QStyledItemDelegate, QTabWidget, QVBoxLayout,
)

from app.desktop.night_dialog import _display_font, _mono_font, night_confirm
from app.desktop.skill_drop import dropped_source
from app.desktop.workbench_tools import style_tool_dialog
from app.workbench.assets import _HARNESSES
from app.workbench.skill_deploy import (
    DeployError, InstallChoice, ROOTS, deployment_agents, deployment_scope, request_install, request_intro, target_info,
)
from app.workbench.skill_intro import SkillIntroError, generate_intro, intro_options
from app.workbench.skill_sources import SkillSourceError, prepare_skills, read_skill_document, source_label, tree_digest


_HINT = "粘贴 GitHub、skills.sh 或 skill.sh 链接，或拖入文件夹"
_STATES = {
    "new": ("可新建", "#86d6cc"),
    "same": ("复用同版", "#9bcaff"),
    "conflict": ("目录冲突", "#ffb19e"),
}


def _size(value):
    if value < 1024:
        return f"{value} B"
    if value < 1024 * 1024:
        return f"{value / 1024:.1f} KB"
    return f"{value / (1024 * 1024):.1f} MB"


def _preview(skill, runtime):
    if tree_digest(skill.directory) != skill.digest:
        raise DeployError("预览文件已变化，请重新选择来源。")
    text = read_skill_document(skill.directory).decode("utf-8-sig")
    files = "\n".join(
        f"{path.relative_to(skill.directory).as_posix()}    {_size(path.stat().st_size)}"
        for path in sorted(skill.directory.rglob("*")) if path.is_file()
    )
    scope = deployment_scope(skill, runtime)
    targets = {key: target_info(skill, key) for key in ROOTS}
    intro = generate_intro("local", skill.name, skill.description[:480])
    return text, files, targets, intro, scope


class _Session:
    """后台只接触会话标记和已选快照，不读写界面控件。"""

    def __init__(self, channel):
        self.channel = channel
        self.generation = channel.generation
        self.runtime = channel.window.runtime
        self.cancelled = Event()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="skill-preview")
        self.workspace = None
        self.closed = False

    def valid(self):
        c = self.channel
        return not c.closed and self.generation == c.generation and c.host.state.valid and not c.has_draft

    def active(self):
        return not self.cancelled.is_set() and self.valid()

    def cleanup(self):
        if self.workspace:
            self.workspace.cleanup()
            self.workspace = None

    def prepare(self, source):
        self.cleanup()
        label = source_label(source)
        self.workspace = TemporaryDirectory(prefix="pmos-skill-")
        if not self.active():
            raise DeployError("已取消预览。")
        try:
            skills = prepare_skills(source, Path(self.workspace.name))
            if not self.active():
                raise DeployError("已取消预览。")
            return label, skills, _preview(skills[0], self.runtime)
        except Exception:
            self.cleanup()
            raise

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.cancelled.set()
        self.channel._skill_dialog = None
        # 清理排在读写任务之后，关闭窗口也不能提前删掉下载或安装所用的快照。
        self.pool.submit(self.cleanup)
        self.pool.shutdown(wait=False)


def _label(text="", name="MutedText"):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setObjectName(name)
    return label


def _combo():
    combo = QComboBox()
    combo.setItemDelegate(QStyledItemDelegate(combo))
    combo.setCursor(Qt.CursorShape.PointingHandCursor)
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    return combo


def _button(text, slot):
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.clicked.connect(slot)
    return button


def _fill_options(combo, options):
    with QSignalBlocker(combo):
        combo.clear()
        popup_width = 0
        for i, option in enumerate(options):
            reason = option["reason"]
            text = option["label"] + (" · " + reason if reason else "")
            combo.addItem(text, option["id"])
            combo.model().item(i).setEnabled(option["available"])
            popup_width = max(popup_width, combo.fontMetrics().horizontalAdvance(text))
        combo.view().setMinimumWidth(min(popup_width + 56, combo.screen().availableGeometry().width() - 32))
        combo.setCurrentIndex(combo.findData("local"))


class _SkillDialog(QDialog):
    def __init__(self, channel):
        super().__init__(channel.window)
        self.session = _Session(channel)
        self.future = None
        self.job = ""
        self.skills = []
        self.targets = {}
        self.scope = {}
        # 仅探测本机可执行文件。选择工具不会启动 CLI，预览与切换技能也不重置选择。
        self.agents = deployment_agents()
        self.options = intro_options()
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setObjectName("SkillDialog")
        self.setWindowTitle("灯箱 · 部署技能")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setSizeGripEnabled(True)
        self.setAcceptDrops(True)
        style_tool_dialog(self)
        self.setStyleSheet(self.styleSheet() + """
            QDialog#SkillDialog {background:transparent; border:0;}
            QFrame#SkillSurface {background:#0a1220; border:1px solid #2a4166; border-radius:12px;}
            QSizeGrip {width:15px; height:15px; background:transparent;}
            QFrame#Deploy {background:#0e192b; border:1px solid #21344e; border-radius:10px;}
            QPushButton#Dismiss {background:transparent; color:#b1c0d6; border:1px solid transparent;
                padding:0; font-size:21px; border-radius:7px;}
            QPushButton#Dismiss:hover {color:#fff; background:#512b39; border-color:#804053;}
            QPushButton#Dismiss:focus {border-color:#78baff;}
            QTabBar {background:transparent;}
            QTabBar::tab {padding:6px 14px; margin:0 6px 7px 0; border:1px solid #203652;
                background:#0e192b; color:#adc1d9; border-radius:7px;}
            QTabBar::tab:hover {background:#152a44; color:#e6effd;}
            QTabBar::tab:selected {background:#173453; color:#a4d4ff; border:1px solid #467db1;}
            QTabBar::tab:selected:focus {border-color:#87c7ff;}
            QTabWidget::pane {border:0; background:transparent;}
            QPlainTextEdit, QPlainTextEdit:read-only {border:1px solid #203652; border-radius:8px;
                background:#070d19; padding:8px; color:#ccd9eb;}
            QPlainTextEdit:focus {border-color:#467db1;}
            QPushButton[primary="true"]:disabled {background:#17263d; color:#7084a1; border-color:#253957;}
        """)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        surface = QFrame()
        surface.setObjectName("SkillSurface")
        outer.addWidget(surface)
        main = QVBoxLayout(surface)
        main.setContentsMargins(22, 17, 22, 17)
        main.setSpacing(12)
        header = self.header = QHBoxLayout()
        header.setSpacing(14)
        title = _label("部署技能", "ToolTitle")
        title.setFont(_display_font(24))
        header.addWidget(title)
        header.addStretch()
        header.addWidget(_label("灯箱只读引用部署目录  ·  不修改来源，不运行脚本"))
        self.close_button = _button("×", self.reject)
        self.close_button.setObjectName("Dismiss")
        self.close_button.setAccessibleName("关闭部署技能窗口")
        self.close_button.setToolTip("关闭 · Esc")
        self.close_button.setFixedSize(30, 30)
        header.addWidget(self.close_button)
        main.addLayout(header)

        top = QHBoxLayout()
        self.source = QLineEdit()
        self.source.setAccessibleName("技能来源链接")
        self.source.setPlaceholderText(_HINT)
        self.source.setEchoMode(QLineEdit.EchoMode.Password)
        self.source.setAcceptDrops(False)
        self.source.textChanged.connect(self._sync)
        self.source.returnPressed.connect(self._from_link)
        self.load = _button("预览链接", self._from_link)
        self.browse = _button("选择文件夹", self._from_folder)
        top.addWidget(self.source, 1)
        top.addWidget(self.load)
        top.addWidget(self.browse)
        main.addLayout(top)

        body = QHBoxLayout()
        body.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(8)
        row = QHBoxLayout()
        self.candidate = _combo()
        self.candidate.currentIndexChanged.connect(self._switch)
        self.candidate.activated.connect(self._choose_source)
        self._source_menu()
        self.size_label = _label()
        self.size_label.setFont(_mono_font(13))
        row.addWidget(self.candidate, 1)
        row.addWidget(self.size_label)
        left.addLayout(row)
        self.tabs = QTabWidget()
        self.tabs.tabBar().setDrawBase(False)
        self.tabs.tabBar().setCursor(Qt.CursorShape.PointingHandCursor)
        self.doc, self.files = QPlainTextEdit(), QPlainTextEdit()
        for view, name in ((self.doc, "SKILL.md"), (self.files, "文件清单")):
            view.setReadOnly(True)
            view.setAcceptDrops(False)
            view.setTabChangesFocus(True)
            view.setFont(_mono_font(14))
            self.tabs.addTab(view, name)
        self.doc.setPlaceholderText("选择来源后，在这里核对技能用途和指令。")
        self.files.setPlaceholderText("这里会列出本次部署包含的文件和大小。")
        left.addWidget(self.tabs, 1)
        body.addLayout(left, 6)

        panel = QFrame()
        panel.setObjectName("Deploy")
        right = QVBoxLayout(panel)
        right.setContentsMargins(15, 12, 15, 12)
        right.setSpacing(5)
        agent_row = QHBoxLayout()
        agent_row.addWidget(_label("执行 Agent · MCP", "SectionTitle"))
        self.agent = _combo()
        self.agent.setAccessibleName("执行 Agent · MCP")
        _fill_options(self.agent, self.agents)
        self.agent.currentIndexChanged.connect(self._sync)
        agent_row.addWidget(self.agent, 1)
        right.addLayout(agent_row)
        right.addStretch(2)
        scope_row = QHBoxLayout()
        scope_row.addWidget(_label("适用范围", "SectionTitle"))
        scope_row.addStretch()
        self.scope_label = _label()
        self.scope_label.setStyleSheet("color:#9bcaff")
        scope_row.addWidget(self.scope_label)
        right.addLayout(scope_row)
        self.checks, self.states = {}, {}
        for key in ROOTS:
            right.addStretch(1)
            target_row = QHBoxLayout()
            check = self.checks[key] = QCheckBox(_HARNESSES[key])
            check.toggled.connect(self._sync)
            target_row.addWidget(check, 1)
            self.states[key] = _label()
            target_row.addWidget(self.states[key])
            right.addLayout(target_row)
        right.addStretch(1)
        self.notice = _label()
        self.notice.setWordWrap(True)
        right.addWidget(self.notice)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background:#253a56")
        right.addWidget(line)
        right.addStretch(2)
        label_row = QHBoxLayout()
        label_row.addWidget(_label("灯箱简介", "SectionTitle"))
        label_row.addStretch()
        self.count = _label()
        self.count.setFont(_mono_font(13))
        label_row.addWidget(self.count)
        right.addLayout(label_row)
        self.intro = QLineEdit()
        self.intro.setAccessibleName("灯箱简介")
        self.intro.setPlaceholderText("填写一行简介，1–28 字")
        self.intro.textChanged.connect(self._sync)
        right.addWidget(self.intro)
        generation = QHBoxLayout()
        self.provider = _combo()
        self.provider.setAccessibleName("简介生成工具")
        _fill_options(self.provider, self.options)
        self.provider.currentIndexChanged.connect(self._sync)
        self.generate = _button("生成简介", self._generate)
        generation.addWidget(self.provider, 1)
        generation.addWidget(self.generate)
        right.addLayout(generation)
        self.privacy = _label()
        right.addWidget(self.privacy)
        body.addWidget(panel, 5)
        main.addLayout(body, 1)

        footer = QHBoxLayout()
        self.status = _label("请选择来源，预览后再部署。")
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(40)
        self.cancel = _button("取消", self.reject)
        self.install = _button("部署技能", self._install)
        self.install.setProperty("primary", True)
        footer.addWidget(self.status, 1)
        footer.addWidget(self.cancel)
        footer.addWidget(self.install)
        main.addLayout(footer)
        self.source.setFocus()
        self._sync()
        screen = self.screen().availableGeometry()
        width = min(1000, screen.width() - 30)
        self.resize(width, min(630, screen.height() - 50, int(width * .72)))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)
        self.timer.start(60)
        self.finished.connect(self.session.close)
        self.destroyed.connect(self.session.close)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.windowHandle():
            pos = event.position().toPoint()
            if self.header.geometry().contains(pos) and self.windowHandle().startSystemMove():
                event.accept()
                return
        super().mousePressEvent(event)

    def _source_menu(self):
        with QSignalBlocker(self.candidate):
            self.candidate.clear()
            self.candidate.setAccessibleName("选择技能来源")
            self.candidate.setPlaceholderText("选择技能来源")
            self.candidate.addItem("选择本机技能文件夹…", "folder")
            self.candidate.addItem("从 GitHub 或 skills.sh 链接预览…", "link")
            self.candidate.setCurrentIndex(-1)

    def _choose_source(self, index):
        if self.skills or self.future is not None or index < 0:
            return
        action = self.candidate.itemData(index)
        self.candidate.setCurrentIndex(-1)
        if action == "folder":
            self._from_folder()
        elif self.load.isEnabled():
            self._from_link()
        else:
            # 等 Qt 收起列表并恢复组合框焦点后，再把输入焦点交回链接框。
            QTimer.singleShot(0, self.source, self.source.setFocus)
            self.status.setStyleSheet("")
            self.status.setText("请在上方粘贴 GitHub、skills.sh 或 skill.sh 链接，按回车预览。")

    def _sync(self):
        idle = self.future is None and self.session.active()
        ready = idle and bool(self.targets) and not self.source.text()
        self.source.setEnabled(idle)
        self.load.setEnabled(idle and bool(self.source.text().strip()))
        self.browse.setEnabled(idle)
        self.candidate.setEnabled(idle)
        self.agent.setEnabled(idle)
        self.provider.setEnabled(idle)
        self.intro.setEnabled(ready)
        option = self.options[self.provider.currentIndex()] if self.provider.currentIndex() >= 0 else None
        self.generate.setEnabled(ready and bool(option and option["available"]))
        self.privacy.setText("简介通过本机 CLI 生成，可能消耗额度。" if option and option["external"]
                             else "仅在本机提炼简介，不外发说明。")
        intro = self.intro.text().strip()
        valid = 1 <= len(intro) <= 28 and intro.isprintable()
        self.count.setText(f"{len(intro)} / 28")
        self.count.setStyleSheet("color:#ffb19e" if not valid and self.targets else "")
        agent = self.agents[self.agent.currentIndex()] if self.agent.currentIndex() >= 0 else None
        self.agent.setToolTip("仅发送固定部署指令，可能消耗额度。" if agent and agent["external"]
                              else "由本机部署助手执行，不调用外部 Agent。")
        allowed = self._sync_scope(ready)
        self.install.setEnabled(ready and valid and allowed and bool(agent and agent["available"]))

    def _selected(self):
        return tuple(key for key, check in self.checks.items() if check.isChecked())

    def _sync_scope(self, ready):
        # 适用范围只由来源限制和用户核对决定，不能根据执行者或简介生成工具联动勾选。
        locked = self.scope.get("locked", False)
        keys = self._selected()
        reason = self.scope.get("reason", "")
        for key, check in self.checks.items():
            check.setEnabled(ready and not locked)
            info = self.targets.get(key)
            path = info["path"] if info else ""
            text, color = _STATES[info["state"]] if info else ("待检查", "#8091ab")
            if locked and key not in self.scope["keys"]:
                text, color = "不适用", "#8091ab"
            check.setToolTip(path)
            check.setAccessibleDescription(path)
            self.states[key].setToolTip(path)
            self.states[key].setText(text)
            self.states[key].setStyleSheet(f"color:{color}")
        n = len(keys)
        summary = {0: "无适用工具" if locked else "未选择", 2: "两端适用", 3: "通用"}.get(n)
        if n == 1:
            summary = _HARNESSES[keys[0]] + " 专用"
        self.scope_label.setText((summary + (" · 已锁定" if locked else "")) if self.targets else "")
        self.scope_label.setToolTip(reason if locked else "勾选一个工具为专用，勾选全部为通用。")
        states = {self.targets[k]["state"] for k in keys if k in self.targets}
        blocked = not keys or (locked and keys != tuple(self.scope["keys"])) or "conflict" in states
        if not self.targets:
            message = "预览后检查各工具的部署目录。"
        elif not keys:
            message = (reason or "来源限制与当前工具不符。") if locked else "请至少勾选一个适用工具。"
        elif "conflict" in states:
            message = "已选目录有冲突，已阻止部署，不会覆盖。"
        else:
            message = reason if locked and reason else "全选即通用，悬停可查看部署目录。"
        self.notice.setText(message)
        self.notice.setToolTip(reason if locked and reason else message)
        self.notice.setStyleSheet("color:#ffb19e" if blocked and self.targets else "")
        action = "仅关联到灯箱" if states == {"same"} else f"部署到 {n} 个工具"
        self.install.setText(action if n else "部署技能")
        return not blocked

    def _start(self, job, message, fn, *args):
        if self.future is not None or not self.session.active():
            return
        self.job = job
        self.status.setStyleSheet("")
        self.status.setText(message)
        self.future = self.session.pool.submit(fn, *args)
        self._sync()

    def _poll(self):
        if self.session.closed:
            return
        if not self.session.valid():
            self.reject()
            return
        if self.future is None or not self.future.done():
            return
        future, self.future = self.future, None
        try:
            value = future.result()
        except Exception as exc:
            if not self.session.active():
                self.reject()
                return
            self.status.setStyleSheet("color:#ffb19e")
            self.status.setText(str(exc) if isinstance(exc, (DeployError, SkillSourceError, SkillIntroError))
                                else "本次操作未完成，请检查来源和本机访问权限后重试。")
        else:
            if self.job == "install":
                self.session.channel.changed.emit(json.dumps({
                    "skill_installed": value["asset_id"], "skill_created": value["installed"],
                    "skill_count": len(value.get("targets", ())),
                }))
                self.accept()
                return
            if self.job == "prepare":
                label, self.skills, value = value
                self.source.setPlaceholderText(label)
                self.source.setToolTip(label)
                with QSignalBlocker(self.candidate):
                    self.candidate.clear()
                    self.candidate.setAccessibleName("选择要部署的技能")
                    self.candidate.addItems([skill.name for skill in self.skills])
                    self.candidate.setCurrentIndex(0)
            if self.job in ("prepare", "preview"):
                text, files, self.targets, intro, self.scope = value
                skill = self.skills[self.candidate.currentIndex()]
                self.size_label.setText(_size(skill.size))
                self.doc.setPlainText(text)
                self.files.setPlainText(files)
                self.tabs.setTabText(1, f"文件清单 · {skill.file_count}")
                self.tabs.setCurrentIndex(0)
                for key, check in self.checks.items():
                    with QSignalBlocker(check):
                        check.setChecked(key in self.scope["keys"])
                self.intro.setText(intro)
                self.status.setText(f"发现 {len(self.skills)} 个技能，本次只部署所选项。请先核对指令和文件。")
            else:
                self.intro.setText(value)
                self.status.setText("简介已生成，可继续编辑。")
        self._sync()

    def _clear_preview(self):
        self.targets = {}
        self.scope = {}
        for check in self.checks.values():
            with QSignalBlocker(check):
                check.setChecked(False)
        self.doc.clear()
        self.files.clear()
        self.tabs.setTabText(1, "文件清单")
        self.size_label.clear()
        self.intro.clear()

    def _switch(self, index):
        if 0 <= index < len(self.skills) and self.future is None:
            self._clear_preview()
            self._start("preview", "正在核对文件与部署位置…", _preview, self.skills[index], self.session.runtime)

    def preview(self, source):
        if self.future is not None or not self.session.active():
            return
        self._clear_preview()
        self.skills = []
        self._source_menu()
        self.source.clear()
        self.source.setPlaceholderText(_HINT)
        self.source.setToolTip("")
        self._start("prepare", "正在准备只读预览并检查文件…", self.session.prepare, source)

    def _from_link(self):
        if self.load.isEnabled():
            self.preview(self.source.text().strip())

    def _from_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "选择技能文件夹")
        if folder and self.session.active():
            self.preview(Path(folder))

    def dragEnterEvent(self, event):
        if self.future is None and event.source() is None and dropped_source(event.mimeData()) is not None:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()

    def dropEvent(self, event):
        source = dropped_source(event.mimeData())
        if self.future is None and event.source() is None and source is not None:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.preview(source)

    def _generate(self):
        if not self.generate.isEnabled():
            return
        skill = self.skills[self.candidate.currentIndex()]
        option = self.options[self.provider.currentIndex()]
        if option["external"] and not night_confirm(
            self, f"使用 {option['label']} 生成简介？",
            f"仅发送本次技能名称 {skill.name} 和最多 480 字的技能说明。"
            "使用本机 CLI 的登录账号，可能消耗额度。不会发送文件清单或正文。",
            accept="发送并生成",
        ):
            return
        self._start("intro", "正在生成简介…", request_intro, self.session.runtime, skill,
                    option["id"], self.session.active)

    def _install(self):
        if not self.install.isEnabled():
            return
        skill = self.skills[self.candidate.currentIndex()]
        agent = self.agents[self.agent.currentIndex()]
        choice = InstallChoice(agent=agent["id"], intro=self.intro.text().strip(), targets=self._selected())
        if agent["external"] and not night_confirm(
            self, f"使用 {agent['label']} 执行部署？",
            "此操作使用本机 CLI 的登录账号，可能消耗额度。仅向执行 Agent 发送固定部署指令，"
            "不发送技能名称、文件、路径、说明或简介。实际部署由本机 MCP 工具完成。",
            accept="确认并部署",
        ):
            return
        self._start("install", "正在复核快照并部署到所选工具…", request_install, self.session.runtime,
                    skill, choice, self.session.active)

    def reject(self):
        self.session.cancelled.set()
        if self.job == "install" and self.future is not None and self.session.valid():
            # 安装有可能已经提交。等待后台给出最终状态，期间不允许再次打开或重复提交。
            self.cancel.setEnabled(False)
            self.status.setText("正在确认部署是否已完成，请稍候…")
            return
        super().reject()


def open_skill_dialog(channel, source: str | Path | None = None) -> None:
    """外部只传原生拖入值。手工输入的字符串始终按链接校验。"""
    if (channel.closed or channel.has_draft or not channel.host.state.valid
            or getattr(channel, "_skill_dialog", None) is not None):
        return
    dialog = _SkillDialog(channel)
    channel._skill_dialog = dialog
    dialog.open()
    if source is not None:
        dialog.preview(source)
