"""冻结打包（安装版 / 绿色便携版）路径解析与统一 CLI 分发测试。"""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path
from xml.etree import ElementTree

import yaml

from app import __version__
from app.cli import resolve_project_root, unified_main
from app.core.config import (
    PORTABLE_MARKER_FILENAME,
    ConfigManager,
    get_bundle_root,
    get_frozen_runtime_root,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_release_versions_match_runtime():
    """发现桌面、默认配置或安装包中遗漏的版本更新。"""
    def source(name: str) -> str:
        return (PROJECT_ROOT / name).read_text(encoding="utf-8-sig")

    assert tomllib.loads(source("pyproject.toml"))["project"]["version"] == __version__
    assert yaml.safe_load(source("config/settings.yaml"))["version"] == __version__
    launcher = source("tools/windows-launcher/Launcher.cs")
    windows_version = __version__ + ".0"
    for name in ("AssemblyVersion", "AssemblyFileVersion"):
        assert f'{name}("{windows_version}")' in launcher
    assert f'AssemblyInformationalVersion("{__version__}")' in launcher
    manifest = ElementTree.fromstring(source("tools/windows-launcher/launcher.manifest"))
    assert manifest.find("{*}assemblyIdentity").get("version") == windows_version
    resource = source("tools/windows-launcher/DesktopHost.rc")
    for name in ("FileVersion", "ProductVersion"):
        assert f'{name.upper()} {windows_version.replace(".", ",")}' in resource
        assert f'VALUE "{name}", "{windows_version}\\0"' in resource
    assert f'#define MyAppVersion "{__version__}"' in source("packaging/pmos_installer.iss")
    for ext in ("setup.exe", "portable.zip"):
        assert f"/download/v{__version__}/ProjectMemoryOS-v{__version__}-win64-{ext}" in source("README.md")


def test_frozen_portable_mode_resolves_to_exe_dir_and_seeds_configs(tmp_path: Path, monkeypatch) -> None:
    """存在 PORTABLE_MODE 标记时，冻结程序以可执行文件同级目录作为可写根目录并自动补齐默认配置。"""
    exe_dir = tmp_path / "portable_app"
    bundle_dir = exe_dir / "_internal"
    (bundle_dir / "config").mkdir(parents=True)
    (bundle_dir / "migrations").mkdir(parents=True)
    (bundle_dir / "config" / "settings.yaml").write_text(
        (PROJECT_ROOT / "config" / "settings.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (exe_dir / PORTABLE_MARKER_FILENAME).write_text("portable\n", encoding="utf-8")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle_dir), raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "ProjectMemoryOS.exe"))
    monkeypatch.delenv("PMOS_PROJECT_ROOT", raising=False)

    assert get_bundle_root() == bundle_dir.resolve()
    assert get_frozen_runtime_root() == exe_dir.resolve()
    assert resolve_project_root() == exe_dir.resolve()

    cfg = ConfigManager.load()
    assert cfg.project_root == exe_dir.resolve()
    assert (exe_dir / "config" / "settings.yaml").is_file()
    # 便携目录无 migrations 时自动回退到只读内置 bundle/migrations
    assert cfg.migrations_dir == (bundle_dir / "migrations").resolve()
    assert cfg.settings.version == __version__


def test_frozen_installed_mode_uses_localappdata_when_no_portable_marker(tmp_path: Path, monkeypatch) -> None:
    """标准安装版（无 PORTABLE_MODE 标记）将数据与配置隔离在 %LOCALAPPDATA%\\ProjectMemoryOS。"""
    install_dir = tmp_path / "ProgramFiles" / "ProjectMemoryOS"
    bundle_dir = install_dir / "_internal"
    local_app_data = tmp_path / "UserLocalAppData"
    (bundle_dir / "config").mkdir(parents=True)
    (bundle_dir / "migrations").mkdir(parents=True)
    (bundle_dir / "config" / "settings.yaml").write_text(
        (PROJECT_ROOT / "config" / "settings.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle_dir), raising=False)
    monkeypatch.setattr(sys, "executable", str(install_dir / "ProjectMemoryOS.exe"))
    monkeypatch.delenv("PMOS_PROJECT_ROOT", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))

    expected_root = (local_app_data / "ProjectMemoryOS").resolve()
    assert get_frozen_runtime_root() == expected_root

    cfg = ConfigManager.load()
    assert cfg.project_root == expected_root
    assert (expected_root / "config" / "settings.yaml").is_file()
    assert cfg.migrations_dir == (bundle_dir / "migrations").resolve()


def test_existing_user_settings_do_not_pin_runtime_version(tmp_path):
    """升级保留已有配置，同时桌面、诊断与 API 读到当前程序版本。"""
    settings = tmp_path / "config/settings.yaml"
    settings.parent.mkdir()
    old = 'version: "3.0.0"\napi:\n  port: 18765\n'
    settings.write_text(old, encoding="utf8")
    cfg = ConfigManager.load(project_root=tmp_path, env={})
    assert cfg.settings.version == __version__
    assert cfg.settings.api.port == 18765
    assert settings.read_text("utf8") == old


def test_unified_cli_version_and_help(capsys) -> None:
    """`pmos --version` 与 `--help` 正常返回当前版本号与帮助文本。"""
    assert unified_main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == __version__

    assert unified_main(["--help"]) == 0
    help_out = capsys.readouterr().out
    assert "Project Memory OS CLI" in help_out
    assert "mcp" in help_out
    assert "backup" in help_out
