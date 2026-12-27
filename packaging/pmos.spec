# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 多入口单目录打包配置（共享 _internal/ 依赖）。

产出：
- dist/ProjectMemoryOS/ProjectMemoryOS.Desktop.exe  由独立启动器拉起的 PySide6 桌面宿主
- dist/ProjectMemoryOS/pmos.exe             统一 CLI（init/doctor/api/mcp/desktop/search/backup）
"""

from __future__ import annotations

from pathlib import Path
import tomllib

from PyInstaller.utils.win32 import versioninfo as vi

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
ICON_PATH = ROOT / "app" / "desktop" / "resources" / "pmos.ico"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]["version"]
NUMBERS = (*map(int, VERSION.split(".")), 0)


def version_info(name, description):
    fields = {
        "FileDescription": description, "FileVersion": VERSION,
        "InternalName": name, "OriginalFilename": name + ".exe",
        "ProductName": "Project Memory OS", "ProductVersion": VERSION,
    }
    return vi.VSVersionInfo(
        ffi=vi.FixedFileInfo(filevers=NUMBERS, prodvers=NUMBERS, fileType=1),
        kids=[
            vi.StringFileInfo([vi.StringTable("080404B0", [vi.StringStruct(k, v) for k, v in fields.items()])]),
            vi.VarFileInfo([vi.VarStruct("Translation", [0x0804, 1200])]),
        ],
    )

# 仅打包纯净静态资源与默认脱敏配置/迁移模板；严禁包含 data/、logs/、backups/、任何数据库或凭据
common_datas: list[tuple[str, str]] = []

for name in ("settings.yaml", "ai_routing.yaml", "exclusions.yaml", "policies.yaml", "sources.yaml"):
    common_datas.append((str(ROOT / "config" / name), "config"))
for name in ("antigravity_mcp.json", "codex_mcp.toml", "gemini_mcp.json", "opencode_mcp.json"):
    common_datas.append((str(ROOT / "config" / "mcp_examples" / name), "config/mcp_examples"))

for sql_file in sorted((ROOT / "migrations").glob("*.sql")):
    common_datas.append((str(sql_file), "migrations"))

resources_dir = ROOT / "app" / "desktop" / "resources"
for res_name in ("pmos.ico", "pmos.svg", "pmos_256.png", "workbench.rcc"):
    res_file = resources_dir / res_name
    if res_file.is_file():
        common_datas.append((str(res_file), "app/desktop/resources"))

icons_dir = resources_dir / "icons"
if icons_dir.is_dir():
    for svg_file in sorted(icons_dir.glob("*.svg")):
        common_datas.append((str(svg_file), "app/desktop/resources/icons"))

# 收集 HTTPS 根证书等必需数据
common_datas += collect_data_files("certifi")
terminal_binaries = collect_dynamic_libs("winpty", search_patterns=["*.dll", "OpenConsole.exe"])

common_hiddenimports: list[str] = sorted(
    set(
        [
            "uvicorn.logging",
            "uvicorn.loops",
            "uvicorn.loops.auto",
            "uvicorn.protocols",
            "uvicorn.protocols.http",
            "uvicorn.protocols.http.auto",
            "uvicorn.protocols.http.h11_impl",
            "uvicorn.protocols.websockets",
            "uvicorn.protocols.websockets.auto",
            "uvicorn.lifespan",
            "uvicorn.lifespan.on",
            "anyio._backends._asyncio",
            "starlette.routing",
            "starlette.middleware.cors",
            "sse_starlette",
            "sse_starlette.sse",
            "pydantic_settings",
            "watchdog.observers",
            "watchdog.observers.read_directory_changes",
            "PySide6.QtSvg",
            "PySide6.QtSvgWidgets",
            "PySide6.QtXml",
            "sqlite3",
            "ctypes.wintypes",
        ]
        + collect_submodules("app", on_error="warn")
        + collect_submodules("mcp", filter=lambda name: name != "mcp.cli" and not name.startswith("mcp.cli."), on_error="ignore")
    )
)

common_excludes: list[str] = [
    "pytest",
    "_pytest",
    "mcp.cli",
    "tkinter",
    "unittest",
    "test",
    "tests",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtLocation",
    "PySide6.QtPositioning",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtSql",
    "PySide6.QtTest",
]

a_desktop = Analysis(
    [str(ROOT / "packaging" / "entry_desktop.py")],
    pathex=[str(ROOT)],
    binaries=terminal_binaries,
    datas=common_datas,
    hiddenimports=common_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=common_excludes,
    noarchive=False,
    optimize=0,
)
pyz_desktop = PYZ(a_desktop.pure)
exe_desktop = EXE(
    pyz_desktop,
    a_desktop.scripts,
    [],
    exclude_binaries=True,
    name="ProjectMemoryOS.Desktop",
    version=version_info("ProjectMemoryOS.Desktop", "记忆工坊 · Project Memory OS"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON_PATH) if ICON_PATH.is_file() else None,
)

a_cli = Analysis(
    [str(ROOT / "packaging" / "entry_cli.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[],
    hiddenimports=common_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=common_excludes,
    noarchive=False,
    optimize=0,
)
pyz_cli = PYZ(a_cli.pure)
exe_cli = EXE(
    pyz_cli,
    a_cli.scripts,
    [],
    exclude_binaries=True,
    name="pmos",
    version=version_info("pmos", "Project Memory OS CLI"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON_PATH) if ICON_PATH.is_file() else None,
)

coll = COLLECT(
    exe_desktop,
    exe_cli,
    a_desktop.binaries,
    a_desktop.datas,
    a_cli.binaries,
    a_cli.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ProjectMemoryOS",
)
