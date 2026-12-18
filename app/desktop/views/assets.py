"""3. 资产库视图（Asset Library，方案 B1 · 温润笔记感）。

支持：
- 顶部常用类型 Chip 快捷筛选（全部 / 图像 / SVG / 3D / 文档 PPT / 提示词与工作流 / 代码）并与 cmb_type 双向联动
- 多维筛选（关键词 / 类型 / 验证状态）、16:10 实线高 DPI 预览
- 不可变版本历史、版本级验证证据录入与查看、关联资产与只读原文件定位
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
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

from app.classification.validation_manager import ValidationEvidenceType, ValidationOutcome
from app.core.models import AssetType, ImportMode, ValidationStatus
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.widgets import (
    ASSET_TYPE_LABELS,
    VALIDATION_STATUS_LABELS,
    AssetPreviewWidget,
    Badge,
    configure_table,
    format_size,
    notify,
    short_ts,
)

_QUICK_TYPE_CHIPS: tuple[tuple[str, AssetType | None], ...] = (
    ("全部", None),
    ("图像", AssetType.IMAGE),
    ("SVG", AssetType.SVG),
    ("3D 模型", AssetType.MODEL_3D),
    ("PPT / 文档", AssetType.DOCUMENT),
    ("工作流", AssetType.AGENT_WORKFLOW),
    ("脚本", AssetType.SCRIPT),
)

_VAL_TONES: dict[str, str] = {
    "verified": "success",
    "partially_verified": "info",
    "unverified": "warn",
    "candidate": "warn",
    "deprecated": "neutral",
    "rejected": "danger",
}


class _RecordValidationDialog(QDialog):
    def __init__(self, asset_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"录入版本验证证据 — {asset_name}")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.cmb_type = QComboBox()
        for vt in ValidationEvidenceType:
            self.cmb_type.addItem(vt.value, vt)

        self.cmb_result = QComboBox()
        self.cmb_result.addItem("通过 (passed)", ValidationOutcome.PASSED)
        self.cmb_result.addItem("部分通过 (partial)", ValidationOutcome.PARTIAL)
        self.cmb_result.addItem("失败 (failed)", ValidationOutcome.FAILED)

        self.inp_env = QLineEdit("Windows 11 / Python 3.12")
        self.inp_uri = QLineEdit()
        self.inp_uri.setPlaceholderText("可选：测试日志或输出截图路径")
        self.inp_details = QTextEdit()
        self.inp_details.setMaximumHeight(90)
        self.inp_details.setPlaceholderText("简述验证方法、结论与环境观察...")

        form.addRow("证据类型：", self.cmb_type)
        form.addRow("验证结论：", self.cmb_result)
        form.addRow("运行环境：", self.inp_env)
        form.addRow("证据链接：", self.inp_uri)
        form.addRow("详细说明：", self.inp_details)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class AssetsView(QWidget):
    def __init__(self, bridge: DesktopServiceBridge) -> None:
        super().__init__()
        self._bridge = bridge
        self._asset_ids: list[str] = []
        self._current_asset_id: str | None = None
        self._syncing_type_filter = False
        self._chip_buttons: list[tuple[AssetType | None, QPushButton]] = []
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(10)

        # 1. 顶部检索与下拉筛选栏（保留 cmb_type 与 cmb_status 向后兼容测试）
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("输入中文或英文关键词（如：海报、架构图、SVG、3D，回车筛选）…")
        self.search_input.returnPressed.connect(self.refresh_data)

        self.cmb_type = QComboBox()
        self.cmb_type.addItem("全部类型", None)
        for at in AssetType:
            self.cmb_type.addItem(ASSET_TYPE_LABELS.get(at.value, at.value), at)
        self.cmb_type.currentIndexChanged.connect(self._on_cmb_type_changed)

        self.cmb_status = QComboBox()
        self.cmb_status.addItem("全部状态", None)
        for st in ValidationStatus:
            self.cmb_status.addItem(VALIDATION_STATUS_LABELS.get(st.value, st.value), st)
        self.cmb_status.currentIndexChanged.connect(self.refresh_data)

        btn_import = QPushButton("+ 导入本地资产")
        btn_import.setProperty("primary", True)
        btn_import.clicked.connect(self.open_import_dialog)

        bar.addWidget(self.search_input, 2)
        bar.addWidget(self.cmb_type)
        bar.addWidget(self.cmb_status)
        bar.addWidget(btn_import)
        root.addLayout(bar)

        # 2. 常用视觉与工具类型 Chip 快捷筛选条
        chip_row = QHBoxLayout()
        chip_row.setSpacing(6)
        self._chip_group = QButtonGroup(self)
        self._chip_group.setExclusive(True)
        for idx, (label, atype) in enumerate(_QUICK_TYPE_CHIPS):
            chip = QPushButton(label)
            chip.setCheckable(True)
            chip.setProperty("chip", True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            if idx == 0:
                chip.setChecked(True)
            self._chip_group.addButton(chip, idx)
            self._chip_buttons.append((atype, chip))
            chip_row.addWidget(chip)
        self._chip_group.idClicked.connect(self._on_chip_clicked)

        chip_row.addStretch()
        self.lbl_count = QLabel("共 0 条资产")
        self.lbl_count.setObjectName("MutedText")
        chip_row.addWidget(self.lbl_count)
        root.addLayout(chip_row)

        # 3. 左右分栏
        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.assets_table = QTableWidget()
        configure_table(self.assets_table, ["资产名称", "类型", "验证状态", "版本", "复用分"])
        self.assets_table.setColumnWidth(0, 196)
        self.assets_table.setColumnWidth(1, 102)
        self.assets_table.setColumnWidth(2, 86)
        self.assets_table.setColumnWidth(3, 46)
        self.assets_table.itemSelectionChanged.connect(self._on_select_asset)
        splitter.addWidget(self.assets_table)

        # 右侧预览与详情面板
        right_card = QFrame()
        right_card.setObjectName("Card")
        r_layout = QVBoxLayout(right_card)
        r_layout.setContentsMargins(16, 14, 16, 14)
        r_layout.setSpacing(10)

        self.preview = AssetPreviewWidget()
        r_layout.addWidget(self.preview)

        header_row = QHBoxLayout()
        header_row.setSpacing(8)
        name_col = QVBoxLayout()
        name_col.setContentsMargins(0, 0, 0, 0)
        name_col.setSpacing(2)
        self.lbl_asset_name = QLabel("请选择左侧资产查看详情")
        self.lbl_asset_name.setObjectName("DetailTitle")
        self.lbl_asset_name.setWordWrap(True)
        self.lbl_asset_meta = QLabel("")
        self.lbl_asset_meta.setObjectName("MutedText")
        name_col.addWidget(self.lbl_asset_name)
        name_col.addWidget(self.lbl_asset_meta)

        self.badge_status = Badge("", "neutral", right_card)
        self.badge_status.setVisible(False)
        self.btn_validate = QPushButton("录入验证")
        self.btn_validate.setEnabled(False)
        self.btn_validate.clicked.connect(self._record_validation_action)

        header_row.addLayout(name_col, 1)
        header_row.addWidget(self.badge_status, 0, Qt.AlignmentFlag.AlignVCenter)
        header_row.addWidget(self.btn_validate)
        r_layout.addLayout(header_row)

        self.detail_tabs = QTabWidget()

        # Tab 1: 概览、来源路径与使用说明
        overview_tab = QWidget()
        ov_layout = QVBoxLayout(overview_tab)
        ov_layout.setContentsMargins(0, 4, 0, 0)
        self.txt_overview = QTextEdit()
        self.txt_overview.setReadOnly(True)
        ov_layout.addWidget(self.txt_overview)
        self.detail_tabs.addTab(overview_tab, "概览与说明")

        # Tab 2: 不可变版本历史
        self.versions_table = QTableWidget()
        configure_table(self.versions_table, ["版本", "文件大小", "SHA-256 摘要", "变更说明", "创建时间"])
        self.versions_table.setColumnWidth(0, 55)
        self.versions_table.setColumnWidth(1, 80)
        self.versions_table.setColumnWidth(2, 140)
        self.detail_tabs.addTab(self.versions_table, "版本历史")

        # Tab 3: 版本级验证记录
        self.validations_table = QTableWidget()
        configure_table(self.validations_table, ["证据类型", "结论", "运行环境", "说明", "时间"])
        self.validations_table.setColumnWidth(0, 120)
        self.validations_table.setColumnWidth(1, 70)
        self.detail_tabs.addTab(self.validations_table, "验证记录")

        # Tab 4: 关联资产
        self.related_table = QTableWidget()
        configure_table(self.related_table, ["关联资产名称", "类型", "关系", "方向"])
        self.related_table.setColumnWidth(0, 210)
        self.detail_tabs.addTab(self.related_table, "关联资产")

        r_layout.addWidget(self.detail_tabs, 1)
        splitter.addWidget(right_card)
        splitter.setSizes([520, 580])
        root.addWidget(splitter, 1)

    def _on_chip_clicked(self, idx: int) -> None:
        if self._syncing_type_filter or not (0 <= idx < len(self._chip_buttons)):
            return
        target_type = self._chip_buttons[idx][0]
        self._syncing_type_filter = True
        try:
            for i in range(self.cmb_type.count()):
                if self.cmb_type.itemData(i) == target_type:
                    self.cmb_type.setCurrentIndex(i)
                    break
        finally:
            self._syncing_type_filter = False
        self.refresh_data()

    def _on_cmb_type_changed(self) -> None:
        if self._syncing_type_filter:
            return
        selected = self.cmb_type.currentData()
        self._syncing_type_filter = True
        try:
            matched = False
            for atype, btn in self._chip_buttons:
                if atype == selected:
                    btn.setChecked(True)
                    matched = True
                    break
            if not matched:
                self._chip_group.setExclusive(False)
                for _atype, btn in self._chip_buttons:
                    btn.setChecked(False)
                self._chip_group.setExclusive(True)
        finally:
            self._syncing_type_filter = False
        self.refresh_data()

    def open_import_dialog(self) -> None:
        self._import_file_action()

    def filter_unverified(self) -> None:
        """一键切换至未验证资产视图（供仪表盘覆盖率条跳转）。"""
        for i in range(self.cmb_status.count()):
            if self.cmb_status.itemData(i) == ValidationStatus.UNVERIFIED:
                self.cmb_status.setCurrentIndex(i)
                return
        self.refresh_data()

    def select_asset_by_id(self, asset_id: str) -> None:
        if asset_id in self._asset_ids:
            idx = self._asset_ids.index(asset_id)
            self.assets_table.selectRow(idx)
            return
        self._load_asset_detail(asset_id)

    def refresh_data(self) -> None:
        assets = self._bridge.list_assets(
            query=self.search_input.text(),
            asset_type=self.cmb_type.currentData(),
            validation_status=self.cmb_status.currentData(),
            limit=400,
        )
        self._asset_ids = [a.id for a in assets]
        self.lbl_count.setText(f"共 {len(assets)} 条资产")
        self.assets_table.setRowCount(len(assets))
        for r, a in enumerate(assets):
            self.assets_table.setItem(r, 0, QTableWidgetItem(a.name))
            self.assets_table.setItem(
                r, 1, QTableWidgetItem(ASSET_TYPE_LABELS.get(a.asset_type.value, a.asset_type.value))
            )
            self.assets_table.setItem(
                r,
                2,
                QTableWidgetItem(
                    VALIDATION_STATUS_LABELS.get(a.validation_status.value, a.validation_status.value)
                ),
            )
            self.assets_table.setItem(r, 3, QTableWidgetItem(f"v{a.current_version}"))
            self.assets_table.setItem(r, 4, QTableWidgetItem(f"{a.reusability_score:.0f}"))

        if assets:
            self.assets_table.selectRow(0)
        else:
            self._current_asset_id = None
            self.btn_validate.setEnabled(False)
            self.badge_status.setVisible(False)
            self.lbl_asset_name.setText("未匹配到符合条件的资产")
            self.lbl_asset_meta.setText("")
            self.preview.clear_preview()
            self.txt_overview.clear()
            self.versions_table.setRowCount(0)
            self.validations_table.setRowCount(0)
            self.related_table.setRowCount(0)

    def _on_select_asset(self) -> None:
        row = self.assets_table.currentRow()
        if row < 0 or row >= len(self._asset_ids):
            return
        self._load_asset_detail(self._asset_ids[row])

    def _load_asset_detail(self, asset_id: str) -> None:
        try:
            bundle = self._bridge.get_asset_detail(asset_id)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "读取资产详情失败", str(exc))
            return

        a = bundle.asset
        self._current_asset_id = a.id
        self.btn_validate.setEnabled(True)
        self.lbl_asset_name.setText(a.name)

        proj_name = bundle.project.name if bundle.project else "未归属项目"
        type_lbl = ASSET_TYPE_LABELS.get(a.asset_type.value, a.asset_type.value)
        val_lbl = VALIDATION_STATUS_LABELS.get(a.validation_status.value, a.validation_status.value)
        self.lbl_asset_meta.setText(
            f"{type_lbl} · v{a.current_version} · 复用分 {a.reusability_score:.0f} · 所属：{proj_name}"
        )
        self.badge_status.setText(val_lbl)
        self.badge_status.set_tone(_VAL_TONES.get(a.validation_status.value, "neutral"))
        self.badge_status.setVisible(True)

        text_excerpt = self._bridge.read_safe_text_preview(a)
        self.preview.show_asset(a.source_location, a.name, text_excerpt=text_excerpt)

        tags_str = "、".join(t.tag for t in a.tags) if a.tags else "无"
        path_state = "文件在线可访问" if bundle.source_file_exists else "仅托管记录或原路径不可访问"
        overview_lines = [
            f"所属项目：{proj_name}",
            f"资产类型：{type_lbl}  |  当前版本：v{a.current_version}",
            f"验证状态：{val_lbl}  |  复用评分：{a.reusability_score:.1f}",
            f"安全分级：{a.security_classification.value}  |  标签：{tags_str}",
            f"原始路径：{a.source_location or '—'}（{path_state}）",
            f"托管存储：{a.storage_location or '引用模式（原文件只读不动）'}",
            f"SHA-256：{a.content_hash}",
            "",
            "【资产说明】",
            a.description or "（暂无说明）",
            "",
            "【使用指南】",
            a.usage_instructions or "（暂无使用说明）",
        ]
        self.txt_overview.setPlainText("\n".join(overview_lines))

        self.versions_table.setRowCount(len(bundle.versions))
        self.detail_tabs.setTabText(1, f"版本 ({len(bundle.versions)})")
        for i, v in enumerate(bundle.versions):
            self.versions_table.setItem(i, 0, QTableWidgetItem(f"v{v.version_number}"))
            self.versions_table.setItem(i, 1, QTableWidgetItem(format_size(v.file_size)))
            self.versions_table.setItem(i, 2, QTableWidgetItem(v.content_hash[:16] + "..."))
            self.versions_table.setItem(i, 3, QTableWidgetItem(v.change_description or "—"))
            self.versions_table.setItem(i, 4, QTableWidgetItem(short_ts(v.created_at)))

        self.validations_table.setRowCount(len(bundle.validations))
        self.detail_tabs.setTabText(2, f"验证 ({len(bundle.validations)})")
        for i, rec in enumerate(bundle.validations):
            self.validations_table.setItem(i, 0, QTableWidgetItem(rec.validation_type.value))
            self.validations_table.setItem(i, 1, QTableWidgetItem(rec.result.value))
            self.validations_table.setItem(i, 2, QTableWidgetItem(rec.environment or "—"))
            self.validations_table.setItem(i, 3, QTableWidgetItem(rec.details or "—"))
            self.validations_table.setItem(i, 4, QTableWidgetItem(short_ts(rec.created_at)))

        self.related_table.setRowCount(len(bundle.related_assets))
        self.detail_tabs.setTabText(3, f"关联 ({len(bundle.related_assets)})")
        for i, rel in enumerate(bundle.related_assets):
            self.related_table.setItem(i, 0, QTableWidgetItem(rel.asset_name))
            self.related_table.setItem(
                i, 1, QTableWidgetItem(ASSET_TYPE_LABELS.get(rel.asset_type.value, rel.asset_type.value))
            )
            self.related_table.setItem(i, 2, QTableWidgetItem(rel.relation_type.value))
            self.related_table.setItem(i, 3, QTableWidgetItem("出向" if rel.direction == "outgoing" else "入向"))

    def _import_file_action(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(self, "选择要只读索引导入的本地资产文件")
        if not file_path:
            return
        try:
            asset = self._bridge.import_asset_file(
                file_path,
                import_mode=ImportMode.REFERENCE,
                description="通过桌面端手动只读导入",
            )
            self.refresh_data()
            self.select_asset_by_id(asset.id)
            notify(self, f"已只读索引导入资产「{asset.name}」")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "导入资产失败", str(exc))

    def _record_validation_action(self) -> None:
        if not self._current_asset_id:
            return
        dlg = _RecordValidationDialog(self.lbl_asset_name.text(), self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            _rec, new_status = self._bridge.record_validation(
                asset_id=self._current_asset_id,
                validation_type=dlg.cmb_type.currentData(),
                result=dlg.cmb_result.currentData(),
                evidence_uri=dlg.inp_uri.text().strip(),
                environment=dlg.inp_env.text().strip(),
                details=dlg.inp_details.toPlainText().strip(),
            )
            cur_id = self._current_asset_id
            self.refresh_data()
            self.select_asset_by_id(cur_id)
            notify(
                self,
                f"验证记录已保存（最新状态：{VALIDATION_STATUS_LABELS.get(new_status.value, new_status.value)}）",
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "保存验证记录失败", str(exc))
