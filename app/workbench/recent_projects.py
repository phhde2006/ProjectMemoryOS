"""桌面星仪的最近打开顺序。只在本机保留四个项目编号的指纹。"""

import hashlib
import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock

LIMIT = 4
_LOCK = RLock()


def _path(runtime) -> Path:
    return runtime.config.data_dir / "desktop_recent_projects.json"


def _fingerprint(project_id: str) -> str:
    return hashlib.sha256(("pmos-orbit-v1:" + project_id).encode("utf-8")).hexdigest()


def _read(target: Path) -> list[str]:
    try:
        if target.is_symlink() or target.stat().st_size > 1024:
            return []
        entries = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(entries, list) or len(entries) > LIMIT:
            return []
        if not all(isinstance(e, str) and re.fullmatch("[0-9a-f]{64}", e) for e in entries):
            return []
        return list(dict.fromkeys(entries))
    except (OSError, ValueError, UnicodeError):
        return []


def recent_ids(runtime) -> list[str]:
    """编号只从当前项目册解析。历史残留的停用、已移除或其他库的项目不显示。"""
    with _LOCK:
        keys = _read(_path(runtime))
    if not keys:
        return []
    rows = runtime.db.query_all("SELECT id FROM projects WHERE status<>'deprecated'")
    lookup = {_fingerprint(row["id"]): row["id"] for row in rows}
    return [lookup[k] for k in keys if k in lookup]


def record_open(runtime, project_id: str) -> bool:
    """仅在桌面确实展示详情后调用。浏览不修改项目版本、进度或更新时间。"""
    if not isinstance(project_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", project_id):
        return False
    with _LOCK:
        target = _path(runtime)
        if target.is_symlink() or not runtime.db.query_one(
            "SELECT 1 FROM projects WHERE id=? AND status<>'deprecated'", (project_id,)
        ):
            return False
        key = _fingerprint(project_id)
        current = _read(target)
        if current and current[0] == key:
            return False
        updated = [key, *(v for v in current if v != key)][:LIMIT]
        # 临时文件与目标同盘，写入失败时保留原来的顺序。
        with NamedTemporaryFile("w", dir=target.parent, delete=False, encoding="utf-8") as part:
            temporary = Path(part.name)
            try:
                json.dump(updated, part, separators=(",", ":"))
                part.flush()
                os.fsync(part.fileno())
                part.close()
                os.replace(temporary, target)
            finally:
                part.close()
                temporary.unlink(missing_ok=True)
        return True
