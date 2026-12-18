"""QTextBrowser 统一暖灰纸感 HTML 富文本模板（方案 B1 · 温润笔记感）。

针对 Qt QTextDocument 富文本渲染引擎特性优化：
- 使用单行 table + 3px 色条单元格绘制 B1 标志性的「纸白底 + 左侧 3px 语义色边」，
  规避 Qt HTML 子集忽略 div 单边 border-left 的限制。
"""

from __future__ import annotations

from html import escape

from app.desktop.tokens import ACTIVE_PALETTE, Palette, resolve_tone_color


def render_meta_box(lines: list[str], *, palette: Palette = ACTIVE_PALETTE) -> str:
    """渲染纸感基础信息摘要盒（lines 为已转义的 HTML 行）。"""
    if not lines:
        return ""
    return (
        f"<table width='100%' cellspacing='0' cellpadding='0' "
        f"style='margin-bottom:12px; border-collapse:collapse;'>"
        f"<tr><td bgcolor='{palette.bg_table_alt}' "
        f"style='border:1px solid {palette.border}; padding:10px 13px; "
        f"line-height:1.85; font-size:13px; color:{palette.text_secondary};'>"
        + "<br/>".join(lines)
        + "</td></tr></table>"
    )


def render_tag_pills(tags: list[str], *, palette: Palette = ACTIVE_PALETTE) -> str:
    """渲染柔和暖灰标签胶囊。"""
    if not tags:
        return ""
    return "&nbsp;".join(
        f"<span style='background-color:{palette.bg_subtle}; color:{palette.text_secondary}; "
        f"font-size:11px;'>&nbsp;#{escape(t)}&nbsp;</span>"
        for t in tags
    )


def render_edge_section(
    title: str,
    content: str,
    *,
    tone: str = "neutral",
    empty_placeholder: str = "（待补充）",
    palette: Palette = ACTIVE_PALETTE,
) -> str:
    """渲染 B1 标志性纸白底 + 左侧 3px 语义色边内容块（100% 兼容 Qt QTextBrowser）。"""
    edge_color = resolve_tone_color(tone, palette)
    if content and content.strip():
        body_html = escape(content.strip()).replace("\n", "<br/>")
    else:
        body_html = f"<span style='color:{palette.text_tertiary};'>{escape(empty_placeholder)}</span>"
    return (
        f"<table width='100%' cellspacing='0' cellpadding='0' "
        f"style='margin-bottom:10px; border-collapse:collapse; border:1px solid {palette.border};'>"
        f"<tr>"
        f"<td width='4' bgcolor='{edge_color}'></td>"
        f"<td bgcolor='{palette.bg_card}' style='padding:9px 13px;'>"
        f"<div style='font-size:12px; font-weight:600; color:{palette.text_secondary}; margin-bottom:4px;'>"
        f"{escape(title)}</div>"
        f"<div style='font-size:13px; color:{palette.text_primary}; line-height:1.68;'>{body_html}</div>"
        f"</td></tr></table>"
    )


def render_timeline(
    title: str,
    entries: list[tuple[str, str, str]],
    *,
    palette: Palette = ACTIVE_PALETTE,
) -> str:
    """渲染修订与来源追溯时间线，entries 元素为 (标题/版本, 元信息, 详情)。"""
    if not entries:
        return ""
    rows: list[str] = []
    for head, meta, detail in entries:
        rows.append(
            f"<table width='100%' cellspacing='0' cellpadding='0' style='margin-bottom:6px;'>"
            f"<tr>"
            f"<td width='2' bgcolor='{palette.border_strong}'></td>"
            f"<td style='padding:2px 0 3px 10px;'>"
            f"<div style='font-size:12px; color:{palette.text_primary};'>"
            f"<b>{escape(head)}</b>"
            + (f" <span style='color:{palette.text_tertiary};'>· {escape(meta)}</span>" if meta else "")
            + "</div>"
            + (
                f"<div style='font-size:12px; color:{palette.text_secondary}; margin-top:2px;'>"
                f"{escape(detail)}</div>"
                if detail
                else ""
            )
            + "</td></tr></table>"
        )
    return (
        f"<table width='100%' cellspacing='0' cellpadding='0' "
        f"style='margin-bottom:10px; border-collapse:collapse; border:1px solid {palette.border};'>"
        f"<tr><td bgcolor='{palette.bg_table_alt}' style='padding:10px 13px;'>"
        f"<div style='font-size:12px; font-weight:600; color:{palette.text_secondary}; margin-bottom:8px;'>"
        f"{escape(title)}</div>"
        + "".join(rows)
        + "</td></tr></table>"
    )


def render_footnote(text: str, *, palette: Palette = ACTIVE_PALETTE) -> str:
    return (
        f"<div style='color:{palette.text_tertiary}; font-size:11px; margin-top:6px;'>"
        f"{escape(text)}</div>"
    )


def render_empty_html(title: str, desc: str, *, palette: Palette = ACTIVE_PALETTE) -> str:
    desc_html = escape(desc).replace("\n", "<br/>")
    return (
        f"<div style='color:{palette.text_secondary}; padding:32px 20px; text-align:center; line-height:1.85;'>"
        f"<div style='font-size:14px; font-weight:600; color:{palette.text_primary}; margin-bottom:6px;'>"
        f"{escape(title)}</div>"
        f"<div style='font-size:12.5px; color:{palette.text_secondary};'>{desc_html}</div>"
        f"</div>"
    )
