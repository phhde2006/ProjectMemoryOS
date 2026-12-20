"""Pack Vite output as Qt read-only resources. Run with the desktop interpreter."""

import os
import subprocess
from pathlib import Path
from xml.sax.saxutils import escape
import PySide6

root = Path(__file__).resolve().parent
dist = root / "dist"
target = root.parent / "app/desktop/resources/workbench.rcc"
rcc = Path(PySide6.__file__).parent / ("rcc.exe" if os.name == "nt" else "Qt/libexec/rcc")
files = sorted(
    p.relative_to(dist)
    for p in dist.rglob("*")
    if p.is_file() and p.suffix in {".js", ".css", ".html", ".svg"}
)
assert Path("index.html") in files and Path("porcelain.js") in files
qrc = dist / "porcelain.qrc"
qrc.write_text(
    '<RCC><qresource prefix="/workbench">'
    + "".join("<file>" + escape(p.as_posix()) + "</file>" for p in files)
    + "</qresource></RCC>",
    encoding="utf8",
)
subprocess.run([str(rcc), "--binary", "--no-compress", str(qrc), "-o", str(target)], check=True)
print(target.name, target.stat().st_size)
