"""仅供本机人脉页使用的独立加密名册。不接入普通人物库、共享索引或同步任务。"""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
import os
from pathlib import Path
import re
import tempfile
import threading

from app.security.credentials import _dpapi_protect, _dpapi_unprotect


_PURPOSE = "pmos.local-wechat-contacts.v1"
_INPUT = {"id", "name", "nickname", "needs_review", "image", "created_at"}
_STATE = {"rev", "updated_at", "status"}
_LOCK = threading.RLock()
_LIMIT = 256 * 1024 * 1024


class LocalContactsError(Exception):
    """固定错误消息不包含联系人、路径、缩略图或系统异常原文。"""


class ContactConflict(LocalContactsError):
    pass


def _check(row: dict, *, initial: bool = False) -> None:
    if not isinstance(row, dict) or set(row) != (_INPUT if initial else _INPUT | _STATE):
        raise ValueError
    if not re.fullmatch(r"wx-[0-9a-f]{32}", row["id"]) or type(row["needs_review"]) is not bool:
        raise ValueError
    for key in ("name", "nickname"):
        value = row[key]
        if not isinstance(value, str) or len(value) > 200 or any(ord(ch) < 32 for ch in value):
            raise ValueError
    if not row["name"].strip():
        raise ValueError
    if not initial and (type(row["rev"]) is not int or row["rev"] < 1 or row["status"] not in ("active", "archived")):
        raise ValueError
    for key in (("created_at",) if initial else ("created_at", "updated_at")):
        if datetime.fromisoformat(row[key]).utcoffset() != timedelta(0):
            raise ValueError
    if not isinstance(row["image"], str) or len(row["image"]) > 2_000_000:
        raise ValueError
    if initial and row["image"]:
        from PIL import Image

        raw = base64.b64decode(row["image"], validate=True)
        with Image.open(BytesIO(raw), formats=["PNG"]) as img:
            if img.width > 2048 or img.height > 512 or img.is_animated:
                raise ValueError
            img.verify()


def _summary(row: dict) -> dict:
    return {k: v for k, v in row.items() if k != "image"}


class LocalContacts:
    def __init__(self, data_dir: Path):
        self.path = Path(data_dir).resolve() / "security" / "wechat-contacts.dpapi"

    def _safe_path(self) -> None:
        folder = self.path.parent
        if (folder.resolve() != folder or self.path.resolve() != self.path
                or folder.is_symlink() or self.path.is_symlink()
                or (self.path.exists() and (not self.path.is_file() or self.path.stat().st_nlink != 1))):
            raise LocalContactsError("无法安全访问本机微信名册。")

    def _load(self) -> tuple[list[dict], bytes]:
        try:
            self._safe_path()
            if not self.path.exists():
                return [], b""
            if not 0 < self.path.stat().st_size <= _LIMIT:
                raise ValueError
            blob = self.path.read_bytes()
            doc = json.loads(_dpapi_unprotect(blob))
            if doc["purpose"] != _PURPOSE or not isinstance(doc["rows"], list):
                raise ValueError
            rows = doc["rows"]
            for row in rows:
                _check(row)
            if len({r["id"] for r in rows}) != len(rows):
                raise ValueError
            return rows, blob
        except Exception:
            raise LocalContactsError("当前账户无法读取本机微信名册，原文件已保留。") from None

    def _save(self, rows: list[dict], previous: bytes | None) -> None:
        self._safe_path()
        data = json.dumps({"purpose": _PURPOSE, "rows": rows}, ensure_ascii=False, separators=(",", ":")).encode()
        if len(data) >= _LIMIT:
            raise LocalContactsError("本机微信名册超过大小上限。")
        blob = _dpapi_protect(data)
        if not blob or len(blob) > _LIMIT or _dpapi_unprotect(blob) != data:
            raise LocalContactsError("本机微信名册加密校验未通过。")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._safe_path()
        fd, name = tempfile.mkstemp(dir=self.path.parent, prefix=".wx-", suffix=".tmp")
        temp = Path(name)
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(blob)
                out.flush()
                os.fsync(out.fileno())
            if temp.read_bytes() != blob:
                raise LocalContactsError("本机微信名册写入校验未通过。")
            self._safe_path()
            if previous is None:
                # 首次发布必须在文件系统层拒绝覆盖，不能只依赖先前的存在性检查。
                if os.name == "nt":
                    os.rename(temp, self.path)
                else:
                    os.link(temp, self.path)
            else:
                if self.path.read_bytes() != previous:
                    raise ContactConflict("名册已变化，请刷新后重试。")
                os.replace(temp, self.path)
        finally:
            temp.unlink(missing_ok=True)

    def initialize(self, rows: list[dict]) -> int:
        """仅首次写入，输入仅允许约定的六个字段。返回写入人数。"""
        with _LOCK:
            try:
                self._safe_path()
                if self.path.exists():
                    raise FileExistsError
                if not isinstance(rows, list) or not rows:
                    raise ValueError
                prepared = []
                for row in rows:
                    _check(row, initial=True)
                    prepared.append(dict(row, rev=1, status="active", updated_at=row["created_at"]))
                if len({r["id"] for r in prepared}) != len(prepared):
                    raise ValueError
                self._save(prepared, None)
                return len(prepared)
            except FileExistsError:
                raise FileExistsError("本机微信名册已存在，未覆盖。") from None
            except (TypeError, ValueError, KeyError):
                raise LocalContactsError("请核对名册字段、编号和校对图。") from None
            except LocalContactsError:
                raise
            except Exception:
                raise LocalContactsError("无法初始化本机微信名册。") from None

    def summaries(self) -> list[dict]:
        return [_summary(r) for r in self._load()[0]]

    def get(self, ident: str) -> dict | None:
        return next((r for r in self._load()[0] if r["id"] == ident), None)

    def update(self, ident: str, expected_rev: int, **changes) -> dict:
        """工作台的写事务串行执行，另核对本机名册版本，避免旧页面覆盖新资料。"""
        with _LOCK:
            try:
                if not changes or set(changes) - {"name", "nickname", "needs_review", "status"}:
                    raise ValueError
                rows, previous = self._load()
                row = next((r for r in rows if r["id"] == ident), None)
                if row is None or row["rev"] != expected_rev:
                    raise ContactConflict("名片已变化，请刷新后重试。")
                row.update(changes, rev=row["rev"] + 1, updated_at=datetime.now(timezone.utc).isoformat())
                _check(row)
                self._save(rows, previous)
                return _summary(row)
            except LocalContactsError:
                raise
            except Exception:
                raise LocalContactsError("请检查称呼、昵称或名册状态，修改未完成。") from None
