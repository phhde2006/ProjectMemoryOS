"""7. 任务中心视图（Task Center，规范第 14、17 节）。

展示：Pending / Running / Completed / Failed 状态统计与筛选、进度、任务日志与错误详情、
一键重试/安全取消以及 AI API 用量概览。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.core.job_manager import JobRecord, JobStatus
from app.desktop.night_dialog import NightMessageBox as QMessageBox
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.widgets import (
    JOB_STATUS_LABELS,
    JOB_TYPE_LABELS,
    MetricCard,
    configure_table,
    short_ts,
)


class TaskCenterView(QWidget):
    def __init__(self, bridge: DesktopServiceBridge, *, embedded=False) -> None:
        super().__init__()
        self._embedded = embedded
        self._bridge = bridge
        self._jobs: list[JobRecord] = []
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        # 状态汇总指标卡
        kpi = QHBoxLayout()
        kpi.setSpacing(10)
        self.c_pending = MetricCard("等待 / 排期重试", "0", "队列待执行", "#D97706")
        self.c_running = MetricCard("运行中", "0", "AI 任务并发限 1", "#2563EB")
        self.c_done = MetricCard("已完成", "0", "累计成功任务", "#059669")
        self.c_failed = MetricCard("失败", "0", "可查看日志并重试", "#DC2626")
        self.c_usage = MetricCard("API 本月消费", "$0.00", "Token: 0", "#0284C7")
        for c in (self.c_pending, self.c_running, self.c_done, self.c_failed, self.c_usage):
            kpi.addWidget(c)
        root.addLayout(kpi)

        # 操作与筛选条
        bar = QHBoxLayout()
        self.cmb_status = QComboBox()
        self.cmb_status.addItem("全部状态", None)
        for st in JobStatus:
            self.cmb_status.addItem(JOB_STATUS_LABELS.get(st.value, st.value), st)
        self.cmb_status.currentIndexChanged.connect(self.refresh_data)

        btn_integrity = QPushButton("触发资产完整性检查")
        btn_integrity.clicked.connect(self._run_integrity_check)
        btn_retry = QPushButton("重试选中任务")
        btn_retry.setProperty("primary", True)
        btn_retry.clicked.connect(self._retry_selected)
        btn_cancel = QPushButton("取消选中任务")
        btn_cancel.setProperty("danger", True)
        btn_cancel.clicked.connect(self._cancel_selected)

        bar.addWidget(QLabel("状态筛选："))
        bar.addWidget(self.cmb_status)
        bar.addStretch()
        bar.addWidget(btn_integrity)
        if not self._embedded:
            bar.addWidget(btn_retry)
        else:
            self.c_failed.hint_label.setText("在设置页核对后重试")
        bar.addWidget(btn_cancel)
        root.addLayout(bar)

        splitter = QSplitter(Qt.Orientation.Vertical)
        self.table = QTableWidget()
        configure_table(
            self.table,
            ["任务类型", "状态", "进度", "重试次数", "发起者", "进度提示 / 错误摘要", "更新时间"],
        )
        self.table.setColumnWidth(0, 145)
        self.table.setColumnWidth(1, 85)
        self.table.setColumnWidth(2, 65)
        self.table.setColumnWidth(3, 75)
        self.table.setColumnWidth(4, 95)
        self.table.setColumnWidth(5, 310)
        self.table.itemSelectionChanged.connect(self._on_select)
        splitter.addWidget(self.table)

        self.txt_log = QTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setPlaceholderText("选择上方任务以查看完整参数、执行结果与错误日志...")
        splitter.addWidget(self.txt_log)
        splitter.setSizes([360, 180])
        root.addWidget(splitter, 1)

    def refresh_data(self) -> None:
        all_jobs = self._bridge.list_jobs(limit=300)
        if self._embedded:
            all_jobs = [j for j in all_jobs if j.job_type.value not in ("vault_sync", "notion_sync")
                        and (j.job_type.value != "backup" or j.payload.get("destination") == "google_drive"
                             or j.payload.get("verify_only") is not None)]
        pending_cnt = sum(
            1 for j in all_jobs if j.status in (JobStatus.PENDING, JobStatus.RETRY_SCHEDULED)
        )
        running_cnt = sum(1 for j in all_jobs if j.status == JobStatus.RUNNING)
        done_cnt = sum(1 for j in all_jobs if j.status == JobStatus.COMPLETED)
        failed_cnt = sum(1 for j in all_jobs if j.status == JobStatus.FAILED)

        self.c_pending.set_metric(str(pending_cnt))
        self.c_running.set_metric(str(running_cnt))
        self.c_done.set_metric(str(done_cnt))
        self.c_failed.set_metric(str(failed_cnt))

        usage = self._bridge.get_ai_provider_overview().usage
        self.c_usage.set_metric(
            f"${usage.monthly_spend_usd:.4f}",
            f"本月 Token: {usage.total_tokens:,} | 上限 ${usage.monthly_limit_usd:.2f}",
        )

        raw_status = self.cmb_status.currentData()
        selected_status = JobStatus(raw_status) if raw_status else None
        self._jobs = [j for j in all_jobs if selected_status is None or j.status == selected_status]
        self.table.setRowCount(len(self._jobs))
        for r, job in enumerate(self._jobs):
            self.table.setItem(
                r, 0, QTableWidgetItem(JOB_TYPE_LABELS.get(job.job_type.value, job.job_type.value))
            )
            self.table.setItem(
                r, 1, QTableWidgetItem(JOB_STATUS_LABELS.get(job.status.value, job.status.value))
            )
            self.table.setItem(r, 2, QTableWidgetItem(f"{int(job.progress * 100)}%"))
            self.table.setItem(r, 3, QTableWidgetItem(f"{job.retry_count}/{job.max_retries}"))
            self.table.setItem(r, 4, QTableWidgetItem(job.actor))
            summary = job.error_message or job.progress_message or "—"
            self.table.setItem(r, 5, QTableWidgetItem(summary))
            self.table.setItem(r, 6, QTableWidgetItem(short_ts(job.updated_at)))
        if self._jobs:
            self.table.selectRow(0)
        else:
            self.txt_log.clear()

    def _on_select(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._jobs):
            return
        job = self._jobs[row]
        lines = [
            f"任务 ID：{job.id}",
            f"类型：{job.job_type.value}  |  状态：{job.status.value}  |  进度：{int(job.progress * 100)}%",
            f"创建时间：{short_ts(job.created_at)}  |  开始：{short_ts(job.started_at)}  |  完成：{short_ts(job.completed_at)}",
            f"幂等键：{job.idempotency_key or '无'}  |  重试：{job.retry_count}/{job.max_retries}",
            f"输入参数：{job.payload}",
            f"执行结果：{job.result}",
            f"错误详情：{job.error_message or '无'}",
        ]
        if self._embedded:
            # 本机任务的原始载荷可能含文件路径、授权标记或正文。只显示进度摘要。
            lines = lines[:3] + [f"重试次数　{job.retry_count}/{job.max_retries}",
                                job.progress_message or "等待任务进度更新"]
            if job.error_message:
                lines.append("任务遇到错误，可在设置页查看脱敏日志。")
        self.txt_log.setPlainText("\n".join(lines))

    def _run_integrity_check(self) -> None:
        try:
            self._bridge.trigger_integrity_check_job()
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "提交失败", str(exc))

    def _retry_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._jobs):
            return
        try:
            new_job = self._bridge.retry_job(self._jobs[row].id)
            QMessageBox.information(self, "已重新入队", f"新任务 ID：{new_job.id[:8]}...")
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "重试失败", str(exc))

    def _cancel_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._jobs):
            return
        try:
            self._bridge.cancel_job(self._jobs[row].id)
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "取消失败", str(exc))
