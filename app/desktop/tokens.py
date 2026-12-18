"""Project Memory OS 桌面端设计 Token（配色、圆角、字号与间距）。

集中管理全部视觉常量，避免视图层散落硬编码 Hex 色值。
当前默认启用方案 B「暖灰纸感工作站」（2026-12-18 选定）。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Palette:
    """单一主题色板定义。"""

    name: str
    # 表面层级
    bg_app: str
    bg_sidebar: str
    bg_card: str
    bg_subtle: str
    bg_topbar: str
    bg_hover: str
    bg_table_alt: str
    # 主色
    primary: str
    primary_hover: str
    primary_pressed: str
    primary_soft: str
    primary_ink: str
    primary_disabled: str
    brand_ink: str
    # 导航选中态
    nav_hover_bg: str
    nav_selected_bg: str
    nav_selected_fg: str
    nav_selected_border: str
    nav_selected_border_bottom: str
    # 边框
    border: str
    border_bottom: str
    border_strong: str
    # 文字
    text_primary: str
    text_secondary: str
    text_tertiary: str
    # 语义色
    success: str
    success_bg: str
    success_ink: str
    warn: str
    warn_dot: str
    warn_bg: str
    warn_border: str
    danger: str
    danger_bg: str
    danger_ink: str
    danger_border: str
    # 滚动条与浮层
    scroll_handle: str
    scroll_handle_hover: str
    tooltip_bg: str
    tooltip_fg: str
    # 圆角
    radius_card: int = 10
    radius_table: int = 10
    radius_control: int = 8
    radius_nav: int = 8


# 方案 B：暖灰纸感工作站（默认）
PALETTE_WARM_PAPER = Palette(
    name="暖灰纸感工作站",
    bg_app="#F5F3EF",
    bg_sidebar="#EDEAE4",
    bg_card="#FFFDF9",
    bg_subtle="#E9E4DB",
    bg_topbar="#F5F3EF",
    bg_hover="#EFECE5",
    bg_table_alt="#FAF8F4",
    primary="#2F4A8A",
    primary_hover="#253C73",
    primary_pressed="#1D305C",
    primary_soft="#E6EAF3",
    primary_ink="#253C73",
    primary_disabled="#9AA8C7",
    brand_ink="#2B2824",
    nav_hover_bg="#E5E0D7",
    nav_selected_bg="#FFFDF9",
    nav_selected_fg="#253C73",
    nav_selected_border="#E4DFD6",
    nav_selected_border_bottom="#D3CCC0",
    border="#E4DFD6",
    border_bottom="#DCD5C9",
    border_strong="#D3CCC0",
    text_primary="#2B2824",
    text_secondary="#6E675E",
    text_tertiary="#9A9288",
    success="#3B7D4F",
    success_bg="#E8F2EB",
    success_ink="#2D623D",
    warn="#A86A12",
    warn_dot="#C9831C",
    warn_bg="#FBF2E3",
    warn_border="#EBD4AE",
    danger="#B3412E",
    danger_bg="#F9E9E6",
    danger_ink="#8F2E1E",
    danger_border="#EBC2BA",
    scroll_handle="#CFC8BC",
    scroll_handle_hover="#A9A093",
    tooltip_bg="#2B2824",
    tooltip_fg="#FFFDF9",
    radius_card=10,
    radius_table=10,
    radius_control=8,
    radius_nav=8,
)

# 方案 A：瓷白星盘（保留备用）
PALETTE_PORCELAIN = Palette(
    name="瓷白星盘",
    bg_app="#F6F7F9",
    bg_sidebar="#FBFBFC",
    bg_card="#FFFFFF",
    bg_subtle="#F1F3F4",
    bg_topbar="#FFFFFF",
    bg_hover="#F1F3F4",
    bg_table_alt="#FAFBFC",
    primary="#1A73E8",
    primary_hover="#1765CC",
    primary_pressed="#1456AD",
    primary_soft="#E8F0FE",
    primary_ink="#174EA6",
    primary_disabled="#A8C7FA",
    brand_ink="#1E3A8A",
    nav_hover_bg="#F1F3F4",
    nav_selected_bg="#E8F0FE",
    nav_selected_fg="#174EA6",
    nav_selected_border="#E8F0FE",
    nav_selected_border_bottom="#E8F0FE",
    border="#E3E6EA",
    border_bottom="#D7DBE0",
    border_strong="#D2D6DC",
    text_primary="#1F2328",
    text_secondary="#5F6368",
    text_tertiary="#80868B",
    success="#1E8E3E",
    success_bg="#E6F4EA",
    success_ink="#137333",
    warn="#B06000",
    warn_dot="#F9AB00",
    warn_bg="#FEF7E0",
    warn_border="#F5DDA0",
    danger="#C5221F",
    danger_bg="#FCE8E6",
    danger_ink="#9B1B18",
    danger_border="#F2BDB7",
    scroll_handle="#C9CDD3",
    scroll_handle_hover="#9AA0A6",
    tooltip_bg="#3C4043",
    tooltip_fg="#FFFFFF",
    radius_card=12,
    radius_table=10,
    radius_control=8,
    radius_nav=8,
)

ACTIVE_PALETTE: Palette = PALETTE_WARM_PAPER

FONT_BODY = '"Microsoft YaHei UI", "Segoe UI Variable Text", "Segoe UI", sans-serif'
FONT_DISPLAY = '"Segoe UI Variable Display", "Segoe UI", "Microsoft YaHei UI", sans-serif'


def resolve_tone_color(tone_or_accent: str, palette: Palette = ACTIVE_PALETTE) -> str:
    """将语义名或历史 Hex 强调色映射为当前色板的柔和色点颜色。"""
    key = (tone_or_accent or "").strip().lower()
    mapping = {
        "primary": palette.primary,
        "info": palette.primary,
        "neutral": palette.text_secondary,
        "success": palette.success,
        "warn": palette.warn_dot,
        "warning": palette.warn_dot,
        "danger": palette.danger,
        # 兼容旧调用传入的 Tailwind Hex
        "#2563eb": palette.primary,
        "#0284c7": palette.primary,
        "#0f172a": palette.text_secondary,
        "#059669": palette.success,
        "#0d9488": palette.success,
        "#d97706": palette.warn_dot,
        "#7c3aed": palette.primary,
        "#dc2626": palette.danger,
    }
    return mapping.get(key, palette.primary)
