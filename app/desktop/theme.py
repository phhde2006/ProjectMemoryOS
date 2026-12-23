"""Project Memory OS Windows 桌面端视觉主题与样式表（PySide6 QSS）。

视觉风格定位（方案 B · 暖灰纸感工作站）：
- 温润纸感暖灰底（#F5F3EF）+ 实色暖灰侧栏（#EDEAE4）+ 纸白浮起选中态（#FFFDF9）
- 克制墨蓝主色（#2F4A8A），KPI 与语义仅通过低饱和小色点/徽章表达，去彩虹化、去 AI 赛博味
- 长时间阅读个人记忆、人物档案与中文元数据不疲劳
"""

from __future__ import annotations

from app.desktop.icons import icon_path_for_qss
from app.desktop.tokens import ACTIVE_PALETTE, FONT_BODY, FONT_DISPLAY, Palette


def build_stylesheet(p: Palette = ACTIVE_PALETTE) -> str:
    """根据给定 Palette 生成完整桌面端 QSS 样式表。"""
    check_url = icon_path_for_qss("check_white.svg")
    chevron_url = icon_path_for_qss("chevron_down.svg")

    return f"""
QMainWindow, QDialog, QWidget {{
    background-color: {p.bg_app};
    color: {p.text_primary};
    font-family: {FONT_BODY};
    font-size: 13px;
}}

QLabel, QSplitter, QStackedWidget, QTabWidget, QTabBar {{
    background-color: transparent;
}}

QAbstractScrollArea::corner {{
    background-color: transparent;
}}

QLabel#MutedText {{
    color: {p.text_secondary};
    font-size: 12px;
    background-color: transparent;
}}

QLabel#BodyText {{
    color: {p.text_secondary};
    font-size: 13px;
    background-color: transparent;
}}

QLabel#WarnText {{
    color: {p.warn};
    background-color: transparent;
}}

QLabel#ErrorText {{
    color: {p.danger_ink};
    background-color: transparent;
}}

QLabel#AccentText {{
    color: {p.success_ink};
    font-weight: 600;
    background-color: transparent;
}}

QLabel#StrongText {{
    color: {p.text_primary};
    font-weight: 600;
    background-color: transparent;
}}

QLabel#DetailTitle {{
    font-size: 16px;
    font-weight: 600;
    color: {p.text_primary};
    background-color: transparent;
}}

/* 左侧导航栏（实色暖灰 + 纸白浮起选中卡） */
QFrame#Sidebar {{
    background-color: {p.bg_sidebar};
    border-right: 1px solid {p.border};
}}

QLabel#BrandTitle {{
    color: {p.brand_ink};
    font-size: 15px;
    font-weight: 600;
    background-color: transparent;
}}

QLabel#BrandSubtitle {{
    color: {p.text_tertiary};
    font-size: 11px;
    background-color: transparent;
}}

QLabel#SidebarStatus {{
    color: {p.text_secondary};
    font-size: 11px;
    background-color: transparent;
}}

QFrame#SidebarFooter {{
    background-color: transparent;
    border-top: 1px solid {p.border};
}}

QPushButton#OpsToggleBtn {{
    background-color: transparent;
    color: {p.text_tertiary};
    border: none;
    border-top: 1px solid {p.border};
    border-radius: 0px;
    padding: 8px 10px 4px 10px;
    text-align: left;
    font-size: 11px;
    font-weight: 600;
}}

QPushButton#OpsToggleBtn:hover {{
    color: {p.text_primary};
    background-color: {p.nav_hover_bg};
    border-radius: 6px;
}}

QListWidget#NavList {{
    background-color: transparent;
    border: none;
    outline: none;
    padding: 2px 0;
}}

QListWidget#NavList::item {{
    color: {p.text_secondary};
    padding: 0;
    margin: 0;
    border: none;
    background-color: transparent;
}}

QLabel#GreetingTitle {{
    font-size: 15px;
    font-weight: 600;
    color: {p.text_primary};
    background-color: transparent;
}}

QFrame#StatStrip {{
    background-color: {p.bg_card};
    border: 1px solid {p.border};
    border-radius: {p.radius_control}px;
}}

QFrame#SegmentedBar {{
    background-color: {p.bg_subtle};
    border-radius: {p.radius_control}px;
}}

QPushButton[segmented="true"] {{
    background-color: transparent;
    color: {p.text_secondary};
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 3px 11px;
    min-height: 18px;
    font-size: 12px;
    font-weight: 500;
}}

QPushButton[segmented="true"]:hover {{
    color: {p.text_primary};
}}

QPushButton[segmented="true"]:checked {{
    background-color: {p.bg_card};
    color: {p.text_primary};
    border: 1px solid {p.border};
    font-weight: 600;
}}

QPushButton[chip="true"] {{
    background-color: {p.bg_card};
    color: {p.text_secondary};
    border: 1px solid {p.border};
    border-radius: 13px;
    padding: 3px 11px;
    min-height: 18px;
    font-size: 12px;
    font-weight: 400;
}}

QPushButton[chip="true"]:hover {{
    border-color: {p.border_strong};
    color: {p.text_primary};
}}

QPushButton[chip="true"]:checked {{
    background-color: {p.primary_soft};
    color: {p.primary_ink};
    border: 1px solid {p.primary_disabled};
    font-weight: 600;
}}

QPushButton[linkBtn="true"] {{
    background-color: transparent;
    color: {p.primary};
    border: none;
    padding: 2px 6px;
    min-height: 18px;
    font-size: 12px;
    font-weight: 600;
}}

QPushButton[linkBtn="true"]:hover {{
    color: {p.primary_hover};
    text-decoration: underline;
}}

QFrame#AutoSyncRow {{
    background-color: {p.bg_table_alt};
    border: 1px solid {p.border};
    border-radius: {p.radius_control}px;
}}

QFrame#ToastFrame {{
    background-color: {p.tooltip_bg};
    border: none;
    border-radius: 9px;
}}

QLabel#ToastText {{
    color: {p.tooltip_fg};
    font-size: 12px;
    font-weight: 500;
    background-color: transparent;
}}

QProgressBar[tone="success"]::chunk {{
    background-color: {p.success};
    border-radius: 3px;
}}

/* 顶部工具栏 */
QFrame#TopBar {{
    background-color: {p.bg_topbar};
    border-bottom: 1px solid {p.border};
}}

QLabel#PageTitle {{
    font-size: 17px;
    font-weight: 600;
    color: {p.text_primary};
    background-color: transparent;
}}

QLabel#PageSubtitle {{
    font-size: 11px;
    color: {p.text_secondary};
    background-color: transparent;
}}

QPushButton#SearchTrigger {{
    background-color: {p.bg_subtle};
    color: {p.text_tertiary};
    border: 1px solid {p.border};
    border-radius: {p.radius_control}px;
    padding: 0 12px;
    min-height: 32px;
    max-height: 32px;
    text-align: left;
    font-weight: 400;
}}

QPushButton#SearchTrigger:hover {{
    background-color: {p.bg_card};
    border-color: {p.border_strong};
    color: {p.text_secondary};
}}

QPushButton#IconBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: {p.radius_control}px;
    min-width: 32px;
    max-width: 32px;
    min-height: 32px;
    max-height: 32px;
    padding: 0;
}}

QPushButton#IconBtn:hover {{
    background-color: {p.bg_subtle};
    border-color: {p.border};
}}

QPushButton#IconBtn:pressed {{
    background-color: {p.border};
}}

/* 卡片容器（底边加深 1 级模拟纸面投影） */
QFrame#Card, QFrame#MetricCard {{
    background-color: {p.bg_card};
    border: 1px solid {p.border};
    border-bottom-color: {p.border_bottom};
    border-radius: {p.radius_card}px;
}}

QFrame#SubCard {{
    background-color: {p.bg_subtle};
    border: 1px solid {p.border};
    border-radius: {p.radius_control}px;
}}

QFrame#MetricCard:hover {{
    border-color: {p.border_strong};
}}

QLabel#MetricValue {{
    font-family: {FONT_DISPLAY};
    font-size: 26px;
    font-weight: 600;
    color: {p.text_primary};
    background-color: transparent;
}}

QLabel#MetricTitle {{
    font-size: 12px;
    color: {p.text_secondary};
    font-weight: 600;
    background-color: transparent;
}}

QLabel#MetricHint {{
    font-size: 11px;
    color: {p.text_tertiary};
    background-color: transparent;
}}

QLabel#SectionTitle {{
    font-size: 14px;
    font-weight: 600;
    color: {p.text_primary};
    background-color: transparent;
}}

/* 按钮体系 */
QPushButton {{
    background-color: {p.bg_card};
    color: {p.text_primary};
    border: 1px solid {p.border_strong};
    border-radius: {p.radius_control}px;
    padding: 6px 14px;
    min-height: 20px;
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: {p.bg_hover};
    border-color: {p.text_tertiary};
}}

QPushButton:pressed {{
    background-color: {p.bg_subtle};
}}

QPushButton:disabled {{
    color: {p.text_tertiary};
    background-color: {p.bg_subtle};
    border-color: {p.border};
}}

QPushButton[primary="true"] {{
    background-color: {p.primary};
    color: #FFFFFF;
    border: 1px solid {p.primary};
    padding: 6px 16px;
    font-weight: 600;
}}

QPushButton[primary="true"]:hover {{
    background-color: {p.primary_hover};
    border-color: {p.primary_hover};
}}

QPushButton[primary="true"]:pressed {{
    background-color: {p.primary_pressed};
}}

QPushButton[primary="true"]:disabled {{
    color: #FFFFFF;
    background-color: {p.primary_disabled};
    border-color: {p.primary_disabled};
}}

QPushButton[danger="true"] {{
    background-color: {p.danger_bg};
    color: {p.danger_ink};
    border: 1px solid {p.danger_border};
}}

QPushButton[danger="true"]:hover {{
    background-color: {p.danger_border};
}}

/* 输入框与下拉框 */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QPlainTextEdit {{
    background-color: {p.bg_card};
    color: {p.text_primary};
    border: 1px solid {p.border_strong};
    border-radius: {p.radius_control}px;
    padding: 6px 10px;
    selection-background-color: {p.primary_soft};
    selection-color: {p.primary_ink};
}}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QTextEdit:focus, QPlainTextEdit:focus {{
    border: 1px solid {p.primary};
    background-color: {p.bg_card};
}}

QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled,
QTextEdit:disabled, QPlainTextEdit:disabled {{
    color: {p.text_tertiary};
    background-color: {p.bg_subtle};
    border-color: {p.border};
}}

QComboBox {{
    padding-right: 28px;
}}

QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border: none;
}}

QComboBox::down-arrow {{
    image: url("{chevron_url}");
    width: 12px;
    height: 12px;
}}

QComboBox QAbstractItemView {{
    background-color: {p.bg_card};
    color: {p.text_primary};
    border: 1px solid {p.border};
    border-radius: {p.radius_control}px;
    padding: 4px;
    selection-background-color: {p.primary_soft};
    selection-color: {p.primary_ink};
    outline: none;
}}

/* 复选框 */
QCheckBox {{
    spacing: 8px;
    background-color: transparent;
    color: {p.text_secondary};
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border: 1px solid {p.text_tertiary};
    border-radius: 4px;
    background-color: {p.bg_card};
}}

QCheckBox::indicator:hover {{
    border-color: {p.primary};
}}

QCheckBox::indicator:checked {{
    background-color: {p.primary};
    border-color: {p.primary};
    image: url("{check_url}");
}}

/* 富文本与列表 */
QTextBrowser {{
    background-color: {p.bg_card};
    color: {p.text_primary};
    border: 1px solid {p.border};
    border-radius: {p.radius_control}px;
    padding: 8px 10px;
}}

QTextBrowser#SubtleBrowser {{
    background-color: {p.bg_table_alt};
    border: 1px solid {p.border};
    border-radius: {p.radius_control}px;
    padding: 6px 8px;
}}

QListWidget {{
    background-color: {p.bg_card};
    color: {p.text_primary};
    border: 1px solid {p.border};
    border-radius: {p.radius_control}px;
    padding: 4px;
    outline: none;
}}

QListWidget::item {{
    padding: 5px 8px;
    border-radius: 6px;
}}

QListWidget::item:selected {{
    background-color: {p.primary_soft};
    color: {p.primary_ink};
}}

/* 表格（去竖线，保留柔和行分隔） */
QTableWidget {{
    background-color: {p.bg_card};
    border: 1px solid {p.border};
    border-radius: {p.radius_table}px;
    gridline-color: transparent;
    alternate-background-color: {p.bg_table_alt};
    selection-background-color: {p.primary_soft};
    selection-color: {p.primary_ink};
    outline: none;
}}

QTableWidget::item {{
    padding: 0 10px;
    border-bottom: 1px solid {p.bg_subtle};
}}

QTableWidget::item:selected {{
    background-color: {p.primary_soft};
    color: {p.primary_ink};
}}

QHeaderView::section {{
    background-color: {p.bg_card};
    color: {p.text_secondary};
    font-size: 12px;
    font-weight: 600;
    padding: 8px 10px;
    border: none;
    border-bottom: 1px solid {p.border};
}}

QTableCornerButton::section {{
    background-color: {p.bg_card};
    border: none;
    border-bottom: 1px solid {p.border};
}}

/* Tab 页签（下划线式） */
QTabWidget::pane {{
    border: none;
    border-top: 1px solid {p.border};
    background-color: transparent;
    padding-top: 8px;
}}

QTabWidget::pane > QWidget {{
    background-color: transparent;
}}

QTabBar::tab {{
    background-color: transparent;
    color: {p.text_secondary};
    padding: 8px 2px;
    margin-right: 20px;
    border: none;
    border-bottom: 2px solid transparent;
}}

QTabBar::tab:hover {{
    color: {p.text_primary};
}}

QTabBar::tab:selected {{
    color: {p.primary};
    border-bottom: 2px solid {p.primary};
    font-weight: 600;
}}

/* 分割条 */
QSplitter::handle:horizontal {{
    width: 10px;
    background: qlineargradient(
        x1:0, y1:0, x2:1, y2:0,
        stop:0 transparent, stop:0.44 transparent,
        stop:0.45 {p.border}, stop:0.55 {p.border},
        stop:0.56 transparent, stop:1 transparent
    );
}}

QSplitter::handle:horizontal:hover {{
    background: qlineargradient(
        x1:0, y1:0, x2:1, y2:0,
        stop:0 transparent, stop:0.39 transparent,
        stop:0.40 {p.primary}, stop:0.60 {p.primary},
        stop:0.61 transparent, stop:1 transparent
    );
}}

QSplitter::handle:vertical {{
    height: 10px;
    background: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 transparent, stop:0.44 transparent,
        stop:0.45 {p.border}, stop:0.55 {p.border},
        stop:0.56 transparent, stop:1 transparent
    );
}}

/* 滚动条 */
QScrollBar:vertical {{
    background-color: transparent;
    width: 10px;
    margin: 2px 0;
}}

QScrollBar::handle:vertical {{
    background-color: {p.scroll_handle};
    border-radius: 3px;
    min-height: 32px;
    margin: 0 2px;
}}

QScrollBar::handle:vertical:hover {{
    background-color: {p.scroll_handle_hover};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background-color: transparent;
}}

QScrollBar:horizontal {{
    background-color: transparent;
    height: 10px;
    margin: 0 2px;
}}

QScrollBar::handle:horizontal {{
    background-color: {p.scroll_handle};
    border-radius: 3px;
    min-width: 32px;
    margin: 2px 0;
}}

QScrollBar::handle:horizontal:hover {{
    background-color: {p.scroll_handle_hover};
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background-color: transparent;
}}

/* 徽章 / 进度条 / 提示 / 菜单 */
QLabel#Badge {{
    border-radius: 10px;
    padding: 1px 8px;
    font-size: 11px;
    font-weight: 600;
}}

QLabel#Badge[tone="success"] {{ background-color: {p.success_bg}; color: {p.success_ink}; }}
QLabel#Badge[tone="warn"]    {{ background-color: {p.warn_bg}; color: {p.warn}; }}
QLabel#Badge[tone="danger"]  {{ background-color: {p.danger_bg}; color: {p.danger_ink}; }}
QLabel#Badge[tone="info"]    {{ background-color: {p.primary_soft}; color: {p.primary_ink}; }}
QLabel#Badge[tone="neutral"] {{ background-color: {p.bg_subtle}; color: {p.text_secondary}; }}

QProgressBar {{
    background-color: {p.bg_subtle};
    border: none;
    border-radius: 3px;
    max-height: 6px;
    text-align: center;
    color: transparent;
}}

QProgressBar::chunk {{
    background-color: {p.primary};
    border-radius: 3px;
}}

QToolTip {{
    background-color: {p.tooltip_bg};
    color: {p.tooltip_fg};
    border: none;
    border-radius: 6px;
    padding: 6px 8px;
    font-size: 12px;
}}

QMenu {{
    background-color: {p.bg_card};
    border: 1px solid {p.border};
    border-radius: {p.radius_card}px;
    padding: 6px;
}}

QMenu::item {{
    padding: 7px 14px;
    border-radius: 6px;
    color: {p.text_primary};
}}

QMenu::item:selected {{
    background-color: {p.bg_subtle};
}}

QMenu::separator {{
    height: 1px;
    background-color: {p.border};
    margin: 4px 6px;
}}

/* 预览容器与警示条 */
QFrame#PreviewBox {{
    background-color: {p.bg_table_alt};
    border: 1px solid {p.border};
    border-radius: {p.radius_card}px;
}}

QFrame#NoticeBanner {{
    background-color: {p.warn_bg};
    border: 1px solid {p.warn_border};
    border-radius: {p.radius_control}px;
}}

QFrame#ErrorBanner {{
    background-color: {p.danger_bg};
    border: 1px solid {p.danger_border};
    border-radius: {p.radius_control}px;
}}

QStatusBar {{
    background-color: {p.bg_card};
    border-top: 1px solid {p.border};
    color: {p.text_secondary};
    font-size: 12px;
}}

QStatusBar::item {{
    border: none;
}}

QGroupBox {{
    border: 1px solid {p.border};
    border-radius: {p.radius_card}px;
    margin-top: 10px;
    padding-top: 10px;
    font-weight: 600;
    color: {p.text_primary};
    background-color: {p.bg_card};
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 4px;
}}
"""


APP_STYLESHEET: str = build_stylesheet(ACTIVE_PALETTE)
