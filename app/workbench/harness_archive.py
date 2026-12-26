"""项目册的本机归档视图。只核对已确认的主会话，不从标题、目录或正文猜测所属项目。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
from collections import defaultdict
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path

LINK_FILE = "desktop_project_sessions.json"
SOURCES = ("codex", "antigravity", "claude")
_ERRORS = (ValueError, TypeError, OSError, sqlite3.Error, RecursionError, OverflowError)
_SESSION = re.compile(r"[A-Za-z0-9_-]{1,160}")
_LIMIT = 1024 * 1024


def fingerprint(source: str, session_id: str) -> str:
    """绑定仅保留区分客户端的会话指纹。客户端的会话编号不会传给前端。"""
    if source not in SOURCES or not isinstance(session_id, str) or not _SESSION.fullmatch(session_id):
        raise ValueError("无效的会话标识")
    return hashlib.sha256(f"pmos-session-v1:{source}:{session_id}".encode()).hexdigest()


def _local(path: Path) -> bool:
    return path.is_absolute() and not str(path).replace("\\", "/").startswith("//")


def _read(path: Path, limit: int = _LIMIT) -> str:
    if not _local(path) or not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError
    with path.open("rb") as file:
        raw = file.read(limit + 1)
    if len(raw) > limit:
        raise ValueError
    return raw.decode("utf-8-sig")


def _links(path: Path, projects: set[str]) -> dict[str, dict[str, set[str]]]:
    doc = json.loads(_read(path))
    if not isinstance(doc, dict) or doc.get("version") != 1 or not isinstance(doc.get("projects"), dict):
        raise ValueError
    links = {source: defaultdict(set) for source in SOURCES}
    for pid, clients in doc["projects"].items():
        if pid not in projects:
            continue
        if not isinstance(clients, dict) or clients.keys() - set(SOURCES):
            raise ValueError
        for source, keys in clients.items():
            if not isinstance(keys, list):
                raise ValueError
            for key in keys:
                if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{64}", key):
                    raise ValueError
                links[source][key].add(pid)
    return links


def _rows(path: Path, query: str):
    if not _local(path) or not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError
    # 保留对 WAL 中最新提交的可见性，读取时不给写入方施加长时间等待。
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.1)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        return db.execute(query).fetchall()


def _codex(keys: set[str]) -> dict[str, bool]:
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    if not _local(home):
        raise ValueError
    # 只使用当前版本的状态库，旧版本迁移前的归档快照可能已失效。
    versions = {int(m[1]): path for path in home.glob("state_*.sqlite")
                if (m := re.fullmatch(r"state_(\d{1,6})\.sqlite", path.name))}
    if not versions:
        return {}
    rows = _rows(versions[max(versions)], """
        SELECT id, archived FROM threads
        WHERE coalesce(agent_role,'')='' AND coalesce(agent_path,'') IN ('','/root')
          AND lower(coalesce(source,'')) NOT LIKE '%subagent%'""")
    flags = {}
    for sid, archived in rows:
        if not isinstance(sid, str) or not _SESSION.fullmatch(sid) or archived not in (0, 1):
            continue
        key = fingerprint("codex", sid)
        if key in keys:
            flags[key] = bool(archived)
    return flags


# 字符串中的 archived:true 可能只是标题的一部分。只接受顶层的布尔字段。
_PBTXT = re.compile(r'''"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|#[^\n]*|//[^\n]*|[{}<>]|[a-zA-Z_]\w*|[:'"]''')


def _annotation(text: str) -> bool:
    depth = 0
    top = []
    for token in _PBTXT.findall(text):
        if token in ("'", '"'):
            raise ValueError
        if token in ("{", "<"):
            depth += 1
        elif token in ("}", ">"):
            depth -= 1
            if depth < 0:
                raise ValueError
        elif not depth and not token.startswith(("#", "//")):
            top.append(token)
    if depth or top.count("archived") > 1:
        raise ValueError
    if "archived" not in top:
        return False
    start = top.index("archived") + 1
    value = top[start:start + 2]
    if value not in ([":", "true"], [":", "false"]):
        raise ValueError
    return value[1] == "true"


def _antigravity(keys: set[str]) -> dict[str, bool]:
    home = Path.home() / ".gemini" / "antigravity"
    rows = _rows(home / "conversation_summaries.db",
                 "SELECT conversation_id FROM conversation_summaries WHERE nesting_depth=0")
    annotations = home / "annotations"
    if not annotations.is_dir() or annotations.is_symlink():
        raise ValueError
    flags = {}
    for (sid,) in rows:
        if not isinstance(sid, str) or not _SESSION.fullmatch(sid):
            continue
        key = fingerprint("antigravity", sid)
        if key not in keys:
            continue
        try:
            flags[key] = _annotation(_read(annotations / f"{sid}.pbtxt", 65536))
        except FileNotFoundError:
            # 已确认主会话存在，默认状态无需保存标注文件。
            flags[key] = False
        except _ERRORS:
            continue
    return flags


def _claude_roots():
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    roaming = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming")
    if _local(local):
        yield local / "Claude-3p"
        yield local / "Claude"
        for app in (local / "Packages").glob("*Claude*"):
            yield app / "LocalCache/Roaming/Claude"
        yield from (local / "Claude-Data").glob("*claude*")
    if _local(roaming):
        yield roaming / "Claude"
        yield roaming / "Claude-3p"


def _claude(keys: set[str]) -> dict[str, bool]:
    flags = {}
    for root in _claude_roots():
        for kind in ("claude-code-sessions", "local-agent-mode-sessions"):
            if flags.keys() == keys:
                return flags
            for path in (root / kind).glob("*/*/*.json"):
                if not _SESSION.fullmatch(path.stem):
                    continue
                key = fingerprint("claude", path.stem)
                if key not in keys or key in flags:
                    continue
                try:
                    meta = json.loads(_read(path))
                    if (isinstance(meta, dict) and meta.get("sessionId") == path.stem
                            and isinstance(meta.get("isArchived"), bool)):
                        flags[key] = meta["isArchived"]
                except _ERRORS:
                    continue
    return flags


def read_archives(
    data_dir: Path, projects: set[str], sessions: Iterable[tuple[str, str, str]] = (),
) -> tuple[dict[str, list[str]], dict[str, str]]:
    """每次查询重新核对归档标记。单个客户端离线时，其余来源和本机归档仍可用。"""
    sources = defaultdict(list)
    health = {}
    if not projects:
        return {}, {}
    links = {source: defaultdict(set) for source in SOURCES}
    try:
        links = _links(data_dir / LINK_FILE, projects)
    except FileNotFoundError:
        pass
    except _ERRORS:
        health["links"] = "unavailable"
    # 新的项目上下文可直接提供客户端编号。归档与否始终由客户端自己的索引决定。
    for pid, source, sid in sessions:
        if pid in projects and source in SOURCES and isinstance(sid, str) and _SESSION.fullmatch(sid):
            links[source][fingerprint(source, sid)].add(pid)
    for source, reader in (("codex", _codex), ("antigravity", _antigravity), ("claude", _claude)):
        targets = links[source]
        if not targets:
            continue
        try:
            flags = reader(set(targets))
        except _ERRORS:
            flags = {}
        health[source] = "ok" if len(flags) == len(targets) else "partial" if flags else "unavailable"
        archived = {pid for key, value in flags.items() if value for pid in targets[key]}
        for pid in archived:
            sources[pid].append(source)
    return dict(sources), health
