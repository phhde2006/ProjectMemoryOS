"""5. 智能检索视图（Intelligent Search，规范第 10、14 节）。

支持自然语言、中文无空格组合词、标签、类型、验证状态与最低复用分检索，
完整呈现 10 项规范结果字段与匹配命中原因，并可一键跳转至资产库预览或定位原文件。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.models import AssetType, SearchQuery, SearchResultItem, ValidationStatus
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.widgets import (
    ASSET_TYPE_LABELS,
    VALIDATION_STATUS_LABELS,
    configure_table,
    open_in_explorer,
)


class IntelligentSearchView(QWidget):
    def __init__(self, bridge: DesktopServiceBridge, on_open_asset=None) -> None:
        super().__init__()
        self._bridge = bridge
        self._on_open_asset = on_open_asset
        self._results: list[SearchResultItem] = []
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        row1 = QHBoxLayout()
        self.inp_query = QLineEdit()
        self.inp_query.setPlaceholderText("自然语言或中文组合词检索，例如：品牌海报、角色三视图、架构文档、SVG 模板...")
        self.inp_query.returnPressed.connect(self.run_search)
        self.inp_tags = QLineEdit()
        self.inp_tags.setPlaceholderText("标签过滤（逗号分隔）")
        self.inp_tags.setMaximumWidth(200)
        btn_go = QPushButton("智能检索")
        btn_go.setProperty("primary", True)
        btn_go.clicked.connect(self.run_search)
        row1.addWidget(self.inp_query, 1)
        row1.addWidget(self.inp_tags)
        row1.addWidget(btn_go)
        root.addLayout(row1)

        row2 = QHBoxLayout()
        self.cmb_type = QComboBox()
        self.cmb_type.addItem("全部资产类型", None)
        for at in AssetType:
            self.cmb_type.addItem(ASSET_TYPE_LABELS.get(at.value, at.value), at)

        self.cmb_status = QComboBox()
        self.cmb_status.addItem("全部验证状态", None)
        for st in ValidationStatus:
            self.cmb_status.addItem(VALIDATION_STATUS_LABELS.get(st.value, st.value), st)

        lbl_score = QLabel("最低复用分：")
        self.spin_score = QDoubleSpinBox()
        self.spin_score.setRange(0.0, 100.0)
        self.spin_score.setValue(0.0)

        self.lbl_summary = QLabel("输入关键词后按回车或点击「智能检索」")
        self.lbl_summary.setObjectName("MutedText")

        row2.addWidget(self.cmb_type)
        row2.addWidget(self.cmb_status)
        row2.addWidget(lbl_score)
        row2.addWidget(self.spin_score)
        row2.addSpacing(12)
        row2.addWidget(self.lbl_summary, 1)
        root.addLayout(row2)

        self.table = QTableWidget()
        configure_table(
            self.table,
            ["资产名称", "所属项目", "类型", "验证状态", "复用分", "匹配原因", "原始路径"],
        )
        self.table.setColumnWidth(0, 230)
        self.table.setColumnWidth(1, 140)
        self.table.setColumnWidth(2, 90)
        self.table.setColumnWidth(3, 75)
        self.table.setColumnWidth(4, 65)
        self.table.setColumnWidth(5, 140)
        self.table.itemDoubleClicked.connect(self._open_selected_asset)
        root.addWidget(self.table, 1)

        footer = QHBoxLayout()
        btn_detail = QPushButton("在资产库中查看选中项")
        btn_detail.clicked.connect(self._open_selected_asset)
        btn_locate = QPushButton("定位原文件目录")
        btn_locate.clicked.connect(self._locate_selected_file)
        footer.addStretch()
        footer.addWidget(btn_detail)
        footer.addWidget(btn_locate)
        root.addLayout(footer)

    def refresh_data(self) -> None:
        if not self._results:
            self.run_search()

    def run_search(self) -> None:
        tags = [t.strip() for t in self.inp_tags.text().split(",") if t.strip()]
        min_score = float(self.spin_score.value())
        raw_type = self.cmb_type.currentData()
        raw_status = self.cmb_status.currentData()
        query = SearchQuery(
            text=self.inp_query.text().strip() or None,
            tags=tags,
            asset_type=AssetType(raw_type) if raw_type else None,
            validation_status=ValidationStatus(raw_status) if raw_status else None,
            min_reusability_score=min_score if min_score > 0 else None,
            limit=100,
        )
        resp = self._bridge.intelligent_search(query)
        self._results = list(resp.items)
        self.lbl_summary.setText(f"共命中 {resp.total_count} 条结果（展示前 {len(self._results)} 条）")
        self.table.setRowCount(len(self._results))
        for r, item in enumerate(self._results):
            self.table.setItem(r, 0, QTableWidgetItem(item.asset_name))
            self.table.setItem(r, 1, QTableWidgetItem(item.project.name if item.project else "—"))
            self.table.setItem(
                r, 2, QTableWidgetItem(ASSET_TYPE_LABELS.get(item.asset_type.value, item.asset_type.value))
            )
            self.table.setItem(
                r,
                3,
                QTableWidgetItem(
                    VALIDATION_STATUS_LABELS.get(item.validation_status.value, item.validation_status.value)
                ),
            )
            self.table.setItem(r, 4, QTableWidgetItem(f"{item.reusability_info.score:.0f} ({item.reusability_info.tier})"))
            self.table.setItem(r, 5, QTableWidgetItem(", ".join(item.match_reasons)))
            self.table.setItem(r, 6, QTableWidgetItem(item.source_location or item.storage_location))

    def _open_selected_asset(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(self._results) and self._on_open_asset is not None:
            self._on_open_asset(self._results[row].asset_id)

    def _locate_selected_file(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(self._results):
            loc = self._results[row].source_location
            if loc:
                open_in_explorer(self, loc, select_file=True)
