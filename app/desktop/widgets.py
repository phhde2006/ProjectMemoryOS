"""桌面端通用高质感 UI 组件与中文标签映射。"""

from __future__ import annotations

import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QMovie, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from app.desktop.icons import load_icon
from app.desktop.tokens import ACTIVE_PALETTE, resolve_tone_color

ASSET_TYPE_LABELS: dict[str, str] = {
    "source_code": "源代码",
    "reusable_component": "可复用组件",
    "ai_prompt": "AI 提示词",
    "agent_workflow": "Agent 工作流",
    "mcp_config": "MCP 配置",
    "model_weights": "模型权重",
    "model_3d": "三维模型 3D",
    "render_output": "渲染成图",
    "image": "图像 / 海报",
    "video": "视觉短片",
    "svg": "矢量图 SVG",
    "design_asset": "设计资产",
    "document": "演示 / 文档",
    "script": "脚本工具",
    "deployment_config": "部署配置",
    "ml_experiment": "机器学习实验",
    "architecture": "系统架构",
    "technical_solution": "技术方案",
    "troubleshooting": "排错经验",
    "other": "其他资产",
}

VALIDATION_STATUS_LABELS: dict[str, str] = {
    "verified": "已验证",
    "partially_verified": "部分验证",
    "unverified": "未验证",
    "candidate": "候选资产",
    "deprecated": "已弃用",
    "rejected": "已拒绝",
}

JOB_STATUS_LABELS: dict[str, str] = {
    "pending": "等待中",
    "running": "运行中",
    "completed": "已完成",
    "failed": "失败",
    "retry_scheduled": "已排期重试",
    "cancelled": "已取消",
}

JOB_TYPE_LABELS: dict[str, str] = {
    "initial_directory_scan": "初始目录扫描",
    "incremental_scan": "增量目录扫描",
    "github_sync": "GitHub 仓库同步",
    "asset_classification": "资产评估与分类",
    "ai_summarization": "AI 摘要生成",
    "knowledge_extraction": "知识抽取",
    "validation_processing": "验证处理",
    "notion_sync": "Notion 云端同步",
    "backup": "数据库安全热备份",
    "integrity_verification": "资产完整性核验",
    "vault_sync": "Obsidian Vault 同步",
    "inbox_process": "Inbox 自动整理",
    "periodic_review": "周期复盘生成",
    "automation_tick": "自动化巡检",
}


def format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    if size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.2f} MB"
    return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"


def short_ts(iso_str: str | None) -> str:
    if not iso_str:
        return "—"
    return iso_str.replace("T", " ")[:19]


def configure_table(table: QTableWidget, headers: list[str]) -> None:
    """统一配置表格列头、只读属性、隔行变色与整行选中。"""
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setWordWrap(False)
    table.setShowGrid(False)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(34)
    table.horizontalHeader().setStretchLastSection(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    table.horizontalHeader().setDefaultAlignment(
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    )


def open_in_explorer(parent: QWidget, target_path: str, *, select_file: bool = True) -> None:
    """在 Windows 资源管理器中打开文件所在位置（安全只读操作）。"""
    path = Path(target_path)
    if not path.exists():
        QMessageBox.warning(parent, "路径不可访问", f"目标文件或目录当前不存在：\n{target_path}")
        return
    try:
        if os.name == "nt":
            if select_file and path.is_file():
                subprocess.Popen(["explorer", "/select,", str(path)])
            else:
                os.startfile(str(path if path.is_dir() else path.parent))  # type: ignore[attr-defined]
    except OSError as exc:
        QMessageBox.warning(parent, "打开失败", f"无法打开目标路径：{exc}")


def open_file_default(parent: QWidget, target_path: str) -> None:
    """使用系统默认关联程序打开本地文件。"""
    path = Path(target_path)
    if not path.is_file():
        QMessageBox.warning(parent, "文件不存在", f"找不到目标文件：\n{target_path}")
        return
    try:
        if os.name == "nt":
            os.startfile(str(path))  # type: ignore[attr-defined]
    except OSError as exc:
        QMessageBox.warning(parent, "打开失败", f"无法调用系统默认程序打开：{exc}")


class StatusDot(QWidget):
    """8×8 极简语义状态圆点，替代大面积彩虹色强调。"""

    def __init__(self, tone: str = "primary", size: int = 8, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._color = QColor(resolve_tone_color(tone))
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_tone(self, tone: str) -> None:
        self._color = QColor(resolve_tone_color(tone))
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(self.rect().adjusted(0, 0, -1, -1))


class Badge(QLabel):
    """轻量语义徽章（tone: success / warn / danger / info / neutral）。"""

    def __init__(self, text: str, tone: str = "neutral", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("Badge")
        self.setProperty("tone", tone)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def set_tone(self, tone: str) -> None:
        self.setProperty("tone", tone)
        self.style().unpolish(self)
        self.style().polish(self)


class MetricCard(QFrame):
    """仪表盘与总览区通用 KPI 指标卡（数字统一主文字色，语义由左上角色点表达）。"""

    def __init__(self, title: str, value: str = "0", hint: str = "", accent: str = "#2563EB") -> None:
        super().__init__()
        self.setObjectName("MetricCard")
        self.setMinimumHeight(96)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(6)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(6)
        self.dot = StatusDot(accent, size=8, parent=self)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("MetricTitle")
        title_row.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(self.title_label, 1)

        self.value_label = QLabel(value)
        self.value_label.setObjectName("MetricValue")

        self.hint_label = QLabel(hint)
        self.hint_label.setObjectName("MetricHint")
        self.hint_label.setWordWrap(True)

        layout.addLayout(title_row)
        layout.addWidget(self.value_label)
        layout.addWidget(self.hint_label)

    def set_metric(self, value: str, hint: str | None = None) -> None:
        self.value_label.setText(value)
        if hint is not None:
            self.hint_label.setText(hint)


class AssetPreviewWidget(QFrame):
    """资产内容预览面板：支持 PNG/JPG/WEBP 位图、SVG 矢量渲染、文本片段及文件定位。"""

    _IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif"}

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("PreviewBox")
        self._current_path: str = ""
        self._active_movie: QMovie | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self.image_label = QLabel("请选择左侧资产以查看实时预览")
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setMinimumHeight(200)
        self.image_label.setWordWrap(True)
        self.image_label.setObjectName("MutedText")

        self.text_preview = QPlainTextEdit()
        self.text_preview.setReadOnly(True)
        self.text_preview.setMinimumHeight(200)
        self.text_preview.setVisible(False)

        btn_row = QHBoxLayout()
        self.btn_open_dir = QPushButton("定位原文件目录")
        self.btn_open_file = QPushButton("默认程序打开")
        self.btn_open_dir.setEnabled(False)
        self.btn_open_file.setEnabled(False)
        self.btn_open_dir.clicked.connect(lambda: open_in_explorer(self, self._current_path, select_file=True))
        self.btn_open_file.clicked.connect(lambda: open_file_default(self, self._current_path))
        btn_row.addStretch()
        btn_row.addWidget(self.btn_open_dir)
        btn_row.addWidget(self.btn_open_file)

        layout.addWidget(self.image_label)
        layout.addWidget(self.text_preview)
        layout.addLayout(btn_row)

    def _stop_movie(self) -> None:
        if self._active_movie is not None:
            self._active_movie.stop()
            self.image_label.setMovie(None)
            self._active_movie.deleteLater()
            self._active_movie = None

    def clear_preview(self) -> None:
        self._stop_movie()
        self._current_path = ""
        self.image_label.setPixmap(QPixmap())
        self.image_label.setText("请选择左侧资产以查看实时预览")
        self.image_label.setVisible(True)
        self.text_preview.setVisible(False)
        self.btn_open_dir.setEnabled(False)
        self.btn_open_file.setEnabled(False)

    def show_asset(self, source_location: str, asset_name: str, text_excerpt: str | None = None) -> None:
        self._stop_movie()
        self._current_path = source_location
        path = Path(source_location) if source_location else None
        exists = bool(path is not None and path.is_file())
        self.btn_open_dir.setEnabled(exists)
        self.btn_open_file.setEnabled(exists)

        if exists and path is not None:
            ext = path.suffix.lower()
            dpr = max(1.0, self.devicePixelRatioF())
            avail_w = max(360, min(520, self.width() - 32 if self.width() > 200 else 420))
            avail_h = int(round(avail_w * 10 / 16))
            avail_h = max(210, min(280, avail_h))

            if ext == ".gif":
                movie = QMovie(str(path))
                if movie.isValid():
                    movie.jumpToFrame(0)
                    frame_size = movie.currentImage().size()
                    if not frame_size.isEmpty():
                        scaled_sz = frame_size.scaled(
                            QSize(avail_w, avail_h), Qt.AspectRatioMode.KeepAspectRatio
                        )
                        movie.setScaledSize(scaled_sz)
                    self._active_movie = movie
                    self.text_preview.setVisible(False)
                    self.image_label.setVisible(True)
                    self.image_label.setMovie(movie)
                    movie.start()
                    return
            if ext in self._IMAGE_EXTS:
                pixmap = QPixmap(str(path))
                if not pixmap.isNull():
                    scaled = pixmap.scaled(
                        int(round(avail_w * dpr)),
                        int(round(avail_h * dpr)),
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    scaled.setDevicePixelRatio(dpr)
                    self.text_preview.setVisible(False)
                    self.image_label.setVisible(True)
                    self.image_label.setPixmap(scaled)
                    return
            if ext == ".svg":
                renderer = QSvgRenderer(str(path))
                if renderer.isValid():
                    default_sz = renderer.defaultSize()
                    if default_sz.isValid() and default_sz.width() > 0 and default_sz.height() > 0:
                        fitted = default_sz.scaled(
                            QSize(avail_w, avail_h), Qt.AspectRatioMode.KeepAspectRatio
                        )
                        w, h = max(32, fitted.width()), max(32, fitted.height())
                    else:
                        w, h = avail_w, avail_h
                    img = QImage(int(round(w * dpr)), int(round(h * dpr)), QImage.Format.Format_ARGB32)
                    img.fill(Qt.GlobalColor.transparent)
                    painter = QPainter(img)
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    renderer.render(painter)
                    painter.end()
                    pm = QPixmap.fromImage(img)
                    pm.setDevicePixelRatio(dpr)
                    self.text_preview.setVisible(False)
                    self.image_label.setVisible(True)
                    self.image_label.setPixmap(pm)
                    return

        if text_excerpt is not None:
            self.image_label.setVisible(False)
            self.text_preview.setVisible(True)
            self.text_preview.setPlainText(text_excerpt)
            return

        self.text_preview.setVisible(False)
        self.image_label.setVisible(True)
        self.image_label.setPixmap(QPixmap())
        if exists and path is not None:
            self.image_label.setText(
                f"文件：{asset_name}\n类型：{path.suffix.upper() or '二进制文件'}（{format_size(path.stat().st_size)}）\n"
                "暂不支持内置渲染预览，请点击下方按钮调用本机专业软件打开。"
            )
        else:
            self.image_label.setText(f"资产：{asset_name}\n（原始文件不在本机或为托管记录）")


# =====================================================================
# Phase B1 通用组件库：头像、亲密度圆点、相对时间、分段切换、分布条与 Toast
# =====================================================================

_AVATAR_SWATCHES: tuple[tuple[str, str], ...] = (
    ("#DCE6F5", "#253C73"),  # 墨蓝淡底
    ("#DFECE3", "#2D623D"),  # 苔绿淡底
    ("#F5E8D3", "#8C5811"),  # 暖杏淡底
    ("#F2DFDC", "#8F2E1E"),  # 陶绯淡底
)


def avatar_palette_for_name(name: str) -> tuple[str, str]:
    """根据姓名稳定哈希返回 (底色, 字色)，严格采用低饱和暖纸调色板。"""
    cleaned = (name or "").strip()
    if not cleaned:
        return _AVATAR_SWATCHES[0]
    digest = sum(ord(ch) * (idx + 1) for idx, ch in enumerate(cleaned))
    return _AVATAR_SWATCHES[digest % len(_AVATAR_SWATCHES)]


def relative_date_label(date_str: str | None) -> tuple[str, bool]:
    """将 YYYY-MM-DD 或 ISO 时间转为中文相对日期文本，并返回是否超过 30 天（久未联系）。"""
    raw = (date_str or "").strip()
    if not raw:
        return "未记录", False
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone().replace(tzinfo=None)
    except ValueError:
        try:
            dt = datetime.strptime(raw[:10], "%Y-%m-%d")
        except ValueError:
            return raw[:10], False
    now = datetime.now()
    days = (now.date() - dt.date()).days
    if days <= 0:
        return "今天", False
    if days == 1:
        return "昨天", False
    if days < 30:
        return f"{days} 天前", False
    return f"{days} 天前", True


def relative_time_short(iso_str: str | None) -> str:
    """将 ISO UTC 时间戳转为简短中文相对时间（用于同步与备份状态展示）。"""
    raw = (iso_str or "").strip()
    if not raw:
        return "尚未执行"
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta_sec = int((datetime.now(timezone.utc) - dt).total_seconds())
    except ValueError:
        return short_ts(raw)
    if delta_sec < 60:
        return "刚刚"
    if delta_sec < 3600:
        return f"{delta_sec // 60} 分钟前"
    if delta_sec < 86400:
        return f"{delta_sec // 3600} 小时前"
    return f"{delta_sec // 86400} 天前"


class Avatar(QWidget):
    """圆形首字头像，按姓名稳定着色。"""

    def __init__(self, name: str = "", size: int = 32, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._name = name
        self._size = size
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_name(self, name: str) -> None:
        self._name = name
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        bg_hex, fg_hex = avatar_palette_for_name(self._name)
        ch = (self._name or "?").strip()[:1].upper()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(bg_hex))
        painter.drawEllipse(QRectF(0.5, 0.5, self._size - 1.0, self._size - 1.0))

        font = QFont(self.font())
        font.setPixelSize(max(11, int(self._size * 0.44)))
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(fg_hex))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, ch)


class ClosenessDots(QWidget):
    """5 枚 6px 实心/空心亲密度圆点，替代低质感星标字符。"""

    def __init__(self, level: int = 3, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._level = max(0, min(5, int(level)))
        self.setFixedSize(50, 14)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_level(self, level: int) -> None:
        self._level = max(0, min(5, int(level)))
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        fill_c = QColor(ACTIVE_PALETTE.primary)
        empty_c = QColor(ACTIVE_PALETTE.border_strong)
        y = (self.height() - 6) / 2.0
        for i in range(5):
            painter.setBrush(fill_c if i < self._level else empty_c)
            painter.drawEllipse(QRectF(2.0 + i * 9.5, y, 6.0, 6.0))


class SectionHeader(QWidget):
    """统一样式区块标题栏（左侧标题与副文案 + 右侧操作区）。"""

    def __init__(
        self,
        title: str,
        subtitle: str = "",
        actions: list[QWidget] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 2)
        row.setSpacing(10)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)
        self.lbl_title = QLabel(title)
        self.lbl_title.setObjectName("SectionTitle")
        col.addWidget(self.lbl_title)
        self.lbl_subtitle = QLabel(subtitle)
        self.lbl_subtitle.setObjectName("MutedText")
        self.lbl_subtitle.setVisible(bool(subtitle))
        col.addWidget(self.lbl_subtitle)

        row.addLayout(col, 1)
        for widget in actions or []:
            row.addWidget(widget)


class EmptyState(QFrame):
    """居中克制空状态占位组件。"""

    def __init__(
        self,
        title: str,
        desc: str,
        *,
        action_text: str = "",
        on_action: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 36, 24, 36)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        lbl_title = QLabel(title)
        lbl_title.setObjectName("SectionTitle")
        lbl_title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        lbl_desc = QLabel(desc)
        lbl_desc.setObjectName("MutedText")
        lbl_desc.setWordWrap(True)
        lbl_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout.addWidget(lbl_title)
        layout.addWidget(lbl_desc)
        if action_text and on_action is not None:
            btn = QPushButton(action_text)
            btn.clicked.connect(on_action)
            layout.addSpacing(4)
            layout.addWidget(btn, 0, Qt.AlignmentFlag.AlignCenter)


class SegmentedControl(QFrame):
    """互斥分段切换条（用于仪表盘动态切换、视图模式切换等）。"""

    currentIndexChanged = Signal(int)

    def __init__(self, labels: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SegmentedBar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: list[QPushButton] = []

        for idx, text in enumerate(labels):
            btn = QPushButton(text)
            btn.setCheckable(True)
            btn.setProperty("segmented", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._group.addButton(btn, idx)
            self._buttons.append(btn)
            layout.addWidget(btn)

        if self._buttons:
            self._buttons[0].setChecked(True)
        self._group.idClicked.connect(self.currentIndexChanged.emit)

    def set_current_index(self, idx: int) -> None:
        if 0 <= idx < len(self._buttons):
            self._buttons[idx].setChecked(True)

    def set_tab_text(self, idx: int, text: str) -> None:
        if 0 <= idx < len(self._buttons):
            self._buttons[idx].setText(text)


class IconButton(QPushButton):
    """32×32 无边框纯图标按钮（用于顶栏刷新、⋯ 更多菜单等）。"""

    def __init__(
        self,
        icon_name: str,
        tooltip: str = "",
        *,
        size: int = 32,
        icon_size: int = 16,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("", parent)
        self.setObjectName("IconBtn")
        self.setFixedSize(size, size)
        self.setToolTip(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        dpr = max(1.0, self.devicePixelRatioF())
        ic = load_icon(icon_name, ACTIVE_PALETTE.text_secondary, icon_size, dpr)
        if not ic.isNull():
            self.setIcon(ic)
            self.setIconSize(QSize(icon_size, icon_size))


class DistributionBar(QWidget):
    """水平分段分布条（用于个人记忆 A/B/C/D 可信度分布展示）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._segments: list[tuple[str, int, str, str]] = []
        self.setMinimumHeight(20)
        self.setMaximumHeight(20)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_segments(self, segments: list[tuple[str, int, str, str]]) -> None:
        """segments 元素为 (标签, 数量, 背景Hex, 文字Hex)。"""
        self._segments = segments
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = self.width()
        h = self.height()
        total = sum(max(0, count) for _lbl, count, _bg, _fg in self._segments)
        if total <= 0 or w <= 8:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(ACTIVE_PALETTE.bg_subtle))
            painter.drawRoundedRect(QRectF(0, 0, w, h), 6.0, 6.0)
            return

        non_zero = [(lbl, cnt, bg, fg) for lbl, cnt, bg, fg in self._segments if cnt > 0]
        gap = 3.0
        usable_w = max(10.0, w - gap * max(0, len(non_zero) - 1))
        x = 0.0
        font = QFont(self.font())
        font.setPixelSize(11)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)

        for idx, (lbl, cnt, bg, fg) in enumerate(non_zero):
            seg_w = usable_w * (cnt / total) if idx < len(non_zero) - 1 else max(0.0, w - x)
            seg_w = max(16.0, seg_w) if len(non_zero) == 1 else seg_w
            rect = QRectF(x, 0.0, seg_w, h)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(bg))
            painter.drawRoundedRect(rect, 5.0, 5.0)
            text = f"{lbl} {cnt}"
            if seg_w >= painter.fontMetrics().horizontalAdvance(text) + 10:
                painter.setPen(QColor(fg))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
            x += seg_w + gap


class Toast(QFrame):
    """右下角克制悬浮轻提示（替代成功类 QMessageBox 弹窗打断）。"""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("ToastFrame")
        self.setVisible(False)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        row = QHBoxLayout(self)
        row.setContentsMargins(14, 9, 16, 9)
        row.setSpacing(8)
        self._dot = StatusDot("success", size=7, parent=self)
        self._label = QLabel("")
        self._label.setObjectName("ToastText")
        row.addWidget(self._dot, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self._label, 1)

        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(0.0)
        self.setGraphicsEffect(self._effect)

        self._anim = QPropertyAnimation(self._effect, b"opacity", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.finished.connect(self._on_anim_finished)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._fade_out)
        self._fading_out = False

    def show_message(self, text: str, *, tone: str = "success", duration_ms: int = 2600) -> None:
        self._dot.set_tone(tone)
        self._label.setText(text)
        self.adjustSize()
        self.reposition()
        self._fading_out = False
        self.setVisible(True)
        self.raise_()

        self._anim.stop()
        self._anim.setStartValue(self._effect.opacity())
        self._anim.setEndValue(1.0)
        self._anim.start()
        self._hide_timer.start(duration_ms)

    def reposition(self) -> None:
        p = self.parentWidget()
        if p is None:
            return
        x = max(16, p.width() - self.width() - 24)
        y = max(16, p.height() - self.height() - 36)
        self.move(x, y)

    def _fade_out(self) -> None:
        self._fading_out = True
        self._anim.stop()
        self._anim.setStartValue(self._effect.opacity())
        self._anim.setEndValue(0.0)
        self._anim.start()

    def _on_anim_finished(self) -> None:
        if self._fading_out and self._effect.opacity() <= 0.01:
            self.setVisible(False)


def notify(widget: QWidget | None, text: str, *, tone: str = "success", duration_ms: int = 2600) -> None:
    """发送无打断轻提示；独立单元测试等无 MainWindow 宿主场景下静默回退，绝不抛异常。"""
    if widget is None:
        return
    try:
        win = widget.window()
        toast = getattr(win, "toast", None)
        if isinstance(toast, Toast):
            toast.show_message(text, tone=tone, duration_ms=duration_ms)
            return
        status_bar = getattr(win, "statusBar", None)
        if callable(status_bar):
            bar = status_bar()
            if bar is not None:
                bar.showMessage(text, duration_ms)
    except Exception:  # noqa: BLE001
        return
