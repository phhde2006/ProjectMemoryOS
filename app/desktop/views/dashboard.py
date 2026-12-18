"""1. 总览仪表盘视图（Dashboard，方案 B1 · 温润笔记感）。

按评审报告与 B1 精修方案重构：
- 顶部无底问候条 + 高频快捷录入（记一条记忆 / 记一位朋友 / 导入资产）
- 4 张核心主 KPI 卡（项目空间 / 资产库 / 知识与图谱 / 记忆·人脉），保留旧指标属性兼容
- 资产验证覆盖率进度条 + 一键直达待复核资产
- 左宽右窄主次分栏：左侧分段切换近期动态表（最新资产 / 发现候选），右侧嵌入「自动同步与灾备组件（Obsidian/Notion/D 盘备份）」+ 系统健康与本月 AI 预算卡
"""

from __future__ import annotations

from datetime import datetime
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.widgets import (
    ASSET_TYPE_LABELS,
    VALIDATION_STATUS_LABELS,
    MetricCard,
    SegmentedControl,
    StatusDot,
    configure_table,
    relative_time_short,
    short_ts,
)
from app.desktop.widgets_autosync import AutoSyncBackupWidget

_WEEKDAYS: tuple[str, ...] = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def _greeting_text() -> str:
    now = datetime.now()
    hour = now.hour
    if hour < 6:
        salute = "夜深了"
    elif hour < 12:
        salute = "上午好"
    elif hour < 14:
        salute = "中午好"
    elif hour < 18:
        salute = "下午好"
    else:
        salute = "晚上好"
    return f"{salute} · {now.month} 月 {now.day} 日 {_WEEKDAYS[now.weekday()]}"


class DashboardView(QWidget):
    def __init__(
        self,
        bridge: DesktopServiceBridge,
        on_navigate: Callable[[str], None] | None = None,
        *,
        on_quick_memory: Callable[[], None] | None = None,
        on_quick_person: Callable[[], None] | None = None,
        on_quick_import_asset: Callable[[], None] | None = None,
        on_open_unverified_assets: Callable[[], None] | None = None,
        on_job_submitted: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self._bridge = bridge
        self._on_navigate = on_navigate
        self._on_quick_memory = on_quick_memory
        self._on_quick_person = on_quick_person
        self._on_quick_import_asset = on_quick_import_asset
        self._on_open_unverified_assets = on_open_unverified_assets
        self._on_job_submitted = on_job_submitted
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)

        # 1. 顶部无底问候条 + 高频快捷录入
        greet_row = QHBoxLayout()
        greet_row.setSpacing(10)

        greet_col = QVBoxLayout()
        greet_col.setContentsMargins(0, 0, 0, 0)
        greet_col.setSpacing(2)
        self.lbl_greeting = QLabel(_greeting_text())
        self.lbl_greeting.setObjectName("GreetingTitle")
        self.lbl_greeting_sub = QLabel("本地 SQLite WAL 权威源运行正常 · 原文件只读保护")
        self.lbl_greeting_sub.setObjectName("MutedText")
        greet_col.addWidget(self.lbl_greeting)
        greet_col.addWidget(self.lbl_greeting_sub)

        btn_quick_mem = QPushButton("+ 记一条记忆")
        btn_quick_mem.setProperty("primary", True)
        btn_quick_mem.clicked.connect(self._handle_quick_memory)

        btn_quick_person = QPushButton("+ 记一位朋友")
        btn_quick_person.clicked.connect(self._handle_quick_person)

        btn_quick_import = QPushButton("导入资产")
        btn_quick_import.clicked.connect(self._handle_quick_import)

        greet_row.addLayout(greet_col, 1)
        greet_row.addWidget(btn_quick_mem)
        greet_row.addWidget(btn_quick_person)
        greet_row.addWidget(btn_quick_import)
        root.addLayout(greet_row)

        # 2. 4 张主 KPI 指标卡（克制去彩虹化）
        kpi_grid = QGridLayout()
        kpi_grid.setSpacing(12)
        self.card_projects = MetricCard("项目空间", "0", "跨项目记忆空间", "primary")
        self.card_assets = MetricCard("资产库", "0", "已验证 0%", "success")
        self.card_knowledge = MetricCard("知识与图谱", "0", "0 条有据关联边", "primary")
        self.card_memory_people = MetricCard("记忆 · 人脉", "0 · 0", "待审批 0 · 互动 0", "warn")

        # 向后兼容保留旧指标卡属性（不占屏幕空间）
        self.card_verified = MetricCard("已验证资产", "0", "", "success")
        self.card_unverified = MetricCard("未验证资产", "0", "", "warn")
        self.card_tasks = MetricCard("活跃任务", "0", "", "primary")
        self.card_ai_tokens = MetricCard("本月 AI Token", "0", "", "info")
        self.card_ai_spend = MetricCard("本月花费", "$0.00", "", "danger")

        for col, card in enumerate(
            (self.card_projects, self.card_assets, self.card_knowledge, self.card_memory_people)
        ):
            kpi_grid.addWidget(card, 0, col)
        root.addLayout(kpi_grid)

        # 3. 资产验证覆盖率条
        cov_card = QFrame()
        cov_card.setObjectName("Card")
        cov_row = QHBoxLayout(cov_card)
        cov_row.setContentsMargins(16, 10, 16, 10)
        cov_row.setSpacing(14)

        lbl_cov_title = QLabel("资产验证覆盖")
        lbl_cov_title.setObjectName("StrongText")
        self.prog_verified = QProgressBar()
        self.prog_verified.setProperty("tone", "success")
        self.prog_verified.setRange(0, 100)
        self.prog_verified.setValue(0)
        self.lbl_cov_detail = QLabel("已验证 0 / 0（待复核 0）")
        self.lbl_cov_detail.setObjectName("MutedText")

        btn_view_unverified = QPushButton("查看待复核 →")
        btn_view_unverified.setProperty("linkBtn", True)
        btn_view_unverified.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_view_unverified.clicked.connect(self._handle_view_unverified)

        cov_row.addWidget(lbl_cov_title)
        cov_row.addWidget(self.prog_verified, 1)
        cov_row.addWidget(self.lbl_cov_detail)
        cov_row.addWidget(btn_view_unverified)
        root.addWidget(cov_card)

        # 4. 左宽右窄主次分栏
        body_row = QHBoxLayout()
        body_row.setSpacing(14)

        # 左侧：合并后的近期动态卡（分段切换 最新资产 / 发现候选）
        left_card = QFrame()
        left_card.setObjectName("Card")
        l_layout = QVBoxLayout(left_card)
        l_layout.setContentsMargins(16, 14, 16, 14)
        l_layout.setSpacing(10)

        l_hdr = QHBoxLayout()
        lbl_recent = QLabel("近期动态")
        lbl_recent.setObjectName("SectionTitle")
        self.seg_dynamic = SegmentedControl(["最新资产", "发现候选 (0)"])
        self.seg_dynamic.currentIndexChanged.connect(self._switch_dynamic_tab)
        l_hdr.addWidget(lbl_recent)
        l_hdr.addStretch()
        l_hdr.addWidget(self.seg_dynamic)
        l_layout.addLayout(l_hdr)

        self.dynamic_stack = QStackedWidget()
        self.recent_assets_table = QTableWidget()
        configure_table(self.recent_assets_table, ["资产名称", "类型", "验证状态", "更新时间"])
        self.recent_assets_table.setColumnWidth(0, 240)
        self.recent_assets_table.setColumnWidth(1, 96)
        self.recent_assets_table.setColumnWidth(2, 82)
        self.dynamic_stack.addWidget(self.recent_assets_table)

        self.discoveries_table = QTableWidget()
        configure_table(self.discoveries_table, ["发现路径", "事件", "状态", "发现时间"])
        self.discoveries_table.setColumnWidth(0, 240)
        self.discoveries_table.setColumnWidth(1, 80)
        self.discoveries_table.setColumnWidth(2, 80)
        self.dynamic_stack.addWidget(self.discoveries_table)

        l_layout.addWidget(self.dynamic_stack, 1)

        # 右侧：自动同步与灾备组件 + 系统健康与 AI 预算卡
        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(12)

        self.auto_sync_widget = AutoSyncBackupWidget(
            self._bridge, on_job_submitted=self._on_job_submitted
        )
        right_col.addWidget(self.auto_sync_widget)

        health_card = QFrame()
        health_card.setObjectName("Card")
        h_layout = QVBoxLayout(health_card)
        h_layout.setContentsMargins(16, 14, 16, 14)
        h_layout.setSpacing(8)

        h_hdr = QHBoxLayout()
        lbl_h = QLabel("系统健康与 AI 预算")
        lbl_h.setObjectName("SectionTitle")
        self.lbl_health_badge = QLabel("正常")
        self.lbl_health_badge.setObjectName("MutedText")
        h_hdr.addWidget(lbl_h)
        h_hdr.addStretch()
        h_hdr.addWidget(self.lbl_health_badge)
        h_layout.addLayout(h_hdr)

        self._health_dots: dict[str, StatusDot] = {}
        self._health_vals: dict[str, QLabel] = {}
        for key, label in (
            ("vault", "Obsidian Vault"),
            ("github", "GitHub 索引"),
            ("notion", "Notion 镜像"),
            ("backup", "D 盘加密备份"),
        ):
            r = QHBoxLayout()
            r.setSpacing(8)
            dot = StatusDot("success", size=7, parent=health_card)
            lbl_k = QLabel(label)
            lbl_k.setObjectName("BodyText")
            lbl_v = QLabel("—")
            lbl_v.setObjectName("MutedText")
            lbl_v.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            r.addWidget(dot, 0, Qt.AlignmentFlag.AlignVCenter)
            r.addWidget(lbl_k)
            r.addWidget(lbl_v, 1)
            h_layout.addLayout(r)
            self._health_dots[key] = dot
            self._health_vals[key] = lbl_v

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setObjectName("SidebarFooter")
        h_layout.addWidget(sep)

        budget_hdr = QHBoxLayout()
        lbl_b = QLabel("本月 AI 预算")
        lbl_b.setObjectName("StrongText")
        self.lbl_budget_amt = QLabel("$0.00 / $10.00")
        self.lbl_budget_amt.setObjectName("MutedText")
        budget_hdr.addWidget(lbl_b)
        budget_hdr.addStretch()
        budget_hdr.addWidget(self.lbl_budget_amt)
        h_layout.addLayout(budget_hdr)

        self.prog_budget = QProgressBar()
        self.prog_budget.setRange(0, 100)
        self.prog_budget.setValue(0)
        h_layout.addWidget(self.prog_budget)

        self.lbl_budget_meta = QLabel("Token 0 · 调用 0 次 · 活跃任务 0")
        self.lbl_budget_meta.setObjectName("MutedText")
        h_layout.addWidget(self.lbl_budget_meta)

        right_col.addWidget(health_card)
        right_col.addStretch()

        body_row.addWidget(left_card, 3)
        body_row.addLayout(right_col, 2)
        root.addLayout(body_row, 1)

    def _go(self, key: str) -> None:
        if self._on_navigate is not None:
            self._on_navigate(key)

    def _switch_dynamic_tab(self, idx: int) -> None:
        self.dynamic_stack.setCurrentIndex(idx)

    def _handle_quick_memory(self) -> None:
        if self._on_quick_memory is not None:
            self._on_quick_memory()
        else:
            self._go("memories")

    def _handle_quick_person(self) -> None:
        if self._on_quick_person is not None:
            self._on_quick_person()
        else:
            self._go("people")

    def _handle_quick_import(self) -> None:
        if self._on_quick_import_asset is not None:
            self._on_quick_import_asset()
        else:
            self._go("assets")

    def _handle_view_unverified(self) -> None:
        if self._on_open_unverified_assets is not None:
            self._on_open_unverified_assets()
        else:
            self._go("assets")

    def refresh_data(self) -> None:
        snap = self._bridge.get_dashboard_snapshot()
        self.lbl_greeting.setText(_greeting_text())

        # 1. 4 主 KPI 更新
        ratio = (snap.verified_asset_count / snap.asset_count * 100.0) if snap.asset_count > 0 else 0.0
        self.card_projects.set_metric(str(snap.project_count), "跨项目统一索引")
        self.card_assets.set_metric(
            str(snap.asset_count),
            f"已验证 {snap.verified_asset_count} · {ratio:.1f}%",
        )
        self.card_knowledge.set_metric(
            str(snap.knowledge_count),
            f"图谱有据关联边 {snap.graph_edge_count} 条",
        )
        self.card_memory_people.set_metric(
            f"{snap.memory_count} · {snap.people_count}",
            f"待审批 {snap.pending_approval_count} · 互动 {snap.interaction_count}",
        )

        # 同步维护向后兼容隐藏卡属性
        self.card_verified.set_metric(str(snap.verified_asset_count))
        self.card_unverified.set_metric(str(snap.unverified_asset_count))
        self.card_tasks.set_metric(str(snap.active_job_count))
        self.card_ai_tokens.set_metric(f"{snap.usage.total_tokens:,}")
        self.card_ai_spend.set_metric(f"${snap.usage.monthly_spend_usd:.4f}")

        # 2. 覆盖率进度条
        self.prog_verified.setValue(int(round(ratio)))
        self.lbl_cov_detail.setText(
            f"已验证 {snap.verified_asset_count} / {snap.asset_count}（待复核 {snap.unverified_asset_count}）"
        )

        # 3. 问候副文与右侧系统健康
        alerts = 0
        self._health_dots["vault"].set_tone("warn" if snap.open_conflict_count > 0 else "success")
        self._health_vals["vault"].setText(
            f"冲突 {snap.open_conflict_count} · Inbox {snap.inbox_pending_count}"
            if snap.open_conflict_count > 0
            else f"正常 · Inbox {snap.inbox_pending_count}"
        )

        self._health_dots["github"].set_tone("success" if snap.github_repo_count > 0 else "neutral")
        self._health_vals["github"].setText(
            f"{snap.github_repo_count} 仓已索引" if snap.github_repo_count > 0 else "未索引仓库"
        )

        if not snap.notion_configured:
            self._health_dots["notion"].set_tone("neutral")
            self._health_vals["notion"].setText("未配 Token")
        elif snap.notion_conflict_count > 0:
            alerts += 1
            self._health_dots["notion"].set_tone("warn")
            self._health_vals["notion"].setText(
                f"{snap.notion_synced_count} 同步 · {snap.notion_conflict_count} 冲突"
            )
        else:
            self._health_dots["notion"].set_tone("success")
            self._health_vals["notion"].setText(f"{snap.notion_synced_count} 条已同步 · 0 冲突")

        if snap.last_backup_at:
            rel_bk = relative_time_short(snap.last_backup_at)
            is_old = "天前" in rel_bk
            if is_old:
                alerts += 1
                self._health_dots["backup"].set_tone("warn")
            else:
                self._health_dots["backup"].set_tone("success")
            self._health_vals["backup"].setText(f"{rel_bk} · 已验真")
        else:
            alerts += 1
            self._health_dots["backup"].set_tone("danger")
            self._health_vals["backup"].setText("尚未创建备份")

        if alerts > 0:
            self.lbl_health_badge.setText(f"{alerts} 项提醒")
            self.lbl_greeting_sub.setText(f"本地 SQLite WAL 权威源运行正常 · {alerts} 项运维状态可关注")
        else:
            self.lbl_health_badge.setText("全部健康")
            self.lbl_greeting_sub.setText("本地 SQLite WAL 权威源运行正常 · 三端状态健康")

        # 4. 本月 AI 预算条
        limit_usd = max(0.01, float(snap.usage.monthly_limit_usd or 10.0))
        spend_pct = min(100, int(round(snap.usage.monthly_spend_usd / limit_usd * 100.0)))
        self.prog_budget.setValue(spend_pct)
        self.lbl_budget_amt.setText(
            f"${snap.usage.monthly_spend_usd:.2f} / ${snap.usage.monthly_limit_usd:.2f}"
        )
        self.lbl_budget_meta.setText(
            f"Token {snap.usage.total_tokens:,} · 调用 {snap.usage.total_calls} 次 · 活跃任务 {snap.active_job_count}"
        )

        # 5. 刷新三端自动同步与灾备组件
        self.auto_sync_widget.refresh_data()

        # 6. 刷新动态表
        self.seg_dynamic.set_tab_text(1, f"发现候选 ({snap.pending_candidate_count})")
        self.recent_assets_table.setRowCount(len(snap.recent_assets))
        for r, asset in enumerate(snap.recent_assets):
            self.recent_assets_table.setItem(r, 0, QTableWidgetItem(asset.name))
            self.recent_assets_table.setItem(
                r, 1, QTableWidgetItem(ASSET_TYPE_LABELS.get(asset.asset_type.value, asset.asset_type.value))
            )
            self.recent_assets_table.setItem(
                r,
                2,
                QTableWidgetItem(
                    VALIDATION_STATUS_LABELS.get(asset.validation_status.value, asset.validation_status.value)
                ),
            )
            self.recent_assets_table.setItem(r, 3, QTableWidgetItem(short_ts(asset.updated_at)))

        self.discoveries_table.setRowCount(len(snap.recent_discoveries))
        for r, cand in enumerate(snap.recent_discoveries):
            self.discoveries_table.setItem(r, 0, QTableWidgetItem(cand.file_path))
            self.discoveries_table.setItem(r, 1, QTableWidgetItem(cand.event_type.value))
            self.discoveries_table.setItem(r, 2, QTableWidgetItem(cand.status.value))
            self.discoveries_table.setItem(r, 3, QTableWidgetItem(short_ts(cand.detected_at)))
