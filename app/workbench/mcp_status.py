"""只读识别当前项目的本机 MCP 配置。既不执行外部命令，也不据此宣称客户端在线。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat
import sys
import tomllib

import yaml

from app.core.config import AppConfig, get_frozen_runtime_root, is_frozen_bundle
from app.mcp.permissions import CORE_READONLY_TOOLS, MCPPermissionLevel, MCPProfile, TOOL_REQUIRED_PERMISSION

_LIMIT = 1024 * 1024
_CLIENTS = ("Codex", "Claude", "Antigravity")
_READ_TOOLS = {name for name, level in TOOL_REQUIRED_PERMISSION.items() if level == MCPPermissionLevel.READ}
_ERRORS = (OSError, ValueError, TypeError, OverflowError, RecursionError, RuntimeError, yaml.YAMLError)


def _local(path: Path) -> bool:
    # 配置中的网络共享、设备路径和相对用户目录不得引起网络访问。
    return path.is_absolute() and not str(path).replace("\\", "/").startswith("//")


def _read(path: Path) -> str | None:
    if not _local(path):
        raise ValueError
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > _LIMIT:
        raise ValueError
    with path.open("rb") as stream:
        data = stream.read(_LIMIT + 1)
    if len(data) > _LIMIT:
        raise ValueError
    return data.decode("utf-8-sig")


def _unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError
    return obj


def _load(path: Path) -> dict | None:
    raw = _read(path)
    if raw is None:
        return None
    doc = tomllib.loads(raw) if path.suffix == ".toml" else json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(doc, dict):
        raise ValueError
    return doc


def _same(raw, expected: Path, base: Path | None = None) -> bool:
    if not isinstance(raw, str) or not raw.strip() or "\0" in raw:
        return False
    path = Path(raw)
    if not path.is_absolute() and base is not None:
        path = base / path
    return _local(path) and Path(os.path.normpath(path)) == expected


def _same_library(cfg: AppConfig) -> bool:
    # 临时工作台可借用源码目录运行，但若数据库不同，不能继承本人客户端的配置状态。
    root = cfg.project_root
    if not _local(root) or cfg.config_dir != root / "config":
        return False
    if is_frozen_bundle():
        if not Path(sys.executable).with_name("pmos.exe").is_file():
            return False
    elif not (root / "scripts/run_mcp.py").is_file():
        return False
    raw = _read(cfg.config_dir / "settings.yaml")
    if raw is None:
        return False
    values = yaml.safe_load(raw) or {}
    if not isinstance(values, dict):
        return False
    paths, database = values.get("paths", {}), values.get("database", {})
    if not isinstance(paths, dict) or not isinstance(database, dict):
        return False
    return (_same(paths.get("data_dir", "data"), cfg.data_dir, root)
            and cfg.db_path == cfg.data_dir / "database" / database.get("filename", "project_memory_os.db"))


def _client_document(client: str) -> dict | None:
    home = Path.home()
    local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData/Local")
    roaming = Path(os.environ.get("APPDATA") or home / "AppData/Roaming")
    if client == "Codex":
        return _load(Path(os.environ.get("CODEX_HOME") or home / ".codex") / "config.toml")
    store_fallback = False
    if client == "Antigravity":
        options = [home / ".gemini/config/mcp_config.json", home / ".gemini/antigravity/mcp_config.json",
                   home / ".gemini/antigravity-ide/mcp_config.json", home / ".antigravity/mcp_config.json",
                   roaming / "Antigravity/User/mcp_config.json"]
    else:
        name = "claude_desktop_config.json"
        # Windows 在常规目录中保留部署模式指针。3p 模式下不能被旧 Store 配置误导。
        pointer = local / "Claude" / name
        marker = _load(pointer) or {}
        third_party = [local / "Claude-3p" / name, roaming / "Claude-3p" / name]
        if marker.get("deploymentMode") == "3p":
            options = third_party
        else:
            options = [roaming / "Claude" / name]
            if "mcpServers" in marker:
                options.append(pointer)
            options.extend([home / "Library/Application Support/Claude" / name, home / ".config/Claude" / name])
            if "deploymentMode" not in marker:
                options.extend(third_party)
            options.append(local / "Packages/Claude_pzs8sxrjxfjjc/LocalCache/Roaming/Claude" / name)
            store_fallback = True
    # 第一个存在的配置拥有优先权。显式停用或清空后，不能从旧版本目录重新激活。
    for path in options:
        doc = _load(path)
        if doc is not None:
            return doc
    if store_fallback and _local(local):
        # 仅在常规配置缺失时查看 Claude 的旧 Store 程序包，不递归查找其他应用。
        for package in (local / "Packages").glob("AnthropicPBC.Claude_*"):
            if re.fullmatch(r"AnthropicPBC\.Claude_[a-z0-9]{13}", package.name):
                doc = _load(package / "LocalCache/Roaming/Claude/claude_desktop_config.json")
                if doc is not None:
                    return doc
    return None


def _options(args: list[str], env: dict) -> set[str]:
    # 只解析 app.cli.mcp_main 支持的选项。不能用 argparse 向错误流回显任意配置文本。
    parsed = {}
    it = iter(args)
    for arg in it:
        if arg == "--start-jobs":
            continue
        flag, sep, value = arg.partition("=")
        if flag not in {"--transport", "--profile", "--permission-level", "--client-name", "--host", "--port"}:
            return set()
        if not sep:
            value = next(it, "")
        if not value or value.startswith("-") or flag in parsed:
            return set()
        parsed[flag] = value
    transport = parsed.get("--transport", env.get("PMOS_MCP_TRANSPORT", "stdio"))
    if transport != "stdio" or not 0 < int(parsed.get("--port", 8766)) <= 65535:
        return set()
    profile = MCPProfile(parsed.get("--profile", env.get("PMOS_MCP_PROFILE", "full")))
    MCPPermissionLevel(parsed.get("--permission-level", env.get("PMOS_MCP_PERMISSION_LEVEL", "read")))
    return set(CORE_READONLY_TOOLS) if profile != MCPProfile.FULL else _READ_TOOLS.copy()


def _matches(cfg: AppConfig, server) -> bool:
    if not isinstance(server, dict) or server.get("enabled", True) is not True or server.get("disabled", False) is not False:
        return False
    if server.get("type", "stdio") != "stdio" or any(k in server for k in ("url", "serverUrl", "httpUrl")):
        return False
    cmd, args, env = server.get("command"), server.get("args", []), server.get("env", {})
    if (not isinstance(cmd, str) or not isinstance(args, list) or len(args) > 64
            or not all(isinstance(arg, str) for arg in args) or not isinstance(env, dict)):
        return False
    if os.name == "nt":
        # Windows 环境变量名不区分大小写。只使用与项目定位和 MCP 选项有关的字段。
        env = _unique([(k.upper(), v) for k, v in env.items() if k.upper() in {
            "PMOS_PROJECT_ROOT", "PMOS_CONFIG_DIR", "PMOS_DATA_DIR", "PMOS_DB_PATH",
            "PMOS_MCP_PROFILE", "PMOS_MCP_PERMISSION_LEVEL", "PMOS_MCP_TRANSPORT",
        }])
    root = cfg.project_root
    for key, expected in (("PMOS_PROJECT_ROOT", root), ("PMOS_CONFIG_DIR", cfg.config_dir),
                          ("PMOS_DATA_DIR", cfg.data_dir), ("PMOS_DB_PATH", cfg.db_path)):
        if key in env and not _same(env[key], expected, root if key == "PMOS_DATA_DIR" else None):
            return False
    cwd = server.get("cwd")
    binary = Path(sys.executable).with_name("pmos.exe") if is_frozen_bundle() else None
    if cwd is not None and not _same(cwd, root) and not (binary and _same(cwd, binary.parent)):
        return False
    exe = Path(cmd)
    if not _local(exe):
        return False
    if binary is not None:
        # 安装版的可写目录和程序目录不同。只能识别同一套程序、同一个资料库。
        if exe != binary or args[:1] != ["mcp"]:
            return False
        if "PMOS_PROJECT_ROOT" not in env:
            default_root = get_frozen_runtime_root({"LOCALAPPDATA": os.environ.get("LOCALAPPDATA", "")})
            if root != default_root:
                return False
        args = args[1:]
    elif re.fullmatch(r"pythonw?(?:3(?:\.\d+)?)?(?:\.exe)?", exe.name, re.IGNORECASE):
        while args and args[0] in ("-u", "-B", "-Xutf8"):
            args = args[1:]
        if not args or not _same(args[0], root / "scripts/run_mcp.py", root if cwd else None):
            return False
        args = args[1:]
    elif exe.parent in (root / ".venv/Scripts", root / ".venv/bin"):
        if exe.stem.lower() == "pmos" and args[:1] == ["mcp"]:
            args = args[1:]
        elif exe.stem.lower() != "pmos-mcp":
            return False
    else:
        return False
    if not exe.is_file():
        return False
    tools = _options(args, env)
    for key in ("enabled_tools", "enabledTools", "disabled_tools", "disabledTools"):
        if key in server:
            names = server[key]
            if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
                return False
            if key.startswith("enabled"):
                tools.intersection_update(names)
            else:
                tools.difference_update(names)
    return bool(tools)


def read_configured(cfg: AppConfig) -> dict[str, bool | None]:
    """每次刷新重新核对。返回值仅为配置是否具备读取能力，异常和隔离库返回未知。"""
    result = dict.fromkeys(_CLIENTS)
    try:
        if not _same_library(cfg):
            return result
    except _ERRORS:
        return result
    for client in _CLIENTS:
        try:
            doc = _client_document(client) or {}
            servers = doc.get("mcp_servers" if client == "Codex" else "mcpServers", {})
            if not isinstance(servers, dict):
                continue
            result[client] = False
            for server in servers.values():
                try:
                    if _matches(cfg, server):
                        result[client] = True
                        break
                except _ERRORS:
                    continue
        except _ERRORS:
            # 无权限、格式错误或客户端正在重写文件时保留未知，不写日志、不缓存配置内容。
            continue
    return result
