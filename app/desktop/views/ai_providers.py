"""8. AI 模型与预算管理视图（AI Provider Management，规范第 14 节）。

安全铁律：
- 严禁部署本地 LLM，仅接入官方 OpenAI API 与 Google Gemini API。
- 严禁在界面任何位置展示完整 API Key（录入采用 Password 掩码框，保存后立即清空，仅展示脱敏预览）。
- 预算调整必须由用户显式保存，绝不允许系统自动提额或静默付费回退。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.desktop.night_dialog import NightMessageBox as QMessageBox
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.widgets import MetricCard, configure_table, short_ts


class _CredentialDialog(QDialog):
    def __init__(self, provider: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"通过 Windows DPAPI 安全配置 {provider.upper()} API 凭据")
        self.setMinimumWidth(570)
        layout = QVBoxLayout(self)

        tip = QLabel(
            "密钥将以 Windows DPAPI 用户态加密保存，绝不会写入 Git、SQLite、YAML 或明文日志。\n"
            "保存后界面仅显示脱敏掩码预览，永不回显完整密钥。"
        )
        tip.setWordWrap(True)
        tip.setObjectName("BodyText")
        layout.addWidget(tip)

        form = QFormLayout()
        self.inp_secret = QLineEdit()
        self.inp_secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.inp_secret.setPlaceholderText("粘贴官方 API Key / Token...")
        form.addRow("API Key / Token：", self.inp_secret)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class AIProvidersView(QWidget):
    def __init__(self, bridge: DesktopServiceBridge, *, embedded=False) -> None:
        super().__init__()
        self._embedded = embedded
        self._bridge = bridge
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        # 预算与消耗 KPI
        kpi = QHBoxLayout()
        self.c_day = MetricCard("今日花费 (USD)", "$0.0000", "日限 $2.00", "#0284C7")
        self.c_month = MetricCard("本月花费 (USD)", "$0.0000", "月限 $10.00", "#2563EB")
        self.c_tokens = MetricCard("本月 Token 总计", "0", "调用 0 次", "#0F172A")
        self.c_policy = MetricCard("静默付费回退", "已禁止", "超预算自动暂停", "#059669")
        for c in (self.c_day, self.c_month, self.c_tokens, self.c_policy):
            kpi.addWidget(c)
        root.addLayout(kpi)

        # Provider 表格与 DPAPI 凭据配置按钮
        hdr = QHBoxLayout()
        lbl_p = QLabel("官方 AI Provider 连接与模型配置（绝不显示明文 Key）")
        lbl_p.setObjectName("SectionTitle")
        btn_oai = QPushButton("配置 OpenAI Key (DPAPI)")
        btn_oai.clicked.connect(lambda: self._config_key("openai"))
        btn_gem = QPushButton("配置 Gemini Key (DPAPI)")
        btn_gem.clicked.connect(lambda: self._config_key("gemini"))
        btn_gh = QPushButton("配置 GitHub Token (DPAPI)")
        btn_gh.clicked.connect(lambda: self._config_key("github"))
        hdr.addWidget(lbl_p, 1)
        if self._embedded:
            lbl_p.setText("模型服务与用量")
        else:
            hdr.addWidget(btn_oai)
            hdr.addWidget(btn_gem)
            hdr.addWidget(btn_gh)
        root.addLayout(hdr)

        self.providers_table = QTableWidget()
        configure_table(
            self.providers_table,
            ["Provider", "配置启用", "默认模型", "向量模型", "凭据掩码", "连接就绪状态"],
        )
        self.providers_table.setColumnWidth(0, 95)
        self.providers_table.setColumnWidth(1, 75)
        self.providers_table.setColumnWidth(2, 150)
        self.providers_table.setColumnWidth(3, 165)
        self.providers_table.setColumnWidth(4, 120)
        self.providers_table.setMaximumHeight(130)
        root.addWidget(self.providers_table)

        # 中间并排：预算上限显式控制 + 任务路由表
        mid = QHBoxLayout()
        mid.setSpacing(12)

        budget_card = QFrame()
        budget_card.setObjectName("Card")
        bl = QVBoxLayout(budget_card)
        bl.setContentsMargins(14, 12, 14, 12)
        bt = QLabel("用户显式预算控制（系统绝不自动提额）")
        bt.setObjectName("SectionTitle")
        bl.addWidget(bt)

        form = QFormLayout()
        self.spin_daily = QDoubleSpinBox()
        self.spin_daily.setRange(0.0, 500.0)
        self.spin_daily.setDecimals(2)
        self.spin_monthly = QDoubleSpinBox()
        self.spin_monthly.setRange(0.0, 5000.0)
        self.spin_monthly.setDecimals(2)
        self.spin_max_tokens = QSpinBox()
        self.spin_max_tokens.setRange(256, 200000)
        self.spin_max_tokens.setSingleStep(1024)
        form.addRow("日消费上限 (USD)：", self.spin_daily)
        form.addRow("月消费上限 (USD)：", self.spin_monthly)
        form.addRow("单任务 Token 上限：", self.spin_max_tokens)
        bl.addLayout(form)

        btn_save_budget = QPushButton("保存预算上限")
        btn_save_budget.setProperty("primary", True)
        btn_save_budget.clicked.connect(self._save_budget)
        bl.addWidget(btn_save_budget)
        mid.addWidget(budget_card, 1)

        route_box = QVBoxLayout()
        rt_lbl = QLabel("任务级模型路由表（config/ai_routing.yaml）")
        rt_lbl.setObjectName("SectionTitle")
        self.routing_table = QTableWidget()
        configure_table(self.routing_table, ["任务类型", "路由目标 Provider"])
        self.routing_table.setColumnWidth(0, 220)
        route_box.addWidget(rt_lbl)
        route_box.addWidget(self.routing_table)
        mid.addLayout(route_box, 1)
        root.addLayout(mid, 1)

        # 底部：近期 AI 失败分析队列
        err_lbl = QLabel("近期 AI 失败分析队列（failed_ai_analyses）")
        err_lbl.setObjectName("SectionTitle")
        self.failures_table = QTableWidget()
        configure_table(self.failures_table, ["Provider", "任务类型", "错误类型", "错误信息", "时间"])
        self.failures_table.setColumnWidth(0, 90)
        self.failures_table.setColumnWidth(1, 130)
        self.failures_table.setColumnWidth(2, 130)
        self.failures_table.setColumnWidth(3, 300)
        root.addWidget(err_lbl)
        root.addWidget(self.failures_table, 1)

    def refresh_data(self) -> None:
        ov = self._bridge.get_ai_provider_overview()
        u = ov.usage
        self.c_day.set_metric(
            f"${u.daily_spend_usd:.4f}",
            f"实际 ${u.daily_actual_usd:.4f} / 估算 ${u.daily_estimated_usd:.4f} | 上限 ${u.daily_limit_usd:.2f}",
        )
        self.c_month.set_metric(
            f"${u.monthly_spend_usd:.4f}",
            f"实际 ${u.monthly_actual_usd:.4f} / 估算 ${u.monthly_estimated_usd:.4f} | 上限 ${u.monthly_limit_usd:.2f}",
        )
        self.c_tokens.set_metric(f"{u.total_tokens:,}", f"本月总调用次数：{u.total_calls}")
        self.c_policy.set_metric(
            "允许" if ov.allow_silent_paid_fallback else "已禁止",
            "预算状态：已暂停" if u.budget_paused else "预算状态：正常可用",
        )

        self.spin_daily.setValue(u.daily_limit_usd)
        self.spin_monthly.setValue(u.monthly_limit_usd)
        self.spin_max_tokens.setValue(ov.per_task_max_tokens)

        self.providers_table.setRowCount(len(ov.providers))
        for r, p in enumerate(ov.providers):
            self.providers_table.setItem(r, 0, QTableWidgetItem(p["provider"].upper()))
            self.providers_table.setItem(r, 1, QTableWidgetItem("启用" if p["enabled"] else "关闭"))
            self.providers_table.setItem(r, 2, QTableWidgetItem(p["default_model"] or "—"))
            self.providers_table.setItem(r, 3, QTableWidgetItem(p["embedding_model"] or "—"))
            self.providers_table.setItem(
                r, 4, QTableWidgetItem(p["masked_preview"] or "未配置")
            )
            self.providers_table.setItem(r, 5, QTableWidgetItem(p["connection_state"]))

        routes = list(ov.task_routing.items())
        self.routing_table.setRowCount(len(routes))
        for r, (task_name, provider_name) in enumerate(routes):
            self.routing_table.setItem(r, 0, QTableWidgetItem(task_name))
            self.routing_table.setItem(r, 1, QTableWidgetItem(provider_name))

        self.failures_table.setRowCount(len(ov.recent_failures))
        for r, f in enumerate(ov.recent_failures):
            self.failures_table.setItem(r, 0, QTableWidgetItem(str(f.get("provider", ""))))
            self.failures_table.setItem(r, 1, QTableWidgetItem(str(f.get("task_type", ""))))
            self.failures_table.setItem(r, 2, QTableWidgetItem(str(f.get("error_type", ""))))
            self.failures_table.setItem(r, 3, QTableWidgetItem(str(f.get("error_message", ""))))
            self.failures_table.setItem(r, 4, QTableWidgetItem(short_ts(f.get("created_at"))))

    def _config_key(self, provider: str) -> None:
        dlg = _CredentialDialog(provider, self)
        try:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            secret = dlg.inp_secret.text().strip()
        finally:
            dlg.inp_secret.clear()
            dlg.deleteLater()
        if not secret:
            QMessageBox.warning(self, "未输入密钥", "请输入有效的 API Key 或 Token。")
            return
        try:
            status = self._bridge.save_provider_credential(provider, secret)
            QMessageBox.information(
                self,
                "已加密保存",
                f"{provider.upper()} 凭据已通过 Windows DPAPI 加密存储。\n脱敏预览：{status['masked_preview']}",
            )
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "保存凭据失败", str(exc))

    def _save_budget(self) -> None:
        try:
            self._bridge.update_ai_budget_limits(
                daily_limit_usd=float(self.spin_daily.value()),
                monthly_limit_usd=float(self.spin_monthly.value()),
                per_task_max_tokens=int(self.spin_max_tokens.value()),
            )
            QMessageBox.information(self, "预算已更新", "已保存新的日/月预算与单任务 Token 上限。")
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "保存预算失败", str(exc))
