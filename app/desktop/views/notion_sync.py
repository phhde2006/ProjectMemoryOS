"""9. Notion 云端镜像同步视图（Notion Synchronization，规范第 14 节）。"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.views.ai_providers import _CredentialDialog
from app.desktop.widgets import JOB_STATUS_LABELS, configure_table, short_ts


class NotionSyncView(QWidget):
    def __init__(self, bridge: DesktopServiceBridge, on_job_submitted=None) -> None:
        super().__init__()
        self._bridge = bridge
        self._on_job_submitted = on_job_submitted
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        notice = QFrame()
        notice.setObjectName("NoticeBanner")
        nl = QVBoxLayout(notice)
        nl.setContentsMargins(14, 10, 14, 10)
        lbl_warn = QLabel(
            "架构定位提醒：SQLite + 本地 CAS 是唯一权威数据源，Notion 仅作为云端镜像与检索视图，"
            "绝不可替代「备份中心」的本地与异地加密备份。敏感凭据类资产永远禁止同步至 Notion。"
        )
        lbl_warn.setWordWrap(True)
        lbl_warn.setObjectName("WarnText")
        nl.addWidget(lbl_warn)
        root.addWidget(notice)

        card = QFrame()
        card.setObjectName("Card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(8)

        self.lbl_cred = QLabel("Notion 凭据状态：—")
        self.lbl_mod = QLabel("同步模块状态：—")
        self.lbl_stat = QLabel("已映射同步记录：—")
        for lbl in (self.lbl_cred, self.lbl_mod, self.lbl_stat):
            lbl.setWordWrap(True)
            lbl.setObjectName("BodyText")
            cl.addWidget(lbl)

        btns = QHBoxLayout()
        btn_cfg = QPushButton("配置 Notion Token (DPAPI)")
        btn_cfg.clicked.connect(self._config_notion_token)
        btn_sync = QPushButton("提交增量同步任务")
        btn_sync.setProperty("primary", True)
        btn_sync.clicked.connect(self._trigger_sync)
        btn_retry = QPushButton("重试失败队列")
        btn_retry.clicked.connect(self._trigger_retry)
        btn_pull = QPushButton("受控双向拉取远端变更")
        btn_pull.clicked.connect(self._trigger_pull)
        btns.addWidget(btn_cfg)
        btns.addWidget(btn_sync)
        btns.addWidget(btn_retry)
        btns.addWidget(btn_pull)
        btns.addStretch()
        cl.addLayout(btns)
        root.addWidget(card)

        t = QLabel("近期 Notion 同步任务记录")
        t.setObjectName("SectionTitle")
        root.addWidget(t)

        self.jobs_table = QTableWidget()
        configure_table(self.jobs_table, ["任务 ID", "状态", "发起者", "结果 / 阻塞原因", "更新时间"])
        self.jobs_table.setColumnWidth(0, 110)
        self.jobs_table.setColumnWidth(1, 90)
        self.jobs_table.setColumnWidth(2, 100)
        self.jobs_table.setColumnWidth(3, 360)
        root.addWidget(self.jobs_table, 1)

    def refresh_data(self) -> None:
        ov = self._bridge.get_notion_overview()
        cred = ov.credential_status
        preview = cred["masked_preview"] or "未配置"
        self.lbl_cred.setText(
            f"Notion 凭据状态：{'已配置' if cred['configured'] else '未配置'}（来源：{cred['source']}，掩码：{preview}）"
        )
        self.lbl_mod.setText(f"同步模块状态：{ov.module_status}")
        by_st = ov.by_status
        self.lbl_stat.setText(
            f"已映射总记录：{ov.total_records}（已同步 {by_st.get('synced', 0)} / "
            f"冲突 {by_st.get('conflict', 0)} / 待重试 {by_st.get('pending_retry', 0)} / "
            f"敏感拦截 {by_st.get('blocked_sensitive', 0)}）  |  最近同步：{short_ts(ov.last_synced_at)}"
        )

        self.jobs_table.setRowCount(len(ov.recent_sync_jobs))
        for r, job in enumerate(ov.recent_sync_jobs):
            self.jobs_table.setItem(r, 0, QTableWidgetItem(job.id[:8] + "..."))
            self.jobs_table.setItem(
                r, 1, QTableWidgetItem(JOB_STATUS_LABELS.get(job.status.value, job.status.value))
            )
            self.jobs_table.setItem(r, 2, QTableWidgetItem(job.actor))
            self.jobs_table.setItem(
                r, 3, QTableWidgetItem(job.error_message or job.progress_message or "—")
            )
            self.jobs_table.setItem(r, 4, QTableWidgetItem(short_ts(job.updated_at)))

    def _config_notion_token(self) -> None:
        dlg = _CredentialDialog("notion", self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        secret = dlg.inp_secret.text().strip()
        dlg.inp_secret.clear()
        if not secret:
            return
        try:
            self._bridge.save_provider_credential("notion", secret)
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "保存失败", str(exc))

    def _trigger_sync(self) -> None:
        try:
            job = self._bridge.trigger_notion_sync(full_sync=False)
            QMessageBox.information(
                self,
                "同步任务已入队",
                f"任务 ID：{job.id[:8]}...\n若未配置 Notion Token，任务将诚实记录外部授权阻塞原因。",
            )
            if self._on_job_submitted is not None:
                self._on_job_submitted()
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "提交同步失败", str(exc))

    def _trigger_retry(self) -> None:
        try:
            job = self._bridge.trigger_notion_sync(full_sync=False, retry_failed_only=True)
            QMessageBox.information(
                self,
                "失败队列重试已提交",
                f"任务 ID：{job.id[:8]}...\n仅对 pending_retry / failed 状态记录发起补同步。",
            )
            if self._on_job_submitted is not None:
                self._on_job_submitted()
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "提交重试失败", str(exc))

    def _trigger_pull(self) -> None:
        try:
            rep = self._bridge.pull_notion_changes()
            QMessageBox.information(
                self,
                "Notion 双向拉取完成",
                f"已合入远端更新：{rep['pulled_updated']} | 跳过未变更：{rep['skipped_unchanged']} | "
                f"检测到冲突：{rep['conflicts_detected']} | 敏感拦截：{rep['blocked_sensitive']}",
            )
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Notion 双向拉取受阻", str(exc))
