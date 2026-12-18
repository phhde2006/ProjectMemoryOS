"""1. 仪表盘视图（Dashboard，规范第 14 节）。

完整展示全部 11 项仪表盘必需指标：
项目数、资产数、已验证资产数、未验证资产数、近期发现、活跃任务、
AI Token 用量、预估 API 花费、GitHub 同步态、Notion 同步态、备份健康度。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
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
    configure_table,
    short_ts,
)


class DashboardView(QWidget):
    def __init__(self, bridge: DesktopServiceBridge, on_navigate=None) -> None:
        super().__init__()
        self._bridge = bridge
        self._on_navigate = on_navigate
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # 第一行：核心数量指标卡（4 张）
        grid = QGridLayout()
        grid.setSpacing(12)
        self.card_projects = MetricCard("项目总数", "0", "跨项目记忆空间", "primary")
        self.card_assets = MetricCard("资产总数", "0", "本地权威索引 + CAS", "neutral")
        self.card_verified = MetricCard("已验证资产", "0", "含明确版本验证证据", "success")
        self.card_unverified = MetricCard("未验证 / 候选", "0", "待补充测试或验证证据", "warn")
        self.card_tasks = MetricCard("活跃后台任务", "0", "等待/运行/重试中", "primary")
        self.card_ai_tokens = MetricCard("本月 AI Token", "0", "统计所有官方 API 调用", "info")
        self.card_ai_spend = MetricCard("本月 API 花费", "$0.00", "上限 $10.00 / 月", "danger")
        self.card_knowledge = MetricCard("可复用知识", "0", "经验/架构/排错沉淀", "success")

        cards = [
            self.card_projects,
            self.card_assets,
            self.card_verified,
            self.card_unverified,
            self.card_tasks,
            self.card_ai_tokens,
            self.card_ai_spend,
            self.card_knowledge,
        ]
        for idx, card in enumerate(cards):
            grid.addWidget(card, idx // 4, idx % 4)
        root.addLayout(grid)

        # 第二行：系统集成与灾备健康态卡片（GitHub / Notion / Backup）
        status_card = QFrame()
        status_card.setObjectName("Card")
        status_layout = QGridLayout(status_card)
        status_layout.setContentsMargins(16, 12, 16, 12)
        status_layout.setSpacing(10)

        self.lbl_github = QLabel("GitHub 同步状态：—")
        self.lbl_notion = QLabel("Notion 同步状态：—")
        self.lbl_backup = QLabel("本地备份健康度：—")
        self.lbl_vault = QLabel("Obsidian Vault 与个人记忆：—")
        for lbl in (self.lbl_github, self.lbl_notion, self.lbl_backup, self.lbl_vault):
            lbl.setWordWrap(True)
            lbl.setObjectName("BodyText")

        btn_mem = QPushButton("个人记忆中心")
        btn_mem.clicked.connect(lambda: self._go("memories"))
        btn_graph = QPushButton("知识图谱")
        btn_graph.clicked.connect(lambda: self._go("graph"))
        btn_backup = QPushButton("备份中心")
        btn_backup.clicked.connect(lambda: self._go("backups"))
        btn_search = QPushButton("智能检索")
        btn_search.setProperty("primary", True)
        btn_search.clicked.connect(lambda: self._go("search"))

        status_layout.addWidget(self.lbl_vault, 0, 0)
        status_layout.addWidget(self.lbl_github, 1, 0)
        status_layout.addWidget(self.lbl_notion, 2, 0)
        status_layout.addWidget(self.lbl_backup, 3, 0)
        btn_box = QHBoxLayout()
        btn_box.addStretch()
        btn_box.addWidget(btn_mem)
        btn_box.addWidget(btn_graph)
        btn_box.addWidget(btn_backup)
        btn_box.addWidget(btn_search)
        status_layout.addLayout(btn_box, 0, 1, 4, 1)
        root.addWidget(status_card)

        # 第三行：并排展示「近期入库资产」与「近期发现候选」
        split_row = QHBoxLayout()
        split_row.setSpacing(14)

        left_box = QVBoxLayout()
        lbl_recent = QLabel("近期资产动态")
        lbl_recent.setObjectName("SectionTitle")
        self.recent_assets_table = QTableWidget()
        configure_table(self.recent_assets_table, ["资产名称", "类型", "验证状态", "更新时间"])
        self.recent_assets_table.setColumnWidth(0, 220)
        self.recent_assets_table.setColumnWidth(1, 100)
        self.recent_assets_table.setColumnWidth(2, 80)
        left_box.addWidget(lbl_recent)
        left_box.addWidget(self.recent_assets_table)

        right_box = QVBoxLayout()
        lbl_disc = QLabel("近期发现待处理候选")
        lbl_disc.setObjectName("SectionTitle")
        self.discoveries_table = QTableWidget()
        configure_table(self.discoveries_table, ["发现路径", "事件", "状态", "发现时间"])
        self.discoveries_table.setColumnWidth(0, 230)
        self.discoveries_table.setColumnWidth(1, 80)
        self.discoveries_table.setColumnWidth(2, 80)
        right_box.addWidget(lbl_disc)
        right_box.addWidget(self.discoveries_table)

        split_row.addLayout(left_box, 1)
        split_row.addLayout(right_box, 1)
        root.addLayout(split_row, 1)

    def _go(self, key: str) -> None:
        if self._on_navigate is not None:
            self._on_navigate(key)

    def refresh_data(self) -> None:
        snap = self._bridge.get_dashboard_snapshot()
        self.card_projects.set_metric(str(snap.project_count))
        self.card_assets.set_metric(str(snap.asset_count))
        self.card_verified.set_metric(str(snap.verified_asset_count))
        self.card_unverified.set_metric(
            str(snap.unverified_asset_count),
            f"待处理发现候选：{snap.pending_candidate_count}",
        )
        self.card_tasks.set_metric(
            str(snap.active_job_count),
            f"失败任务数：{snap.failed_job_count}",
        )
        self.card_ai_tokens.set_metric(
            f"{snap.usage.total_tokens:,}",
            f"本月调用次数：{snap.usage.total_calls}",
        )
        self.card_ai_spend.set_metric(
            f"${snap.usage.monthly_spend_usd:.4f}",
            f"预估 ${snap.usage.monthly_estimated_usd:.4f} | 月限 ${snap.usage.monthly_limit_usd:.2f}",
        )
        self.card_knowledge.set_metric(
            str(snap.knowledge_count),
            f"个人记忆 {snap.memory_count} 条 | 图谱边 {snap.graph_edge_count}",
        )

        self.lbl_vault.setText(
            f"Obsidian Vault：{snap.vault_status_text}  |  "
            f"未决冲突：{snap.open_conflict_count}  |  待审批高敏操作：{snap.pending_approval_count}"
        )
        self.lbl_github.setText(f"GitHub 同步状态：{snap.github_status_text}")
        self.lbl_notion.setText(f"Notion 同步状态：{snap.notion_status_text}")
        last_bk = short_ts(snap.last_backup_at) if snap.last_backup_at else "尚无记录"
        self.lbl_backup.setText(f"本地备份健康度：{snap.backup_health_text}（最近备份：{last_bk}）")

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
