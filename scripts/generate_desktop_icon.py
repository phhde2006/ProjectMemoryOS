"""将写实星仪封装为工作台和 Windows 宿主的品牌资源。

母图仅在构建时读取。窗口内保留透明星仪，系统图标使用满幅星空底，避免在 Dock 中显得过小。
小尺寸使用 32 位 BGRA DIB 与 AND 掩码，128 和 256 像素使用 PNG 图标帧。
"""

from __future__ import annotations

import argparse
import base64
import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import QApplication

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RESOURCES_DIR = PROJECT_ROOT / "app" / "desktop" / "resources"
BRAND = PROJECT_ROOT / "workbench" / "art" / "pmos-orbit.png"
DOCK = PROJECT_ROOT / "workbench" / "art" / "pmos-dock.png"
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)


def icon_frames(source: Path) -> list[tuple[int, QImage]]:
    original = QImage(str(source))
    if original.isNull() or not original.hasAlphaChannel():
        raise ValueError("图标母图缺失或不包含透明通道")
    if original.width() != original.height() or original.width() < max(ICON_SIZES):
        raise ValueError("图标母图必须是至少 256 像素的正方形")
    # 预乘透明度可避免边缘的透明像素在缩放时产生杂色。
    source_image = original.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    return [
        (size, source_image.scaled(
            size, size, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ).convertToFormat(QImage.Format.Format_ARGB32))
        for size in ICON_SIZES
    ]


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
    sheet_w, sheet_h = 920, 610
    canvas = QImage(sheet_w, sheet_h, QImage.Format.Format_ARGB32)
    canvas.fill(QColor("#11151D"))

    p = QPainter(canvas)
    p.setFont(QFont("Consolas", 10))
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    # 上半部分：深色壁纸模拟；下半部分：浅色壁纸模拟
    p.fillRect(0, 0, sheet_w, 305, QColor("#141B29"))
    p.fillRect(0, 305, sheet_w, 305, QColor("#EDF2F7"))
    p.setPen(QColor("#334155"))
    p.drawLine(0, 305, sheet_w, 305)

    # 从大到小横向排列（256, 128, 64, 48, 32, 24, 16）
    ordered = sorted(frames, key=lambda item: item[0], reverse=True)
    x = 24
    for size, img in ordered:
        draw_size = size  # 每一格均按该图标的原始像素数显示
        # 深底行
        y_dark = (305 - draw_size) // 2 - 10
        p.drawImage(QRectF(x, y_dark, draw_size, draw_size), img)
        p.setPen(QColor("#CBD5E1"))
        p.drawText(x, 291, f"{size}px")
        # 浅底行
        y_light = 305 + (305 - draw_size) // 2 - 10
        p.drawImage(QRectF(x, y_light, draw_size, draw_size), img)
        p.setPen(QColor("#334155"))
        p.drawText(x, 596, f"{size}px")
        x += max(draw_size, 52) + 28

    p.end()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(str(out_path), "PNG")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qa-sheet", type=Path, help="可选的深浅背景图标验收图")
    parser.add_argument("--check", action="store_true", help="只检查打包结果是否与母图一致")
    args = parser.parse_args()
    app = QApplication.instance() or QApplication([sys.argv[0]])
    frames = icon_frames(DOCK)
    png = _image_to_png_bytes(icon_frames(BRAND)[-1][1])
    # 保留旧版资源名与 SVG 读取接口。自包含的图像不依赖任何网络和外部文件。
    data = base64.b64encode(png).decode("ascii")
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        'width="256" height="256" viewBox="0 0 256 256">\n'
        '  <title>记忆工坊</title>\n'
        f'  <image x="0" y="0" width="256" height="256" xlink:href="data:image/png;base64,{data}"/>\n'
        '</svg>\n'
    )
    targets = {"pmos_256.png": png, "pmos.svg": svg.encode("utf-8"), "pmos.ico": pack_ico(frames)}
    if not args.check:
        RESOURCES_DIR.mkdir(parents=True, exist_ok=True)
    for name, payload in targets.items():
        dest = RESOURCES_DIR / name
        if not dest.is_file() or dest.read_bytes() != payload:
            if args.check:
                raise SystemExit(f"资源与图标母图不一致，需重新生成 {name}")
            dest.write_bytes(payload)
        print(f"{name}  {len(payload):,} bytes")
    if args.qa_sheet:
        build_qa_preview_sheet(frames, args.qa_sheet)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
