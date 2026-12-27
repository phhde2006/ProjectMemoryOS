"""Pack Vite output as Qt read-only resources. Run with the desktop interpreter."""

import os
import subprocess
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape
import PySide6

root = Path(__file__).resolve().parent
dist = root / "dist"
target = root.parent / "app/desktop/resources/workbench.rcc"
rcc = Path(PySide6.__file__).parent / ("rcc.exe" if os.name == "nt" else "Qt/libexec/rcc")
fonts = {"SmileySans-Oblique.ttf", "SpaceGrotesk.ttf", "OFL-SmileySans.txt", "OFL-SpaceGrotesk.txt"}
files = sorted(
    p.relative_to(dist)
    for p in dist.rglob("*")
    if p.is_file() and (
        p.suffix in {".js", ".css", ".html", ".svg", ".webp"} or p.name == "pmos_256.png" or p.name in fonts
    )
)
missing = {Path(name) for name in ("index.html", "porcelain.js", "pmos_256.png", *fonts)} - set(files)
if missing:
    raise RuntimeError("请重新构建前端，缺少离线资源 " + "、".join(sorted(map(str, missing))))
qrc = dist / "porcelain.qrc"
qrc.write_text(
    '<RCC><qresource prefix="/workbench">'
    + "".join("<file>" + escape(p.as_posix()) + "</file>" for p in files)
    + "</qresource></RCC>",
    encoding="utf8",
)
# 先在同一分区独立生成资源，构建失败时保留当前版本，避免写坏运行中的工作台。
with tempfile.TemporaryDirectory(dir=target.parent, prefix=".pmos-build-") as work:
    candidate = Path(work) / target.name
    subprocess.run([str(rcc), "--binary", "--no-compress", str(qrc), "-o", str(candidate)], check=True)
    if not candidate.stat().st_size:
        raise RuntimeError("离线资源为空，未替换当前版本")
    os.replace(candidate, target)
print(target.name, target.stat().st_size)
