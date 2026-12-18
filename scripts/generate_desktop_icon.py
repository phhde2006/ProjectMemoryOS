"""生成 Project Memory OS 专属 D1「瓷白四色流光星盘」矢量母版与多分辨率 Windows 图标。

设计规格（已定稿 D1 方案）：
- 外形：温润瓷白正圆星盘，四周保留安全呼吸边距，兼具深/浅桌面壁纸高对比辨识度。
- 色彩：借鉴 Google / Gemini 高品位四色流光光谱（宝石蓝 / 翡翠绿 / 暖阳金 / 珊瑚红），
  四段留白呼吸弧线自然环绕，彻底去除赛博霓虹感与细碎噪点。
- 核心：深石板蓝流光四角星核（#2563EB -> #161E2E），与桌面端 PySide6 UI 视觉同源。
- 工艺：
  1. 输出高精矢量母版 `app/desktop/resources/pmos.svg` 与 `pmos_256.png`；
  2. 为小尺寸（16/24/32px）启用光学调优（加粗色弧、简化内细线与微中心点防糊）；
  3. 4x 超采样抗锯齿光栅化后封装 7 档（16/24/32/48/64/128/256px）标准 Windows `.ico`
     （<=64px 采用 32-bit BGRA DIB + AND 掩码确保全系统零兼容隐患，>=128px 采用无损 PNG-in-ICO）。
"""

from __future__ import annotations

import math
import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RESOURCES_DIR = PROJECT_ROOT / "app" / "desktop" / "resources"
ICON_SIZES: tuple[int, ...] = (16, 24, 32, 48, 64, 128, 256)


def _arc_path(cx: float, cy: float, r: float, start_deg: float, end_deg: float) -> str:
    """按顺时针角度（0° 为 12 点钟方向）生成精准 SVG 圆弧路径。"""
    rad1 = math.radians(start_deg - 90.0)
    rad2 = math.radians(end_deg - 90.0)
    x1 = cx + r * math.cos(rad1)
    y1 = cy + r * math.sin(rad1)
    x2 = cx + r * math.cos(rad2)
    y2 = cy + r * math.sin(rad2)
    return f"M {x1:.2f} {y1:.2f} A {r:.2f} {r:.2f} 0 0 1 {x2:.2f} {y2:.2f}"


def _sparkle_path(cx: float, cy: float, radius: float, curve: float = 0.40) -> str:
    """生成与定稿 D1 缩略图一致的优雅 Gemini 四角星贝塞尔路径。"""
    k = radius * curve
    top = (cx, cy - radius)
    right = (cx + radius, cy)
    bottom = (cx, cy + radius)
    left = (cx - radius, cy)
    return (
        f"M {top[0]:.2f} {top[1]:.2f} "
        f"C {cx:.2f} {cy - k:.2f}, {cx + k:.2f} {cy:.2f}, {right[0]:.2f} {right[1]:.2f} "
        f"C {cx + k:.2f} {cy:.2f}, {cx:.2f} {cy + k:.2f}, {bottom[0]:.2f} {bottom[1]:.2f} "
        f"C {cx:.2f} {cy + k:.2f}, {cx - k:.2f} {cy:.2f}, {left[0]:.2f} {left[1]:.2f} "
        f"C {cx - k:.2f} {cy:.2f}, {cx:.2f} {cy - k:.2f}, {top[0]:.2f} {top[1]:.2f} Z"
    )


def build_d1_svg(optical_tier: str = "large") -> str:
    """构建 D1「瓷白四色流光星盘」SVG 源码。

    optical_tier:
      - "large": 48–256px（全细节：瓷白立体微光、极淡内星轨、四向定位微点、中心纯白锚点）
      - "medium": 32px（加粗四色弧、省去细微内圈防灰糊）
      - "small": 16–24px（最大视觉分量、加宽弧段与留白、强化中心星核锐度）
    """
    cx = cy = 128.0
    if optical_tier == "small":
        disc_r = 118.0
        border_w = 5.5
        arc_r = 85.0
        arc_w = 24.5
        gap_deg = 17.0
        star_r = 56.0
        show_inner_ring = False
        show_center_dot = False
        show_inner_highlight = False
    elif optical_tier == "medium":
        disc_r = 115.0
        border_w = 4.5
        arc_r = 85.0
        arc_w = 20.5
        gap_deg = 15.0
        star_r = 53.0
        show_inner_ring = False
        show_center_dot = True
        center_dot_r = 6.5
        show_inner_highlight = True
    else:
        disc_r = 114.0
        border_w = 3.5
        arc_r = 85.0
        arc_w = 17.5
        gap_deg = 13.5
        star_r = 52.0
        show_inner_ring = True
        show_center_dot = True
        center_dot_r = 7.2
        show_inner_highlight = True

    blue_arc = _arc_path(cx, cy, arc_r, 0.0 + gap_deg, 90.0 - gap_deg)
    green_arc = _arc_path(cx, cy, arc_r, 90.0 + gap_deg, 180.0 - gap_deg)
    yellow_arc = _arc_path(cx, cy, arc_r, 180.0 + gap_deg, 270.0 - gap_deg)
    red_arc = _arc_path(cx, cy, arc_r, 270.0 + gap_deg, 360.0 - gap_deg)
    star_d = _sparkle_path(cx, cy, star_r, curve=0.40)

    inner_ring_markup = ""
    if show_inner_ring:
        inner_ring_markup = (
            '  <!-- 极克制星盘坐标内环与四向锚点 -->\n'
            '  <circle cx="128" cy="128" r="61" fill="none" stroke="#CBD5E1" stroke-opacity="0.52" stroke-width="2.2"/>\n'
            '  <circle cx="128" cy="43" r="2.6" fill="#94A3B8" fill-opacity="0.65"/>\n'
            '  <circle cx="213" cy="128" r="2.6" fill="#94A3B8" fill-opacity="0.65"/>\n'
            '  <circle cx="128" cy="213" r="2.6" fill="#94A3B8" fill-opacity="0.65"/>\n'
            '  <circle cx="43" cy="128" r="2.6" fill="#94A3B8" fill-opacity="0.65"/>\n'
        )

    inner_highlight_markup = ""
    if show_inner_highlight:
        inner_highlight_markup = (
            f'  <circle cx="128" cy="128" r="{disc_r - 2.4:.1f}" fill="none" '
            'stroke="url(#d1-rim-light)" stroke-width="2.2"/>\n'
        )

    center_dot_markup = ""
    if show_center_dot:
        center_dot_markup = (
            f'  <circle cx="128" cy="128" r="{center_dot_r:.1f}" fill="#FFFFFF"/>\n'
        )

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">
  <defs>
    <!-- 温润瓷白圆盘光学渐变 -->
    <radialGradient id="d1-porcelain" cx="35%" cy="24%" r="78%">
      <stop offset="0%" stop-color="#FFFFFF"/>
      <stop offset="62%" stop-color="#F8FAFC"/>
      <stop offset="100%" stop-color="#E8EEF6"/>
    </radialGradient>
    <linearGradient id="d1-border" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#DCE4F0"/>
      <stop offset="50%" stop-color="#CBD5E1"/>
      <stop offset="100%" stop-color="#B8C5D8"/>
    </linearGradient>
    <linearGradient id="d1-rim-light" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.95"/>
      <stop offset="45%" stop-color="#FFFFFF" stop-opacity="0.18"/>
      <stop offset="100%" stop-color="#94A3B8" stop-opacity="0.12"/>
    </linearGradient>
    <!-- Gemini / Google 四色流光光谱 -->
    <linearGradient id="d1-blue" x1="128" y1="36" x2="218" y2="128" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#5B9BFF"/>
      <stop offset="100%" stop-color="#1A73E8"/>
    </linearGradient>
    <linearGradient id="d1-green" x1="218" y1="128" x2="128" y2="218" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#34A853"/>
      <stop offset="100%" stop-color="#1E8E3E"/>
    </linearGradient>
    <linearGradient id="d1-yellow" x1="128" y1="218" x2="36" y2="128" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#F9AB00"/>
      <stop offset="100%" stop-color="#FDD663"/>
    </linearGradient>
    <linearGradient id="d1-red" x1="36" y1="128" x2="128" y2="36" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#EA4335"/>
      <stop offset="100%" stop-color="#F28B82"/>
    </linearGradient>
    <!-- 深石板流光四角星核（呼应 Project Memory OS 桌面 UI 主题色） -->
    <linearGradient id="d1-star" x1="74" y1="74" x2="182" y2="182" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#3B82F6"/>
      <stop offset="45%" stop-color="#1E3A8A"/>
      <stop offset="100%" stop-color="#111827"/>
    </linearGradient>
  </defs>

  <!-- 温润瓷白主圆盘 -->
  <circle cx="128" cy="128" r="{disc_r:.1f}" fill="url(#d1-porcelain)" stroke="url(#d1-border)" stroke-width="{border_w:.1f}"/>
{inner_highlight_markup}{inner_ring_markup}  <!-- 四段 Google / Gemini 光谱呼吸星轨弧 -->
  <path d="{blue_arc}" fill="none" stroke="url(#d1-blue)" stroke-width="{arc_w:.1f}" stroke-linecap="round"/>
  <path d="{green_arc}" fill="none" stroke="url(#d1-green)" stroke-width="{arc_w:.1f}" stroke-linecap="round"/>
  <path d="{yellow_arc}" fill="none" stroke="url(#d1-yellow)" stroke-width="{arc_w:.1f}" stroke-linecap="round"/>
  <path d="{red_arc}" fill="none" stroke="url(#d1-red)" stroke-width="{arc_w:.1f}" stroke-linecap="round"/>

  <!-- 中心深石板流光记忆星核 -->
  <path d="{star_d}" fill="url(#d1-star)"/>
{center_dot_markup}</svg>
"""


def render_svg_to_image(svg_text: str, target_size: int, supersample: int = 4) -> QImage:
    """使用 4x 超采样将 SVG 精准抗锯齿光栅化为目标尺寸透明 QImage。"""
    hi_size = target_size * supersample
    hi_img = QImage(hi_size, hi_size, QImage.Format.Format_ARGB32_Premultiplied)
    hi_img.fill(Qt.GlobalColor.transparent)

    renderer = QSvgRenderer(QByteArray(svg_text.encode("utf-8")))
    if not renderer.isValid():
        raise RuntimeError("D1 SVG 渲染器初始化失败，请检查 SVG 语法。")

    painter = QPainter(hi_img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter, QRectF(0.0, 0.0, float(hi_size), float(hi_size)))
    painter.end()

    final_img = hi_img.scaled(
        target_size,
        target_size,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    return final_img.convertToFormat(QImage.Format.Format_ARGB32)


def _image_to_png_bytes(img: QImage) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    ok = img.save(buf, "PNG")
    buf.close()
    if not ok:
        raise RuntimeError("PNG 编码失败。")
    return bytes(buf.data())


def _image_to_ico_dib_bytes(img: QImage) -> bytes:
    """将 QImage 编码为标准 32-bit BGRA Windows ICO DIB 块（含 1-bit AND 掩码）。"""
    argb = img.convertToFormat(QImage.Format.Format_ARGB32)
    w, h = argb.width(), argb.height()

    # BITMAPINFOHEADER (40 bytes): biHeight 为实际高度的 2 倍（XOR + AND）
    header = struct.pack(
        "<IIIHHIIIIII",
        40,        # biSize
        w,         # biWidth
        h * 2,     # biHeight (XOR + AND)
        1,         # biPlanes
        32,        # biBitCount
        0,         # biCompression (BI_RGB)
        0,         # biSizeImage
        0,         # biXPelsPerMeter
        0,         # biYPelsPerMeter
        0,         # biClrUsed
        0,         # biClrImportant
    )

    # XOR 像素数据：自底向上逐行写入 B, G, R, A
    xor_rows = bytearray()
    for y in range(h - 1, -1, -1):
        for x in range(w):
            c = argb.pixelColor(x, y)
            xor_rows.extend((c.blue(), c.green(), c.red(), c.alpha()))

    # AND 掩码：每行按 4 字节对齐，自底向上；alpha == 0 时置 1（透明）
    and_row_stride = ((w + 31) // 32) * 4
    and_rows = bytearray()
    for y in range(h - 1, -1, -1):
        row = bytearray(and_row_stride)
        for x in range(w):
            if argb.pixelColor(x, y).alpha() == 0:
                row[x // 8] |= 1 << (7 - (x % 8))
        and_rows.extend(row)

    return header + bytes(xor_rows) + bytes(and_rows)


def pack_ico(frames: list[tuple[int, QImage]]) -> bytes:
    """将多尺寸 QImage 列表打包为标准 Windows Multi-Resolution .ico 二进制。"""
    count = len(frames)
    header = struct.pack("<HHH", 0, 1, count)
    entries = bytearray()
    payloads = bytearray()
    offset = 6 + 16 * count

    for size, img in frames:
        # >=128px 使用无损 PNG-in-ICO（256px 微软标准），<=64px 使用 32-bit DIB BMP 兼顾全版本 Windows
        if size >= 128:
            blob = _image_to_png_bytes(img)
        else:
            blob = _image_to_ico_dib_bytes(img)

        dim_byte = 0 if size >= 256 else size
        entry = struct.pack(
            "<BBBBHHII",
            dim_byte,   # bWidth (0 表示 256)
            dim_byte,   # bHeight
            0,          # bColorCount
            0,          # bReserved
            1,          # wPlanes
            32,         # wBitCount
            len(blob),  # dwBytesInRes
            offset,     # dwImageOffset
        )
        entries.extend(entry)
        payloads.extend(blob)
        offset += len(blob)

    return header + bytes(entries) + bytes(payloads)


def build_qa_preview_sheet(frames: list[tuple[int, QImage]], out_path: Path) -> None:
    """生成深/浅双桌面背景下的全尺寸视觉验收拼图，便于人工逐档质检。"""
    sheet_w, sheet_h = 920, 420
    canvas = QImage(sheet_w, sheet_h, QImage.Format.Format_ARGB32)
    canvas.fill(QColor("#11151D"))

    p = QPainter(canvas)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    # 上半部分：深色壁纸模拟；下半部分：浅色壁纸模拟
    p.fillRect(0, 0, sheet_w, 210, QColor("#141B29"))
    p.fillRect(0, 210, sheet_w, 210, QColor("#EDF2F7"))
    p.setPen(QColor("#334155"))
    p.drawLine(0, 210, sheet_w, 210)

    # 从大到小横向排列（256, 128, 64, 48, 32, 24, 16）
    ordered = sorted(frames, key=lambda item: item[0], reverse=True)
    x = 24
    for size, img in ordered:
        draw_size = min(size, 152)  # 256px 展示时缩至 152px 方便一图全览
        # 深底行
        y_dark = (210 - draw_size) // 2 - 8
        p.drawImage(QRectF(x, y_dark, draw_size, draw_size), img)
        p.setPen(QColor("#CBD5E1"))
        p.drawText(x, 198, f"{size}px")
        # 浅底行
        y_light = 210 + (210 - draw_size) // 2 - 8
        p.drawImage(QRectF(x, y_light, draw_size, draw_size), img)
        p.setPen(QColor("#334155"))
        p.drawText(x, 406, f"{size}px")
        x += max(draw_size, 52) + 28

    p.end()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(str(out_path), "PNG")


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    _ = app

    RESOURCES_DIR.mkdir(parents=True, exist_ok=True)

    # 1. 保存永久 256x256 矢量母版 SVG
    svg_large = build_d1_svg("large")
    svg_medium = build_d1_svg("medium")
    svg_small = build_d1_svg("small")

    svg_path = RESOURCES_DIR / "pmos.svg"
    svg_path.write_text(svg_large, encoding="utf-8")

    # 2. 按光学分级渲染 7 档透明图标帧
    frames: list[tuple[int, QImage]] = []
    for size in ICON_SIZES:
        if size <= 24:
            svg_src = svg_small
        elif size <= 32:
            svg_src = svg_medium
        else:
            svg_src = svg_large
        img = render_svg_to_image(svg_src, size, supersample=4)
        frames.append((size, img))

    # 3. 保存 256px 预览 PNG 与 7 档多分辨率 ICO
    png_256_path = RESOURCES_DIR / "pmos_256.png"
    frames[-1][1].save(str(png_256_path), "PNG")

    ico_path = RESOURCES_DIR / "pmos.ico"
    ico_bytes = pack_ico(frames)
    ico_path.write_bytes(ico_bytes)

    # 可选：若通过 --qa-sheet 传入路径，则导出深/浅背景全尺寸验收图
    if "--qa-sheet" in sys.argv:
        idx = sys.argv.index("--qa-sheet")
        if idx + 1 < len(sys.argv):
            build_qa_preview_sheet(frames, Path(sys.argv[idx + 1]))

    print(f"已生成矢量母版：{svg_path}")
    print(f"已生成高清预览：{png_256_path}")
    print(f"已生成多帧图标：{ico_path}（{len(ico_bytes):,} 字节，含尺寸：{', '.join(str(s) for s in ICON_SIZES)}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
