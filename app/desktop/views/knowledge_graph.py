"""交互式知识关系图谱视图（Knowledge Graph，v2.0）。

采用 PySide6 原生 QGraphicsView / QGraphicsScene 矢量画布可视化展示：
- 知识笔记（蓝色）、项目（翠绿）、个人长期记忆（紫色）、原始材料（琥珀）多实体拓扑
- 7 类有依据关系边（CONTRADICTS 红色高亮、DEPENDS_ON 琥珀、SUPPORTS 绿色等）
- 关系依据明细表、图谱健康指标与一键导出 Obsidian Knowledge-Map / Mermaid 拓扑
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGraphicsEllipseItem,
    QGraphicsLineItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.desktop.night_dialog import NightMessageBox as QMessageBox
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.widgets import MetricCard, configure_table
from app.graph.knowledge_graph import GraphSnapshot

NODE_COLORS: dict[str, str] = {
    "knowledge": "#2563EB",
    "project": "#059669",
    "memory": "#7C3AED",
    "source": "#D97706",
}

EDGE_COLORS: dict[str, str] = {
    "CONTRADICTS": "#DC2626",
    "DEPENDS_ON": "#D97706",
    "SUPPORTS": "#059669",
    "PART_OF": "#0284C7",
    "DERIVED_FROM": "#7C3AED",
    "APPLIED_IN": "#0D9488",
    "RELATED_TO": "#64748B",
}


class KnowledgeGraphView(QWidget):
    """原生交互式知识关系图谱与冲突拓扑浏览器。"""

    def __init__(self, bridge: DesktopServiceBridge, *, embedded=False) -> None:
        super().__init__()
        self._embedded = embedded
        self._bridge = bridge
        self._snapshot: GraphSnapshot | None = None
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        kpi = QHBoxLayout()
        self.c_nodes = MetricCard("图谱节点数", "0", "知识/项目/记忆/来源", "#2563EB")
        self.c_edges = MetricCard("有依据关系边", "0", "7 类强类型语义边", "#059669")
        self.c_isolated = MetricCard("孤立知识节点", "0", "尚无外部关联的知识", "#D97706")
        self.c_conflicts = MetricCard("未决知识冲突", "0", "CONTRADICTS 待裁决", "#DC2626")
        for c in (self.c_nodes, self.c_edges, self.c_isolated, self.c_conflicts):
            kpi.addWidget(c)
        root.addLayout(kpi)

        bar = QHBoxLayout()
        self.chk_projects = QCheckBox("包含项目")
        self.chk_projects.setChecked(True)
        self.chk_projects.stateChanged.connect(self.refresh_data)
        self.chk_memories = QCheckBox("包含个人记忆")
        self.chk_memories.setChecked(True)
        self.chk_memories.stateChanged.connect(self.refresh_data)
        self.chk_sources = QCheckBox("包含原始材料")
        self.chk_sources.setChecked(False)
        self.chk_sources.stateChanged.connect(self.refresh_data)

        self.cmb_rel = QComboBox()
        self.cmb_rel.addItem("全部 7 类关系", "")
        for rtype in (
            "RELATED_TO",
            "DEPENDS_ON",
            "PART_OF",
            "CONTRADICTS",
            "SUPPORTS",
            "DERIVED_FROM",
            "APPLIED_IN",
        ):
            self.cmb_rel.addItem(rtype, rtype)
        self.cmb_rel.currentIndexChanged.connect(self.refresh_data)

        btn_sync = QPushButton("刷新 Obsidian Knowledge-Map")
        btn_sync.setProperty("primary", True)
        btn_sync.clicked.connect(self._sync_vault_map)

        bar.addWidget(self.chk_projects)
        bar.addWidget(self.chk_memories)
        bar.addWidget(self.chk_sources)
        bar.addWidget(self.cmb_rel)
        bar.addStretch()
        if not self._embedded:
            bar.addWidget(btn_sync)
        root.addLayout(bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # 左侧交互式矢量画布
        self.scene = QGraphicsScene(self)
        self.canvas = QGraphicsView(self.scene)
        self.canvas.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.canvas.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.canvas.setObjectName("Card")
        splitter.addWidget(self.canvas)

        # 右侧关系依据表与 Mermaid 代码
        tabs = QTabWidget()
        self.edges_table = QTableWidget()
        configure_table(self.edges_table, ["源节点", "关系类型", "目标节点", "关联依据", "置信度"])
        self.edges_table.setColumnWidth(0, 140)
        self.edges_table.setColumnWidth(1, 105)
        self.edges_table.setColumnWidth(2, 140)
        self.edges_table.setColumnWidth(3, 190)
        tabs.addTab(self.edges_table, "有依据关系明细")

        self.txt_mermaid = QTextEdit()
        self.txt_mermaid.setReadOnly(True)
        tabs.addTab(self.txt_mermaid, "Mermaid 拓扑源码")

        splitter.addWidget(tabs)
        splitter.setSizes([640, 460])
        root.addWidget(splitter, 1)

    def refresh_data(self) -> None:
        rel_val = self.cmb_rel.currentData()
        snap = self._bridge.get_knowledge_graph(
            include_projects=self.chk_projects.isChecked(),
            include_memories=self.chk_memories.isChecked(),
            include_sources=self.chk_sources.isChecked(),
            relation_types=[rel_val] if rel_val else None,
            max_nodes=80,
        )
        self._snapshot = snap
        h = snap.health
        self.c_nodes.set_metric(str(h.total_nodes))
        self.c_edges.set_metric(str(h.total_edges))
        self.c_isolated.set_metric(str(len(h.isolated_knowledge_ids)))
        self.c_conflicts.set_metric(str(h.open_conflict_count))

        self._render_canvas(snap)

        id_to_label = {n.id: n.label for n in snap.nodes}
        self.edges_table.setRowCount(len(snap.edges))
        for r, e in enumerate(snap.edges):
            self.edges_table.setItem(r, 0, QTableWidgetItem(id_to_label.get(e.source_id, e.source_id[:8])))
            self.edges_table.setItem(r, 1, QTableWidgetItem(e.relation_type))
            self.edges_table.setItem(r, 2, QTableWidgetItem(id_to_label.get(e.target_id, e.target_id[:8])))
            self.edges_table.setItem(r, 3, QTableWidgetItem(e.evidence or "—"))
            self.edges_table.setItem(r, 4, QTableWidgetItem(f"{e.confidence:.2f}"))

        self.txt_mermaid.setPlainText(self._bridge.render_graph_mermaid(snap))

    def _render_canvas(self, snap: GraphSnapshot) -> None:
        self.scene.clear()
        if not snap.nodes:
            empty_txt = self.scene.addSimpleText("暂无图谱节点，录入知识或执行 LLM Wiki 整理后将自动构建知识网络")
            empty_txt.setBrush(QBrush(QColor("#64748B")))
            return

        # 按连接度排序采用分层同心圆布局，确保核心枢纽位于中央、节点不重叠
        ordered = sorted(snap.nodes, key=lambda n: (-n.degree, n.entity_type, n.label))
        positions: dict[str, QPointF] = {}
        n_total = len(ordered)
        for idx, node in enumerate(ordered):
            if idx == 0 and n_total > 1:
                positions[node.id] = QPointF(0.0, 0.0)
            else:
                ring = 1 if idx <= 10 else (2 if idx <= 28 else 3)
                ring_radius = 155.0 * ring
                ring_count = min(10, n_total - 1) if ring == 1 else (min(18, max(1, n_total - 11)) if ring == 2 else max(1, n_total - 29))
                pos_in_ring = (idx - 1) if ring == 1 else ((idx - 11) if ring == 2 else (idx - 29))
                angle = (2.0 * math.pi * pos_in_ring) / max(1, ring_count)
                positions[node.id] = QPointF(
                    ring_radius * math.cos(angle),
                    ring_radius * math.sin(angle),
                )

        # 绘制有依据关系边
        edge_font = QFont("Microsoft YaHei UI", 8)
        for e in snap.edges:
            p1 = positions.get(e.source_id)
            p2 = positions.get(e.target_id)
            if p1 is None or p2 is None:
                continue
            color = QColor(EDGE_COLORS.get(e.relation_type, "#94A3B8"))
            pen = QPen(color, 2.2 if e.relation_type == "CONTRADICTS" else 1.4)
            line = QGraphicsLineItem(p1.x(), p1.y(), p2.x(), p2.y())
            line.setPen(pen)
            line.setToolTip(f"{e.relation_type}: {e.evidence}")
            self.scene.addItem(line)

            mid = QPointF((p1.x() + p2.x()) / 2.0, (p1.y() + p2.y()) / 2.0)
            lbl = QGraphicsSimpleTextItem(e.relation_type)
            lbl.setFont(edge_font)
            lbl.setBrush(QBrush(color))
            lbl.setPos(mid.x() - 28, mid.y() - 8)
            self.scene.addItem(lbl)

        # 绘制实体节点
        node_font = QFont("Microsoft YaHei UI", 9)
        for node in ordered:
            pt = positions[node.id]
            radius = min(24.0, 14.0 + node.degree * 1.6)
            color = QColor(NODE_COLORS.get(node.entity_type, "#334155"))
            circle = QGraphicsEllipseItem(pt.x() - radius, pt.y() - radius, radius * 2, radius * 2)
            circle.setBrush(QBrush(color))
            circle.setPen(QPen(QColor("#FFFFFF"), 2.0))
            circle.setToolTip(
                f"[{node.entity_type}] {node.label}\n状态: {node.status} | 连接度: {node.degree}"
            )
            self.scene.addItem(circle)

            short_lbl = node.label if self._embedded else node.label[:14] + ("…" if len(node.label) > 14 else "")
            txt = QGraphicsSimpleTextItem(short_lbl)
            txt.setFont(node_font)
            txt.setBrush(QBrush(QColor("#E7EFFF" if self._embedded else "#0F172A")))
            txt.setPos(pt.x() - radius - 14, pt.y() + radius + 3)
            self.scene.addItem(txt)

        self.scene.setSceneRect(self.scene.itemsBoundingRect().adjusted(-60, -60, 60, 60))

    def _sync_vault_map(self) -> None:
        try:
            res = self._bridge.sync_vault()
            QMessageBox.information(
                self,
                "Knowledge Map 已更新",
                f"已同步 Obsidian Vault：\n导出知识 {res['exported_knowledge']} 篇、记忆 {res['exported_memories']} 条、项目 {res['exported_projects']} 个。\n"
                f"Vault 路径：{res['vault_dir']}",
            )
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "同步失败", str(exc))
