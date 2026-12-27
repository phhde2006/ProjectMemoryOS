"""从锁定的工作台依赖和发行环境收集第三方许可，不复制 site-packages 或本机配置。"""
from __future__ import annotations

import json
import sys
import tomllib
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]


def runtime_distributions():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
    pending = [*project["dependencies"], *project["optional-dependencies"]["workbench"], "pyinstaller"]
    seen = set()
    while pending:
        req = Requirement(pending.pop())
        if req.marker and not req.marker.evaluate({"extra": ""}):
            continue
        name = canonicalize_name(req.name)
        if name in seen:
            continue
        seen.add(name)
        dist = metadata.distribution(name)
        yield dist
        if name != "pyinstaller":
            pending.extend(dist.requires or [])


def notices():
    yield """Project Memory OS / Third-party notices

The project license is in LICENSE. Third-party components retain their own terms.
Qt, Qt for Python and Shiboken are dynamically linked and supplied under the
GNU LGPL v3. The special terms of the application license do not restrict the
rights provided under these third-party licenses. The Qt libraries are in
_internal/PySide6 and can be replaced by compatible builds.

Qt sources and original distribution
https://download.qt.io/official_releases/qt/
https://download.qt.io/official_releases/QtForPython/
https://code.qt.io/cgit/pyside/pyside-setup.git/
https://code.qt.io/cgit/qt/qtwebengine.git/
https://doc.qt.io/qtforpython-6/licenses.html
https://doc.qt.io/qt-6/qtwebengine-licensing.html

Qt WebEngine contains Chromium and other components. See chrome://credits
in a compatible Qt WebEngine browser for the Chromium attribution list.
The application runs its own local WebEngine page with navigation restricted.
"""
    for name in ("LGPL-3.0-only.txt", "GPL-3.0-only.txt"):
        yield (ROOT / "packaging/licenses" / name).read_text("utf-8")
    for face, file_name in (("Smiley Sans", "OFL-SmileySans.txt"), ("Space Grotesk", "OFL-SpaceGrotesk.txt")):
        yield face + " (desktop and workbench)\n" + (ROOT / "workbench/public" / file_name).read_text("utf-8")
    yield f"Python {sys.version.split()[0]}\n" + (Path(sys.base_prefix) / "LICENSE.txt").read_text("utf-8")
    for dist in sorted(runtime_distributions(), key=lambda d: d.name.casefold()):
        yield f"{dist.name} {dist.version} · https://pypi.org/project/{dist.name}/{dist.version}/"
        if canonicalize_name(dist.name).startswith(("pyside6-", "shiboken6")):
            yield "LGPL-3.0-only (see the GNU license texts above)"
            continue
        files = [
            path for path in dist.files or []
            if any(s.endswith(".dist-info") for s in path.parts)
            and path.name.lower().startswith(("license", "copying", "notice"))
        ]
        if not files:
            raise ValueError(f"未找到 {dist.name} 的许可文件")
        for path in sorted(files):
            yield path.locate().read_bytes().decode("utf-8-sig", errors="replace")
    workbench = ROOT / "workbench"
    lock = json.loads((workbench / "package-lock.json").read_text("utf-8"))
    for module, entry in sorted(lock["packages"].items()):
        if not module or entry.get("dev"):
            continue
        directory = (workbench / module).resolve()
        if not directory.is_relative_to((workbench / "node_modules").resolve()):
            raise ValueError("工作台依赖目录异常")
        licenses = sorted(p for p in directory.glob("LICENSE*") if p.is_file())
        if not licenses:
            raise ValueError(f"请先运行 npm ci --prefix workbench，缺少 {module} 的许可")
        yield f"{module.removeprefix('node_modules/')} {entry['version']}"
        for path in licenses:
            yield path.read_text("utf-8-sig")


if __name__ == "__main__":
    Path(sys.argv[1]).write_text("\n\n".join(n.strip() for n in notices()) + "\n", encoding="utf-8")
