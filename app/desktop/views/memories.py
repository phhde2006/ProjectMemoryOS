"""个人记忆中心视图（Personal Memory Center，方案 B1 · 温润笔记感）。

按评审报告与 B1 精修落地：
- 4 张 KPI 卡收敛为 1 条 A/B/C/D 可信度分布分段条
- 搜索栏回车即检索，去掉多余按钮
- 右侧详情采用结构化 QTextBrowser HTML 排版（来源追溯时间线 + 关联知识）
- 「用户确认为 A 级」仅在非 A 级记忆上显示，视觉上守住防自动升级红线
- 归档/回滚收进「更多 ▾」菜单；成功反馈改用 Toast，失败保留弹窗
"""

from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.desktop.rich_text import (
    render_edge_section,
    render_empty_html,
    render_footnote,
    render_timeline,
)
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.tokens import ACTIVE_PALETTE
from app.desktop.widgets import (
    Badge,
    DistributionBar,
    configure_table,
    notify,
    short_ts,
)
from app.memory.models import (
    MemoryCategory,
    MemoryExpirationStatus,
    MemoryVerificationStatus,
    PendingApprovalRecord,
    PersonalMemoryRecord,
)

CATEGORY_LABELS: dict[str, str] = {
    "identity": "身份背景",
    "goals": "目标规划",
    "preferences": "偏好约束",
    "experiences": "经历反馈",
    "decisions": "关键决策",
}

VERIFICATION_LABELS: dict[str, str] = {
    "user_stated": "A · 用户确认",
    "source_backed": "B · 材料支撑",
    "ai_inferred": "C · AI 推断",
    "unconfirmed": "D · 待确认",
}

_VER_TONES: dict[str, str] = {
    "user_stated": "success",
    "source_backed": "info",
    "ai_inferred": "warn",
    "unconfirmed": "neutral",
}


class _MemoryEditorDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        existing: PersonalMemoryRecord | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("编辑/纠错个人记忆" if existing else "新增个人长期记忆")
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.inp_title = QLineEdit(existing.title if existing else "")
        self.inp_title.setPlaceholderText("简洁概括该条个人记忆标题")
        self.cmb_cat = QComboBox()
        for k, label in CATEGORY_LABELS.items():
            self.cmb_cat.addItem(label, k)
        if existing:
            idx = self.cmb_cat.findData(existing.category.value)
            if idx >= 0:
                self.cmb_cat.setCurrentIndex(idx)
            self.cmb_cat.setEnabled(False)

        self.cmb_ver = QComboBox()
        for k, label in VERIFICATION_LABELS.items():
            self.cmb_ver.addItem(label, k)
        if existing:
            self.cmb_ver.setEnabled(False)

        self.spin_conf = QDoubleSpinBox()
        self.spin_conf.setRange(0.0, 1.0)
        self.spin_conf.setSingleStep(0.05)
        self.spin_conf.setValue(existing.confidence if existing else 0.95)
        if existing:
            self.spin_conf.setEnabled(False)

        self.inp_content = QTextEdit(existing.content if existing else "")
        self.inp_content.setMinimumHeight(110)
        self.inp_reason = QLineEdit()
        self.inp_reason.setPlaceholderText("修改/纠错原因（用于修订历史追溯）")
        self.inp_tags = QLineEdit(", ".join(existing.tags) if existing else "")
        self.inp_tags.setPlaceholderText("标签（逗号分隔，可选）")

        form.addRow("记忆标题：", self.inp_title)
        form.addRow("所属模块：", self.cmb_cat)
        if not existing:
            form.addRow("可信度来源：", self.cmb_ver)
            form.addRow("初始置信度：", self.spin_conf)
            form.addRow("标签：", self.inp_tags)
        else:
            form.addRow("纠错原因：", self.inp_reason)
        form.addRow("记忆正文*：", self.inp_content)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class PersonalMemoryView(QWidget):
    """个人长期记忆中心与高敏操作审批视图。"""

    def __init__(self, bridge: DesktopServiceBridge) -> None:
        super().__init__()
        self._bridge = bridge
        self._records: list[PersonalMemoryRecord] = []
        self._approvals: list[PendingApprovalRecord] = []
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(12)

        # 1. 可信度分布分段条（取代 4 张大 KPI 卡片）
        dist_card = QFrame()
        dist_card.setObjectName("Card")
        dist_row = QHBoxLayout(dist_card)
        dist_row.setContentsMargins(16, 10, 16, 10)
        dist_row.setSpacing(14)

        lbl_dist = QLabel("可信度分布")
        lbl_dist.setObjectName("StrongText")
        self.dist_bar = DistributionBar(dist_card)
        self.lbl_dist_summary = QLabel("共 0 条 · 待审批 0")
        self.lbl_dist_summary.setObjectName("MutedText")

        dist_row.addWidget(lbl_dist)
        dist_row.addWidget(self.dist_bar, 1)
        dist_row.addWidget(self.lbl_dist_summary)
        root.addWidget(dist_card)

        # 2. 搜索与过滤条（回车即检索，去掉多余检索按钮）
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.inp_query = QLineEdit()
        self.inp_query.setPlaceholderText("搜索背景、目标、偏好、经历或历史决策（回车检索）…")
        self.inp_query.returnPressed.connect(self.refresh_data)

        self.cmb_cat = QComboBox()
        self.cmb_cat.addItem("全部模块", "")
        for k, label in CATEGORY_LABELS.items():
            self.cmb_cat.addItem(label, k)
        self.cmb_cat.currentIndexChanged.connect(self.refresh_data)

        self.cmb_ver = QComboBox()
        self.cmb_ver.addItem("全部可信度", "")
        for k, label in VERIFICATION_LABELS.items():
            self.cmb_ver.addItem(label, k)
        self.cmb_ver.currentIndexChanged.connect(self.refresh_data)

        self.chk_inactive = QCheckBox("含已归档")
        self.chk_inactive.stateChanged.connect(self.refresh_data)

        btn_new = QPushButton("+ 新增记忆")
        btn_new.setProperty("primary", True)
        btn_new.clicked.connect(self.open_create_dialog)

        bar.addWidget(self.inp_query, 1)
        bar.addWidget(self.cmb_cat)
        bar.addWidget(self.cmb_ver)
        bar.addWidget(self.chk_inactive)
        bar.addWidget(btn_new)
        root.addLayout(bar)

        # 3. 主体左右分栏
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.memory_table = QTableWidget()
        configure_table(self.memory_table, ["标题", "模块", "可信度", "版本", "更新时间"])
        self.memory_table.setColumnWidth(0, 240)
        self.memory_table.setColumnWidth(1, 86)
        self.memory_table.setColumnWidth(2, 108)
        self.memory_table.setColumnWidth(3, 52)
        self.memory_table.itemSelectionChanged.connect(self._on_select_memory)
        splitter.addWidget(self.memory_table)

        right_card = QFrame()
        right_card.setObjectName("Card")
        rc_layout = QVBoxLayout(right_card)
        rc_layout.setContentsMargins(16, 12, 16, 12)
        rc_layout.setSpacing(8)

        self.right_tabs = QTabWidget()

        # Tab 1: 记忆详情、结构化来源追溯与分级操作
        detail_tab = QWidget()
        dt_layout = QVBoxLayout(detail_tab)
        dt_layout.setContentsMargins(0, 8, 0, 0)
        dt_layout.setSpacing(10)

        meta_badges = QHBoxLayout()
        meta_badges.setSpacing(6)
        self.badge_cat = Badge("—", "neutral", detail_tab)
        self.badge_ver = Badge("—", "neutral", detail_tab)
        self.badge_cat.setVisible(False)
        self.badge_ver.setVisible(False)
        meta_badges.addWidget(self.badge_cat)
        meta_badges.addWidget(self.badge_ver)
        meta_badges.addStretch()
        dt_layout.addLayout(meta_badges)

        self.lbl_detail_title = QLabel("请选择左侧个人记忆查看完整内容与来源追溯")
        self.lbl_detail_title.setObjectName("DetailTitle")
        self.lbl_detail_title.setWordWrap(True)
        dt_layout.addWidget(self.lbl_detail_title)

        self.txt_provenance = QTextBrowser()
        self.txt_provenance.setOpenExternalLinks(False)
        dt_layout.addWidget(self.txt_provenance, 1)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self.btn_confirm = QPushButton("✓ 用户确认为 A 级")
        self.btn_confirm.setProperty("primary", True)
        self.btn_confirm.setVisible(False)
        self.btn_confirm.clicked.connect(self._confirm_selected_memory)

        self.btn_edit = QPushButton("编辑 / 纠错")
        self.btn_edit.setEnabled(False)
        self.btn_edit.clicked.connect(self._edit_selected_memory)

        self.btn_more = QPushButton("更多操作")
        self.btn_more.setEnabled(False)
        self._more_menu = QMenu(self)
        act_rollback = QAction("撤销回上一版", self)
        act_rollback.triggered.connect(self._rollback_selected_memory)
        act_archive = QAction("标记过期 / 归档", self)
        act_archive.triggered.connect(self._archive_selected_memory)
        self._more_menu.addAction(act_rollback)
        self._more_menu.addSeparator()
        self._more_menu.addAction(act_archive)
        self.btn_more.clicked.connect(
            lambda: self._more_menu.exec(self.btn_more.mapToGlobal(self.btn_more.rect().bottomLeft()))
        )

        action_row.addWidget(self.btn_confirm)
        action_row.addWidget(self.btn_edit)
        action_row.addStretch()
        action_row.addWidget(self.btn_more)
        dt_layout.addLayout(action_row)

        self.right_tabs.addTab(detail_tab, "记忆详情")

        # Tab 2: 高敏操作审批队列
        app_tab = QWidget()
        ap_layout = QVBoxLayout(app_tab)
        ap_layout.setContentsMargins(0, 8, 0, 0)
        ap_layout.setSpacing(8)
        ap_bar = QHBoxLayout()
        btn_approve = QPushButton("批准执行选中项")
        btn_approve.setProperty("primary", True)
        btn_approve.clicked.connect(lambda: self._decide_selected_approval("approved"))
        btn_reject = QPushButton("拒绝拦截选中项")
        btn_reject.setProperty("danger", True)
        btn_reject.clicked.connect(lambda: self._decide_selected_approval("rejected"))
        ap_bar.addWidget(btn_approve)
        ap_bar.addWidget(btn_reject)
        ap_bar.addStretch()
        ap_layout.addLayout(ap_bar)

        self.approvals_table = QTableWidget()
        configure_table(self.approvals_table, ["动作类型", "发起者", "变更摘要", "提交时间"])
        self.approvals_table.setColumnWidth(0, 145)
        self.approvals_table.setColumnWidth(1, 100)
        self.approvals_table.setColumnWidth(2, 240)
        ap_layout.addWidget(self.approvals_table, 1)
        self.right_tabs.addTab(app_tab, "高风险审批 (0)")

        rc_layout.addWidget(self.right_tabs, 1)
        splitter.addWidget(right_card)
        splitter.setSizes([520, 580])
        root.addWidget(splitter, 1)

    def open_create_dialog(self) -> None:
        self._create_memory()

    def _current_memory(self) -> PersonalMemoryRecord | None:
        row = self.memory_table.currentRow()
        if 0 <= row < len(self._records):
            return self._records[row]
        return None

    def refresh_data(self) -> None:
        cat = self.cmb_cat.currentData() or None
        ver = self.cmb_ver.currentData() or None
        self._records = self._bridge.search_memories(
            query=self.inp_query.text(),
            category=cat,
            verification_status=ver,
            include_inactive=self.chk_inactive.isChecked(),
            limit=300,
        )
        all_active = self._bridge.search_memories(include_inactive=False, limit=1000)
        self._approvals = self._bridge.list_pending_approvals(status="pending")

        cnt_a = sum(1 for m in all_active if m.verification_status == MemoryVerificationStatus.USER_STATED)
        cnt_b = sum(1 for m in all_active if m.verification_status == MemoryVerificationStatus.SOURCE_BACKED)
        cnt_c = sum(1 for m in all_active if m.verification_status == MemoryVerificationStatus.AI_INFERRED)
        cnt_d = sum(1 for m in all_active if m.verification_status == MemoryVerificationStatus.UNCONFIRMED)
        p = ACTIVE_PALETTE
        self.dist_bar.set_segments(
            [
                ("A", cnt_a, p.success_bg, p.success_ink),
                ("B", cnt_b, p.primary_soft, p.primary_ink),
                ("C 候选", cnt_c, p.warn_bg, p.warn),
                ("D", cnt_d, p.bg_subtle, p.text_secondary),
            ]
        )
        self.lbl_dist_summary.setText(f"共 {len(all_active)} 条活跃  ·  待审批 {len(self._approvals)}")
        self.right_tabs.setTabText(1, f"高风险审批 ({len(self._approvals)})")

        self.memory_table.setRowCount(len(self._records))
        for r, m in enumerate(self._records):
            self.memory_table.setItem(r, 0, QTableWidgetItem(m.title or m.content[:32]))
            self.memory_table.setItem(r, 1, QTableWidgetItem(CATEGORY_LABELS.get(m.category.value, m.category.value)))
            self.memory_table.setItem(
                r, 2, QTableWidgetItem(VERIFICATION_LABELS.get(m.verification_status.value, m.verification_status.value))
            )
            self.memory_table.setItem(r, 3, QTableWidgetItem(f"v{m.current_revision}"))
            self.memory_table.setItem(r, 4, QTableWidgetItem(short_ts(m.updated_at)))

        self.approvals_table.setRowCount(len(self._approvals))
        for r, ap in enumerate(self._approvals):
            self.approvals_table.setItem(r, 0, QTableWidgetItem(ap.action_type))
            self.approvals_table.setItem(r, 1, QTableWidgetItem(ap.requested_by))
            self.approvals_table.setItem(r, 2, QTableWidgetItem(ap.summary))
            self.approvals_table.setItem(r, 3, QTableWidgetItem(short_ts(ap.created_at)))

        if self._records:
            self.memory_table.selectRow(0)
        else:
            self.badge_cat.setVisible(False)
            self.badge_ver.setVisible(False)
            self.btn_confirm.setVisible(False)
            self.btn_edit.setEnabled(False)
            self.btn_more.setEnabled(False)
            self.lbl_detail_title.setText("当前条件下暂无个人记忆记录")
            self.txt_provenance.setHtml(
                render_empty_html("没有匹配的记忆条目", "可以调整上方筛选条件，或点击「+ 新增记忆」沉淀一条长期偏好或决策。")
            )

    def _on_select_memory(self) -> None:
        mem = self._current_memory()
        if mem is None:
            return
        cat_label = CATEGORY_LABELS.get(mem.category.value, mem.category.value)
        ver_label = VERIFICATION_LABELS.get(mem.verification_status.value, mem.verification_status.value)
        ver_tone = _VER_TONES.get(mem.verification_status.value, "neutral")

        self.badge_cat.setText(cat_label)
        self.badge_cat.set_tone("neutral")
        self.badge_cat.setVisible(True)

        self.badge_ver.setText(f"{ver_label} · 置信度 {mem.confidence:.2f}")
        self.badge_ver.set_tone(ver_tone)
        self.badge_ver.setVisible(True)

        self.lbl_detail_title.setText(mem.title or cat_label)
        # 仅在当前不是 A 级时显示「用户确认为 A 级」，从视觉守住 A 级红线
        self.btn_confirm.setVisible(mem.verification_status != MemoryVerificationStatus.USER_STATED)
        self.btn_edit.setEnabled(True)
        self.btn_more.setEnabled(True)

        try:
            bundle = self._bridge.trace_memory_provenance(mem.memory_id)
        except Exception as exc:  # noqa: BLE001
            self.txt_provenance.setPlainText(f"加载溯源失败：{exc}")
            return

        html_parts = [
            render_edge_section("记忆正文", mem.content, tone=ver_tone),
        ]
        rev_entries = [
            (
                f"v{rev.revision_number} · {rev.operation}",
                f"{rev.actor} · {short_ts(rev.created_at)}",
                rev.change_reason or "",
            )
            for rev in bundle.revisions[:8]
        ]
        if rev_entries:
            html_parts.append(
                render_timeline(f"来源追溯与修订历史（共 {len(bundle.revisions)} 版）", rev_entries)
            )
        if bundle.impacted_knowledge:
            k_lines = "\n".join(
                f"• {k['title']}（{k['validation_status']}）" for k in bundle.impacted_knowledge[:8]
            )
            html_parts.append(render_edge_section("潜在关联知识条目", k_lines, tone="primary"))

        foot = f"Memory ID：{mem.memory_id[:12]}  ·  来源：{mem.source_id or '用户直接录入'}"
        if mem.vault_note_path:
            foot += f"  ·  Vault：{mem.vault_note_path}"
        html_parts.append(render_footnote(foot))
        self.txt_provenance.setHtml("".join(html_parts))

    def _create_memory(self) -> None:
        dlg = _MemoryEditorDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        content = dlg.inp_content.toPlainText().strip()
        if not content:
            QMessageBox.warning(self, "参数缺失", "记忆正文不能为空")
            return
        tags = [t.strip() for t in dlg.inp_tags.text().split(",") if t.strip()]
        try:
            self._bridge.create_memory(
                title=dlg.inp_title.text().strip(),
                content=content,
                category=MemoryCategory(dlg.cmb_cat.currentData()),
                verification_status=MemoryVerificationStatus(dlg.cmb_ver.currentData()),
                confidence=dlg.spin_conf.value(),
                tags=tags,
            )
            self.refresh_data()
            notify(self, "已保存新的个人长期记忆")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "创建个人记忆失败", str(exc))

    def _edit_selected_memory(self) -> None:
        mem = self._current_memory()
        if mem is None:
            return
        dlg = _MemoryEditorDialog(self, existing=mem)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            res = self._bridge.update_memory(
                mem.memory_id,
                title=dlg.inp_title.text().strip(),
                content=dlg.inp_content.toPlainText().strip(),
                reason=dlg.inp_reason.text().strip() or "桌面端用户纠正记忆",
            )
            self.refresh_data()
            if res.impact and res.impact.impacted_knowledge:
                titles = ", ".join(k["title"] for k in res.impact.impacted_knowledge[:5])
                QMessageBox.information(
                    self,
                    "记忆已更新（有关联知识待核查）",
                    f"已更新至修订版本 v{res.revision_number}。\n\n"
                    f"检测到 {len(res.impact.impacted_knowledge)} 条相关知识建议同步核查：\n{titles}",
                )
            else:
                notify(self, f"记忆已更新至修订版本 v{res.revision_number}")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "更新失败", str(exc))

    def _confirm_selected_memory(self) -> None:
        mem = self._current_memory()
        if mem is None:
            return
        try:
            self._bridge.confirm_memory(mem.memory_id)
            self.refresh_data()
            notify(self, "已显式确认为 A 级用户明确事实")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "确认失败", str(exc))

    def _archive_selected_memory(self) -> None:
        mem = self._current_memory()
        if mem is None:
            return
        try:
            self._bridge.archive_memory(mem.memory_id, mode=MemoryExpirationStatus.ARCHIVED)
            self.refresh_data()
            notify(self, "已归档该条个人记忆")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "归档失败", str(exc))

    def _rollback_selected_memory(self) -> None:
        mem = self._current_memory()
        if mem is None:
            return
        if mem.current_revision <= 1:
            notify(self, "当前记忆仍处于初始版本 v1，无需回滚", tone="info")
            return
        try:
            target = mem.current_revision - 1
            self._bridge.rollback_memory(mem.memory_id, target)
            self.refresh_data()
            notify(self, f"已回滚至历史版本 v{target}")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "回滚失败", str(exc))

    def _decide_selected_approval(self, decision: str) -> None:
        row = self.approvals_table.currentRow()
        if row < 0 or row >= len(self._approvals):
            return
        ap = self._approvals[row]
        try:
            self._bridge.decide_approval(ap.id, decision=decision, note=f"桌面端用户点击 {decision}")
            self.refresh_data()
            notify(self, "已批准执行该审批项" if decision == "approved" else "已拦截拒绝该审批项")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "审批处理失败", str(exc))
