"""Project Memory OS Windows 桌面端主窗口（MainWindow，方案 B1 · 温润笔记感）。

整合全部 15 大中文导航模块（5 组分组导航 + 线性 SVG 图标 + 系统运维折叠 + 待处理徽章），
并内置右下角无打断 Toast 轻提示与 Obsidian / Notion / D 盘加密备份低频自动调度器。
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.desktop.icons import load_brand_pixmap, load_icon
from app.desktop.nav_delegate import (
    NAV_ROLE_BADGE_COUNT,
    NAV_ROLE_BADGE_TONE,
    NAV_ROLE_GROUP,
    NAV_ROLE_ICON,
    NAV_ROLE_IS_GROUP_FIRST,
    NAV_ROLE_KEY,
    NavItemDelegate,
)
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.theme import APP_STYLESHEET
from app.desktop.tokens import ACTIVE_PALETTE
from app.desktop.views.agent_mcp import AgentMCPCenterView
from app.desktop.views.ai_providers import AIProvidersView
from app.desktop.views.assets import AssetsView
from app.desktop.views.backups import BackupCenterView
from app.desktop.views.dashboard import DashboardView
from app.desktop.views.github_sources import GitHubSourcesView
from app.desktop.views.knowledge import KnowledgeView
from app.desktop.views.knowledge_graph import KnowledgeGraphView
from app.desktop.views.memories import PersonalMemoryView
from app.desktop.views.notion_sync import NotionSyncView
from app.desktop.views.people import PeopleView
from app.desktop.views.projects import ProjectsView
from app.desktop.views.search import IntelligentSearchView
from app.desktop.views.settings import SystemSettingsView
from app.desktop.views.tasks import TaskCenterView
from app.desktop.widgets import StatusDot, Toast, notify, relative_time_short

# 15 项导航按 B1 5 组排序：日常 / 知识沉淀 / 项目与资产 / 数据接入 / 系统运维（默认折叠）
NAV_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("dashboard", "总览仪表盘", "系统总览、资产覆盖、自动同步与灾备健康度"),
    ("search", "智能检索", "自然语言与中文无空格组合词快速召回"),
    ("memories", "个人记忆中心", "Personal Knowledge Model（5 子模块 · A/B/C/D 可信度 · 溯源回滚）"),
    ("people", "人际关系表", "记录遇见的人：喜好、雷区、性格特点、工作协作偏好与互动时间线"),
    ("knowledge", "知识库管理", "结构化可复用知识、来源引用、适用条件与局限性沉淀"),
    ("graph", "知识图谱", "7 类有依据关系拓扑画布、冲突检测与 Obsidian Knowledge-Map"),
    ("projects", "项目管理", "跨项目记忆空间、目标进展、技术栈、关联资产与复盘"),
    ("assets", "资产库", "类型快捷筛选、高 DPI 预览、不可变版本历史与版本级验证"),
    ("github", "数据源与 GitHub", "本地只读目录注册扫描与 GitHub 仓库选择性分析"),
    ("notion", "Notion 同步", "受控双向同步、冲突检测与失败重试队列（绝非备份替代品）"),
    ("tasks", "任务中心", "持久化后台任务队列、进度追踪、重试取消与并发限流"),
    ("ai", "AI 模型与成本", "OpenAI / Gemini 官方路由、DPAPI 凭据、动态切换与预算硬限"),
    ("agents", "Agent 与 MCP", "MCP 39 工具状态、Obsidian Vault/LLM Wiki、每日每周复盘与自动化"),
    ("backups", "备份与恢复", "SQLite 在线一致热备、AES-256-GCM 加密校验与恢复点"),
    ("settings", "日志与系统设置", "路径诊断、实时脱敏运行日志、本地 API Token 与安全审计"),
)

NAV_GROUPS: dict[str, str] = {
    "dashboard": "日常",
    "search": "日常",
    "memories": "日常",
    "people": "日常",
    "knowledge": "知识沉淀",
    "graph": "知识沉淀",
    "projects": "项目与资产",
    "assets": "项目与资产",
    "github": "数据接入",
    "notion": "数据接入",
    "tasks": "系统运维",
    "ai": "系统运维",
    "agents": "系统运维",
    "backups": "系统运维",
    "settings": "系统运维",
}

_OPS_KEYS: frozenset[str] = frozenset({"tasks", "ai", "agents", "backups", "settings"})


class ProjectMemoryMainWindow(QMainWindow):
    """Project Memory OS 原生 PySide6 主窗体。"""

    def __init__(self, bridge: DesktopServiceBridge, *, enable_auto_refresh: bool = True) -> None:
        super().__init__()
        self._bridge = bridge
        self._key_to_index: dict[str, int] = {}
        self._views: dict[str, QWidget] = {}
        self._ops_expanded: bool = False

        self.setWindowTitle(f"{bridge.app_name} v{bridge.app_version} — 个人记忆与认知操作系统")
        self.resize(1380, 860)
        self.setMinimumSize(1080, 680)
        self.setStyleSheet(APP_STYLESHEET)

        brand_icon_pm = load_brand_pixmap(64, max(1.0, self.devicePixelRatioF()))
        if not brand_icon_pm.isNull():
            self.setWindowIcon(QIcon(brand_icon_pm))

        self._setup_ui()
        self.toast = Toast(self)
        self._setup_shortcuts()
        self._set_ops_expanded(False)
        self.navigate_to("dashboard")

        # 轻量定时刷新（仅在桌面交互模式启用，实时反映后台任务进度）
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(5000)
        self._refresh_timer.timeout.connect(self._auto_refresh_active_if_dynamic)

        # 低频自动同步与灾备巡检定时器（每 60 秒检查一次 Obsidian / Notion / D 盘备份到期规则）
        self._automation_timer = QTimer(self)
        self._automation_timer.setInterval(60000)
        self._automation_timer.timeout.connect(self._poll_auto_sync_and_backup)

        if enable_auto_refresh:
            self._refresh_timer.start()
            self._automation_timer.start()
            # 启动 8 秒后首轮温和巡检，不拖慢冷启动
            QTimer.singleShot(8000, self._poll_auto_sync_and_backup)

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        if hasattr(self, "toast"):
            self.toast.reposition()

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+R"), self, activated=self.refresh_current_view)
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.focus_global_search)

    def focus_global_search(self) -> None:
        self.navigate_to("search")
        search_view = self._views.get("search")
        if isinstance(search_view, IntelligentSearchView):
            search_view.inp_query.setFocus()
            search_view.inp_query.selectAll()

    def _setup_ui(self) -> None:
        dpr = max(1.0, self.devicePixelRatioF())
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # 左侧导航栏（B1：实色暖灰 + 5 组分组 + 1.5px 线性图标 + 纸白浮起选卡）
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(232)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(12, 16, 12, 12)
        sb_layout.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(4, 2, 4, 8)
        brand_row.setSpacing(10)
        logo_lbl = QLabel()
        logo_pm = load_brand_pixmap(28, dpr)
        if not logo_pm.isNull():
            logo_lbl.setPixmap(logo_pm)
        logo_lbl.setFixedSize(28, 28)

        brand_text = QVBoxLayout()
        brand_text.setContentsMargins(0, 0, 0, 0)
        brand_text.setSpacing(1)
        brand = QLabel("记忆星盘")
        brand.setObjectName("BrandTitle")
        sub = QLabel("个人认知操作系统")
        sub.setObjectName("BrandSubtitle")
        brand_text.addWidget(brand)
        brand_text.addWidget(sub)

        brand_row.addWidget(logo_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        brand_row.addLayout(brand_text, 1)
        sb_layout.addLayout(brand_row)

        self.nav_list = QListWidget()
        self.nav_list.setObjectName("NavList")
        self.nav_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav_list.setMouseTracking(True)
        self.nav_list.setItemDelegate(NavItemDelegate(self.nav_list))

        prev_group = ""
        for idx, (key, title, _desc) in enumerate(NAV_ITEMS):
            group = NAV_GROUPS.get(key, "")
            is_first = group != prev_group
            prev_group = group
            item = QListWidgetItem(title)
            item.setData(NAV_ROLE_KEY, key)
            # 系统运维组标题由独立的折叠按钮承载，避免隐藏行后标题消失
            item.setData(NAV_ROLE_GROUP, "" if key in _OPS_KEYS else group)
            item.setData(NAV_ROLE_IS_GROUP_FIRST, False if key in _OPS_KEYS else is_first)
            item.setData(NAV_ROLE_ICON, f"nav_{key}")
            item.setData(NAV_ROLE_BADGE_COUNT, 0)
            item.setData(NAV_ROLE_BADGE_TONE, "warn" if key == "notion" else "danger")
            self.nav_list.addItem(item)
            self._key_to_index[key] = idx
        self.nav_list.currentRowChanged.connect(self._on_nav_row_changed)
        sb_layout.addWidget(self.nav_list, 1)

        # 系统运维组折叠/展开切换按钮（保持 nav_list.count() == 15 且行号恒定）
        self.btn_ops_toggle = QPushButton("系统运维（5 项）· 展开")
        self.btn_ops_toggle.setObjectName("OpsToggleBtn")
        self.btn_ops_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        ops_icon = load_icon("nav_settings", ACTIVE_PALETTE.text_tertiary, 14, dpr)
        if not ops_icon.isNull():
            self.btn_ops_toggle.setIcon(ops_icon)
            self.btn_ops_toggle.setIconSize(QSize(14, 14))
        self.btn_ops_toggle.clicked.connect(lambda: self._set_ops_expanded(not self._ops_expanded))
        sb_layout.addWidget(self.btn_ops_toggle)

        footer = QFrame()
        footer.setObjectName("SidebarFooter")
        f_layout = QHBoxLayout(footer)
        f_layout.setContentsMargins(6, 10, 6, 2)
        f_layout.setSpacing(7)
        self._sidebar_dot = StatusDot("success", size=7, parent=footer)
        self._sidebar_status = QLabel("本地权威 · 原文件只读保护")
        self._sidebar_status.setObjectName("SidebarStatus")
        f_layout.addWidget(self._sidebar_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        f_layout.addWidget(self._sidebar_status, 1)
        sb_layout.addWidget(footer)
        main_layout.addWidget(sidebar)

        # 右侧主体：顶部栏 + 可见错误提示条 + 页面堆叠区
        right_wrap = QWidget()
        r_layout = QVBoxLayout(right_wrap)
        r_layout.setContentsMargins(0, 0, 0, 0)
        r_layout.setSpacing(0)

        topbar = QFrame()
        topbar.setObjectName("TopBar")
        topbar.setFixedHeight(56)
        tb_layout = QHBoxLayout(topbar)
        tb_layout.setContentsMargins(24, 0, 24, 0)
        tb_layout.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(1)
        self.lbl_page_title = QLabel("总览仪表盘")
        self.lbl_page_title.setObjectName("PageTitle")
        self.lbl_page_subtitle = QLabel("")
        self.lbl_page_subtitle.setObjectName("PageSubtitle")
        title_col.addStretch()
        title_col.addWidget(self.lbl_page_title)
        title_col.addWidget(self.lbl_page_subtitle)
        title_col.addStretch()

        self.btn_search_trigger = QPushButton("  搜索或跳转…        Ctrl+K")
        self.btn_search_trigger.setObjectName("SearchTrigger")
        self.btn_search_trigger.setFixedWidth(224)
        self.btn_search_trigger.setCursor(Qt.CursorShape.PointingHandCursor)
        search_icon = load_icon("search", ACTIVE_PALETTE.text_tertiary, 15, dpr)
        if not search_icon.isNull():
            self.btn_search_trigger.setIcon(search_icon)
            self.btn_search_trigger.setIconSize(QSize(15, 15))
        self.btn_search_trigger.clicked.connect(self.focus_global_search)

        self.btn_refresh = QPushButton("")
        self.btn_refresh.setObjectName("IconBtn")
        self.btn_refresh.setToolTip("刷新当前页（Ctrl+R）")
        self.btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_icon = load_icon("refresh", ACTIVE_PALETTE.text_secondary, 16, dpr)
        if not refresh_icon.isNull():
            self.btn_refresh.setIcon(refresh_icon)
            self.btn_refresh.setIconSize(QSize(16, 16))
        else:
            self.btn_refresh.setText("↻")
        self.btn_refresh.clicked.connect(self._on_manual_refresh)

        tb_layout.addLayout(title_col, 1)
        tb_layout.addWidget(self.btn_search_trigger)
        tb_layout.addWidget(self.btn_refresh)
        r_layout.addWidget(topbar)

        # 显式可见错误横幅（遵循 M6 验收标准：Errors are visible）
        self.error_banner = QFrame()
        self.error_banner.setObjectName("ErrorBanner")
        self.error_banner.setVisible(False)
        eb_layout = QHBoxLayout(self.error_banner)
        eb_layout.setContentsMargins(16, 10, 16, 10)
        self.lbl_error = QLabel("")
        self.lbl_error.setWordWrap(True)
        self.lbl_error.setObjectName("ErrorText")
        btn_dismiss = QPushButton("关闭提示")
        btn_dismiss.clicked.connect(self.clear_error)
        eb_layout.addWidget(self.lbl_error, 1)
        eb_layout.addWidget(btn_dismiss)

        eb_container = QWidget()
        eb_c_layout = QVBoxLayout(eb_container)
        eb_c_layout.setContentsMargins(24, 12, 24, 0)
        eb_c_layout.setSpacing(0)
        eb_c_layout.addWidget(self.error_banner)
        self._error_container = eb_container
        self._error_container.setVisible(False)
        r_layout.addWidget(eb_container)

        # 15 大功能页面堆叠区
        self.stack = QStackedWidget()
        self._views["dashboard"] = DashboardView(
            self._bridge,
            on_navigate=self.navigate_to,
            on_quick_memory=self._quick_create_memory,
            on_quick_person=self._quick_create_person,
            on_quick_import_asset=self._quick_import_asset,
            on_open_unverified_assets=self._open_unverified_assets,
            on_job_submitted=self._on_background_job_submitted,
        )
        self._views["search"] = IntelligentSearchView(
            self._bridge, on_open_asset=self.open_asset_in_library
        )
        self._views["memories"] = PersonalMemoryView(self._bridge)
        self._views["people"] = PeopleView(self._bridge)
        self._views["knowledge"] = KnowledgeView(self._bridge)
        self._views["graph"] = KnowledgeGraphView(self._bridge)
        self._views["projects"] = ProjectsView(self._bridge)
        self._views["assets"] = AssetsView(self._bridge)
        self._views["github"] = GitHubSourcesView(
            self._bridge, on_job_submitted=self._on_background_job_submitted
        )
        self._views["notion"] = NotionSyncView(
            self._bridge, on_job_submitted=self._on_background_job_submitted
        )
        self._views["tasks"] = TaskCenterView(self._bridge)
        self._views["ai"] = AIProvidersView(self._bridge)
        self._views["agents"] = AgentMCPCenterView(self._bridge)
        self._views["backups"] = BackupCenterView(
            self._bridge, on_job_submitted=self._on_background_job_submitted
        )
        self._views["settings"] = SystemSettingsView(self._bridge)

        for key, _title, _desc in NAV_ITEMS:
            self.stack.addWidget(self._views[key])
        r_layout.addWidget(self.stack, 1)
        main_layout.addWidget(right_wrap, 1)

        self.statusBar().showMessage("就绪 — 所有操作均通过应用服务接口安全执行，不直接修改数据库表")

    @property
    def views(self) -> dict[str, QWidget]:
        return self._views

    def _set_ops_expanded(self, expanded: bool) -> None:
        self._ops_expanded = expanded
        for key in _OPS_KEYS:
            row = self._key_to_index.get(key)
            if row is not None:
                self.nav_list.setRowHidden(row, not expanded)
        state_txt = "收起" if expanded else "展开"
        self.btn_ops_toggle.setText(f"系统运维（5 项）· {state_txt}")

    def _quick_create_memory(self) -> None:
        self.navigate_to("memories")
        mem_view = self._views.get("memories")
        if hasattr(mem_view, "open_create_dialog"):
            mem_view.open_create_dialog()

    def _quick_create_person(self) -> None:
        self.navigate_to("people")
        ppl_view = self._views.get("people")
        if hasattr(ppl_view, "open_create_dialog"):
            ppl_view.open_create_dialog()

    def _quick_import_asset(self) -> None:
        self.navigate_to("assets")
        assets_view = self._views.get("assets")
        if hasattr(assets_view, "open_import_dialog"):
            assets_view.open_import_dialog()

    def _open_unverified_assets(self) -> None:
        self.navigate_to("assets")
        assets_view = self._views.get("assets")
        if hasattr(assets_view, "filter_unverified"):
            assets_view.filter_unverified()

    def show_visible_error(self, message: str) -> None:
        self.lbl_error.setText(f"发生错误：{message}")
        self._error_container.setVisible(True)
        self.error_banner.setVisible(True)
        self._sidebar_dot.set_tone("danger")
        self.statusBar().showMessage(f"错误：{message}", 8000)

    def clear_error(self) -> None:
        self.error_banner.setVisible(False)
        self._error_container.setVisible(False)
        self.lbl_error.setText("")
        self._sidebar_dot.set_tone("success")

    def navigate_to(self, key: str) -> None:
        idx = self._key_to_index.get(key)
        if idx is None:
            return
        if key in _OPS_KEYS and not self._ops_expanded:
            self._set_ops_expanded(True)
        if self.nav_list.currentRow() != idx:
            self.nav_list.setCurrentRow(idx)
        else:
            self._on_nav_row_changed(idx)

    def open_asset_in_library(self, asset_id: str) -> None:
        self.navigate_to("assets")
        assets_view = self._views["assets"]
        if isinstance(assets_view, AssetsView):
            assets_view.select_asset_by_id(asset_id)

    def _on_nav_row_changed(self, row: int) -> None:
        if row < 0 or row >= len(NAV_ITEMS):
            return
        key, title, desc = NAV_ITEMS[row]
        self.lbl_page_title.setText(title)
        self.lbl_page_subtitle.setText(desc)
        self.stack.setCurrentIndex(row)
        self.refresh_current_view()

    def _on_manual_refresh(self) -> None:
        self.refresh_current_view()
        row = self.stack.currentIndex()
        if 0 <= row < len(NAV_ITEMS):
            notify(self, f"已刷新：{NAV_ITEMS[row][1]}")

    def _refresh_sidebar_indicators(self) -> None:
        try:
            badges = self._bridge.get_sidebar_badges()
        except Exception:  # noqa: BLE001
            return
        for key in ("memories", "notion"):
            idx = self._key_to_index.get(key)
            if idx is not None:
                item = self.nav_list.item(idx)
                if item is not None:
                    item.setData(NAV_ROLE_BADGE_COUNT, int(badges.get(key, 0)))
        self.nav_list.viewport().update()

        if not self.error_banner.isVisible():
            if badges.get("has_backup"):
                rel = relative_time_short(badges.get("last_backup_at"))
                self._sidebar_dot.set_tone("success")
                self._sidebar_status.setText(f"本地权威 · 备份 {rel}")
            else:
                self._sidebar_dot.set_tone("warn")
                self._sidebar_status.setText("本地权威 · 尚未备份")

    def refresh_current_view(self) -> None:
        row = self.stack.currentIndex()
        if row < 0 or row >= len(NAV_ITEMS):
            return
        key = NAV_ITEMS[row][0]
        view = self._views[key]
        try:
            if hasattr(view, "refresh_data"):
                view.refresh_data()
            self.clear_error()
            self._refresh_sidebar_indicators()
            self.statusBar().showMessage(f"已刷新：{NAV_ITEMS[row][1]}", 3000)
        except Exception as exc:  # noqa: BLE001
            self.show_visible_error(str(exc))

    def _on_background_job_submitted(self) -> None:
        self.statusBar().showMessage("后台任务已提交，可在「任务中心」查看实时进度", 5000)

    def _auto_refresh_active_if_dynamic(self) -> None:
        row = self.stack.currentIndex()
        if row < 0 or row >= len(NAV_ITEMS):
            return
        key = NAV_ITEMS[row][0]
        if key in ("dashboard", "tasks", "backups", "notion"):
            self.refresh_current_view()

    def _poll_auto_sync_and_backup(self) -> None:
        """定时轮询 Obsidian / Notion / D 盘加密备份到期规则并异步提交后台队列。"""
        try:
            rep = self._bridge.poll_due_sync_and_backup()
            executed = rep.get("executed_rules") or []
            failed = rep.get("failed_rules") or {}
            if executed:
                notify(self, f"自动守护已触发 {len(executed)} 项后台同步/备份任务", tone="info")
                if self.stack.currentIndex() == self._key_to_index.get("dashboard"):
                    self.refresh_current_view()
            if failed:
                first_err = next(iter(failed.values()))
                self.show_visible_error(f"自动同步/备份巡检异常：{first_err}")
        except Exception as exc:  # noqa: BLE001
            self.show_visible_error(f"自动调度轮询异常：{exc}")
