"""「关于我」的私密字段。独立于正文库和索引，仅以加密副本进入备份。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import unicodedata

from app.security.credentials import _dpapi_protect, _dpapi_unprotect

FIELD_LABELS = {
    "name": "姓名",
    "class_name": "班级",
    "student_id": "学号",
    "github_login": "GitHub 用户名",
    "github_noreply": "GitHub 匿名提交邮箱",
}
CLIENTS = frozenset({"codex", "antigravity", "claude-code"})
GRANT_ENV = "PMOS_PRIVATE_IDENTITY_GRANT"
_PROFILE = "pmos.private-identity.v1"
_GRANT = "pmos.private-identity.read.v1"


def has_private_identity(config) -> bool:
    data_dir = getattr(config, "data_dir", None)
    return bool(data_dir and PrivateIdentity(data_dir).path.is_file())


class ProfileError(Exception):
    """仅包含可公开的固定错误信息。"""


def validate_fields(data: dict[str, str]) -> dict[str, str]:
    if not isinstance(data, dict) or set(data) != set(FIELD_LABELS):
        raise ProfileError("请填写五项个人资料。")
    clean: dict[str, str] = {}
    for key, label in FIELD_LABELS.items():
        value = data[key]
        if not isinstance(value, str) or not value.strip() or len(value) > 128 or not value.isprintable():
            raise ProfileError(f"请核对{label}。")
        clean[key] = value.strip()
    if not all(unicodedata.category(c)[0] in "LM" or c in " ·.'’-・" for c in clean["name"]):
        raise ProfileError("请核对姓名。")
    if not re.fullmatch(r"[\w .()（）·-]{1,64}", clean["class_name"]):
        raise ProfileError("请核对班级。")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", clean["student_id"]):
        raise ProfileError("请核对学号。")
    login = clean["github_login"]
    if not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,37}[a-zA-Z0-9])?", login) or "--" in login:
        raise ProfileError("请核对 GitHub 用户名。")
    if not re.fullmatch(r"(?:[0-9]{1,20}\+)?" + re.escape(login) + r"@users\.noreply\.github\.com",
                        clean["github_noreply"], re.ASCII | re.IGNORECASE):
        raise ProfileError("请填写该 GitHub 用户名对应的匿名提交邮箱。")
    return clean


def _sealed(payload: dict) -> bytes:
    return _dpapi_protect(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _opened(ciphertext: bytes, purpose: str) -> dict:
    try:
        item = json.loads(_dpapi_unprotect(ciphertext).decode("utf-8"))
        if isinstance(item, dict) and item.get("purpose") == purpose:
            return item
    except Exception:
        pass
    raise ProfileError("此资料无法由当前 Windows 账户打开。")


def issue_read_grant(client: str) -> tuple[str, str]:
    """本机初始化时为指定工具生成独立的只读授权。应用仅保留校验值。"""
    if client not in CLIENTS:
        raise ProfileError("未知工具。")
    key = secrets.token_bytes(32)
    protected = _sealed({"purpose": _GRANT, "client": client, "key": key.hex()})
    return base64.urlsafe_b64encode(protected).decode("ascii"), hashlib.sha256(key).hexdigest()


def _check_authorizations(grants: dict[str, str]) -> None:
    if not isinstance(grants, dict) or not set(grants).issubset(CLIENTS) or not all(
        isinstance(digest, str) and re.fullmatch(r"[a-f0-9]{64}", digest) for digest in grants.values()
    ):
        raise ProfileError("本地资料的授权记录无效。")


class PrivateIdentity:
    def __init__(self, data_dir: Path):
        self.path = Path(data_dir).resolve() / "security" / "private-identity.dpapi"

    def _safe_path(self) -> None:
        directory = self.path.parent
        if directory.resolve() != directory or self.path.resolve() != self.path:
            raise ProfileError("个人资料目录不可用。")
        if self.path.exists() and (not self.path.is_file() or self.path.stat().st_nlink != 1):
            raise ProfileError("个人资料文件不可用。")

    def _load(self) -> tuple[dict, str]:
        self._safe_path()
        if self.path.stat().st_size > 32_768:
            raise ProfileError("个人资料文件异常。")
        raw = self.path.read_bytes()
        obj = _opened(raw, _PROFILE)
        _check_authorizations(obj.get("access"))
        obj["fields"] = validate_fields(obj.get("fields"))
        return obj, hashlib.sha256(raw).hexdigest()

    def _write(self, fields: dict[str, str], access: dict[str, str], expected: str) -> str:
        _check_authorizations(access)
        payload = {"purpose": _PROFILE, "fields": validate_fields(fields), "access": access}
        raw = _sealed(payload)
        if not raw or _opened(raw, _PROFILE) != payload:
            raise ProfileError("个人资料加密校验未通过。")
        self._safe_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # 仅把密文写到同目录临时文件，写盘及回读成功后再替换。
        fd, name = tempfile.mkstemp(prefix=".private-", suffix=".tmp", dir=self.path.parent)
        temp = Path(name)
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(raw)
                out.flush()
                os.fsync(out.fileno())
            if temp.read_bytes() != raw:
                raise ProfileError("个人资料保存校验失败。")
            self._safe_path()
            if not expected:
                if self.path.exists():
                    raise ProfileError("个人资料已存在，请重新验证后修改。")
                # 本功能只支持 Windows，rename 在目标已存在时拒绝覆盖。
                os.rename(temp, self.path)
            else:
                if not self.path.is_file() or hashlib.sha256(self.path.read_bytes()).hexdigest() != expected:
                    raise ProfileError("个人资料已变化，请重新验证后编辑。")
                os.replace(temp, self.path)
            return hashlib.sha256(raw).hexdigest()
        finally:
            temp.unlink(missing_ok=True)

    def initialize(self, fields: dict[str, str], access: dict[str, str] | None = None) -> str:
        return self._write(fields, access or {}, "")

    def backup_fields(self) -> dict[str, str]:
        """仅供本机加密归档打包，授权数据不属于备份范围。"""
        return self._load()[0]["fields"]

    def for_desktop(self) -> tuple[dict[str, str], str]:
        """仅供桌面端在本次系统身份验证通过后使用。"""
        doc, revision = self._load()
        return doc["fields"], revision

    def update(self, fields: dict[str, str], revision: str) -> str:
        previous, now = self._load()
        if not revision or revision != now:
            raise ProfileError("个人资料已变化，请重新验证后编辑。")
        return self._write(fields, previous["access"], revision)

    def for_client(self, client: str, grant: str, fields: list[str]) -> dict[str, str]:
        """每次读取都重新检查加密授权，未指明字段时拒绝返回任何值。"""
        if (client not in CLIENTS or not isinstance(grant, str) or not 0 < len(grant) <= 4096
                or not isinstance(fields, list) or not 1 <= len(fields) <= len(FIELD_LABELS)
                or not all(isinstance(k, str) and k in FIELD_LABELS for k in fields)
                or len(set(fields)) != len(fields)):
            raise ProfileError("需要指定合法的个人资料字段和授权。")
        try:
            ticket = _opened(base64.b64decode(grant, altchars=b"-_", validate=True), _GRANT)
            key = bytes.fromhex(ticket.get("key", ""))
            if ticket.get("client") != client or len(key) != 32:
                raise ValueError
            doc, _ = self._load()
            valid = hmac.compare_digest(doc["access"].get(client, ""), hashlib.sha256(key).hexdigest())
            if valid:
                return {field: doc["fields"][field] for field in fields}
        except Exception:
            pass
        raise ProfileError("未获此账户的个人资料读取授权，或资料不可用。")
