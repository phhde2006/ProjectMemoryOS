"""三端自动同步与灾备组件（Obsidian Vault + Notion 云端镜像 + D 盘加密备份）。

严格遵循架构隔离红线：
- 仅通过 DesktopServiceBridge 调用应用服务与后台任务队列，绝不直接触碰 SQLite。
- 所有开关与周期修改实时持久化至自动化规则库，并由桌面端低频定时器后台非阻塞自动执行。
"""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.widgets import StatusDot, notify, relative_time_short

_RULE_META: tuple[dict[str, Any], ...] = (
    {
        "rule_id": "rule-vault-sync",
        "title": "Obsidian Vault",
        "desc": "双向同步笔记、人脉与主页",
        "intervals": [(15, "15 分钟"), (30, "30 分钟"), (60, "1 小时"), (360, "6 小时")],
        "flag": "include_obsidian",
    },
    {
        "rule_id": "rule-notion-sync",
        "title": "Notion 镜像",
        "desc": "六库增量镜像（保护本地权威）",
        "intervals": [(30, "30 分钟"), (60, "1 小时"), (180, "3 小时"), (360, "6 小时"), (1440, "每天")],
        "flag": "include_notion",
    },
    {
        "rule_id": "rule-encrypted-backup",
        "title": "D 盘加密备份",
        "desc": "AES-256-GCM 热备并验真",
        "intervals": [(360, "6 小时"), (720, "12 小时"), (1440, "每天"), (4320, "每 3 天")],
        "flag": "include_backup",
    },
)


class AutoSyncBackupWidget(QFrame):
    """三端自动同步与灾备控制卡片（可嵌入仪表盘与运维中心）。"""

    def __init__(
        self,
        bridge: DesktopServiceBridge,
        *,
        on_job_submitted: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._bridge = bridge
        self._on_job_submitted = on_job_submitted
        self._loading = False
        self._rows: dict[str, dict[str, Any]] = {}
        self.setObjectName("Card")
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)

        title_line = QHBoxLayout()
        title_line.setContentsMargins(0, 0, 0, 0)
        title_line.setSpacing(6)
        self.dot_overall = StatusDot("success", size=8, parent=self)
        lbl_title = QLabel("自动同步与灾备")
        lbl_title.setObjectName("SectionTitle")
        title_line.addWidget(self.dot_overall, 0, Qt.AlignmentFlag.AlignVCenter)
        title_line.addWidget(lbl_title)
        title_line.addStretch()

        self.lbl_summary = QLabel("Obsidian · Notion · D 盘加密备份自动守护中")
        self.lbl_summary.setObjectName("MutedText")
        title_col.addLayout(title_line)
        title_col.addWidget(self.lbl_summary)

        self.btn_run_all = QPushButton("一键全同步")
        self.btn_run_all.setProperty("primary", True)
        self.btn_run_all.setToolTip("立即排队执行 Obsidian 双向同步、Notion 增量同步与 D 盘加密备份")
        self.btn_run_all.clicked.connect(self.run_all_now)

        hdr.addLayout(title_col, 1)
        hdr.addWidget(self.btn_run_all)
        root.addLayout(hdr)

        for meta in _RULE_META:
            rid = meta["rule_id"]
            row_frame = QFrame()
            row_frame.setObjectName("AutoSyncRow")
            r_layout = QHBoxLayout(row_frame)
            r_layout.setContentsMargins(10, 7, 10, 7)
            r_layout.setSpacing(8)

            dot = StatusDot("neutral", size=7, parent=row_frame)

            left_col = QVBoxLayout()
            left_col.setContentsMargins(0, 0, 0, 0)
            left_col.setSpacing(1)
            chk = QCheckBox(meta["title"])
            chk.setToolTip(meta["desc"])
            chk.toggled.connect(lambda checked, r=rid: self._on_toggle_rule(r, checked))
            lbl_state = QLabel("待首次同步")
            lbl_state.setObjectName("MutedText")
            left_col.addWidget(chk)
            left_col.addWidget(lbl_state)

            cmb = QComboBox()
            cmb.setFixedWidth(108)
            for mins, text in meta["intervals"]:
                cmb.addItem(text, mins)
            cmb.currentIndexChanged.connect(lambda _idx, r=rid: self._on_interval_changed(r))

            btn_now = QPushButton("立即")
            btn_now.setFixedWidth(52)
            btn_now.setToolTip(f"立即执行 {meta['title']}")
            btn_now.clicked.connect(lambda _checked=False, r=rid, f=meta["flag"]: self._run_single(r, f))

            r_layout.addWidget(dot, 0, Qt.AlignmentFlag.AlignVCenter)
            r_layout.addLayout(left_col, 1)
            r_layout.addWidget(cmb)
            r_layout.addWidget(btn_now)
            root.addWidget(row_frame)

            self._rows[rid] = {
                "meta": meta,
                "chk": chk,
                "dot": dot,
                "lbl_state": lbl_state,
                "cmb": cmb,
                "btn_now": btn_now,
            }

    def refresh_data(self) -> None:
        self._loading = True
        try:
            suite = self._bridge.get_auto_sync_suite()
            items = {it["rule_id"]: it for it in suite.get("items", [])}
            enabled_cnt = 0
            has_error = False
            has_running = False

            for rid, widgets in self._rows.items():
                info = items.get(rid)
                if info is None:
                    continue
                enabled = bool(info.get("enabled", False))
                if enabled:
                    enabled_cnt += 1
                interval = int(info.get("interval_minutes", 60))
                last_status = str(info.get("last_status") or "never_run")
                last_run = info.get("last_run_at")
                running = bool(info.get("active_job_running"))
                cred_ready = bool(info.get("credential_ready", True))
                if running:
                    has_running = True

                chk: QCheckBox = widgets["chk"]
                chk.blockSignals(True)
                chk.setChecked(enabled)
                chk.blockSignals(False)

                cmb: QComboBox = widgets["cmb"]
                cmb.blockSignals(True)
                idx = cmb.findData(interval)
                if idx < 0:
                    label_txt = f"{interval // 60} 小时" if interval >= 60 and interval % 60 == 0 else f"{interval} 分钟"
                    cmb.addItem(label_txt, interval)
                    idx = cmb.count() - 1
                cmb.setCurrentIndex(idx)
                cmb.setEnabled(enabled)
                cmb.blockSignals(False)

                dot: StatusDot = widgets["dot"]
                lbl: QLabel = widgets["lbl_state"]
                if not cred_ready:
                    dot.set_tone("neutral")
                    lbl.setText("未配 Token")
                elif running or last_status == "queued":
                    dot.set_tone("warn")
                    lbl.setText("后台同步中…")
                elif last_status == "error":
                    has_error = True
                    dot.set_tone("danger")
                    lbl.setText(f"上次异常 · {relative_time_short(last_run)}")
                elif last_status == "warn_conflict":
                    dot.set_tone("warn")
                    lbl.setText(f"有冲突 · {relative_time_short(last_run)}")
                elif last_status == "ok":
                    dot.set_tone("success" if enabled else "neutral")
                    lbl.setText(f"{relative_time_short(last_run)} · 正常")
                else:
                    dot.set_tone("primary" if enabled else "neutral")
                    lbl.setText("待首次同步" if enabled else "已暂停")

            if has_error:
                self.dot_overall.set_tone("danger")
                self.lbl_summary.setText(f"已开启 {enabled_cnt}/3 项自动任务 · 存在异常请排查")
            elif has_running:
                self.dot_overall.set_tone("warn")
                self.lbl_summary.setText(f"后台正在执行同步/备份任务（已开启 {enabled_cnt}/3 项）")
            elif enabled_cnt > 0:
                self.dot_overall.set_tone("success")
                self.lbl_summary.setText(f"已开启 {enabled_cnt}/3 项自动守护 · 到期自动后台执行")
            else:
                self.dot_overall.set_tone("neutral")
                self.lbl_summary.setText("自动同步已全部暂停（仍支持手动一键同步）")
        finally:
            self._loading = False

    def _on_toggle_rule(self, rule_id: str, enabled: bool) -> None:
        if self._loading:
            return
        try:
            self._bridge.update_auto_sync_rule(rule_id, enabled=enabled)
            self.refresh_data()
            title = self._rows[rule_id]["meta"]["title"]
            notify(self, f"{title} 自动任务已{'开启' if enabled else '暂停'}")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "保存自动化配置失败", str(exc))

    def _on_interval_changed(self, rule_id: str) -> None:
        if self._loading:
            return
        cmb: QComboBox = self._rows[rule_id]["cmb"]
        mins = int(cmb.currentData() or 60)
        try:
            self._bridge.update_auto_sync_rule(rule_id, interval_minutes=mins)
            self.refresh_data()
            title = self._rows[rule_id]["meta"]["title"]
            notify(self, f"{title} 自动周期已调整为「{cmb.currentText()}」")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "调整周期失败", str(exc))

    def _run_single(self, rule_id: str, flag_name: str) -> None:
        kwargs = {
            "include_obsidian": False,
            "include_notion": False,
            "include_backup": False,
            flag_name: True,
            "via_job_queue": True,
        }
        try:
            res = self._bridge.trigger_auto_sync_suite(**kwargs)
            errs = res.get("errors") or {}
            if errs:
                QMessageBox.critical(self, "触发失败", "\n".join(f"{k}: {v}" for k, v in errs.items()))
                return
            outcome = (res.get("results") or {}).get(rule_id, {})
            title = self._rows[rule_id]["meta"]["title"]
            if outcome.get("status") == "skipped_no_token":
                notify(self, f"{title} 未配置凭据，已跳过", tone="warn")
            elif outcome.get("status") == "already_running":
                notify(self, f"{title} 已有后台任务运行中", tone="info")
            else:
                notify(self, f"已提交「{title}」后台任务")
                if self._on_job_submitted is not None:
                    self._on_job_submitted()
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "执行失败", str(exc))

    def run_all_now(self) -> None:
        try:
            res = self._bridge.trigger_auto_sync_suite(
                include_obsidian=True,
                include_notion=True,
                include_backup=True,
                via_job_queue=True,
            )
            errs = res.get("errors") or {}
            if errs:
                QMessageBox.critical(self, "部分任务触发失败", "\n".join(f"{k}: {v}" for k, v in errs.items()))
            else:
                queued = sum(
                    1
                    for item in (res.get("results") or {}).values()
                    if isinstance(item, dict) and item.get("job_id")
                )
                notify(self, f"已一键提交 {queued} 项三端同步与备份后台任务")
                if queued > 0 and self._on_job_submitted is not None:
                    self._on_job_submitted()
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "一键全同步失败", str(exc))
