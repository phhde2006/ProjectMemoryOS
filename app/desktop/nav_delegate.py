"""B1 侧栏导航自定义绘制代理（分组标题 + 线性图标 + 纸白浮起选卡 + 计数徽章）。

遵循评审报告第 3.1 节约束：
- 组标题不作为独立 QListWidgetItem 插入，严格保持 `nav_list.count() == 15` 与 `row == stack index`。
- 每组第一项通过 sizeHint 在上方预留 22px 渲染组标题。
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from app.desktop.icons import ICONS_DIR, render_svg_pixmap
from app.desktop.tokens import ACTIVE_PALETTE, Palette

NAV_ROLE_KEY = 256
NAV_ROLE_GROUP = 257
NAV_ROLE_IS_GROUP_FIRST = 258
NAV_ROLE_ICON = 259
NAV_ROLE_BADGE_COUNT = 260
NAV_ROLE_BADGE_TONE = 261

_ITEM_HEIGHT = 34
_GROUP_HEADER_HEIGHT = 24


class NavItemDelegate(QStyledItemDelegate):
    """按 B1「温润笔记感」绘制侧栏分组导航项。"""

    def __init__(self, parent=None, *, palette: Palette = ACTIVE_PALETTE) -> None:
        super().__init__(parent)
        self._p = palette

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:  # type: ignore[override]
        is_first = bool(index.data(NAV_ROLE_IS_GROUP_FIRST))
        group_name = str(index.data(NAV_ROLE_GROUP) or "")
        extra = _GROUP_HEADER_HEIGHT if (is_first and group_name) else 0
        width = option.rect.width() if option.rect.width() > 0 else 204
        return QSize(width, _ITEM_HEIGHT + extra)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:  # type: ignore[override]
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = option.rect
        is_first = bool(index.data(NAV_ROLE_IS_GROUP_FIRST))
        group_name = str(index.data(NAV_ROLE_GROUP) or "")
        icon_name = str(index.data(NAV_ROLE_ICON) or "")
        title = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        badge_count = int(index.data(NAV_ROLE_BADGE_COUNT) or 0)
        badge_tone = str(index.data(NAV_ROLE_BADGE_TONE) or "danger")

        top_offset = 0
        if is_first and group_name:
            top_offset = _GROUP_HEADER_HEIGHT
            header_rect = QRect(rect.left() + 10, rect.top() + 5, rect.width() - 20, _GROUP_HEADER_HEIGHT - 6)
            g_font = QFont(option.font)
            g_font.setPixelSize(11)
            g_font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(g_font)
            painter.setPen(QColor(self._p.text_tertiary))
            painter.drawText(
                header_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                group_name,
            )

        item_rect = QRect(rect.left() + 1, rect.top() + top_offset + 1, rect.width() - 2, _ITEM_HEIGHT - 2)
        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        is_hover = bool(option.state & QStyle.StateFlag.State_MouseOver)

        # 选中态：纸白浮起卡 + 底边微深；悬停态：柔和暖灰
        if is_selected:
            painter.setPen(QPen(QColor(self._p.nav_selected_border), 1.0))
            painter.setBrush(QColor(self._p.nav_selected_bg))
            painter.drawRoundedRect(QRectF(item_rect).adjusted(0.5, 0.5, -0.5, -0.5), 8.0, 8.0)
            # 底边 1px 压边增强纸面浮起感
            painter.setPen(QPen(QColor(self._p.nav_selected_border_bottom), 1.0))
            painter.drawLine(
                item_rect.left() + 7,
                item_rect.bottom(),
                item_rect.right() - 7,
                item_rect.bottom(),
            )
        elif is_hover:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self._p.nav_hover_bg))
            painter.drawRoundedRect(QRectF(item_rect), 8.0, 8.0)

        # 左侧 16px 线性 SVG 图标
        icon_color = self._p.primary if is_selected else self._p.text_secondary
        text_left = item_rect.left() + 12
        if icon_name:
            dpr = painter.device().devicePixelRatioF() if painter.device() else 1.0
            pm = render_svg_pixmap(
                str(ICONS_DIR / f"{icon_name}.svg"),
                16,
                int(round(max(1.0, dpr) * 100)),
                color=icon_color,
            )
            if not pm.isNull():
                iy = item_rect.top() + (item_rect.height() - 16) // 2
                painter.drawPixmap(item_rect.left() + 10, iy, pm)
                text_left = item_rect.left() + 34

        # 右侧计数徽章（待审批红点 / 冲突暖黄胶囊）
        right_margin = 10
        if badge_count > 0:
            badge_text = str(badge_count) if badge_count < 100 else "99+"
            b_font = QFont(option.font)
            b_font.setPixelSize(10)
            b_font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(b_font)
            fm = painter.fontMetrics()
            bw = max(18, fm.horizontalAdvance(badge_text) + 10)
            bh = 17
            bx = item_rect.right() - bw - 8
            by = item_rect.top() + (item_rect.height() - bh) // 2
            b_rect = QRectF(bx, by, bw, bh)
            if badge_tone == "warn":
                bg_c = QColor(self._p.warn_bg)
                fg_c = QColor(self._p.warn)
                painter.setPen(QPen(QColor(self._p.warn_border), 1.0))
            else:
                bg_c = QColor(self._p.danger)
                fg_c = QColor("#FFFDF9")
                painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg_c)
            painter.drawRoundedRect(b_rect, bh / 2.0, bh / 2.0)
            painter.setPen(fg_c)
            painter.drawText(b_rect, Qt.AlignmentFlag.AlignCenter, badge_text)
            right_margin = bw + 14

        # 导航文案
        t_font = QFont(option.font)
        t_font.setPixelSize(13)
        t_font.setWeight(QFont.Weight.DemiBold if is_selected else QFont.Weight.Normal)
        painter.setFont(t_font)
        painter.setPen(QColor(self._p.nav_selected_fg if is_selected else self._p.text_secondary))
        text_rect = QRect(
            text_left,
            item_rect.top(),
            max(10, item_rect.right() - text_left - right_margin),
            item_rect.height(),
        )
        elided = painter.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, text_rect.width())
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided)

        painter.restore()
