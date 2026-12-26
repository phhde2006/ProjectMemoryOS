"""11. 系统设置视图（System Settings，规范第 14 节）。

展示：核心存储与日志路径、非系统盘建议、本地 REST API 回环与 DPAPI Token 状态、
数据库迁移版本与近期安全审计日志。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.desktop.night_dialog import NightMessageBox as QMessageBox
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.widgets import configure_table, open_in_explorer, short_ts


class SystemSettingsView(QWidget):
    def __init__(self, bridge: DesktopServiceBridge, *, embedded: bool = False) -> None:
        super().__init__()
        self._bridge = bridge
        self._embedded = embedded
        self._logs_dir: str = ""
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        info_card = QFrame()
        info_card.setObjectName("Card")
        il = QVBoxLayout(info_card)
        il.setContentsMargins(16, 14, 16, 14)
        il.setSpacing(6)

        t1 = QLabel("核心路径与运行环境诊断")
        t1.setObjectName("SectionTitle")
        self.lbl_paths = QLabel("—")
        self.lbl_paths.setWordWrap(True)
        self.lbl_paths.setObjectName("BodyText")
        self.lbl_api = QLabel("—")
        self.lbl_api.setWordWrap(True)
        self.lbl_api.setObjectName("BodyText")

        btns = QHBoxLayout()
        btn_logs = QPushButton("打开日志目录")
        btn_logs.clicked.connect(lambda: open_in_explorer(self, self._logs_dir, select_file=False))
        btn_checklist = QPushButton("查看首次运行就绪清单 (12 步)")
        btn_checklist.clicked.connect(self._show_first_run_checklist)
        btn_diag = QPushButton("导出脱敏诊断包")
        btn_diag.clicked.connect(self._export_diagnostics)
        btns.addWidget(btn_logs)
        btns.addWidget(btn_checklist)
        btns.addWidget(btn_diag)
        if not self._embedded:
            btn_token = QPushButton("生成 / 轮换本地 API Token (DPAPI)")
            btn_token.setProperty("primary", True)
            btn_token.clicked.connect(self._rotate_local_api_token)
            btns.addWidget(btn_token)
        btns.addStretch()

        il.addWidget(t1)
        il.addWidget(self.lbl_paths)
        il.addWidget(self.lbl_api)
        il.addLayout(btns)
        root.addWidget(info_card)

        log_tabs = QTabWidget()

        self.audit_table = QTableWidget()
        configure_table(self.audit_table, ["时间", "执行者", "动作", "目标类型", "目标 ID", "脱敏详情"])
        self.audit_table.setColumnWidth(0, 140)
        self.audit_table.setColumnWidth(1, 110)
        self.audit_table.setColumnWidth(2, 165)
        self.audit_table.setColumnWidth(3, 95)
        self.audit_table.setColumnWidth(4, 150)
        log_tabs.addTab(self.audit_table, "安全与操作审计日志 (audit_logs)")

        self.txt_runtime_logs = QTextEdit()
        self.txt_runtime_logs.setReadOnly(True)
        log_tabs.addTab(self.txt_runtime_logs, "脱敏运行日志 (JSONL 最近 120 行)")

        root.addWidget(log_tabs, 1)

    def refresh_data(self) -> None:
        snap = self._bridge.get_system_settings_snapshot()
        self._logs_dir = snap.logs_dir
        self.lbl_paths.setText(
            f"应用：{snap.app_name} v{snap.version} ({snap.environment})\n"
            f"SQLite 数据库：{snap.db_path}（已应用迁移：{', '.join(snap.applied_migrations)}）\n"
            f"CAS 托管对象库：{snap.cas_dir}\n"
            f"日志目录：{snap.logs_dir}  |  推荐大容量数据目录：{snap.suggested_non_system_dir}"
        )
        api = ""
        if not self._embedded:
            tok = snap.api_token_status
            api = (
                f"本地 REST API：http://{snap.api_host}:{snap.api_port}/api/v1"
                f"（鉴权：{'强制开启' if snap.api_require_auth else '关闭'}，"
                f"Token 掩码：{tok['masked_preview'] or '尚未初始化'}，来源：{tok['source']}）\n"
            )
        self.lbl_api.setText(
            f"{api}后台任务调度器：{'运行中' if snap.job_worker_running else '未启动'}  |  "
            f"文件监控服务：{'运行中' if snap.file_monitor_running else '待机'}"
        )

        self.audit_table.setRowCount(len(snap.audit_logs))
        for r, entry in enumerate(snap.audit_logs):
            self.audit_table.setItem(r, 0, QTableWidgetItem(short_ts(entry.timestamp)))
            self.audit_table.setItem(r, 1, QTableWidgetItem(entry.actor))
            self.audit_table.setItem(r, 2, QTableWidgetItem(entry.action))
            self.audit_table.setItem(r, 3, QTableWidgetItem(entry.target_type))
            self.audit_table.setItem(r, 4, QTableWidgetItem(entry.target_id))
            self.audit_table.setItem(r, 5, QTableWidgetItem(str(entry.details)))

        recent_logs = self._bridge.read_recent_runtime_logs(max_lines=120)
        self.txt_runtime_logs.setPlainText(
            "\n".join(recent_logs) if recent_logs else "暂无脱敏运行日志记录。"
        )

    def _rotate_local_api_token(self) -> None:
        from app.desktop.night_dialog import night_confirm

        if not night_confirm(
            self, "更换本机 API 令牌？", "原令牌会立即失效。使用旧令牌的本机程序需要重新配置。",
            accept="更换令牌", danger=True,
        ):
            return
        try:
            status = self._bridge.generate_local_api_token()
            QMessageBox.information(
                self,
                "本地 API Token 已更新",
                f"已生成新的高熵本地 API Token 并通过 Windows DPAPI 加密保存。\n"
                f"脱敏预览：{status['masked_preview']}（永不以明文落盘）",
            )
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "生成 Token 失败", str(exc))

    def _show_first_run_checklist(self) -> None:
        try:
            report = self._bridge.get_health_report(check_db_integrity=True)
            icon_map = {
                "completed": "[已完成]",
                "optional_pending": "[可选待配]",
                "pending": "[待完成]",
            }
            lines = [
                f"系统健康状态：{report.overall_status}（SQLite 完整性：{report.db_integrity}）",
                "",
            ]
            for step in report.first_run_checklist:
                mark = icon_map.get(step.status, f"[{step.status}]")
                lines.append(f"{step.step:02d}. {mark} {step.title} — {step.detail}")
            if report.warnings:
                lines.append("")
                lines.append("注意事项：")
                for w in report.warnings:
                    lines.append(f"- {w}")
            QMessageBox.information(self, "系统健康与首次运行 12 步就绪清单", "\n".join(lines))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "健康诊断失败", str(exc))

    def _export_diagnostics(self) -> None:
        try:
            out_path = self._bridge.export_diagnostic_bundle()
            QMessageBox.information(
                self,
                "诊断包导出成功",
                f"已导出全脱敏诊断报告（不含任何明文密钥或敏感内容）：\n{out_path}",
            )
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "导出诊断包失败", str(exc))
