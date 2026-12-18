"""4. 知识库视图（Knowledge Base，规范第 14 节）。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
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
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.classification.knowledge_manager import KnowledgeRecord
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.widgets import VALIDATION_STATUS_LABELS, configure_table, short_ts


class _NewKnowledgeDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("沉淀可复用技术知识")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.inp_title = QLineEdit()
        self.inp_title.setPlaceholderText("例如：PowerPoint 矢量 SVG 无锯齿导入经验")
        self.inp_content = QTextEdit()
        self.inp_content.setMinimumHeight(110)
        self.inp_cond = QLineEdit()
        self.inp_cond.setPlaceholderText("适用环境或前置条件")
        self.inp_limit = QLineEdit()
        self.inp_limit.setPlaceholderText("已知局限性或边界条件")
        self.spin_conf = QDoubleSpinBox()
        self.spin_conf.setRange(0.0, 1.0)
        self.spin_conf.setSingleStep(0.1)
        self.spin_conf.setValue(0.8)

        form.addRow("知识标题*：", self.inp_title)
        form.addRow("正文内容*：", self.inp_content)
        form.addRow("适用条件：", self.inp_cond)
        form.addRow("局限性：", self.inp_limit)
        form.addRow("可信度：", self.spin_conf)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class KnowledgeView(QWidget):
    def __init__(self, bridge: DesktopServiceBridge) -> None:
        super().__init__()
        self._bridge = bridge
        self._records: list[KnowledgeRecord] = []
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        bar = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("按主题、经验关键词或排错现象全文搜索知识库...")
        self.search_input.returnPressed.connect(self.refresh_data)
        btn_search = QPushButton("检索")
        btn_search.clicked.connect(self.refresh_data)
        btn_new = QPushButton("+ 新增知识")
        btn_new.setProperty("primary", True)
        btn_new.clicked.connect(self._create_knowledge_dialog)
        bar.addWidget(self.search_input, 1)
        bar.addWidget(btn_search)
        bar.addWidget(btn_new)
        root.addLayout(bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.table = QTableWidget()
        configure_table(self.table, ["知识标题", "验证状态", "可信度", "更新时间"])
        self.table.setColumnWidth(0, 260)
        self.table.setColumnWidth(1, 80)
        self.table.setColumnWidth(2, 70)
        self.table.itemSelectionChanged.connect(self._on_select)
        splitter.addWidget(self.table)

        detail = QFrame()
        detail.setObjectName("Card")
        d_layout = QVBoxLayout(detail)
        d_layout.setContentsMargins(16, 14, 16, 14)
        self.lbl_title = QLabel("请选择左侧知识条目查看完整详情")
        self.lbl_title.setObjectName("SectionTitle")
        self.lbl_title.setWordWrap(True)
        self.txt_body = QTextEdit()
        self.txt_body.setReadOnly(True)
        d_layout.addWidget(self.lbl_title)
        d_layout.addWidget(self.txt_body, 1)
        splitter.addWidget(detail)
        splitter.setSizes([500, 580])
        root.addWidget(splitter, 1)

    def refresh_data(self) -> None:
        self._records = self._bridge.search_knowledge(self.search_input.text())
        self.table.setRowCount(len(self._records))
        for r, rec in enumerate(self._records):
            self.table.setItem(r, 0, QTableWidgetItem(rec.title))
            self.table.setItem(
                r,
                1,
                QTableWidgetItem(
                    VALIDATION_STATUS_LABELS.get(rec.validation_status.value, rec.validation_status.value)
                ),
            )
            self.table.setItem(r, 2, QTableWidgetItem(f"{rec.confidence:.2f}"))
            self.table.setItem(r, 3, QTableWidgetItem(short_ts(rec.updated_at)))
        if self._records:
            self.table.selectRow(0)
        else:
            self.lbl_title.setText("知识库暂无匹配记录")
            self.txt_body.clear()

    def _on_select(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._records):
            return
        rec = self._records[row]
        self.lbl_title.setText(rec.title)
        lines = [
            f"验证状态：{VALIDATION_STATUS_LABELS.get(rec.validation_status.value, rec.validation_status.value)}  |  可信度：{rec.confidence:.2f}",
            f"来源项目 ID：{rec.source_project_id or '通用跨项目'}",
            f"引用资产数：{len(rec.source_asset_ids)}",
            "",
            "【核心内容】",
            rec.content,
            "",
            "【适用前置条件】",
            rec.applicable_conditions or "（未填写）",
            "",
            "【已知局限性】",
            rec.limitations or "（未填写）",
        ]
        self.txt_body.setPlainText("\n".join(lines))

    def _create_knowledge_dialog(self) -> None:
        dlg = _NewKnowledgeDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self._bridge.create_knowledge(
                title=dlg.inp_title.text().strip(),
                content=dlg.inp_content.toPlainText().strip(),
                confidence=float(dlg.spin_conf.value()),
                applicable_conditions=dlg.inp_cond.text().strip(),
                limitations=dlg.inp_limit.text().strip(),
            )
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "保存知识失败", str(exc))
