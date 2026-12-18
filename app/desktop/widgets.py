"""桌面端通用高质感 UI 组件与中文标签映射。"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QImage, QMovie, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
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

from app.desktop.tokens import resolve_tone_color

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
            if ext == ".gif":
                movie = QMovie(str(path))
                if movie.isValid():
                    movie.jumpToFrame(0)
                    frame_size = movie.currentImage().size()
                    if not frame_size.isEmpty():
                        scaled_sz = frame_size.scaled(
                            QSize(360, 210), Qt.AspectRatioMode.KeepAspectRatio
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
                        380,
                        220,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    self.text_preview.setVisible(False)
                    self.image_label.setVisible(True)
                    self.image_label.setPixmap(scaled)
                    return
            if ext == ".svg":
                renderer = QSvgRenderer(str(path))
                if renderer.isValid():
                    dpr = max(1.0, self.devicePixelRatioF())
                    w, h = 380, 220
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
