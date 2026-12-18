"""2. 项目库视图（Project Library，规范第 14 节）。

支持：项目摘要、技术栈、关联资产、关联知识、GitHub 关联、历史迁移状态与新建项目。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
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
from app.desktop.widgets import (
    ASSET_TYPE_LABELS,
    VALIDATION_STATUS_LABELS,
    configure_table,
    short_ts,
)


class _NewProjectDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("新建项目空间")
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.inp_name = QLineEdit()
        self.inp_name.setPlaceholderText("例如：三维角色视觉工作流")
        self.inp_type = QLineEdit("general")
        self.inp_stack = QLineEdit()
        self.inp_stack.setPlaceholderText("以逗号分隔，例如：Python, Blender, FastAPI")
        self.inp_desc = QTextEdit()
        self.inp_desc.setMaximumHeight(90)

        form.addRow("项目名称*：", self.inp_name)
        form.addRow("项目类型：", self.inp_type)
        form.addRow("技术栈：", self.inp_stack)
        form.addRow("项目说明：", self.inp_desc)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class ProjectsView(QWidget):
    def __init__(self, bridge: DesktopServiceBridge) -> None:
        super().__init__()
        self._bridge = bridge
        self._project_ids: list[str] = []
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        toolbar = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("按项目名称、说明或技术栈检索...")
        self.search_input.returnPressed.connect(self.refresh_data)
        btn_search = QPushButton("搜索")
        btn_search.clicked.connect(self.refresh_data)
        btn_new = QPushButton("+ 新建项目")
        btn_new.setProperty("primary", True)
        btn_new.clicked.connect(self._create_project_dialog)
        toolbar.addWidget(self.search_input, 1)
        toolbar.addWidget(btn_search)
        toolbar.addWidget(btn_new)
        root.addLayout(toolbar)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # 左侧项目表
        self.projects_table = QTableWidget()
        configure_table(self.projects_table, ["项目名称", "类型", "技术栈", "状态", "更新时间"])
        self.projects_table.setColumnWidth(0, 190)
        self.projects_table.setColumnWidth(1, 95)
        self.projects_table.setColumnWidth(2, 140)
        self.projects_table.setColumnWidth(3, 75)
        self.projects_table.itemSelectionChanged.connect(self._on_select_project)
        splitter.addWidget(self.projects_table)

        # 右侧项目详情区
        detail_panel = QFrame()
        detail_panel.setObjectName("Card")
        d_layout = QVBoxLayout(detail_panel)
        d_layout.setContentsMargins(16, 14, 16, 14)
        d_layout.setSpacing(10)

        self.lbl_title = QLabel("请选择左侧项目查看详情")
        self.lbl_title.setObjectName("SectionTitle")
        self.lbl_meta = QLabel("")
        self.lbl_meta.setWordWrap(True)
        self.lbl_meta.setObjectName("MutedText")
        self.lbl_migration = QLabel("")
        self.lbl_migration.setObjectName("AccentText")

        d_layout.addWidget(self.lbl_title)
        d_layout.addWidget(self.lbl_meta)
        d_layout.addWidget(self.lbl_migration)

        self.tabs = QTabWidget()
        self.assets_table = QTableWidget()
        configure_table(self.assets_table, ["资产名称", "类型", "验证状态", "复用分"])
        self.assets_table.setColumnWidth(0, 220)

        self.knowledge_table = QTableWidget()
        configure_table(self.knowledge_table, ["知识标题", "状态", "可信度", "适用条件"])
        self.knowledge_table.setColumnWidth(0, 200)

        self.github_table = QTableWidget()
        configure_table(self.github_table, ["仓库名", "分析层级", "验证分层", "默认分支"])
        self.github_table.setColumnWidth(0, 200)

        self.tabs.addTab(self.assets_table, "关联资产")
        self.tabs.addTab(self.knowledge_table, "关联知识")
        self.tabs.addTab(self.github_table, "GitHub 关联")
        d_layout.addWidget(self.tabs, 1)

        splitter.addWidget(detail_panel)
        splitter.setSizes([520, 560])
        root.addWidget(splitter, 1)

    def refresh_data(self) -> None:
        projects = self._bridge.list_projects(query=self.search_input.text())
        self._project_ids = [p.id for p in projects]
        self.projects_table.setRowCount(len(projects))
        for r, proj in enumerate(projects):
            self.projects_table.setItem(r, 0, QTableWidgetItem(proj.name))
            self.projects_table.setItem(r, 1, QTableWidgetItem(proj.project_type))
            self.projects_table.setItem(r, 2, QTableWidgetItem(", ".join(proj.tech_stack) or "—"))
            self.projects_table.setItem(r, 3, QTableWidgetItem(proj.status.value))
            self.projects_table.setItem(r, 4, QTableWidgetItem(short_ts(proj.updated_at)))
        if projects:
            self.projects_table.selectRow(0)
        else:
            self.lbl_title.setText("暂无项目记录")
            self.lbl_meta.setText("")
            self.lbl_migration.setText("")
            self.assets_table.setRowCount(0)
            self.knowledge_table.setRowCount(0)
            self.github_table.setRowCount(0)

    def _on_select_project(self) -> None:
        row = self.projects_table.currentRow()
        if row < 0 or row >= len(self._project_ids):
            return
        try:
            bundle = self._bridge.get_project_detail(self._project_ids[row])
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "读取项目详情失败", str(exc))
            return

        p = bundle.project
        self.lbl_title.setText(p.name)
        stack_txt = " / ".join(p.tech_stack) if p.tech_stack else "未指定"
        self.lbl_meta.setText(
            f"来源：{p.origin.value}  |  类型：{p.project_type}  |  技术栈：{stack_txt}\n"
            f"简介：{p.description or '（暂无简介）'}"
        )
        self.lbl_migration.setText(f"历史迁移与资产沉淀状态：{bundle.migration_status}")

        self.assets_table.setRowCount(len(bundle.assets))
        for i, a in enumerate(bundle.assets):
            self.assets_table.setItem(i, 0, QTableWidgetItem(a.name))
            self.assets_table.setItem(
                i, 1, QTableWidgetItem(ASSET_TYPE_LABELS.get(a.asset_type.value, a.asset_type.value))
            )
            self.assets_table.setItem(
                i,
                2,
                QTableWidgetItem(
                    VALIDATION_STATUS_LABELS.get(a.validation_status.value, a.validation_status.value)
                ),
            )
            self.assets_table.setItem(i, 3, QTableWidgetItem(f"{a.reusability_score:.1f}"))

        self.knowledge_table.setRowCount(len(bundle.knowledge))
        for i, k in enumerate(bundle.knowledge):
            self.knowledge_table.setItem(i, 0, QTableWidgetItem(k.title))
            self.knowledge_table.setItem(
                i,
                1,
                QTableWidgetItem(
                    VALIDATION_STATUS_LABELS.get(k.validation_status.value, k.validation_status.value)
                ),
            )
            self.knowledge_table.setItem(i, 2, QTableWidgetItem(f"{k.confidence:.2f}"))
            self.knowledge_table.setItem(i, 3, QTableWidgetItem(k.applicable_conditions or "—"))

        self.github_table.setRowCount(len(bundle.github_repos))
        for i, repo in enumerate(bundle.github_repos):
            self.github_table.setItem(i, 0, QTableWidgetItem(repo.full_name))
            self.github_table.setItem(i, 1, QTableWidgetItem(f"Level {repo.analysis_level}"))
            self.github_table.setItem(i, 2, QTableWidgetItem(repo.verification_tier.value))
            self.github_table.setItem(i, 3, QTableWidgetItem(repo.default_branch))

    def _create_project_dialog(self) -> None:
        dlg = _NewProjectDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        name = dlg.inp_name.text().strip()
        if not name:
            QMessageBox.warning(self, "输入无效", "项目名称不能为空。")
            return
        techs = [t.strip() for t in dlg.inp_stack.text().split(",") if t.strip()]
        try:
            self._bridge.create_project(
                name=name,
                description=dlg.inp_desc.toPlainText().strip(),
                project_type=dlg.inp_type.text().strip() or "general",
                tech_stack=techs,
            )
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "创建项目失败", str(exc))
