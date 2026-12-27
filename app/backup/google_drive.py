"""Google 云端硬盘的本机授权与已验证密文上传。不会保存明文授权文件。"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import subprocess
import tempfile
import threading
import time
from functools import lru_cache
from pathlib import Path

from app.backup.crypto import MAGIC_HEADER
from app.security.credentials import CredentialManager

_VERSION = "v1.76.1"
_EXE_SHA256 = "a85e45ea173c71fba29698c784a2af6173a3baafc522e67b409c3de6c4ad80c7"
_AUTH = "pmos_drive"
_LOCK = threading.RLock()
_REMOTE = "pmosdrive:Project Memory OS"
_LOCAL_URL = re.compile(r"http://127\.0\.0\.1:53682/auth\?state=[a-zA-Z0-9_.%~-]+")
_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_MESSAGES = {
    "rate_limit": "Google 云端硬盘暂时限制了请求频率，请稍后重试",
    "storage_full": "Google 云端硬盘存储空间不足，请清理空间后重试",
    "authorization": "Google 云端硬盘授权不可用，请重新连接",
    "network": "未能连接网盘，请检查网络后重试",
    "not_found": "未在云端找到指定的加密归档",
    "quota": "Google 云端硬盘的服务配额已用尽，请等待配额恢复",
    "access_denied": "Google 云端硬盘拒绝了此次访问，请检查账号权限",
    "checksum": "网盘回执的大小或校验值不匹配，请检查备份",
    "receipt": "未取得完整的网盘回执，请重新核验",
    "transfer": "网盘传输未完成，请稍后检查备份状态",
}
_BACKOFF = (2, 6)


class DriveError(RuntimeError):
    """只向界面提供固定的提示，不转发命令输出、账户信息或路径。"""

    def __init__(self, message: str, *, code: str = "transfer", retryable: bool = False):
        super().__init__(message)
        self.code = code if isinstance(code, str) and code in _MESSAGES else "transfer"
        self.retryable = retryable and self.code in {"rate_limit", "network"}


def failure_message(code: str) -> str:
    """只返回本机预定义的诊断，历史回执中的任意文本都不回显。"""
    return _MESSAGES.get(code, _MESSAGES["transfer"]) if isinstance(code, str) else _MESSAGES["transfer"]


def _failure(code: str, *, retryable: bool = False) -> DriveError:
    return DriveError(failure_message(code), code=code, retryable=retryable)


def _bundled_executable() -> Path:
    return Path(__file__).resolve().parents[2] / "tools" / "google-drive" / f"rclone-{_VERSION}" / "rclone.exe"


def _executable() -> Path:
    # 快捷方式和独立宿主可能没有相同的本地应用目录。只用两个固定位置，不在 PATH 中搜索。
    root = os.environ.get("LOCALAPPDATA")
    bundled = _bundled_executable()
    if not root or not Path(root).is_absolute():
        return bundled
    local = Path(root) / "ProjectMemoryOS" / "tools" / f"rclone-{_VERSION}" / "rclone.exe"
    if local.is_file() or not bundled.is_file():
        return local
    return bundled


def _verified_executable() -> str:
    path = _executable()
    try:
        with path.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != _EXE_SHA256:
                raise DriveError("传输组件版本或校验值不匹配，请重新安装")
        return str(path)
    except OSError:
        raise DriveError("未能读取传输组件，请重新安装") from None


@lru_cache(maxsize=4)
def _checked_for_display(path: Path, signature: tuple, expected: str) -> bool:
    # 只缓存页面只读检测。真正授权或传输前 _verified_executable 仍会逐次读取和完整校验。
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest() == expected


def _vault(rt) -> CredentialManager:
    cfg = getattr(rt, "config", getattr(rt, "_config", rt))
    return CredentialManager(
        vault_path=cfg.data_dir / "security" / "google-drive.dpapi.json", allow_env_fallback=False
    )


def _connection(rt) -> dict | None:
    try:
        with _LOCK:
            protected = _vault(rt).get_credential(_AUTH)
        if not protected:
            return None
        data = json.loads(protected)
        if not re.fullmatch("[0-9a-f]{32}", data["id"]) or not data["token"].get("refresh_token"):
            raise ValueError()
        return data
    except Exception:
        raise DriveError("未能读取本机授权，请重新连接 Google 云端硬盘", code="authorization") from None


def status(rt) -> dict:
    """只读本机状态，不访问网盘，也不把身份凭据传给前端。"""
    state = dict(connected=False, available=False, reason="尚未准备传输组件", connection_id="")
    try:
        path = _executable()
        if not path.is_file():
            return state
        stat = path.stat()
        signature = (stat.st_ino, stat.st_ctime_ns, stat.st_mtime_ns, stat.st_size)
        if not _checked_for_display(path, signature, _EXE_SHA256):
            state.update(reason="传输组件校验失败，请重新安装")
            return state
        state.update(available=True, reason="尚未连接 Google 云端硬盘")
        account = _connection(rt)
        if account:
            state.update(connected=True, connection_id=account["id"], reason="已保存本机授权")
    except (DriveError, OSError):
        state.update(reason="请重新连接 Google 云端硬盘" if state["available"] else "无法读取网盘传输组件")
    return state


def disconnect(rt) -> None:
    """只移除此数据目录下的本机授权，保留云端文件及其他服务凭据。"""
    with _LOCK:
        _vault(rt).delete_credential(_AUTH)


def _environment(token: dict | None = None) -> dict:
    # 不继承用户的其他远端、日志、访问密钥或自定义配置，令牌只传给这次子进程。
    allow = {"SYSTEMROOT", "WINDIR", "LOCALAPPDATA", "APPDATA", "USERPROFILE", "TEMP", "TMP",
             "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY"}
    env = {k: v for k, v in os.environ.items() if k.upper() in allow}
    if token:
        env.update(RCLONE_CONFIG_PMOSDRIVE_TYPE="drive", RCLONE_CONFIG_PMOSDRIVE_SCOPE="drive.file",
                   RCLONE_CONFIG_PMOSDRIVE_TOKEN=json.dumps(token, separators=(",", ":")))
    return env


def _decode_authorization(line: str) -> dict | None:
    # 指定范围时 rclone 返回一个由 URL 安全 Base64 包裹的配置映射。
    if len(line) > 65536:
        return None
    try:
        raw = line if line.startswith("{") else base64.urlsafe_b64decode(line + "=" * (-len(line) % 4))
        payload = json.loads(raw)
        scopes = ("drive.file", "https://www.googleapis.com/auth/drive.file")
        if payload.get("scope", "drive.file") not in scopes:
            return None
        token = payload.get("token", payload)
        if isinstance(token, str):
            token = json.loads(token)
        if token.get("scope", "drive.file") not in scopes:
            return None
        if not all(isinstance(token.get(k), str) and token[k] for k in ("access_token", "refresh_token")):
            return None
        return {k: token[k] for k in ("access_token", "refresh_token", "token_type", "expiry", "expires_in")
                if k in token}
    except (ValueError, TypeError, AttributeError, UnicodeError):
        return None


def authorize(rt, open_browser, cancelled: threading.Event, timeout=300) -> None:
    """由本人点击后在本机浏览器授权。锁定、关闭或超时均不保存迟到的结果。"""
    if cancelled.is_set():
        raise DriveError("已取消连接")
    exe = _verified_executable()
    scope = base64.urlsafe_b64encode(b'{"scope":"drive.file"}').decode().rstrip("=")
    args = [exe, "authorize", "drive", scope, "--auth-no-open-browser", "--config", "NUL"]
    try:
        child = subprocess.Popen(args, env=_environment(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, creationflags=_HIDDEN)
    except OSError:
        raise DriveError("无法启动本机 Google 授权") from None
    deadline = time.monotonic() + timeout
    end = threading.Event()

    def watch():
        while not end.wait(.2):
            if cancelled.is_set() or time.monotonic() >= deadline:
                if child.poll() is None:
                    child.terminate()
                return

    threading.Thread(target=watch, daemon=True, name="pmos-drive-auth").start()
    token = None
    opened = False
    try:
        with child.stdout as stream:
            for raw in stream:
                if cancelled.is_set() or time.monotonic() >= deadline:
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                address = _LOCAL_URL.search(line)
                if address and not opened:
                    open_browser(address[0])
                    opened = True
                elif opened and line:
                    token = _decode_authorization(line) or token
        if not cancelled.is_set() and time.monotonic() < deadline and child.wait(timeout=5) == 0 and token and opened:
            with _LOCK:
                if cancelled.is_set():
                    raise DriveError("已取消连接")
                vault = _vault(rt)
                if cancelled.is_set() or time.monotonic() >= deadline:
                    raise DriveError("本次授权已取消或超时，请重新连接")
                vault.set_credential(_AUTH, json.dumps({"id": secrets.token_hex(16), "token": token}))
            return
        if cancelled.is_set():
            raise DriveError("已取消连接")
        raise DriveError("本次授权未完成或已超时，请重新连接")
    except DriveError:
        raise
    except Exception:
        raise DriveError("无法完成 Google 授权，请检查网络后重试") from None
    finally:
        end.set()
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=5)


def _classify_failure(returncode: int, stderr: bytes) -> DriveError:
    # 输出可能带有对象名、路径或账户信息，只在内存做分类。优先看具体原因，
    # 避免将 Google 返回的配额错误误报为通用 403 或后续的目录未找到。
    # rclone 每次用共享客户端都会单独提示如何提高配额，其中也有 rate limit。
    # 只去掉这条文档提示，保留同一轮真正的 403、429 和对象不存在等诊断。
    text = "\n".join(
        line.replace("rate limit", "client advice")
        if "notice:" in line and "client_id" in line and "rclone.org/drive/#" in line else line
        for line in stderr.decode("utf-8", errors="replace").lower().splitlines()
    )
    if any(t in text for t in ("storagequotaexceeded", "storage quota", "insufficient storage",
                               "storage full", "out of storage space")):
        return _failure("storage_full")
    if any(t in text for t in ("dailylimitexceeded", "daily limit", "downloadquotaexceeded",
                               "per day", "teamdrivefilelimitexceeded", "activeitemcreationlimitexceeded")):
        return _failure("quota")
    if (re.search(r"\b429\b", text)
            or any(t in text for t in ("ratelimitexceeded", "rate limit", "too many requests", "rate_limit_exceeded"))
            or ("quota" in text and re.search(r"per (?:\d+ )?(?:minute|second)", text))):
        return _failure("rate_limit", retryable=True)
    if any(t in text for t in ("quota", "resource_exhausted", "resource exhausted")):
        return _failure("quota")
    if (re.search(r"\b401\b", text)
            or any(t in text for t in ("invalid_grant", "invalid credentials", "invalid_token", "invalid_client",
                                       "token has been expired", "token expired", "token revoked",
                                       "refresh token is empty", "unauthorized", "autherror"))):
        return _failure("authorization")
    if (re.search(r"\b403\b", text)
            or any(t in text for t in ("insufficientpermissions", "insufficientfilepermissions",
                                       "permission denied", "permission_denied", "forbidden", "access_denied",
                                       "access denied", "insufficient permission", "appnotauthorizedtofile"))):
        return _failure("access_denied")
    if (re.search(r"\b(?:408|500|502|503|504)\b", text)
            or any(t in text for t in ("i/o timeout", "timed out", "deadline exceeded", "connection reset",
                                       "connection refused", "unexpected eof", "tls handshake timeout",
                                       "backenderror", "server misbehaving", "no such host",
                                       "temporary failure", "connection was forcibly closed", "broken pipe"))):
        return _failure("network", retryable=True)
    if any(t in text for t in ("x509:", "certificate", "dial tcp", "network is unreachable",
                               "no route to host", "proxyconnect", "timeout")):
        return _failure("network")
    if any(t in text for t in ("checksum mismatch", "hashes differ", "corrupted on transfer", "immutable file")):
        return _failure("checksum")
    if (returncode in (3, 4) or re.search(r"\b404\b", text)
            or any(t in text for t in ("file not found", "object not found", "directory not found"))):
        return _failure("not_found")
    return _failure("transfer")


def _run(exe, token, *args, timeout=1800) -> bytes:
    try:
        result = subprocess.run(
            [exe, *args, "--config", "NUL", "--drive-skip-shortcuts", "--retries", "1",
             # 使用 Drive 自身的根目录别名，避免每个短进程都额外查询一次根目录编号。
             "--drive-root-folder-id", "root", "--low-level-retries", "1",
             "--contimeout", "20s", "--timeout", "2m", "--stats", "0"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=_environment(token), timeout=timeout, creationflags=_HIDDEN,
        )
    except subprocess.TimeoutExpired:
        # 已达到整条命令的时间上限，禁止再次执行一轮长时间传输。
        error = _failure("network")
    except (OSError, subprocess.SubprocessError):
        error = _failure("transfer")
    else:
        if not result.returncode:
            return result.stdout
        error = _classify_failure(result.returncode, getattr(result, "stderr", None) or b"")
        del result
    # 离开 except 后再抛固定消息，不把原始命令或输出作为异常上下文带出去。
    raise error


def _record(rt, backup_id: str):
    manager = getattr(rt, "backups", rt)
    rec = manager.get_backup(backup_id)
    if (not rec or rec.id != backup_id or rec.encrypted is not True or rec.status != "completed"
            or rec.verification_status != "verified" or type(rec.total_size_bytes) is not int
            or rec.total_size_bytes <= 0 or not isinstance(rec.archive_sha256, str)
            or not re.fullmatch("[0-9a-f]{64}", rec.archive_sha256)):
        raise DriveError("只允许使用已通过校验的加密备份", code="checksum")
    return rec


def _checked_account(rt, expected_connection_id):
    current = _connection(rt)
    if not current or not expected_connection_id or current["id"] != expected_connection_id:
        raise DriveError("网盘授权已变更，请重新确认备份", code="authorization")
    return current["token"]


def _destination(rec) -> str:
    return f"{_REMOTE}/pmos-{rec.archive_sha256}.pmosbak.enc"


def _receipt(rt, rec, connection_id) -> dict:
    destination = _destination(rec)
    filename = destination.rsplit("/", 1)[1]
    # 仅允许对同一文件的只读查询退避。每次查询前重新核对程序摘要和授权身份。
    for attempt in range(len(_BACKOFF) + 1):
        if attempt:
            time.sleep(_BACKOFF[attempt - 1])
        exe = _verified_executable()
        token = _checked_account(rt, connection_id)
        try:
            raw = _run(exe, token, "lsjson", destination, "--stat", "--hash-type", "SHA-256", timeout=90)
            break
        except DriveError as exc:
            if not exc.retryable or attempt == len(_BACKOFF):
                raise
    try:
        receipt = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        receipt = None
    if (not isinstance(receipt, dict) or not isinstance(receipt.get("ID"), str)
            or not receipt["ID"].strip() or receipt.get("IsDir", False) is not False
            or receipt.get("Name", filename) != filename
            or type(receipt.get("Size")) is not int or not isinstance(receipt.get("Hashes"), dict)
            or not isinstance(receipt["Hashes"].get("sha256"), str)
            or not re.fullmatch("[a-fA-F0-9]{64}", receipt["Hashes"]["sha256"])):
        raise _failure("receipt")
    if receipt["Size"] != rec.total_size_bytes or receipt["Hashes"]["sha256"].lower() != rec.archive_sha256:
        raise _failure("checksum")
    return {"remote_id": receipt["ID"], "size_bytes": receipt["Size"]}


def verify_remote(rt, backup_id: str, *, expected_connection_id: str) -> dict:
    """仅读取已登记密文对应的单个云端对象的元数据，不遍历目录、不传输文件。"""
    return _receipt(rt, _record(rt, backup_id), expected_connection_id)


def upload_verified(rt, backup_id: str, *, expected_connection_id: str) -> dict:
    """仅上传本机登记的单一已验证密文文件，不同步目录或上传旁边的清单。"""
    manager = getattr(rt, "backups", rt)
    rec = _record(rt, backup_id)
    archive = Path(rec.backup_path)
    if (archive.is_symlink() or archive.resolve().parent != manager.get_default_backup_dir().resolve()
            or not archive.name.endswith(".pmosbak.enc")):
        raise DriveError("备份位置或类型与记录不符")
    _checked_account(rt, expected_connection_id)
    try:
        # 制作一份临时密文快照，杜绝校验后本机原件被替换导致上传其他文件。
        with tempfile.TemporaryDirectory(prefix="pmos-drive-") as tmp:
            local = Path(tmp) / "backup.pmosbak.enc"
            fingerprint = hashlib.sha256()
            with archive.open("rb") as source, local.open("xb") as target:
                if source.read(len(MAGIC_HEADER)) != MAGIC_HEADER:
                    raise DriveError("备份文件的加密标记无效", code="checksum")
                source.seek(0)
                while block := source.read(1024 * 1024):
                    fingerprint.update(block)
                    target.write(block)
            if fingerprint.hexdigest() != rec.archive_sha256 or local.stat().st_size != rec.total_size_bytes:
                raise DriveError("备份在校验后发生了变化，未上传", code="checksum")
            # 一次授权只调用一次 copyto，即便限流、断网或回执延迟，也不重新发送文件。
            _run(_verified_executable(), _checked_account(rt, expected_connection_id),
                 "copyto", str(local), _destination(rec), "--immutable", "--checksum")
        return _receipt(rt, rec, expected_connection_id)
    except OSError:
        raise DriveError("无法完成网盘备份和回执校验，本机归档已保留") from None
