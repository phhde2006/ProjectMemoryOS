"""10. 备份中心视图（Backup Center，规范第 14、15 节）。

展示：上次备份、备份目录、完整性校验结果、恢复点列表、备份失败记录，
支持一键触发 SQLite 一致性在线热备份与快照完整性只读核验。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.desktop.service_bridge import BackupPointInfo, DesktopServiceBridge
from app.desktop.widgets import (
    MetricCard,
    configure_table,
    format_size,
    open_in_explorer,
    short_ts,
)


class BackupCenterView(QWidget):
    def __init__(self, bridge: DesktopServiceBridge, on_job_submitted=None) -> None:
        super().__init__()
        self._bridge = bridge
        self._on_job_submitted = on_job_submitted
        self._points: list[BackupPointInfo] = []
        self._backup_dir: str = ""
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        kpi = QHBoxLayout()
        self.c_last = MetricCard("最近一次备份", "尚无", "SQLite 在线一致热备", "#2563EB")
        self.c_verify = MetricCard("最新快照校验", "未校验", "PRAGMA integrity_check", "#059669")
        self.c_count = MetricCard("可用恢复点", "0", "本地快照数量", "#0F172A")
        self.c_fail = MetricCard("备份失败记录", "0", "历史失败任务", "#DC2626")
        for c in (self.c_last, self.c_verify, self.c_count, self.c_fail):
            kpi.addWidget(c)
        root.addLayout(kpi)

        dir_bar = QHBoxLayout()
        self.lbl_dir = QLabel("默认备份位置：—")
        self.lbl_dir.setObjectName("StrongText")
        self.lbl_dir.setWordWrap(True)

        self.btn_change_dir = QPushButton("更改默认位置...")
        self.btn_change_dir.setToolTip("选择新的默认备份文件夹（自动记住，默认 D 盘）")
        self.btn_change_dir.clicked.connect(self._choose_default_dir)

        self.btn_open = QPushButton("打开所在目录")
        self.btn_open.clicked.connect(self._open_selected_or_default_dir)

        dir_bar.addWidget(self.lbl_dir, 1)
        dir_bar.addWidget(self.btn_change_dir)
        dir_bar.addWidget(self.btn_open)
        root.addLayout(dir_bar)
        self.inbox_choice = QComboBox()
        self.inbox_choice.addItem("原稿备份 · 沿用工作台设置", None)
        self.inbox_choice.addItem("仅本次包含收件箱原稿（含已配置的异地加密副本）", True)
        self.inbox_choice.addItem("仅本次不含收件箱原稿", False)
        root.addWidget(self.inbox_choice)

        action_bar = QHBoxLayout()
        hint = QLabel("提示：默认加密备份到 D 盘；也可点击右侧「备份到指定位置...」临时存往 U 盘或任意目录。")
        hint.setObjectName("MutedText")

        self.btn_verify = QPushButton("校验选中快照")
        self.btn_verify.clicked.connect(self._verify_selected)

        self.btn_backup_to = QPushButton("备份到指定位置...")
        self.btn_backup_to.setToolTip("临时选择一个目标文件夹执行本次备份，不修改默认备份目录")
        self.btn_backup_to.clicked.connect(self._trigger_backup_to_custom_dir)

        self.btn_backup = QPushButton("立即执行安全热备份")
        self.btn_backup.setProperty("primary", True)
        self.btn_backup.clicked.connect(self._trigger_backup)

        action_bar.addWidget(hint, 1)
        action_bar.addWidget(self.btn_verify)
        action_bar.addWidget(self.btn_backup_to)
        action_bar.addWidget(self.btn_backup)
        root.addLayout(action_bar)

        t1 = QLabel("本地与 3-2-1 加密恢复点清单（AES-256-GCM 认证加密，密钥独立存于 Windows DPAPI）")
        t1.setObjectName("SectionTitle")
        root.addWidget(t1)

        self.points_table = QTableWidget()
        configure_table(self.points_table, ["快照文件名", "体积", "创建时间", "完整性校验结果", "路径"])
        self.points_table.setColumnWidth(0, 230)
        self.points_table.setColumnWidth(1, 90)
        self.points_table.setColumnWidth(2, 145)
        self.points_table.setColumnWidth(3, 140)
        root.addWidget(self.points_table, 2)

        t2 = QLabel("备份失败任务记录")
        t2.setObjectName("SectionTitle")
        root.addWidget(t2)

        self.failures_table = QTableWidget()
        configure_table(self.failures_table, ["任务 ID", "重试次数", "错误信息", "时间"])
        self.failures_table.setColumnWidth(0, 120)
        self.failures_table.setColumnWidth(2, 360)
        self.failures_table.setMaximumHeight(140)
        root.addWidget(self.failures_table, 1)

    def refresh_data(self) -> None:
        ov = self._bridge.get_backup_overview(verify_latest=True)
        self._backup_dir = ov.backup_dir
        self._points = list(ov.restore_points)

        self.lbl_dir.setText(f"默认备份位置：{ov.backup_dir}")
        self.c_last.set_metric(
            short_ts(ov.last_backup_at) if ov.last_backup_at else "尚无",
            ov.last_backup_file or "建议点击右侧立即创建首个热备快照",
        )
        self.c_verify.set_metric(ov.verification_result)
        self.c_count.set_metric(str(len(ov.restore_points)))
        self.c_fail.set_metric(str(len(ov.failed_jobs)))

        self.points_table.setRowCount(len(self._points))
        for r, pt in enumerate(self._points):
            self.points_table.setItem(r, 0, QTableWidgetItem(pt.filename))
            self.points_table.setItem(r, 1, QTableWidgetItem(format_size(pt.size_bytes)))
            self.points_table.setItem(r, 2, QTableWidgetItem(short_ts(pt.modified_at)))
            self.points_table.setItem(r, 3, QTableWidgetItem(pt.integrity_status))
            self.points_table.setItem(r, 4, QTableWidgetItem(pt.full_path))

        self.failures_table.setRowCount(len(ov.failed_jobs))
        for r, job in enumerate(ov.failed_jobs):
            self.failures_table.setItem(r, 0, QTableWidgetItem(job.id[:8] + "..."))
            self.failures_table.setItem(r, 1, QTableWidgetItem(f"{job.retry_count}/{job.max_retries}"))
            self.failures_table.setItem(r, 2, QTableWidgetItem(job.error_message or "—"))
            self.failures_table.setItem(r, 3, QTableWidgetItem(short_ts(job.updated_at)))

    def _open_selected_or_default_dir(self) -> None:
        row = self.points_table.currentRow()
        if 0 <= row < len(self._points):
            pt = self._points[row]
            if Path(pt.full_path).exists():
                open_in_explorer(self, pt.full_path, select_file=True)
                return
        open_in_explorer(self, self._backup_dir, select_file=False)

    def _choose_default_dir(self) -> None:
        start_dir = self._backup_dir if self._backup_dir and Path(self._backup_dir).exists() else "D:\\"
        selected = QFileDialog.getExistingDirectory(
            self,
            "选择默认备份存放位置",
            start_dir,
        )
        if not selected:
            return
        try:
            new_dir = self._bridge.set_default_backup_dir(selected, persist_to_settings=True)
            self.refresh_data()
            QMessageBox.information(
                self,
                "默认备份位置已更新",
                f"默认备份位置已设为：\n{new_dir}\n\n后续点击「立即执行安全热备份」将默认保存到此目录。",
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "修改备份位置失败", str(exc))

    def _trigger_backup(self) -> None:
        try:
            job = self._bridge.trigger_backup_job(include_inbox=self.inbox_choice.currentData())
            self.inbox_choice.setCurrentIndex(0)
            QMessageBox.information(
                self,
                "备份任务已提交",
                f"已提交 SQLite 在线热备份任务（Job ID: {job.id[:8]}...），\n"
                f"目标目录：{self._backup_dir}\n完成后将自动出现在恢复点清单中。",
            )
            if self._on_job_submitted is not None:
                self._on_job_submitted()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "创建备份失败", str(exc))

    def _trigger_backup_to_custom_dir(self) -> None:
        start_dir = self._backup_dir if self._backup_dir and Path(self._backup_dir).exists() else "D:\\"
        selected = QFileDialog.getExistingDirectory(
            self,
            "选择本次备份保存位置（不影响默认目录）",
            start_dir,
        )
        if not selected:
            return
        try:
            job = self._bridge.trigger_backup_job(
                target_dir=selected, include_inbox=self.inbox_choice.currentData()
            )
            self.inbox_choice.setCurrentIndex(0)
            QMessageBox.information(
                self,
                "定向备份任务已提交",
                f"已提交加密热备份任务（Job ID: {job.id[:8]}...），\n"
                f"本次输出目录：{selected}\n完成后将自动记录到恢复点清单中。",
            )
            if self._on_job_submitted is not None:
                self._on_job_submitted()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "创建定向备份失败", str(exc))

    def _verify_selected(self) -> None:
        row = self.points_table.currentRow()
        if row < 0 or row >= len(self._points):
            QMessageBox.information(self, "提示", "请先选择一条恢复点快照。")
            return
        pt = self._points[row]
        result = self._bridge.verify_backup_target(Path(pt.full_path))
        self.points_table.setItem(row, 3, QTableWidgetItem(result))
        QMessageBox.information(self, "备份完整性校验结果", f"文件：{pt.filename}\n结果：{result}")
