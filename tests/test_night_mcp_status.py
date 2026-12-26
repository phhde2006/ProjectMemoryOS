"""只在合成用户目录中检查客户端配置，禁止执行任何配置里声明的命令。"""

from __future__ import annotations

import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from app.core.config import ConfigManager
from app.core.container import MemoryOSRuntime
from app.workbench import mcp_status
from app.workbench.api import Host
from app.workbench.system import _signal_sources


@pytest.fixture
def setup(tmp_path, monkeypatch):
    home = tmp_path / "用户"
    local, roaming = home / "AppData/Local", home / "AppData/Roaming"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    project = tmp_path / "临时项目"
    (project / "config").mkdir(parents=True)
    (project / "config/settings.yaml").write_text("paths:\n  data_dir: data\n", encoding="utf-8")
    (project / "scripts").mkdir()
    (project / "scripts/run_mcp.py").write_text("raise RuntimeError()", encoding="utf-8")
    cfg = ConfigManager.load(project_root=project, env={
        "PMOS_MIGRATIONS_DIR": str(Path(__file__).resolve().parents[1] / "migrations"),
        "PMOS_BACKUPS_DIR": str(tmp_path / "backups"),
    })
    assert all(p.is_relative_to(tmp_path) for p in (
        cfg.db_path, cfg.vault_dir, cfg.cas_dir, cfg.logs_dir, cfg.backups_dir, cfg.config_dir
    ))
    paths = {
        "Codex": home / ".codex/config.toml",
        "Claude": local / "Claude-3p/claude_desktop_config.json",
        "Antigravity": home / ".gemini/config/mcp_config.json",
    }
    return SimpleNamespace(cfg=cfg, root=project, home=home, local=local, roaming=roaming, paths=paths)


def _entry(root: Path, client="Claude"):
    return dict(command=sys.executable, args=[str(root / "scripts/run_mcp.py"), "--transport", "stdio",
                "--client-name", client, "--profile", "core", "--permission-level", "read"],
                env={"PMOS_PROJECT_ROOT": str(root), "UNRELATED_FIELD": "synthetic-private-value"})


def _put(path: Path, server: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".toml":
        raw = "[mcp_servers.project-memory-os]\n"
        for key, value in server.items():
            if key != "env":
                raw += f"{key} = {json.dumps(value, ensure_ascii=False)}\n"
        raw += "[mcp_servers.project-memory-os.env]\n"
        for key, value in server.get("env", {}).items():
            raw += f"{key} = {json.dumps(value, ensure_ascii=False)}\n"
    else:
        raw = json.dumps({"mcpServers": {"project-memory-os": server}}, ensure_ascii=False)
    path.write_text(raw, encoding="utf-8-sig")


def test_isolated_runtime_does_not_inspect_user_configuration(runtime, monkeypatch):
    def forbidden(*args):
        pytest.fail("隔离的数据库不能探查个人客户端配置")

    monkeypatch.setattr(mcp_status, "_client_document", forbidden)
    assert set(mcp_status.read_configured(runtime.config).values()) == {None}


def test_three_clients_current_settings_override_activity_on_refresh(setup):
    cfg, paths = setup.cfg, setup.paths
    marker = setup.local / "Claude/claude_desktop_config.json"
    marker.parent.mkdir(parents=True)
    marker.write_text('{"deploymentMode":"3p"}', encoding="utf-8")
    with MemoryOSRuntime(cfg, start_jobs=False) as rt:
        rt.credentials.has_credential = lambda _: False
        host = Host(rt, debug_errors=True)
        assert host.call("open_session", body={"protocol": 1, "build": "test-mcp-status"})["status"] == 200

        def status():
            reply = host.call("system")
            assert reply["status"] == 200
            clients = reply["data"]["mcp_clients"]
            assert not any(r["api_authorized"] or r["last_activity_at"] for r in clients)
            assert "synthetic-private-value" not in str(reply) and str(setup.home) not in str(reply)
            return {r["client"]: r["read_configured"] for r in clients}

        initial = status()
        assert initial == {"ChatGPT": False, "Claude": False, "Antigravity": False}
        for client, path in paths.items():
            _put(path, _entry(setup.root, client))
        assert status() == dict.fromkeys(initial, True)
        for client, path in paths.items():
            _put(path, {**_entry(setup.root, client), "enabled": False})
        assert status() == initial
        for path in paths.values():
            path.unlink()
        assert status() == initial


def test_installed_and_portable_cli_match_only_the_same_library(setup, monkeypatch):
    install = setup.home / "应用目录"
    install.mkdir(parents=True)
    exe = install / "pmos.exe"
    exe.touch()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(install / "ProjectMemoryOS.Desktop.exe"))
    command = dict(command=str(exe), args=["mcp", "--profile", "readonly", "--permission-level", "read"])
    _put(setup.paths["Codex"], command)
    assert mcp_status.read_configured(setup.cfg)["Codex"] is False
    (setup.root / "scripts/run_mcp.py").unlink()
    _put(setup.paths["Codex"], {**command, "env": {"PMOS_PROJECT_ROOT": str(setup.root)}})
    assert mcp_status.read_configured(setup.cfg)["Codex"] is True
    installed = setup.local / "ProjectMemoryOS"
    (installed / "config").mkdir(parents=True)
    (installed / "config/settings.yaml").write_text("{}", encoding="utf-8")
    cfg = ConfigManager.load(project_root=installed, env={})
    _put(setup.paths["Codex"], {**command, "cwd": str(install)})
    assert mcp_status.read_configured(cfg)["Codex"] is True
    (install / "PORTABLE_MODE").touch()
    assert mcp_status.read_configured(cfg)["Codex"] is False
    (install / "config").mkdir()
    (install / "config/settings.yaml").write_text("{}", encoding="utf-8")
    portable = ConfigManager.load(project_root=install, env={})
    assert mcp_status.read_configured(portable)["Codex"] is True
    for wrong in ({"command": str(setup.root / "pmos.exe")}, {"args": ["doctor"]},
                  {"env": {"PMOS_DATA_DIR": str(setup.root)}}):
        _put(setup.paths["Codex"], {**command, **wrong})
        assert mcp_status.read_configured(portable)["Codex"] is False


def test_history_does_not_mean_configured(setup):
    ctx = SimpleNamespace(rt=SimpleNamespace(config=setup.cfg), all=lambda query: [
        {"client": "Claude Desktop", "at": "2026-01-01T00:00:00Z"},
    ])
    row = next(row for row in _signal_sources(ctx) if row["client"] == "Claude")
    assert row["last_activity_at"] and row["read_configured"] is False


@pytest.mark.parametrize("change", [
    {"disabled": True}, {"enabled": "false"}, {"type": "sse"}, {"url": "invalid"},
    {"command": "powershell.exe"}, {"command": "//invalid-share/python.exe"},
    {"args": []}, {"args": "run_mcp.py"}, {"args": ["--transport", "stdio"]},
    {"enabled_tools": []}, {"disabledTools": ["pmos_search", "pmos_read", "pmos_brief"]},
    {"env": {"PMOS_PROJECT_ROOT": "elsewhere"}}, {"env": {"PMOS_CONFIG_DIR": "elsewhere"}},
    {"env": {"PMOS_DATA_DIR": "different-library"}}, {"env": {"PMOS_DB_PATH": "other.db"}},
])
def test_disabled_invalid_and_other_library_entries_do_not_count(setup, change):
    _put(setup.paths["Antigravity"], {**_entry(setup.root), **change})
    assert mcp_status.read_configured(setup.cfg)["Antigravity"] is False


@pytest.mark.parametrize("args", [
    ["--transport", "streamable-http"], ["--transport=sse"], ["--profile", "invalid"],
    ["--permission-level=invalid"], ["--transport"], ["--unknown"], ["--port=nan"],
])
def test_invalid_server_options_fail_closed(setup, args):
    entry = _entry(setup.root)
    entry["args"] = entry["args"][:1] + args
    _put(setup.paths["Claude"], entry)
    assert mcp_status.read_configured(setup.cfg)["Claude"] is False


def test_wrong_project_script_and_missing_executable_are_rejected(setup):
    entry = _entry(setup.root)
    path = setup.paths["Codex"]
    _put(path, {**entry, "command": str(setup.root / "missing/python.exe")})
    assert not mcp_status.read_configured(setup.cfg)["Codex"]
    other = setup.home / "other/scripts/run_mcp.py"
    other.parent.mkdir(parents=True)
    other.write_text("raise RuntimeError()", encoding="utf-8")
    entry["args"][0] = str(other)
    _put(path, entry)
    assert not mcp_status.read_configured(setup.cfg)["Codex"]


def test_legacy_paths_and_active_deployment_precedence(setup, monkeypatch):
    alternate = setup.home / "codex-home"
    monkeypatch.setenv("CODEX_HOME", str(alternate))
    _put(setup.paths["Codex"], _entry(setup.root))
    _put(setup.roaming / "Claude/claude_desktop_config.json", _entry(setup.root))
    _put(setup.home / ".gemini/antigravity/mcp_config.json", _entry(setup.root))
    assert mcp_status.read_configured(setup.cfg) == {"Codex": False, "Claude": True, "Antigravity": True}
    _put(alternate / "config.toml", _entry(setup.root))
    marker = setup.local / "Claude/claude_desktop_config.json"
    marker.parent.mkdir(parents=True)
    marker.write_text('{"deploymentMode":"3p"}', encoding="utf-8")
    _put(setup.paths["Antigravity"], {**_entry(setup.root), "disabled": True})
    assert mcp_status.read_configured(setup.cfg) == {"Codex": True, "Claude": False, "Antigravity": False}
    _put(setup.paths["Claude"], _entry(setup.root))
    assert mcp_status.read_configured(setup.cfg)["Claude"] is True


@pytest.mark.parametrize("payload", [
    b"{", b"\xff\xfe", b'{"mcpServers": {}, "mcpServers": {}}', b"[" * 2000, b" " * (mcp_status._LIMIT + 1),
])
def test_malformed_files_return_unknown_without_blocking_other_clients(setup, payload):
    _put(setup.paths["Codex"], _entry(setup.root))
    path = setup.paths["Claude"]
    path.parent.mkdir(parents=True)
    path.write_bytes(payload)
    assert mcp_status.read_configured(setup.cfg) == {"Codex": True, "Claude": None, "Antigravity": False}


def test_relative_script_needs_explicit_cwd_and_valid_read_profile(setup):
    entry = _entry(setup.root)
    entry["args"] = ["scripts/run_mcp.py", "--profile=readonly", "--transport=stdio"]
    path = setup.paths["Codex"]
    _put(path, entry)
    assert mcp_status.read_configured(setup.cfg)["Codex"] is False
    _put(path, {**entry, "cwd": str(setup.root)})
    assert mcp_status.read_configured(setup.cfg)["Codex"] is True


def test_store_fallback_and_repaired_toml_are_read_without_restart(setup):
    path = setup.local / "Packages/AnthropicPBC.Claude_0123456789abc/LocalCache/Roaming/Claude/claude_desktop_config.json"
    _put(path, _entry(setup.root))
    codex = setup.paths["Codex"]
    codex.parent.mkdir(parents=True)
    codex.write_text("[mcp_servers", encoding="utf-8")
    assert mcp_status.read_configured(setup.cfg) == {"Codex": None, "Claude": True, "Antigravity": False}
    _put(codex, _entry(setup.root, "Codex"))
    assert mcp_status.read_configured(setup.cfg)["Codex"] is True


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 的环境变量名不区分大小写")
def test_lowercase_database_override_cannot_select_a_different_library(setup):
    entry = _entry(setup.root)
    entry["env"]["pmos_db_path"] = "other.db"
    _put(setup.paths["Codex"], entry)
    assert mcp_status.read_configured(setup.cfg)["Codex"] is False
