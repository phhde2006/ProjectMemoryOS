"""把需要本机文件、凭据和高级筛选的工具嵌进工作台内容区。"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout,
)

from app.desktop.icons import icon_path_for_qss
from app.desktop.night_dialog import _display_font, _font


TITLES = {
    "search": "智能检索", "github": "数据源与 GitHub", "assets": "素材管理",
    "settings": "系统管理", "ai": "AI 服务与凭据", "graph": "关系分析",
    "agents": "协作工具", "tasks": "任务详情",
}

_STYLE = """
QFrame#WorkbenchTool, QScrollArea, QScrollArea > QWidget > QWidget {background:#03060e;border:0;}
QWidget {color:#e6effd;
    selection-background-color:#235887; selection-color:#f4f7ff;}
QDialog, QMenu, QFrame#Card, QFrame#MetricCard, QFrame#NoticeBanner, QFrame#PreviewBox {
    background:#0a1220; border:1px solid #1b2c47; border-radius:8px;}
QLabel {color:#b1c0d6; background:transparent; border:0;}
QLabel#ToolTitle {color:#f4f7ff;}
QLabel#SectionTitle, QLabel#MetricTitle {font-size:15px; color:#e6effd; font-weight:600;}
QLabel#MetricValue {font-size:23px; font-weight:600; color:#78baff;}
QLabel#MetricHint, QLabel#MutedText {font-size:13px; color:#9daec8;}
QLabel#WarnText {color:#e7c68c;}
QPushButton, QToolButton {background:#0a1220; border:1px solid #2a4166; border-radius:6px;
    padding:7px 13px; min-height:20px; color:#e6effd;}
QPushButton:hover, QToolButton:hover {background:#14243d; border-color:#5686bb;}
QPushButton[primary="true"] {background:#78baff; color:#051226; border-color:#78baff; font-weight:600;}
QPushButton[primary="true"]:hover {background:#a4ceff;}
QPushButton[danger="true"] {color:#ff9f9b; border-color:#693f50;}
QPushButton:disabled, QToolButton:disabled {background:#0d1626; color:#687a95; border-color:#1b2c47;}
QPushButton:focus, QLineEdit:focus, QComboBox:focus, QTextEdit:focus {border-color:#78baff;}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QTextEdit, QPlainTextEdit,
QAbstractItemView, QGraphicsView {
    background:#070d19; alternate-background-color:#0a1220; border:1px solid #1b2c47;
    border-radius:6px; padding:5px 8px; gridline-color:#1b2c47; color:#e6effd;}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {min-height:24px;}
QComboBox {padding-right:32px;}
QComboBox:enabled:hover {border-color:#456990;}
QComboBox:focus, QComboBox:on {border-color:#78baff;}
QComboBox:disabled {color:#8194ae; background:#0b1422;}
QComboBox::drop-down {subcontrol-origin:padding; subcontrol-position:center right;
    width:30px; border:0; background:transparent;}
QComboBox::down-arrow {image:url("__chevron_ice__"); width:16px; height:16px;}
QComboBox QAbstractItemView {background:#0e1829; selection-background-color:#1e3c5f;
    border:1px solid #2a4566; border-radius:7px; padding:5px; outline:0;}
QComboBox QAbstractItemView::item {padding:7px 10px; border-radius:5px; min-height:20px;}
QComboBox QAbstractItemView::item:selected {background:#1e3c5f; color:#f4f7ff;}
QComboBox QAbstractItemView::item:disabled {color:#8091ab;}
QCheckBox {background:transparent; color:#c7d7ec; spacing:9px; min-height:22px;}
QCheckBox:enabled:hover {color:#f4f7ff;}
QCheckBox:disabled {color:#8094af;}
QCheckBox:disabled:checked {color:#b6cce7;}
QCheckBox::indicator {
    width:16px; height:16px; border:1px solid #526d90; border-radius:5px; background:#081222;}
QCheckBox::indicator:checked {
    border-color:#70b8fe; background:#173a5e; image:url("__check_ice__");}
QCheckBox::indicator:enabled:hover {background:#193d63; border-color:#9bcfff;}
QCheckBox::indicator:enabled:pressed {background:#0b2540;}
QCheckBox::indicator:focus {width:14px; height:14px; border:2px solid #b7e5ff;}
QCheckBox::indicator:disabled {border-color:#2c435f; background:#0b1525;}
QCheckBox::indicator:disabled:checked {border-color:#446788; background:#18304b;}
QAbstractItemView::item:selected {background:#183451; color:#f4f7ff;}
QHeaderView, QHeaderView::section, QTableCornerButton::section {
    background:#101c30; color:#9fb2ce; padding:6px; border:none; border-bottom:1px solid #2a4166;}
QTabWidget::pane {background:#0a1220; border:1px solid #1b2c47; border-radius:7px;}
QTabBar::tab {background:#03060e; color:#9fb2ce; border:0; padding:10px 16px; border-bottom:2px solid transparent;}
QTabBar::tab:selected {color:#f4f7ff; border-bottom-color:#78baff;}
QTabBar::tab:hover {color:#78baff;}
QGroupBox {border:1px solid #1b2c47; border-radius:8px; margin-top:12px; padding-top:12px;}
QGroupBox::title {subcontrol-origin:margin; left:14px; padding:0 5px;}
QScrollBar {background:#070d19; border:0;}
QScrollBar:vertical {width:10px;}
QScrollBar:horizontal {height:10px;}
QScrollBar::handle {background:#2a4166; min-height:28px; min-width:28px; border-radius:4px;}
QScrollBar::add-line, QScrollBar::sub-line {height:0; width:0;}
QScrollBar::add-page, QScrollBar::sub-page {background:transparent;}
QSplitter::handle {background:#1b2c47;}
QToolTip {color:#e6effd; background:#101c30; border:1px solid #2a4166; padding:5px;}
""".replace("__check_ice__", icon_path_for_qss("check_ice.svg")).replace(
    "__chevron_ice__", icon_path_for_qss("chevron_ice.svg"))


def style_tool_dialog(dialog):
    dialog.setStyleSheet(_STYLE)
    dialog.setFont(_font(14))


class ToolPanel(QFrame):
    leave = Signal()
    search_requested = Signal()

    def __init__(self, window, area):
        super().__init__(window)
        self.setObjectName("WorkbenchTool")
        from app.desktop.service_bridge import DesktopServiceBridge

        self.setFont(_font(14))
        self.setStyleSheet(_STYLE)
        self.area = area
        self.bridge = DesktopServiceBridge(window.runtime)
        self.title = QLabel(TITLES[area])
        self.title.setObjectName("ToolTitle")
        self.title.setFont(_display_font(26))
        self.exit_button = QPushButton("返回")
        self.exit_button.setToolTip("返回当前页面  ·  Esc")
        self.exit_button.clicked.connect(self.leave)
        reload_button = QPushButton("刷新")
        reload_button.clicked.connect(self.refresh_view)
        header = QHBoxLayout()
        header.setSpacing(16)
        header.setContentsMargins(24, 20, 24, 0)
        header.addWidget(self.exit_button)
        header.addWidget(self.title, 1)
        header.addWidget(reload_button)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        box.addLayout(header)
        box.addWidget(self.scroll, 1)
        for key, slot in (("Escape", self.leave), ("Alt+Left", self.leave), ("Ctrl+K", self.search_requested)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(slot)
        self.setAccessibleName(TITLES[area])
        self.reposition()

    def reposition(self):
        # 同 ui.css 的侧栏断点及顶栏高度。使用 Qt 逻辑像素，与系统缩放保持一致。
        window = self.parentWidget()
        left, top = window.tool_origin or (184 if window.width() >= 1400 else 56, 56)
        self.setGeometry(left, top, window.width() - left, window.height() - top)

    def _make_view(self, area):
        if area == "search":
            from app.desktop.views.search import IntelligentSearchView
            return IntelligentSearchView(self.bridge, on_open_asset=self.open_asset)
        if area == "github":
            from app.desktop.views.github_sources import GitHubSourcesView
            return GitHubSourcesView(self.bridge, on_job_submitted=self.refresh_view)
        if area == "assets":
            from app.desktop.views.assets import AssetsView
            return AssetsView(self.bridge)
        if area == "ai":
            from app.desktop.views.ai_providers import AIProvidersView
            return AIProvidersView(self.bridge, embedded=True)
        if area == "settings":
            from app.desktop.views.settings import SystemSettingsView
            return SystemSettingsView(self.bridge, embedded=True)
        if area == "agents":
            from app.desktop.views.agent_mcp import AgentMCPCenterView
            return AgentMCPCenterView(self.bridge, embedded=True)
        if area == "graph":
            from app.desktop.views.knowledge_graph import KnowledgeGraphView
            return KnowledgeGraphView(self.bridge, embedded=True)
        if area == "tasks":
            from app.desktop.views.tasks import TaskCenterView
            return TaskCenterView(self.bridge, embedded=True)
        raise ValueError("未知工具")

    def attach(self, area):
        view = self._make_view(area)
        previous = self.scroll.takeWidget()
        if previous is not None:
            previous.hide()
            previous.deleteLater()
        self.area = area
        self.title.setText(TITLES[area])
        self.setAccessibleName(TITLES[area])
        self.scroll.setWidget(view)
        self.refresh_view()
        self.show()
        self.raise_()
        self.exit_button.setFocus()

    def refresh_view(self):
        view = self.scroll.widget()
        if view is not None:
            if self.area == "search":
                view.run_search()
            else:
                view.refresh_data()

    def open_asset(self, asset_id):
        self.attach("assets")
        self.scroll.widget().select_asset_by_id(asset_id, force_reload=True)

    def discard(self):
        self.hide()
        for box in self.findChildren(QDialog):
            if box.isVisible():
                box.reject()
        self.deleteLater()
