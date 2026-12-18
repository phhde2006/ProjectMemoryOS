"""个人记忆中心视图（Personal Memory Center，v2.0）。

覆盖规范第 5 节与第 8 节：
- 5 大个人认知子模块筛选：Identity / Goals / Preferences / Experiences / Decisions
- A/B/C/D 四级可信度区分与显式用户确认升级
- 记忆新增、纠错编辑（联动检查受影响知识）、归档/标过期、版本历史回滚与来源追溯
- 高风险操作待审批队列（批准 / 拒绝）
"""

from __future__ import annotations

from PySide6.QtCore import Qt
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
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.widgets import MetricCard, configure_table, short_ts
from app.memory.models import (
    MemoryCategory,
    MemoryExpirationStatus,
    MemoryVerificationStatus,
    PendingApprovalRecord,
    PersonalMemoryRecord,
)

CATEGORY_LABELS: dict[str, str] = {
    "identity": "身份与背景 (Identity)",
    "goals": "目标与规划 (Goals)",
    "preferences": "偏好与约束 (Preferences)",
    "experiences": "经历与反馈 (Experiences)",
    "decisions": "关键决策 (Decisions)",
}

VERIFICATION_LABELS: dict[str, str] = {
    "user_stated": "A · 用户明确事实",
    "source_backed": "B · 原始材料支撑",
    "ai_inferred": "C · AI 推断",
    "unconfirmed": "D · 待确认",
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
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        kpi = QHBoxLayout()
        self.c_total = MetricCard("活跃个人记忆", "0", "5 大认知子模块", "primary")
        self.c_grade_a = MetricCard("A 级用户确认", "0", "用户明确表达事实", "success")
        self.c_grade_c = MetricCard("C 级 AI 推断", "0", "绝不自动升格为 A 级", "warn")
        self.c_approvals = MetricCard("待审批高敏操作", "0", "核心记忆修改保护队列", "danger")
        for c in (self.c_total, self.c_grade_a, self.c_grade_c, self.c_approvals):
            kpi.addWidget(c)
        root.addLayout(kpi)

        # 搜索与过滤条
        bar = QHBoxLayout()
        self.inp_query = QLineEdit()
        self.inp_query.setPlaceholderText("搜索个人背景、目标、偏好、项目经历或历史决策...")
        self.inp_query.returnPressed.connect(self.refresh_data)

        self.cmb_cat = QComboBox()
        self.cmb_cat.addItem("全部分类", "")
        for k, label in CATEGORY_LABELS.items():
            self.cmb_cat.addItem(label, k)
        self.cmb_cat.currentIndexChanged.connect(self.refresh_data)

        self.cmb_ver = QComboBox()
        self.cmb_ver.addItem("全部可信度", "")
        for k, label in VERIFICATION_LABELS.items():
            self.cmb_ver.addItem(label, k)
        self.cmb_ver.currentIndexChanged.connect(self.refresh_data)

        self.chk_inactive = QCheckBox("含已归档/过期")
        self.chk_inactive.stateChanged.connect(self.refresh_data)

        btn_search = QPushButton("检索")
        btn_search.clicked.connect(self.refresh_data)
        btn_new = QPushButton("+ 新增记忆")
        btn_new.setProperty("primary", True)
        btn_new.clicked.connect(self._create_memory)

        bar.addWidget(self.inp_query, 1)
        bar.addWidget(self.cmb_cat)
        bar.addWidget(self.cmb_ver)
        bar.addWidget(self.chk_inactive)
        bar.addWidget(btn_search)
        bar.addWidget(btn_new)
        root.addLayout(bar)

        # 主体左右分栏
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.memory_table = QTableWidget()
        configure_table(
            self.memory_table,
            ["标题", "模块", "可信度", "置信度", "状态", "版本", "更新时间"],
        )
        self.memory_table.setColumnWidth(0, 210)
        self.memory_table.setColumnWidth(1, 120)
        self.memory_table.setColumnWidth(2, 125)
        self.memory_table.setColumnWidth(3, 60)
        self.memory_table.setColumnWidth(4, 72)
        self.memory_table.setColumnWidth(5, 50)
        self.memory_table.itemSelectionChanged.connect(self._on_select_memory)
        splitter.addWidget(self.memory_table)

        right_tabs = QTabWidget()

        # Tab 1: 记忆详情、来源追溯与纠错操作
        detail_tab = QWidget()
        dt_layout = QVBoxLayout(detail_tab)
        dt_layout.setContentsMargins(12, 12, 12, 12)
        self.lbl_detail_title = QLabel("请选择左侧个人记忆查看完整内容、来源追溯与修改历史")
        self.lbl_detail_title.setObjectName("SectionTitle")
        self.lbl_detail_title.setWordWrap(True)

        action_row = QHBoxLayout()
        btn_edit = QPushButton("编辑 / 纠错")
        btn_edit.clicked.connect(self._edit_selected_memory)
        btn_confirm = QPushButton("用户确认为 A 级")
        btn_confirm.setProperty("primary", True)
        btn_confirm.clicked.connect(self._confirm_selected_memory)
        btn_archive = QPushButton("标记过期 / 归档")
        btn_archive.clicked.connect(self._archive_selected_memory)
        btn_rollback = QPushButton("撤销回上一版")
        btn_rollback.clicked.connect(self._rollback_selected_memory)
        for b in (btn_edit, btn_confirm, btn_archive, btn_rollback):
            action_row.addWidget(b)
        action_row.addStretch()

        self.txt_provenance = QTextEdit()
        self.txt_provenance.setReadOnly(True)
        dt_layout.addWidget(self.lbl_detail_title)
        dt_layout.addLayout(action_row)
        dt_layout.addWidget(self.txt_provenance, 1)
        right_tabs.addTab(detail_tab, "记忆详情与来源追溯")

        # Tab 2: 高敏操作审批队列
        app_tab = QWidget()
        ap_layout = QVBoxLayout(app_tab)
        ap_layout.setContentsMargins(12, 12, 12, 12)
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
        right_tabs.addTab(app_tab, "高风险审批门禁")

        splitter.addWidget(right_tabs)
        splitter.setSizes([580, 520])
        root.addWidget(splitter, 1)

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

        grade_a = sum(1 for m in all_active if m.verification_status == MemoryVerificationStatus.USER_STATED)
        grade_c = sum(1 for m in all_active if m.verification_status == MemoryVerificationStatus.AI_INFERRED)
        self.c_total.set_metric(str(len(all_active)))
        self.c_grade_a.set_metric(str(grade_a))
        self.c_grade_c.set_metric(str(grade_c))
        self.c_approvals.set_metric(str(len(self._approvals)))

        self.memory_table.setRowCount(len(self._records))
        for r, m in enumerate(self._records):
            self.memory_table.setItem(r, 0, QTableWidgetItem(m.title or m.content[:32]))
            self.memory_table.setItem(r, 1, QTableWidgetItem(m.category.value))
            self.memory_table.setItem(
                r, 2, QTableWidgetItem(VERIFICATION_LABELS.get(m.verification_status.value, m.verification_status.value))
            )
            self.memory_table.setItem(r, 3, QTableWidgetItem(f"{m.confidence:.2f}"))
            self.memory_table.setItem(r, 4, QTableWidgetItem(m.expiration_status.value))
            self.memory_table.setItem(r, 5, QTableWidgetItem(f"v{m.current_revision}"))
            self.memory_table.setItem(r, 6, QTableWidgetItem(short_ts(m.updated_at)))

        self.approvals_table.setRowCount(len(self._approvals))
        for r, ap in enumerate(self._approvals):
            self.approvals_table.setItem(r, 0, QTableWidgetItem(ap.action_type))
            self.approvals_table.setItem(r, 1, QTableWidgetItem(ap.requested_by))
            self.approvals_table.setItem(r, 2, QTableWidgetItem(ap.summary))
            self.approvals_table.setItem(r, 3, QTableWidgetItem(short_ts(ap.created_at)))

        if self._records:
            self.memory_table.selectRow(0)
        else:
            self.lbl_detail_title.setText("当前条件下暂无个人记忆记录")
            self.txt_provenance.clear()

    def _on_select_memory(self) -> None:
        mem = self._current_memory()
        if mem is None:
            return
        self.lbl_detail_title.setText(f"[{mem.verification_grade}] {mem.title or mem.category.value}")
        try:
            bundle = self._bridge.trace_memory_provenance(mem.memory_id)
        except Exception as exc:  # noqa: BLE001
            self.txt_provenance.setPlainText(f"加载溯源失败：{exc}")
            return
        lines = [
            f"Memory ID：{mem.memory_id}",
            f"所属模块：{CATEGORY_LABELS.get(mem.category.value, mem.category.value)}",
            f"可信度：{VERIFICATION_LABELS.get(mem.verification_status.value, mem.verification_status.value)}（置信度 {mem.confidence:.2f}）",
            f"状态：{mem.expiration_status.value}  |  当前修订版：v{mem.current_revision}",
            f"来源标识 (source_id)：{mem.source_id or '用户直接录入'}",
            f"Vault 路径：{mem.vault_note_path or '尚未导出'}",
            "",
            "【记忆正文】",
            mem.content,
            "",
            f"【修订历史（共 {len(bundle.revisions)} 版，支持一键撤销回滚）】",
        ]
        for rev in bundle.revisions[:8]:
            lines.append(
                f"  - v{rev.revision_number} [{rev.operation}] by {rev.actor} ({short_ts(rev.created_at)}): {rev.change_reason}"
            )
        if bundle.impacted_knowledge:
            lines.extend(["", "【潜在关联知识条目】"])
            for k in bundle.impacted_knowledge[:8]:
                lines.append(f"  - {k['title']} ({k['validation_status']})")
        self.txt_provenance.setPlainText("\n".join(lines))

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
            msg = f"已更新至修订版本 v{res.revision_number}。"
            if res.impact and res.impact.impacted_knowledge:
                titles = ", ".join(k["title"] for k in res.impact.impacted_knowledge[:5])
                msg += f"\n\n系统检测到 {len(res.impact.impacted_knowledge)} 条相关既有知识，建议同步核查：\n{titles}"
            QMessageBox.information(self, "记忆已更新", msg)
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "更新失败", str(exc))

    def _confirm_selected_memory(self) -> None:
        mem = self._current_memory()
        if mem is None:
            return
        try:
            self._bridge.confirm_memory(mem.memory_id)
            QMessageBox.information(self, "已确认升级", "该条记忆已由您显式确认为 A 级用户明确事实 (user_stated)。")
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "确认失败", str(exc))

    def _archive_selected_memory(self) -> None:
        mem = self._current_memory()
        if mem is None:
            return
        try:
            self._bridge.archive_memory(mem.memory_id, mode=MemoryExpirationStatus.ARCHIVED)
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "归档失败", str(exc))

    def _rollback_selected_memory(self) -> None:
        mem = self._current_memory()
        if mem is None:
            return
        if mem.current_revision <= 1:
            QMessageBox.information(self, "无需回滚", "当前记忆仍处于初始版本 v1。")
            return
        try:
            target = mem.current_revision - 1
            self._bridge.rollback_memory(mem.memory_id, target)
            QMessageBox.information(self, "回滚成功", f"已恢复至历史版本 v{target} 的内容快照。")
            self.refresh_data()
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
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "审批处理失败", str(exc))
