"""6. GitHub 与本地数据源视图（GitHub Sources，规范第 14 节）。"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.desktop.night_dialog import NightMessageBox as QMessageBox
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.widgets import configure_table, short_ts


class GitHubSourcesView(QWidget):
    def __init__(self, bridge: DesktopServiceBridge, on_job_submitted=None) -> None:
        super().__init__()
        self._bridge = bridge
        self._on_job_submitted = on_job_submitted
        self._source_ids: list[str] = []
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        banner = QFrame()
        banner.setObjectName("NoticeBanner")
        bl = QHBoxLayout(banner)
        bl.setContentsMargins(12, 8, 12, 8)
        lbl = QLabel(
            "安全边界：系统仅扫描您显式注册的本地目录（拒绝磁盘根目录与系统目录），"
            "GitHub 仓库默认标记为 external_reference，绝不自动标为本地已验证，绝不自动执行外部代码。"
        )
        lbl.setWordWrap(True)
        lbl.setObjectName("WarnText")
        bl.addWidget(lbl)
        root.addWidget(banner)

        # 本地注册数据源区
        src_hdr = QHBoxLayout()
        t1 = QLabel("已注册数据源（本地目录 / GitHub 源）")
        t1.setObjectName("SectionTitle")
        btn_add_dir = QPushButton("+ 注册本地目录")
        btn_add_dir.setProperty("primary", True)
        btn_add_dir.clicked.connect(self._register_local_dir)
        btn_add_gh = QPushButton("+ 注册 GitHub 仓库")
        btn_add_gh.clicked.connect(self._register_github_repo)
        btn_scan = QPushButton("异步增量扫描选中源")
        btn_scan.clicked.connect(self._trigger_scan_selected)
        src_hdr.addWidget(t1, 1)
        src_hdr.addWidget(btn_add_dir)
        src_hdr.addWidget(btn_add_gh)
        src_hdr.addWidget(btn_scan)
        root.addLayout(src_hdr)

        self.sources_table = QTableWidget()
        configure_table(self.sources_table, ["类型", "位置 / 仓库", "启用状态", "上次扫描时间"])
        self.sources_table.setColumnWidth(0, 120)
        self.sources_table.setColumnWidth(1, 380)
        self.sources_table.setColumnWidth(2, 80)
        root.addWidget(self.sources_table, 1)

        # GitHub 已分析仓库清单区
        t2 = QLabel("GitHub 仓库选择性分析清单（按 Repository ID 唯一标识）")
        t2.setObjectName("SectionTitle")
        root.addWidget(t2)

        self.repos_table = QTableWidget()
        configure_table(
            self.repos_table,
            ["仓库全名", "语言", "分析层级", "验证分层", "默认分支", "最近同步"],
        )
        self.repos_table.setColumnWidth(0, 220)
        self.repos_table.setColumnWidth(1, 90)
        self.repos_table.setColumnWidth(2, 85)
        self.repos_table.setColumnWidth(3, 150)
        root.addWidget(self.repos_table, 1)

    def refresh_data(self) -> None:
        sources = self._bridge.list_registered_sources()
        self._source_ids = [s.id for s in sources]
        self.sources_table.setRowCount(len(sources))
        for r, s in enumerate(sources):
            self.sources_table.setItem(r, 0, QTableWidgetItem(s.source_type.value))
            self.sources_table.setItem(r, 1, QTableWidgetItem(s.source_location))
            self.sources_table.setItem(r, 2, QTableWidgetItem("已启用" if s.enabled else "已暂停"))
            self.sources_table.setItem(r, 3, QTableWidgetItem(short_ts(s.last_scanned_at)))

        repos = self._bridge.list_github_repositories()
        self.repos_table.setRowCount(len(repos))
        for r, repo in enumerate(repos):
            self.repos_table.setItem(r, 0, QTableWidgetItem(repo.full_name))
            self.repos_table.setItem(r, 1, QTableWidgetItem(repo.language or "—"))
            self.repos_table.setItem(r, 2, QTableWidgetItem(f"Level {repo.analysis_level}"))
            self.repos_table.setItem(r, 3, QTableWidgetItem(repo.verification_tier.value))
            self.repos_table.setItem(r, 4, QTableWidgetItem(repo.default_branch))
            self.repos_table.setItem(r, 5, QTableWidgetItem(short_ts(repo.synced_at)))

    def _register_local_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择要注册的本地项目或资产目录")
        if not folder:
            return
        try:
            src = self._bridge.register_local_directory(folder)
            QMessageBox.information(self, "注册成功", f"已注册本地只读目录源：\n{src.source_location}")
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "注册被拒绝", str(exc))

    def _register_github_repo(self) -> None:
        repo_name, ok = QInputDialog.getText(
            self,
            "注册 GitHub 仓库源",
            "请输入仓库全名（格式：owner/repo）：",
        )
        if not ok or not repo_name.strip():
            return
        try:
            src = self._bridge.register_github_source(repo_name.strip())
            QMessageBox.information(self, "注册成功", f"已登记 GitHub 仓库源：{src.source_location}")
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "注册失败", str(exc))

    def _trigger_scan_selected(self) -> None:
        row = self.sources_table.currentRow()
        source_id = self._source_ids[row] if 0 <= row < len(self._source_ids) else None
        try:
            job = self._bridge.trigger_source_scan(source_id=source_id, incremental=True)
            QMessageBox.information(
                self,
                "扫描任务已提交",
                f"已提交异步只读扫描任务（Job ID: {job.id[:8]}...），可在「任务中心」查看实时进度。",
            )
            if self._on_job_submitted is not None:
                self._on_job_submitted()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "提交扫描失败", str(exc))
