"""Agent、MCP 服务状态、Obsidian Vault、复盘与自动化中心视图（v2.0）。"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.automation.scheduler import AutomationRuleRecord
from app.desktop.night_dialog import NightMessageBox as QMessageBox, night_confirm
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.widgets import MetricCard, configure_table, open_in_explorer, short_ts
from app.memory.models import ReviewReportRecord


class AgentMCPCenterView(QWidget):
    """集中管理跨 AI MCP 服务状态、Obsidian Vault / Inbox、每日每周复盘与自动化策略。"""

    def __init__(self, bridge: DesktopServiceBridge, *, embedded=False) -> None:
        super().__init__()
        self._embedded = embedded
        self._bridge = bridge
        self._vault_dir: str = ""
        self._reviews: list[ReviewReportRecord] = []
        self._rules: list[AutomationRuleRecord] = []
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        kpi = QHBoxLayout()
        self.c_mcp_tools = MetricCard("MCP 注册工具数", "39", "4 级权限 · 零物理删除", "#2563EB")
        self.c_sessions = MetricCard("跨 AI 会话数", "0", "GPT / Gemini / Codex / AGY", "#7C3AED")
        self.c_vault_notes = MetricCard("Obsidian 笔记数", "0", "9 目录标准 Vault", "#059669")
        self.c_inbox = MetricCard("待整理 Inbox", "0", "00-Inbox 自动入库队列", "#D97706")
        for c in (self.c_mcp_tools, self.c_sessions, self.c_vault_notes, self.c_inbox):
            kpi.addWidget(c)
        if self._embedded:
            self.c_vault_notes.hide()
            self.c_sessions.hint_label.setText("Codex / Claude / Antigravity")
        root.addLayout(kpi)

        tabs = QTabWidget()

        # Tab 1: Obsidian Vault & LLM Wiki 快速入库
        vault_tab = QWidget()
        vl = QVBoxLayout(vault_tab)
        vl.setContentsMargins(14, 12, 14, 12)
        vl.setSpacing(10)

        self.lbl_vault_info = QLabel("Obsidian Vault 状态：—")
        self.lbl_vault_info.setWordWrap(True)
        vl.addWidget(self.lbl_vault_info)

        v_btns = QHBoxLayout()
        btn_open_v = QPushButton("在资源管理器打开 Vault")
        btn_open_v.clicked.connect(lambda: open_in_explorer(self, self._vault_dir, select_file=False))
        btn_sync_v = QPushButton("执行 SQLite ↔ Vault 双向同步")
        btn_sync_v.setProperty("primary", True)
        btn_sync_v.clicked.connect(self._sync_vault)
        btn_inbox = QPushButton("批量整理 00-Inbox 材料")
        btn_inbox.clicked.connect(self._process_inbox)
        btn_file = QPushButton("导入文件至 LLM Wiki (PDF/DOCX/PPTX/XLSX/MD)")
        btn_file.clicked.connect(self._ingest_file)
        for b in (btn_open_v, btn_sync_v, btn_inbox, btn_file):
            v_btns.addWidget(b)
        if self._embedded:
            btn_sync_v.hide()
            btn_open_v.setText("打开本机材料目录")
            btn_file.setText("导入文档")
            btn_inbox.setText("批量整理收件箱")
            self.lbl_vault_info.hide()
        v_btns.addStretch()
        vl.addLayout(v_btns)

        quick_card = QFrame()
        quick_card.setObjectName("Card")
        ql = QVBoxLayout(quick_card)
        ql.setContentsMargins(12, 10, 12, 10)
        ql.addWidget(QLabel("快速文本入库（自动执行 9 步 LLM Wiki 整理、关系识别、冲突检测与 Markdown 落盘）"))
        self.inp_wiki_title = QLineEdit()
        self.inp_wiki_title.setPlaceholderText("材料标题（例如：RAG 混合检索引擎调研笔记）")
        self.inp_wiki_text = QTextEdit()
        self.inp_wiki_text.setPlaceholderText("粘贴笔记、文章、会议纪要或实验记录...")
        self.inp_wiki_text.setMaximumHeight(130)
        btn_ingest_txt = QPushButton("立即执行 LLM Wiki 自动整理")
        btn_ingest_txt.setProperty("primary", True)
        btn_ingest_txt.clicked.connect(self._ingest_text)
        ql.addWidget(self.inp_wiki_title)
        ql.addWidget(self.inp_wiki_text)
        ql.addWidget(btn_ingest_txt)
        vl.addWidget(quick_card, 1)
        tabs.addTab(vault_tab, "材料整理" if self._embedded else "Obsidian Vault 与 LLM Wiki")

        # Tab 2: MCP 工具与 Agent 会话
        mcp_tab = QWidget()
        ml = QVBoxLayout(mcp_tab)
        ml.setContentsMargins(14, 12, 14, 12)
        self.mcp_tools_table = QTableWidget()
        configure_table(self.mcp_tools_table, ["MCP 工具名称", "最低权限等级"])
        self.mcp_tools_table.setColumnWidth(0, 260)
        ml.addWidget(QLabel("MCP Server 2.0 统一工具与权限矩阵（供 GPT / Gemini / Codex / Antigravity 共享）"))
        ml.addWidget(self.mcp_tools_table, 1)

        ml.addWidget(QLabel("近期跨 AI Agent 会话记录"))
        self.sessions_table = QTableWidget()
        configure_table(self.sessions_table, ["会话 ID", "Agent 客户端", "关联项目", "开始时间"])
        self.sessions_table.setColumnWidth(0, 110)
        self.sessions_table.setColumnWidth(1, 150)
        ml.addWidget(self.sessions_table, 1)
        tabs.addTab(mcp_tab, "Agent 管理与 MCP 状态")

        # Tab 3: 每日总结与每周复盘
        rev_tab = QWidget()
        rl = QVBoxLayout(rev_tab)
        rl.setContentsMargins(14, 12, 14, 12)
        r_btns = QHBoxLayout()
        btn_daily = QPushButton("生成今日每日总结")
        btn_daily.setProperty("primary", True)
        btn_daily.clicked.connect(self._gen_daily)
        btn_weekly = QPushButton("生成近 7 天每周复盘")
        btn_weekly.clicked.connect(self._gen_weekly)
        r_btns.addWidget(btn_daily)
        r_btns.addWidget(btn_weekly)
        r_btns.addStretch()
        rl.addLayout(r_btns)

        self.reviews_table = QTableWidget()
        configure_table(self.reviews_table, ["复盘标题", "类型", "统计区间", "生成时间"])
        self.reviews_table.setColumnWidth(0, 240)
        self.reviews_table.setColumnWidth(1, 80)
        self.reviews_table.setMaximumHeight(160)
        self.reviews_table.itemSelectionChanged.connect(self._on_select_review)
        self.txt_review_md = QTextEdit()
        self.txt_review_md.setReadOnly(True)
        rl.addWidget(self.reviews_table)
        rl.addWidget(self.txt_review_md, 1)
        tabs.addTab(rev_tab, "每日总结与每周复盘")

        if self._embedded:
            # 自动化计划统一在工作台的备份、设置页管理。
            root.addWidget(tabs, 1)
            return

        # Tab 4: 自动化策略管理
        auto_tab = QWidget()
        al = QVBoxLayout(auto_tab)
        al.setContentsMargins(14, 12, 14, 12)
        a_btns = QHBoxLayout()
        btn_toggle = QPushButton("启用 / 暂停选中规则")
        btn_toggle.clicked.connect(self._toggle_selected_rule)
        btn_tick = QPushButton("立即运行到期低风险规则")
        btn_tick.setProperty("primary", True)
        btn_tick.clicked.connect(self._run_automation_tick)
        a_btns.addWidget(btn_toggle)
        a_btns.addWidget(btn_tick)
        a_btns.addStretch()
        al.addLayout(a_btns)

        self.rules_table = QTableWidget()
        configure_table(
            self.rules_table,
            ["规则名称", "类型", "状态", "周期(分)", "风险级", "上次运行状态", "上次运行时间"],
        )
        self.rules_table.setColumnWidth(0, 210)
        self.rules_table.setColumnWidth(1, 140)
        al.addWidget(self.rules_table, 1)
        tabs.addTab(auto_tab, "低风险自动化策略")

        root.addWidget(tabs, 1)

    def refresh_data(self) -> None:
        tools = self._bridge.get_mcp_tools_overview()
        sessions = self._bridge.list_agent_sessions(limit=50)
        v_status = self._bridge.get_vault_status()
        self._vault_dir = v_status.vault_dir
        self._reviews = self._bridge.list_reviews(limit=30)
        self._rules = [] if self._embedded else self._bridge.list_automation_rules()

        self.c_mcp_tools.set_metric(str(len(tools)))
        self.c_sessions.set_metric(str(len(sessions)))
        self.c_vault_notes.set_metric(str(v_status.total_markdown_notes))
        self.c_inbox.set_metric(str(len(v_status.inbox_pending_files)))

        dir_summary = " | ".join(f"{k}:{v}" for k, v in v_status.note_counts_by_dir.items())
        self.lbl_vault_info.setText(
            f"Vault 路径：{v_status.vault_dir}  |  状态：{'已初始化 9 目录' if v_status.initialized else '待初始化'}\n"
            f"目录统计：{dir_summary}\n"
            f"Homepage：{'就绪' if v_status.homepage_exists else '待生成'}  |  "
            f"Knowledge-Map：{'就绪' if v_status.knowledge_map_exists else '待生成'}  |  双向冲突：{v_status.sync_conflicts}"
        )

        self.mcp_tools_table.setRowCount(len(tools))
        for r, t in enumerate(tools):
            self.mcp_tools_table.setItem(r, 0, QTableWidgetItem(t["tool"]))
            self.mcp_tools_table.setItem(r, 1, QTableWidgetItem(t["min_permission"]))

        self.sessions_table.setRowCount(len(sessions))
        for r, s in enumerate(sessions):
            self.sessions_table.setItem(r, 0, QTableWidgetItem(str(s["id"])[:8] + "..."))
            self.sessions_table.setItem(r, 1, QTableWidgetItem(str(s["agent_name"])))
            self.sessions_table.setItem(r, 2, QTableWidgetItem(str(s.get("project_id") or "—")))
            self.sessions_table.setItem(r, 3, QTableWidgetItem(short_ts(s.get("started_at"))))

        self.reviews_table.setRowCount(len(self._reviews))
        for r, rep in enumerate(self._reviews):
            self.reviews_table.setItem(r, 0, QTableWidgetItem(rep.title))
            self.reviews_table.setItem(r, 1, QTableWidgetItem(rep.review_type))
            self.reviews_table.setItem(r, 2, QTableWidgetItem(f"{rep.period_start} ~ {rep.period_end}"))
            self.reviews_table.setItem(r, 3, QTableWidgetItem(short_ts(rep.created_at)))
        if self._reviews:
            self.reviews_table.selectRow(0)

        if self._embedded:
            return
        self.rules_table.setRowCount(len(self._rules))
        for r, rule in enumerate(self._rules):
            self.rules_table.setItem(r, 0, QTableWidgetItem(rule.name))
            self.rules_table.setItem(r, 1, QTableWidgetItem(rule.rule_type))
            self.rules_table.setItem(r, 2, QTableWidgetItem("已启用" if rule.enabled else "已暂停"))
            self.rules_table.setItem(r, 3, QTableWidgetItem(str(rule.interval_minutes)))
            self.rules_table.setItem(r, 4, QTableWidgetItem(rule.risk_level))
            self.rules_table.setItem(r, 5, QTableWidgetItem(rule.last_error or rule.last_status))
            self.rules_table.setItem(r, 6, QTableWidgetItem(short_ts(rule.last_run_at)))

    def _on_select_review(self) -> None:
        row = self.reviews_table.currentRow()
        if 0 <= row < len(self._reviews):
            self.txt_review_md.setPlainText(self._reviews[row].summary_markdown)

    def _sync_vault(self) -> None:
        try:
            res = self._bridge.sync_vault()
            QMessageBox.information(
                self,
                "Vault 双向同步完成",
                f"从 Obsidian 回写：{res['imported_from_vault']} 篇 | 双向冲突：{res['conflicts_detected']}\n"
                f"导出知识：{res['exported_knowledge']} | 记忆：{res['exported_memories']} | 项目：{res['exported_projects']}",
            )
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "同步失败", str(exc))

    def _allow_ai(self, subject: str) -> bool:
        return not self._embedded or night_confirm(
            self, "使用 AI 整理材料？",
            f"将把{subject}发送给已配置的 AI 服务，可能产生费用。请先核对是否包含敏感信息。",
            accept="继续整理",
        )

    def _process_inbox(self) -> None:
        if not self._allow_ai("收件箱中的待整理材料"):
            return
        try:
            res = self._bridge.process_vault_inbox(use_ai=True)
            QMessageBox.information(
                self,
                "Inbox 整理完成",
                f"扫描 {res['inbox_scanned']} 份，成功整理 {res['processed_count']} 份，失败 {res['failed_count']} 份。",
            )
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "整理失败", str(exc))

    def _ingest_text(self) -> None:
        title = self.inp_wiki_title.text().strip()
        text = self.inp_wiki_text.toPlainText().strip()
        if not text:
            QMessageBox.warning(self, "提示", "请输入待整理的文本材料")
            return
        if not self._allow_ai("本次填写的标题和正文"):
            return
        try:
            res = self._bridge.ingest_wiki_text(title=title or "快速整理笔记", text=text, use_ai=True)
            self.inp_wiki_title.clear()
            self.inp_wiki_text.clear()
            QMessageBox.information(
                self,
                "LLM Wiki 整理完成",
                f"知识标题：{res.knowledge.title}\n提取模式：{res.extraction_mode}\n"
                f"新建关系：{len(res.relations_created)} | 发现冲突：{len(res.conflicts_detected)}\n"
                f"本机笔记路径：{res.vault_note_path}",
            )
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "整理失败", str(exc))

    def _ingest_file(self) -> None:
        fpath, _ = QFileDialog.getOpenFileName(
            self,
            "选择导入 LLM Wiki 的材料文件",
            "",
            "支持文档 (*.md *.txt *.pdf *.docx *.pptx *.xlsx *.html *.json);;所有文件 (*.*)",
        )
        if not fpath or not self._allow_ai("所选文档的内容"):
            return
        try:
            res = self._bridge.ingest_wiki_file(fpath, use_ai=True)
            QMessageBox.information(
                self,
                "文件整理完成",
                f"已提取知识：《{res.knowledge.title}》（{res.extraction_mode}）\n路径：{res.vault_note_path}",
            )
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "文件导入失败", str(exc))

    def _gen_daily(self) -> None:
        try:
            rep = self._bridge.generate_daily_summary()
            QMessageBox.information(self, "每日总结已生成", f"已保存到本机笔记：{rep.vault_note_path}")
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "生成失败", str(exc))

    def _gen_weekly(self) -> None:
        try:
            rep = self._bridge.generate_weekly_review(days=7)
            QMessageBox.information(self, "每周复盘已生成", f"已保存到本机笔记：{rep.vault_note_path}")
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "生成失败", str(exc))

    def _toggle_selected_rule(self) -> None:
        row = self.rules_table.currentRow()
        if row < 0 or row >= len(self._rules):
            return
        rule = self._rules[row]
        try:
            self._bridge.toggle_automation_rule(rule.rule_id, not rule.enabled)
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "切换失败", str(exc))

    def _run_automation_tick(self) -> None:
        try:
            res = self._bridge.run_automation_tick(force_all=False)
            QMessageBox.information(
                self,
                "自动化巡检完成",
                f"已执行规则：{len(res['executed_rules'])} | 跳过：{len(res['skipped_rules'])} | 异常：{len(res['failed_rules'])}",
            )
            self.refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "执行失败", str(exc))
