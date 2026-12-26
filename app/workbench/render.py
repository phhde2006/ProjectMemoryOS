"""Isolated, pathless decoder. Stdin is a verified, bounded snapshot, stdout only WebP."""

import io
import math
import re
import struct
import sys
import zipfile


def model(raw, size, view):
    from PIL import Image, ImageDraw

    n = struct.unpack_from("<I", raw, 80)[0]
    if not (0 < n <= 150000 and len(raw) == 84 + n * 50):
        raise ValueError()
    points = []
    for off in range(84, len(raw), 50):
        for i in range(3):
            x, y, z = struct.unpack_from("<fff", raw, off + 12 + i * 12)
            if not all(math.isfinite(v) and abs(v) < 1e12 for v in (x, y, z)):
                raise ValueError()
            points.append(
                ((x - y) * 0.707, (x + y) * 0.36 - z * 0.857) if view == 1 else (x, -z if view == 2 else y)
            )
    lo, hi = map(min, zip(*points)), map(max, zip(*points))
    x0, y0 = lo
    x1, y1 = hi
    scale = 0.85 * size / max(x1 - x0, y1 - y0, 1e-6)
    img = Image.new("RGB", (size, size), "#f0f2f5")
    draw = ImageDraw.Draw(img)
    for i in range(0, len(points), 3):
        draw.polygon(
            [
                (size / 2 + (x - 0.5 * (x0 + x1)) * scale, size / 2 + (y - 0.5 * (y0 + y1)) * scale)
                for x, y in points[i : i + 3]
            ],
            outline="#445a72",
        )
    return img


def decode(raw, kind, size, view):
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = 32_000_000
    if kind == "slides":
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if len(z.infolist()) > 4000 or sum(x.file_size for x in z.infolist()) > 134217728:
                raise OverflowError()
            thumb = next(
                x
                for x in z.infolist()
                if x.filename
                in ("docProps/thumbnail.jpeg", "docProps/thumbnail.jpg", "docProps/thumbnail.png")
            )
            if thumb.file_size > 8 * 1024**2:
                raise OverflowError()
            raw = z.read(thumb)
    if kind == "svg":
        from defusedxml.ElementTree import fromstring
        from resvg_py import svg_to_bytes

        if len(raw) > 2 * 1024**2:
            raise OverflowError()
        text = raw.decode("utf-8-sig")
        root = fromstring(text, forbid_dtd=True)
        if root.tag.split("}")[-1] != "svg":
            raise ValueError()
        for el in root.iter():
            if el.tag.split("}")[-1].lower() in {
                "script",
                "foreignobject",
                "image",
                "feimage",
                "style",
                "filter",
                "animate",
                "set",
            }:
                raise ValueError()
            for k, v in el.attrib.items():
                key = k.split("}")[-1].lower()
                if (
                    key.startswith("on")
                    or (key == "href" and not v.startswith("#"))
                    or ("url" in v.lower() and re.search(r"url\s*\(\s*(?!#)", v, re.I))
                ):
                    raise ValueError()
        # 宽高是等比缩放的边界。明确 CSS 标准分辨率，兼容用厘米、毫米指定尺寸的 SVG。
        raw = svg_to_bytes(svg_string=text, skip_system_fonts=True, width=size, height=size, dpi=96.0)
    if kind in ("model", "model_3d"):
        img = model(raw, size, view)
    else:
        img = Image.open(io.BytesIO(raw), formats=["PNG", "JPEG", "WEBP", "GIF", "BMP"])
        if img.width * img.height > 32_000_000:
            raise OverflowError()
        img.thumbnail((size, size), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    clean = img.convert("RGBA")
    clean.info.clear()
    clean.save(out, format="WEBP", quality=88, method=2)
    return out.getvalue()


def main(args):
    try:
        sys.stdout.buffer.write(
            decode(sys.stdin.buffer.read(64 * 1024**2 + 1), args[0], int(args[1]), int(args[2]))
        )
    except OverflowError:
        return 3
    except Exception:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
