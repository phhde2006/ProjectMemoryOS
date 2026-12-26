"""桌面端 SVG 图标与品牌图形加载工具（支持高 DPI 清晰渲染与缓存）。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from app.core.config import get_bundle_root


def _resolve_resources_dir() -> Path:
    local_dir = Path(__file__).resolve().parent / "resources"
    if local_dir.is_dir():
        return local_dir
    bundled_dir = (get_bundle_root() / "app" / "desktop" / "resources").resolve()
    if bundled_dir.is_dir():
        return bundled_dir
    return local_dir


RESOURCES_DIR = _resolve_resources_dir()
ICONS_DIR = RESOURCES_DIR / "icons"


def icon_path_for_qss(filename: str) -> str:
    """返回可直接写入 QSS url(...) 的正斜杠绝对路径。"""
    return (ICONS_DIR / filename).resolve().as_posix()


@lru_cache(maxsize=128)
def render_svg_pixmap(svg_path: str, size: int, dpr_x100: int = 100, color: str | None = None) -> QPixmap:
    """按目标逻辑尺寸与设备像素比渲染 SVG 为 QPixmap。"""
    path = Path(svg_path)
    if not path.is_file():
        return QPixmap()

    dpr = max(1.0, dpr_x100 / 100.0)
    raw = path.read_text(encoding="utf-8")
    if color:
        raw = raw.replace("currentColor", color)

    renderer = QSvgRenderer(QByteArray(raw.encode("utf-8")))
    if not renderer.isValid():
        return QPixmap()

    px = max(1, int(round(size * dpr)))
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter)
    painter.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def load_brand_pixmap(size: int = 28, dpr: float = 1.0) -> QPixmap:
    """经典界面与工作台从同一张写实星仪图标加载高分屏资源。"""
    image = QPixmap(str(RESOURCES_DIR / "pmos_256.png"))
    if image.isNull():
        return render_svg_pixmap(str(RESOURCES_DIR / "pmos.svg"), size, int(round(dpr * 100)))
    edge = max(1, round(size * dpr))
    pixmap = image.scaled(edge, edge, Qt.AspectRatioMode.KeepAspectRatio,
                          Qt.TransformationMode.SmoothTransformation)
    pixmap.setDevicePixelRatio(dpr)
    return pixmap


def load_icon(name: str, color: str, size: int = 16, dpr: float = 1.0) -> QIcon:
    """加载 resources/icons/<name>.svg 并着色为 QIcon。"""
    pm = render_svg_pixmap(str(ICONS_DIR / f"{name}.svg"), size, int(round(dpr * 100)), color=color)
    return QIcon(pm)
