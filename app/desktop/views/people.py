"""人际关系表视图（Personal CRM View）。

用于记录遇见的人及其喜好、雷区、性格特点、工作协作偏好与互动时间线：
- 顶部 4 张 KPI 指标卡（活跃联系人 / 核心圈 / 有联系记录 / 互动总数）
- 多维筛选栏（中文关键词搜索 + 关系圈子 + 亲密度 + 含已归档）
- 左侧清晰关系总表 + 右侧人物画像 HTML 卡片与互动记录时间线双 Tab
- 新增/编辑三 Tab 弹窗（仅姓名必填，其余全选填，降低记录摩擦）
- 严格通过 DesktopServiceBridge 调用服务，绝不直接操作数据库
"""

from __future__ import annotations

from datetime import datetime
from html import escape
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.core.models import Project
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.widgets import MetricCard, configure_table
from app.memory.people_manager import (
    RELATIONSHIP_TYPE_LABELS,
    PersonInteractionRecord,
    PersonRecord,
    PersonStatus,
    RelationshipType,
)

_INTERACTION_CHANNELS: tuple[str, ...] = (
    "线下见面",
    "一起吃饭 / 咖啡",
    "微信 / 聊天",
    "电话 / 语音",
    "开会 / 协作",
    "课程 / 实验",
    "邮件 / 其他",
)


def _stars(level: int) -> str:
    lv = max(1, min(5, int(level)))
    return "★" * lv + "☆" * (5 - lv)


def _snippet(*texts: str, max_len: int = 34) -> str:
    parts = [t.replace("\n", " ").strip() for t in texts if t and t.strip()]
    joined = " · ".join(parts)
    if len(joined) <= max_len:
        return joined or "—"
    return joined[: max_len - 1] + "…"


class _PersonEditorDialog(QDialog):
    """新增或编辑人物档案弹窗（3 个紧凑 Tab，仅姓名必填）。"""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        existing: PersonRecord | None = None,
        projects: list[Project] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"编辑人物档案 — {existing.name}" if existing else "记录新朋友 / 联系人")
        self.setMinimumWidth(560)
        self.setMinimumHeight(490)

        root = QVBoxLayout(self)
        tabs = QTabWidget()

        # Tab 1: 基本信息
        tab_basic = QWidget()
        f1 = QFormLayout(tab_basic)
        f1.setSpacing(10)

        self.inp_name = QLineEdit(existing.name if existing else "")
        self.inp_name.setPlaceholderText("必填，例如：张明")

        self.inp_nickname = QLineEdit(existing.nickname if existing else "")
        self.inp_nickname.setPlaceholderText("选填，称呼/外号，例如：明哥、老张")

        self.cmb_rel_type = QComboBox()
        for rt in RelationshipType:
            self.cmb_rel_type.addItem(RELATIONSHIP_TYPE_LABELS[rt.value], rt.value)
        if existing:
            idx = self.cmb_rel_type.findData(existing.relationship_type.value)
            if idx >= 0:
                self.cmb_rel_type.setCurrentIndex(idx)

        self.inp_relationship = QLineEdit(existing.relationship if existing else "")
        self.inp_relationship.setPlaceholderText("选填，具体关系，例如：数模竞赛队友、计网课老师")

        self.spin_closeness = QSpinBox()
        self.spin_closeness.setRange(1, 5)
        self.spin_closeness.setValue(existing.closeness if existing else 3)
        self.spin_closeness.setSuffix(" 星（1 泛泛之交 · 5 非常亲近）")

        self.inp_org = QLineEdit(existing.organization if existing else "")
        self.inp_org.setPlaceholderText("选填，学校/学院/公司/社团")

        self.inp_role = QLineEdit(existing.role if existing else "")
        self.inp_role.setPlaceholderText("选填，职位/身份/专业")

        self.inp_how_met = QLineEdit(existing.how_met if existing else "")
        self.inp_how_met.setPlaceholderText("选填，如何认识/初识场景")

        self.inp_first_met = QLineEdit(existing.first_met_date if existing else "")
        self.inp_first_met.setPlaceholderText("选填，YYYY-MM-DD")

        self.inp_birthday = QLineEdit(existing.birthday if existing else "")
        self.inp_birthday.setPlaceholderText("选填，例如：05-12 或 2004-05-12")

        self.inp_contact = QLineEdit(existing.contact_info if existing else "")
        self.inp_contact.setPlaceholderText("选填，微信备注 / 常驻城市（请勿填入密码或密钥）")

        f1.addRow("姓名*：", self.inp_name)
        f1.addRow("称呼 / 昵称：", self.inp_nickname)
        f1.addRow("关系圈子：", self.cmb_rel_type)
        f1.addRow("具体关系：", self.inp_relationship)
        f1.addRow("亲密度：", self.spin_closeness)
        f1.addRow("单位 / 学校：", self.inp_org)
        f1.addRow("角色 / 专业：", self.inp_role)
        f1.addRow("初识场景：", self.inp_how_met)
        f1.addRow("初识日期：", self.inp_first_met)
        f1.addRow("生日：", self.inp_birthday)
        f1.addRow("联系备注：", self.inp_contact)
        tabs.addTab(tab_basic, "基本信息")

        # Tab 2: 喜好与特点
        tab_traits = QWidget()
        f2 = QFormLayout(tab_traits)
        f2.setSpacing(10)

        self.inp_likes = QTextEdit(existing.likes if existing else "")
        self.inp_likes.setPlaceholderText("喜欢什么、兴趣爱好、饮品食物等。例如：喝无糖乌龙、喜欢摄影、科幻电影")
        self.inp_likes.setMinimumHeight(90)

        self.inp_dislikes = QTextEdit(existing.dislikes if existing else "")
        self.inp_dislikes.setPlaceholderText("雷区、忌讳、忌口等。例如：不吃香菜、讨厌临时放鸽子")
        self.inp_dislikes.setMinimumHeight(80)

        self.inp_traits = QTextEdit(existing.traits if existing else "")
        self.inp_traits.setPlaceholderText("性格与个人特点。例如：慢热但靠谱、细节控、很有幽默感、执行力强")
        self.inp_traits.setMinimumHeight(90)

        self.inp_tags = QLineEdit(", ".join(existing.tags) if existing else "")
        self.inp_tags.setPlaceholderText("标签（中英文逗号分隔），例如：靠谱, 摄影, 项目搭档")

        f2.addRow("喜欢什么：", self.inp_likes)
        f2.addRow("雷区 / 忌讳：", self.inp_dislikes)
        f2.addRow("性格与特点：", self.inp_traits)
        f2.addRow("标签：", self.inp_tags)
        tabs.addTab(tab_traits, "喜好与特点")

        # Tab 3: 工作偏好与关联
        tab_work = QWidget()
        f3 = QFormLayout(tab_work)
        f3.setSpacing(10)

        self.inp_work_pref = QTextEdit(existing.work_preferences if existing else "")
        self.inp_work_pref.setPlaceholderText("工作/合作偏好。例如：喜欢先说结论再展开、习惯提前对齐DDL、偏爱异步文字沟通")
        self.inp_work_pref.setMinimumHeight(90)

        self.inp_comm = QTextEdit(existing.communication_style if existing else "")
        self.inp_comm.setPlaceholderText("沟通风格与相处建议。例如：直来直去不拐弯、晚上 10 点后尽量不发工作消息")
        self.inp_comm.setMinimumHeight(80)

        self.inp_notes = QTextEdit(existing.notes if existing else "")
        self.inp_notes.setPlaceholderText("其他补充备注（重要约定、背景信息等）")
        self.inp_notes.setMinimumHeight(75)

        self.lst_projects = QListWidget()
        self.lst_projects.setMaximumHeight(120)
        selected_pids = set(existing.related_project_ids) if existing else set()
        for proj in projects or []:
            item = QListWidgetItem(proj.name)
            item.setData(Qt.ItemDataRole.UserRole, proj.id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if proj.id in selected_pids else Qt.CheckState.Unchecked
            )
            self.lst_projects.addItem(item)

        f3.addRow("工作 / 协作偏好：", self.inp_work_pref)
        f3.addRow("沟通与相处建议：", self.inp_comm)
        f3.addRow("补充备注：", self.inp_notes)
        f3.addRow("关联项目：", self.lst_projects)
        tabs.addTab(tab_work, "工作偏好与关联")

        root.addWidget(tabs, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("保存")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _on_accept(self) -> None:
        if not self.inp_name.text().strip():
            QMessageBox.warning(self, "缺少必填项", "请填写「姓名」。")
            return
        self.accept()

    def get_payload(self) -> dict[str, Any]:
        raw_tags = self.inp_tags.text().replace("，", ",")
        tags = [t.strip() for t in raw_tags.split(",") if t.strip()]
        project_ids: list[str] = []
        for i in range(self.lst_projects.count()):
            item = self.lst_projects.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                pid = item.data(Qt.ItemDataRole.UserRole)
                if pid:
                    project_ids.append(str(pid))
        return {
            "name": self.inp_name.text().strip(),
            "nickname": self.inp_nickname.text().strip(),
            "relationship_type": str(self.cmb_rel_type.currentData() or "other"),
            "relationship": self.inp_relationship.text().strip(),
            "closeness": int(self.spin_closeness.value()),
            "organization": self.inp_org.text().strip(),
            "role": self.inp_role.text().strip(),
            "how_met": self.inp_how_met.text().strip(),
            "first_met_date": self.inp_first_met.text().strip(),
            "birthday": self.inp_birthday.text().strip(),
            "contact_info": self.inp_contact.text().strip(),
            "likes": self.inp_likes.toPlainText().strip(),
            "dislikes": self.inp_dislikes.toPlainText().strip(),
            "traits": self.inp_traits.toPlainText().strip(),
            "work_preferences": self.inp_work_pref.toPlainText().strip(),
            "communication_style": self.inp_comm.toPlainText().strip(),
            "notes": self.inp_notes.toPlainText().strip(),
            "tags": tags,
            "related_project_ids": project_ids,
        }


class _InteractionDialog(QDialog):
    """快速新增一条互动 / 见面记录弹窗。"""

    def __init__(self, person_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"记一笔互动 — {person_name}")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)

        self.inp_date = QLineEdit(datetime.now().strftime("%Y-%m-%d"))
        self.inp_date.setPlaceholderText("YYYY-MM-DD")

        self.cmb_channel = QComboBox()
        self.cmb_channel.setEditable(True)
        for ch in _INTERACTION_CHANNELS:
            self.cmb_channel.addItem(ch)

        self.inp_summary = QTextEdit()
        self.inp_summary.setPlaceholderText("聊了什么、一起做了什么、新发现了哪些喜好或特点？")
        self.inp_summary.setMinimumHeight(100)

        self.inp_follow_up = QLineEdit()
        self.inp_follow_up.setPlaceholderText("选填，后续待办，例如：下周发他那篇论文 / 记得带咖啡")

        self.inp_mood = QLineEdit()
        self.inp_mood.setPlaceholderText("选填，例如：愉快、高效、有启发")

        form.addRow("日期：", self.inp_date)
        form.addRow("方式 / 场景：", self.cmb_channel)
        form.addRow("互动内容*：", self.inp_summary)
        form.addRow("后续待办：", self.inp_follow_up)
        form.addRow("氛围 / 感受：", self.inp_mood)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("记录")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_accept(self) -> None:
        if not self.inp_summary.toPlainText().strip():
            QMessageBox.warning(self, "缺少必填项", "请填写「互动内容」。")
            return
        self.accept()

    def get_payload(self) -> dict[str, str]:
        return {
            "interaction_date": self.inp_date.text().strip(),
            "channel": self.cmb_channel.currentText().strip() or "线下见面",
            "summary": self.inp_summary.toPlainText().strip(),
            "follow_up": self.inp_follow_up.text().strip(),
            "mood": self.inp_mood.text().strip(),
        }


class PeopleView(QWidget):
    """人际关系表（Personal CRM）主视图。"""

    def __init__(self, bridge: DesktopServiceBridge) -> None:
        super().__init__()
        self._bridge = bridge
        self._records: list[PersonRecord] = []
        self._selected: PersonRecord | None = None
        self._interactions: list[PersonInteractionRecord] = []
        self._project_name_map: dict[str, str] = {}
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        # 1. KPI 卡片
        kpi = QHBoxLayout()
        self.c_total = MetricCard("活跃联系人", "0", "已归档 0 人", "primary")
        self.c_core = MetricCard("核心圈层", "0", "亲密度 4–5 ★", "success")
        self.c_contacted = MetricCard("有联系日期", "0", "便于回看久未联系", "warn")
        self.c_interactions = MetricCard("互动记录", "0", "见面 / 沟通时间线", "info")
        for c in (self.c_total, self.c_core, self.c_contacted, self.c_interactions):
            kpi.addWidget(c)
        root.addLayout(kpi)

        # 2. 搜索与筛选栏
        bar = QHBoxLayout()
        self.inp_query = QLineEdit()
        self.inp_query.setPlaceholderText("搜索姓名、称呼、单位、喜欢什么、雷区、性格特点或工作偏好...")
        self.inp_query.returnPressed.connect(self.refresh_data)

        self.cmb_rel = QComboBox()
        self.cmb_rel.addItem("全部圈子", "")
        for rt in RelationshipType:
            self.cmb_rel.addItem(RELATIONSHIP_TYPE_LABELS[rt.value], rt.value)
        self.cmb_rel.currentIndexChanged.connect(self.refresh_data)

        self.cmb_close = QComboBox()
        self.cmb_close.addItem("全部亲密度", 0)
        self.cmb_close.addItem("4★ 及以上（核心）", 4)
        self.cmb_close.addItem("3★ 及以上（熟悉）", 3)
        self.cmb_close.currentIndexChanged.connect(self.refresh_data)

        self.chk_archived = QCheckBox("含已归档")
        self.chk_archived.stateChanged.connect(self.refresh_data)

        btn_search = QPushButton("检索")
        btn_search.clicked.connect(self.refresh_data)

        self.btn_new = QPushButton("+ 记录新朋友")
        self.btn_new.setProperty("primary", True)
        self.btn_new.clicked.connect(self._create_person)

        bar.addWidget(self.inp_query, 1)
        bar.addWidget(self.cmb_rel)
        bar.addWidget(self.cmb_close)
        bar.addWidget(self.chk_archived)
        bar.addWidget(btn_search)
        bar.addWidget(self.btn_new)
        root.addLayout(bar)

        # 3. 主体左右分栏
        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.table = QTableWidget()
        configure_table(
            self.table,
            ["姓名 / 称呼", "关系圈子", "亲密度", "单位 / 角色", "喜欢与特点", "工作偏好", "最近联系"],
        )
        self.table.setColumnWidth(0, 145)
        self.table.setColumnWidth(1, 100)
        self.table.setColumnWidth(2, 82)
        self.table.setColumnWidth(3, 145)
        self.table.setColumnWidth(4, 185)
        self.table.setColumnWidth(5, 165)
        self.table.itemSelectionChanged.connect(self._on_select_person)
        self.table.itemDoubleClicked.connect(lambda _item: self._edit_selected())
        splitter.addWidget(self.table)

        # 右侧详情区
        right_panel = QFrame()
        right_panel.setObjectName("Card")
        r_layout = QVBoxLayout(right_panel)
        r_layout.setContentsMargins(14, 12, 14, 12)
        r_layout.setSpacing(10)

        # 详情顶部操作条
        hdr = QHBoxLayout()
        self.lbl_detail_name = QLabel("请选择一位联系人")
        self.lbl_detail_name.setObjectName("DetailTitle")
        hdr.addWidget(self.lbl_detail_name, 1)

        self.btn_edit = QPushButton("编辑档案")
        self.btn_edit.clicked.connect(self._edit_selected)
        self.btn_add_inter = QPushButton("记一笔互动")
        self.btn_add_inter.clicked.connect(self._add_interaction)
        self.btn_sync_vault = QPushButton("同步 Vault")
        self.btn_sync_vault.clicked.connect(self._sync_selected_to_vault)
        self.btn_archive = QPushButton("归档")
        self.btn_archive.clicked.connect(self._toggle_archive)
        for b in (self.btn_edit, self.btn_add_inter, self.btn_sync_vault, self.btn_archive):
            b.setEnabled(False)
            hdr.addWidget(b)
        r_layout.addLayout(hdr)

        self.detail_tabs = QTabWidget()

        # Tab 1: 人物画像卡片
        self.browser_profile = QTextBrowser()
        self.browser_profile.setOpenExternalLinks(False)
        self.detail_tabs.addTab(self.browser_profile, "人物画像")

        # Tab 2: 互动记录
        inter_wrap = QWidget()
        il = QVBoxLayout(inter_wrap)
        il.setContentsMargins(0, 6, 0, 0)
        il.setSpacing(8)

        inter_bar = QHBoxLayout()
        self.lbl_inter_hint = QLabel("按时间倒序展示与该联系人的互动记录")
        self.lbl_inter_hint.setObjectName("MutedText")
        self.btn_del_inter = QPushButton("删除选中记录")
        self.btn_del_inter.setEnabled(False)
        self.btn_del_inter.clicked.connect(self._delete_selected_interaction)
        inter_bar.addWidget(self.lbl_inter_hint, 1)
        inter_bar.addWidget(self.btn_del_inter)
        il.addLayout(inter_bar)

        self.inter_table = QTableWidget()
        configure_table(self.inter_table, ["日期", "方式", "内容摘要", "后续待办"])
        self.inter_table.setColumnWidth(0, 96)
        self.inter_table.setColumnWidth(1, 96)
        self.inter_table.setColumnWidth(2, 220)
        self.inter_table.itemSelectionChanged.connect(self._on_select_interaction)
        il.addWidget(self.inter_table, 1)

        self.inter_preview = QTextBrowser()
        self.inter_preview.setMaximumHeight(110)
        self.inter_preview.setObjectName("SubtleBrowser")
        il.addWidget(self.inter_preview)

        self.detail_tabs.addTab(inter_wrap, "互动记录")
        r_layout.addWidget(self.detail_tabs, 1)

        splitter.addWidget(right_panel)
        splitter.setSizes([720, 480])
        root.addWidget(splitter, 1)

        self._render_empty_detail()

    # ------------------------------------------------------------------
    # 数据刷新与渲染
    # ------------------------------------------------------------------
    def refresh_data(self, *, select_id: str | None = None) -> None:
        keep_id = select_id or (self._selected.id if self._selected else None)

        stats = self._bridge.get_people_stats()
        self.c_total.set_metric(str(stats["total_active"]), f"已归档 {stats['total_archived']} 人")
        self.c_core.set_metric(str(stats["core_circle"]), "亲密度 4–5 ★")
        self.c_contacted.set_metric(str(stats["with_contact_date"]), "已记录最近联系日期")
        self.c_interactions.set_metric(str(stats["total_interactions"]), "见面 / 沟通时间线")

        # 缓存项目名映射（用于详情展示）
        try:
            projects = self._bridge.list_projects()
            self._project_name_map = {p.id: p.name for p in projects}
        except Exception:  # noqa: BLE001
            self._project_name_map = {}

        query = self.inp_query.text().strip()
        rel_type = str(self.cmb_rel.currentData() or "")
        min_close = int(self.cmb_close.currentData() or 0)
        include_archived = self.chk_archived.isChecked()

        self._records = self._bridge.search_people(
            query,
            relationship_type=rel_type or None,
            min_closeness=min_close or None,
            include_archived=include_archived,
        )

        self.table.blockSignals(True)
        self.table.setRowCount(len(self._records))
        target_row = -1
        for row_idx, rec in enumerate(self._records):
            name_text = rec.display_name
            if rec.status == PersonStatus.ARCHIVED:
                name_text = f"[已归档] {name_text}"
            org_role = _snippet(rec.organization, rec.role, max_len=24)
            like_trait = _snippet(rec.likes, rec.traits, max_len=28)
            work_snip = _snippet(rec.work_preferences, rec.communication_style, max_len=26)
            vals = [
                name_text,
                rec.relationship_label,
                _stars(rec.closeness),
                org_role,
                like_trait,
                work_snip,
                rec.last_contact_date or "—",
            ]
            for col_idx, val in enumerate(vals):
                item = QTableWidgetItem(val)
                if col_idx == 2:
                    item.setForeground(Qt.GlobalColor.darkYellow)
                if rec.status == PersonStatus.ARCHIVED:
                    item.setForeground(Qt.GlobalColor.gray)
                self.table.setItem(row_idx, col_idx, item)
            if keep_id and rec.id == keep_id:
                target_row = row_idx
        self.table.blockSignals(False)

        if target_row >= 0:
            self.table.selectRow(target_row)
            self._show_person(self._records[target_row])
        elif self._records:
            self.table.selectRow(0)
            self._show_person(self._records[0])
        else:
            self._selected = None
            self._render_empty_detail()

    def _on_select_person(self) -> None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            self._selected = None
            self._render_empty_detail()
            return
        idx = rows[0].row()
        if 0 <= idx < len(self._records):
            self._show_person(self._records[idx])

    def _render_empty_detail(self) -> None:
        self.lbl_detail_name.setText("暂无选中联系人")
        for b in (self.btn_edit, self.btn_add_inter, self.btn_sync_vault, self.btn_archive):
            b.setEnabled(False)
        self.browser_profile.setHtml(
            "<div style='color:#64748B; padding:24px; text-align:center; line-height:1.8;'>"
            "<p style='font-size:14px; font-weight:600; color:#334155;'>人际关系表还是空的</p>"
            "<p>点击右上角 <b>「+ 记录新朋友」</b> 添加第一位遇见的人，<br/>"
            "记录他们的喜好、雷区、性格特点与工作偏好。<br/>"
            "以后也可以直接在对话里让 AI 帮你快速记录与查询。</p></div>"
        )
        self._interactions = []
        self.inter_table.setRowCount(0)
        self.inter_preview.setPlainText("")
        self.btn_del_inter.setEnabled(False)

    def _show_person(self, rec: PersonRecord) -> None:
        self._selected = rec
        self.lbl_detail_name.setText(rec.display_name)
        for b in (self.btn_edit, self.btn_add_inter, self.btn_sync_vault, self.btn_archive):
            b.setEnabled(True)
        self.btn_archive.setText("恢复" if rec.status == PersonStatus.ARCHIVED else "归档")

        def _block(title: str, content: str, bg: str, border: str, accent: str) -> str:
            text = escape(content).replace("\n", "<br/>") if content else "<span style='color:#94A3B8;'>（待补充）</span>"
            return (
                f"<div style='background:{bg}; border-left:3px solid {border}; "
                f"border-radius:6px; padding:8px 12px; margin-bottom:10px;'>"
                f"<div style='font-size:12px; font-weight:700; color:{accent}; margin-bottom:4px;'>{escape(title)}</div>"
                f"<div style='font-size:13px; color:#1E293B; line-height:1.6;'>{text}</div></div>"
            )

        meta_items: list[str] = [
            f"<b>圈子：</b>{escape(rec.relationship_label)}"
            + (f"（{escape(rec.relationship)}）" if rec.relationship else ""),
            f"<b>亲密度：</b><span style='color:#D97706;'>{_stars(rec.closeness)}</span> ({rec.closeness}/5)",
        ]
        if rec.organization or rec.role:
            meta_items.append(
                f"<b>单位 / 角色：</b>{escape(' · '.join(x for x in (rec.organization, rec.role) if x))}"
            )
        if rec.how_met or rec.first_met_date:
            meta_items.append(
                f"<b>初识：</b>{escape(' · '.join(x for x in (rec.first_met_date, rec.how_met) if x))}"
            )
        if rec.last_contact_date:
            meta_items.append(f"<b>最近联系：</b>{escape(rec.last_contact_date)}")
        if rec.birthday:
            meta_items.append(f"<b>生日：</b>{escape(rec.birthday)}")
        if rec.contact_info:
            meta_items.append(f"<b>联系备注：</b>{escape(rec.contact_info)}")
        if rec.tags:
            tag_html = " ".join(
                f"<span style='background:#EFF6FF; color:#1D4ED8; padding:2px 7px; "
                f"border-radius:4px; font-size:11px;'>#{escape(t)}</span>"
                for t in rec.tags
            )
            meta_items.append(f"<b>标签：</b>{tag_html}")
        if rec.related_project_ids:
            proj_names = [self._project_name_map.get(pid, pid[:8]) for pid in rec.related_project_ids]
            meta_items.append(f"<b>关联项目：</b>{escape('、'.join(proj_names))}")

        html_parts = [
            "<div style='background:#F8FAFC; border:1px solid #E2E8F0; border-radius:8px; "
            "padding:10px 12px; margin-bottom:12px; line-height:1.8; font-size:13px; color:#334155;'>"
            + "<br/>".join(meta_items)
            + "</div>",
            _block("喜欢什么 / 兴趣爱好", rec.likes, "#F0FDF4", "#16A34A", "#15803D"),
            _block("雷区 / 忌讳", rec.dislikes, "#FEF2F2", "#DC2626", "#B91C1C"),
            _block("性格与个人特点", rec.traits, "#EFF6FF", "#2563EB", "#1D4ED8"),
            _block("工作与协作偏好", rec.work_preferences, "#F5F3FF", "#7C3AED", "#6D28D9"),
            _block("沟通风格与相处建议", rec.communication_style, "#FFFBEB", "#D97706", "#B45309"),
        ]
        if rec.notes:
            html_parts.append(_block("补充备注", rec.notes, "#F8FAFC", "#64748B", "#475569"))
        if rec.vault_note_path:
            html_parts.append(
                f"<div style='color:#64748B; font-size:11px; margin-top:6px;'>"
                f"Obsidian 笔记：{escape(rec.vault_note_path)}</div>"
            )
        self.browser_profile.setHtml("".join(html_parts))

        # 加载互动记录
        self._interactions = self._bridge.list_person_interactions(rec.id, limit=100)
        self.detail_tabs.setTabText(1, f"互动记录 ({len(self._interactions)})")
        self.inter_table.blockSignals(True)
        self.inter_table.setRowCount(len(self._interactions))
        for i, it in enumerate(self._interactions):
            self.inter_table.setItem(i, 0, QTableWidgetItem(it.interaction_date))
            self.inter_table.setItem(i, 1, QTableWidgetItem(it.channel))
            self.inter_table.setItem(i, 2, QTableWidgetItem(_snippet(it.summary, max_len=36)))
            self.inter_table.setItem(i, 3, QTableWidgetItem(it.follow_up or "—"))
        self.inter_table.blockSignals(False)
        self.inter_preview.setPlainText("")
        self.btn_del_inter.setEnabled(False)

    def _on_select_interaction(self) -> None:
        rows = self.inter_table.selectionModel().selectedRows() if self.inter_table.selectionModel() else []
        if not rows:
            self.inter_preview.setPlainText("")
            self.btn_del_inter.setEnabled(False)
            return
        idx = rows[0].row()
        if 0 <= idx < len(self._interactions):
            it = self._interactions[idx]
            lines = [f"日期：{it.interaction_date}  |  方式：{it.channel}"]
            if it.mood:
                lines.append(f"氛围：{it.mood}")
            lines.append("")
            lines.append(it.summary)
            if it.follow_up:
                lines.extend(["", f"后续待办：{it.follow_up}"])
            self.inter_preview.setPlainText("\n".join(lines))
            self.btn_del_inter.setEnabled(True)

    # ------------------------------------------------------------------
    # 用户交互动作
    # ------------------------------------------------------------------
    def _create_person(self) -> None:
        try:
            projects = self._bridge.list_projects()
        except Exception:  # noqa: BLE001
            projects = []
        dlg = _PersonEditorDialog(self, projects=projects)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            created = self._bridge.create_person(**dlg.get_payload())
            self.refresh_data(select_id=created.id)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "保存失败", str(exc))

    def _edit_selected(self) -> None:
        if self._selected is None:
            return
        try:
            projects = self._bridge.list_projects()
        except Exception:  # noqa: BLE001
            projects = []
        dlg = _PersonEditorDialog(self, existing=self._selected, projects=projects)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            updated = self._bridge.update_person(self._selected.id, **dlg.get_payload())
            self.refresh_data(select_id=updated.id)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "更新失败", str(exc))

    def _add_interaction(self) -> None:
        if self._selected is None:
            return
        dlg = _InteractionDialog(self._selected.name, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self._bridge.add_person_interaction(person_id=self._selected.id, **dlg.get_payload())
            self.refresh_data(select_id=self._selected.id)
            self.detail_tabs.setCurrentIndex(1)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "记录失败", str(exc))

    def _delete_selected_interaction(self) -> None:
        if self._selected is None:
            return
        rows = self.inter_table.selectionModel().selectedRows() if self.inter_table.selectionModel() else []
        if not rows:
            return
        idx = rows[0].row()
        if not (0 <= idx < len(self._interactions)):
            return
        it = self._interactions[idx]
        ans = QMessageBox.question(
            self,
            "确认删除互动记录",
            f"确定删除 {it.interaction_date} 的这条互动记录吗？",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            self._bridge.delete_person_interaction(it.id)
            self.refresh_data(select_id=self._selected.id)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "删除失败", str(exc))

    def _toggle_archive(self) -> None:
        if self._selected is None:
            return
        target_archived = self._selected.status != PersonStatus.ARCHIVED
        try:
            self._bridge.archive_person(self._selected.id, archived=target_archived)
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "操作失败", str(exc))

    def _sync_selected_to_vault(self) -> None:
        if self._selected is None:
            return
        try:
            rel = self._bridge.sync_person_to_vault(self._selected.id)
            QMessageBox.information(self, "同步成功", f"已同步至 Obsidian Vault：\n{rel}")
            self.refresh_data(select_id=self._selected.id)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "同步失败", str(exc))
