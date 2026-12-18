"""人际关系表视图（Personal CRM View，方案 B1 · 温润笔记感）。

按评审报告与 B1 精修落地：
- 单行统计条取代 4 张大卡片，把首屏留给联系人列表与人物画像
- 左侧精简为 4 列（姓名+首字头像 / 圈子 / 5 圆点亲密度 / 相对最近联系）
- 右侧采用 B1 纸白底 + 左侧 3px 语义色边人物画像（经由 rich_text.py 统一渲染），告别 6 色彩虹底
- 按钮层级清晰：主按钮「记一笔互动」、次按钮「编辑」、⋯ 菜单收起同步 Vault 与归档
- 成功操作通过无打断 Toast 轻提示，失败保留明确弹窗
"""

from __future__ import annotations

from html import escape

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QAction, QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.desktop.rich_text import (
    render_edge_section,
    render_empty_html,
    render_footnote,
    render_meta_box,
    render_tag_pills,
)
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.tokens import ACTIVE_PALETTE
from app.desktop.views.people_dialogs import InteractionDialog, PersonEditorDialog
from app.desktop.widgets import (
    Avatar,
    ClosenessDots,
    IconButton,
    avatar_palette_for_name,
    configure_table,
    notify,
    relative_date_label,
)
from app.memory.people_manager import (
    RELATIONSHIP_TYPE_LABELS,
    PersonInteractionRecord,
    PersonRecord,
    PersonStatus,
    RelationshipType,
)

_ROLE_RAW_NAME = 260
_ROLE_CLOSENESS = 261
_ROLE_OVERDUE = 262
_ROLE_ARCHIVED = 263


def _snippet(*texts: str, max_len: int = 36) -> str:
    parts = [t.replace("\n", " ").strip() for t in texts if t and t.strip()]
    joined = " · ".join(parts)
    if len(joined) <= max_len:
        return joined or "—"
    return joined[: max_len - 1] + "…"


class _PeopleTableDelegate(QStyledItemDelegate):
    """为左侧 4 列表绘制第 0 列首字头像圆、第 2 列 5 枚亲密度圆点。"""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:  # type: ignore[override]
        col = index.column()
        if col == 0:
            self._paint_avatar_name(painter, option, index)
            return
        if col == 2:
            self._paint_closeness_dots(painter, option, index)
            return
        super().paint(painter, option, index)

    def _paint_avatar_name(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = opt.text
        opt.text = ""
        style = opt.widget.style() if opt.widget else None
        if style is not None:
            style.drawControl(style.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = option.rect
        raw_name = str(index.data(_ROLE_RAW_NAME) or text)
        archived = bool(index.data(_ROLE_ARCHIVED))
        bg_hex, fg_hex = avatar_palette_for_name(raw_name)

        size = 24
        ax = rect.left() + 8
        ay = rect.top() + (rect.height() - size) // 2
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(ACTIVE_PALETTE.bg_subtle if archived else bg_hex))
        painter.drawEllipse(QRectF(ax, ay, size, size))

        a_font = QFont(option.font)
        a_font.setPixelSize(11)
        a_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(a_font)
        painter.setPen(QColor(ACTIVE_PALETTE.text_tertiary if archived else fg_hex))
        painter.drawText(QRect(ax, ay, size, size), Qt.AlignmentFlag.AlignCenter, raw_name[:1].upper())

        t_font = QFont(option.font)
        t_font.setPixelSize(12)
        t_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(t_font)
        painter.setPen(QColor(ACTIVE_PALETTE.text_tertiary if archived else ACTIVE_PALETTE.text_primary))
        text_rect = QRect(ax + size + 8, rect.top(), max(10, rect.right() - (ax + size + 14)), rect.height())
        elided = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, text_rect.width())
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided)
        painter.restore()

    def _paint_closeness_dots(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        style = opt.widget.style() if opt.widget else None
        if style is not None:
            style.drawControl(style.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)

        level = int(index.data(_ROLE_CLOSENESS) or 0)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        fill_c = QColor(ACTIVE_PALETTE.primary)
        empty_c = QColor(ACTIVE_PALETTE.border_strong)
        rect = option.rect
        y = rect.top() + (rect.height() - 6) / 2.0
        x0 = rect.left() + 10.0
        for i in range(5):
            painter.setBrush(fill_c if i < level else empty_c)
            painter.drawEllipse(QRectF(x0 + i * 9.5, y, 6.0, 6.0))
        painter.restore()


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
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(12)

        # 1. 单行统计条（取代 4 张大卡片，把空间让给列表与画像）
        stat_strip = QFrame()
        stat_strip.setObjectName("StatStrip")
        st_row = QHBoxLayout(stat_strip)
        st_row.setContentsMargins(14, 8, 14, 8)
        st_row.setSpacing(12)
        self.lbl_stat_summary = QLabel("活跃 0 人  ·  核心圈 0  ·  累计互动 0 次  ·  久未联系 (>30天) 0")
        self.lbl_stat_summary.setObjectName("BodyText")
        self.lbl_vault_hint = QLabel("04-People/ 单向同步至 Obsidian")
        self.lbl_vault_hint.setObjectName("MutedText")
        st_row.addWidget(self.lbl_stat_summary, 1)
        st_row.addWidget(self.lbl_vault_hint)
        root.addWidget(stat_strip)

        # 2. 搜索与筛选栏（回车与下拉实时过滤，去掉多余检索按钮）
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.inp_query = QLineEdit()
        self.inp_query.setPlaceholderText("搜索姓名、称呼、单位、喜欢什么、雷区、性格或工作偏好（回车检索）…")
        self.inp_query.returnPressed.connect(self.refresh_data)

        self.cmb_rel = QComboBox()
        self.cmb_rel.addItem("全部圈子", "")
        for rt in RelationshipType:
            self.cmb_rel.addItem(RELATIONSHIP_TYPE_LABELS[rt.value], rt.value)
        self.cmb_rel.currentIndexChanged.connect(self.refresh_data)

        self.cmb_close = QComboBox()
        self.cmb_close.addItem("全部亲密度", 0)
        self.cmb_close.addItem("4 级及以上（核心）", 4)
        self.cmb_close.addItem("3 级及以上（熟悉）", 3)
        self.cmb_close.currentIndexChanged.connect(self.refresh_data)

        self.chk_archived = QCheckBox("含已归档")
        self.chk_archived.stateChanged.connect(self.refresh_data)

        self.btn_new = QPushButton("+ 记录新朋友")
        self.btn_new.setProperty("primary", True)
        self.btn_new.clicked.connect(self.open_create_dialog)

        bar.addWidget(self.inp_query, 1)
        bar.addWidget(self.cmb_rel)
        bar.addWidget(self.cmb_close)
        bar.addWidget(self.chk_archived)
        bar.addWidget(self.btn_new)
        root.addLayout(bar)

        # 3. 主体左右分栏
        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.table = QTableWidget()
        configure_table(self.table, ["姓名 / 称呼", "圈子", "亲密度", "最近联系"])
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setColumnWidth(0, 185)
        self.table.setColumnWidth(1, 108)
        self.table.setColumnWidth(2, 74)
        self.table.setItemDelegate(_PeopleTableDelegate(self.table))
        self.table.itemSelectionChanged.connect(self._on_select_person)
        self.table.itemDoubleClicked.connect(lambda _item: self._edit_selected())
        splitter.addWidget(self.table)

        # 右侧详情区
        right_panel = QFrame()
        right_panel.setObjectName("Card")
        r_layout = QVBoxLayout(right_panel)
        r_layout.setContentsMargins(16, 14, 16, 14)
        r_layout.setSpacing(10)

        # 详情头部：首字头像 + 姓名/副信息 + 主次按钮层级 + ⋯ 菜单
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        self.detail_avatar = Avatar("?", size=38, parent=right_panel)

        name_col = QVBoxLayout()
        name_col.setContentsMargins(0, 0, 0, 0)
        name_col.setSpacing(3)
        self.lbl_detail_name = QLabel("请选择一位联系人")
        self.lbl_detail_name.setObjectName("DetailTitle")
        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(8)
        self.lbl_detail_sub = QLabel("")
        self.lbl_detail_sub.setObjectName("MutedText")
        self.detail_dots = ClosenessDots(0, parent=right_panel)
        self.detail_dots.setVisible(False)
        meta_row.addWidget(self.lbl_detail_sub)
        meta_row.addWidget(self.detail_dots, 0, Qt.AlignmentFlag.AlignVCenter)
        meta_row.addStretch()
        name_col.addWidget(self.lbl_detail_name)
        name_col.addLayout(meta_row)

        self.btn_add_inter = QPushButton("记一笔互动")
        self.btn_add_inter.setProperty("primary", True)
        self.btn_add_inter.clicked.connect(self._add_interaction)

        self.btn_edit = QPushButton("编辑")
        self.btn_edit.clicked.connect(self._edit_selected)

        self.btn_more = IconButton("more_horizontal", "更多操作（同步 Vault / 归档）", parent=right_panel)
        self._more_menu = QMenu(self)
        self._act_sync_vault = QAction("同步至 Obsidian Vault", self)
        self._act_sync_vault.triggered.connect(self._sync_selected_to_vault)
        self._act_archive = QAction("归档该联系人", self)
        self._act_archive.triggered.connect(self._toggle_archive)
        self._more_menu.addAction(self._act_sync_vault)
        self._more_menu.addSeparator()
        self._more_menu.addAction(self._act_archive)
        self.btn_more.clicked.connect(self._show_more_menu)

        for b in (self.btn_add_inter, self.btn_edit, self.btn_more):
            b.setEnabled(False)

        hdr.addWidget(self.detail_avatar, 0, Qt.AlignmentFlag.AlignVCenter)
        hdr.addLayout(name_col, 1)
        hdr.addWidget(self.btn_add_inter)
        hdr.addWidget(self.btn_edit)
        hdr.addWidget(self.btn_more)
        r_layout.addLayout(hdr)

        self.detail_tabs = QTabWidget()

        # Tab 1: B1 纸白底 + 左侧 3px 语义色边人物画像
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

        self.detail_tabs.addTab(inter_wrap, "互动记录 (0)")
        r_layout.addWidget(self.detail_tabs, 1)

        splitter.addWidget(right_panel)
        splitter.setSizes([450, 670])
        root.addWidget(splitter, 1)

        self._render_empty_detail()

    # ------------------------------------------------------------------
    # 公开入口（供仪表盘快捷录入回调）
    # ------------------------------------------------------------------
    def open_create_dialog(self) -> None:
        self._create_person()

    def _show_more_menu(self) -> None:
        pos = self.btn_more.mapToGlobal(self.btn_more.rect().bottomLeft())
        self._more_menu.exec(pos)

    # ------------------------------------------------------------------
    # 数据刷新与渲染
    # ------------------------------------------------------------------
    def refresh_data(self, *, select_id: str | None = None) -> None:
        keep_id = select_id or (self._selected.id if self._selected else None)

        stats = self._bridge.get_people_stats()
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

        # 统计久未联系（>30天）人数（不新增 SQL）
        all_active = self._bridge.search_people("", include_archived=False)
        overdue_cnt = sum(
            1 for p in all_active if p.last_contact_date and relative_date_label(p.last_contact_date)[1]
        )
        self.lbl_stat_summary.setText(
            f"活跃 {stats['total_active']} 人  ·  核心圈 {stats['core_circle']}  ·  "
            f"累计互动 {stats['total_interactions']} 次  ·  久未联系 (>30天) {overdue_cnt}"
        )

        self.table.blockSignals(True)
        self.table.setRowCount(len(self._records))
        target_row = -1
        for row_idx, rec in enumerate(self._records):
            archived = rec.status == PersonStatus.ARCHIVED
            name_text = f"[已归档] {rec.display_name}" if archived else rec.display_name
            rel_label, is_overdue = relative_date_label(rec.last_contact_date)
            last_display = f"{rel_label} ⚠" if is_overdue else rel_label

            it_name = QTableWidgetItem(name_text)
            it_name.setData(_ROLE_RAW_NAME, rec.name)
            it_name.setData(_ROLE_ARCHIVED, archived)

            it_group = QTableWidgetItem(rec.relationship_label)
            it_close = QTableWidgetItem(f"{rec.closeness}/5")
            it_close.setData(_ROLE_CLOSENESS, rec.closeness)

            it_last = QTableWidgetItem(last_display)
            it_last.setData(_ROLE_OVERDUE, is_overdue)
            if is_overdue and not archived:
                it_last.setForeground(QColor(ACTIVE_PALETTE.warn))
            else:
                it_last.setForeground(QColor(ACTIVE_PALETTE.text_secondary))

            for col_idx, item in enumerate((it_name, it_group, it_close, it_last)):
                if archived:
                    item.setForeground(QColor(ACTIVE_PALETTE.text_tertiary))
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
        self.detail_avatar.set_name("?")
        self.lbl_detail_name.setText("暂无选中联系人")
        self.lbl_detail_sub.setText("")
        self.detail_dots.setVisible(False)
        for b in (self.btn_add_inter, self.btn_edit, self.btn_more):
            b.setEnabled(False)
        self.browser_profile.setHtml(
            render_empty_html(
                "人际关系表还没有选中记录",
                "点击右上角「+ 记录新朋友」添加遇见的人，记录他们的喜好、雷区、性格与协作偏好。\n"
                "也可以直接在对话中让 AI 帮你随时录入与查询。",
            )
        )
        self._interactions = []
        self.detail_tabs.setTabText(1, "互动记录 (0)")
        self.inter_table.setRowCount(0)
        self.inter_preview.setPlainText("")
        self.btn_del_inter.setEnabled(False)

    def _show_person(self, rec: PersonRecord) -> None:
        self._selected = rec
        self.detail_avatar.set_name(rec.name)
        self.lbl_detail_name.setText(rec.display_name)
        sub_parts = [rec.relationship_label]
        if rec.organization or rec.role:
            sub_parts.append(" · ".join(x for x in (rec.organization, rec.role) if x))
        if rec.last_contact_date:
            rel_txt, _ = relative_date_label(rec.last_contact_date)
            sub_parts.append(f"最近联系 {rel_txt}")
        self.lbl_detail_sub.setText(" · ".join(sub_parts))
        self.detail_dots.set_level(rec.closeness)
        self.detail_dots.setVisible(True)

        for b in (self.btn_add_inter, self.btn_edit, self.btn_more):
            b.setEnabled(True)
        self._act_archive.setText("恢复该联系人" if rec.status == PersonStatus.ARCHIVED else "归档该联系人")

        meta_lines: list[str] = []
        if rec.relationship:
            meta_lines.append(f"<b>关系说明：</b>{escape(rec.relationship)}")
        if rec.how_met or rec.first_met_date:
            meta_lines.append(
                f"<b>初识：</b>{escape(' · '.join(x for x in (rec.first_met_date, rec.how_met) if x))}"
            )
        if rec.birthday:
            meta_lines.append(f"<b>生日：</b>{escape(rec.birthday)}")
        if rec.contact_info:
            meta_lines.append(f"<b>联系备注：</b>{escape(rec.contact_info)}")
        if rec.related_project_ids:
            proj_names = [self._project_name_map.get(pid, pid[:8]) for pid in rec.related_project_ids]
            meta_lines.append(f"<b>关联项目：</b>{escape('、'.join(proj_names))}")
        if rec.tags:
            meta_lines.append(f"<b>标签：</b>{render_tag_pills(rec.tags)}")

        html_parts = [
            render_meta_box(meta_lines),
            render_edge_section("喜欢什么 / 兴趣爱好", rec.likes, tone="success"),
            render_edge_section("雷区 / 忌讳", rec.dislikes, tone="danger"),
            render_edge_section("性格与个人特点", rec.traits, tone="primary"),
            render_edge_section("工作与协作偏好", rec.work_preferences, tone="warn"),
            render_edge_section("沟通风格与相处建议", rec.communication_style, tone="neutral"),
        ]
        if rec.notes:
            html_parts.append(render_edge_section("补充备注", rec.notes, tone="neutral"))
        if rec.vault_note_path:
            html_parts.append(render_footnote(f"Obsidian 镜像：{rec.vault_note_path}"))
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
        dlg = PersonEditorDialog(self, projects=projects)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            created = self._bridge.create_person(**dlg.get_payload())
            self.refresh_data(select_id=created.id)
            notify(self, f"已记录联系人「{created.display_name}」")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "保存失败", str(exc))

    def _edit_selected(self) -> None:
        if self._selected is None:
            return
        try:
            projects = self._bridge.list_projects()
        except Exception:  # noqa: BLE001
            projects = []
        dlg = PersonEditorDialog(self, existing=self._selected, projects=projects)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            updated = self._bridge.update_person(self._selected.id, **dlg.get_payload())
            self.refresh_data(select_id=updated.id)
            notify(self, f"已更新「{updated.display_name}」的档案")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "更新失败", str(exc))

    def _add_interaction(self) -> None:
        if self._selected is None:
            return
        dlg = InteractionDialog(self._selected.name, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self._bridge.add_person_interaction(person_id=self._selected.id, **dlg.get_payload())
            self.refresh_data(select_id=self._selected.id)
            self.detail_tabs.setCurrentIndex(1)
            notify(self, "已记录一条互动时间线")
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
            notify(self, "已删除选中的互动记录")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "删除失败", str(exc))

    def _toggle_archive(self) -> None:
        if self._selected is None:
            return
        target_archived = self._selected.status != PersonStatus.ARCHIVED
        name = self._selected.display_name
        try:
            self._bridge.archive_person(self._selected.id, archived=target_archived)
            self.refresh_data()
            notify(self, f"已{'归档' if target_archived else '恢复'}联系人「{name}」")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "操作失败", str(exc))

    def _sync_selected_to_vault(self) -> None:
        if self._selected is None:
            return
        try:
            rel = self._bridge.sync_person_to_vault(self._selected.id)
            self.refresh_data(select_id=self._selected.id)
            notify(self, f"已同步至 Obsidian Vault：{rel}")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "同步失败", str(exc))
