"""网盘适配层测试。授权和网盘命令全部由内存替身接管，真工具只对本机临时目录操作。"""

import base64
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace

import pytest

from app.backup import google_drive as drive
from app.backup.manager import BackupRecord


def forbidden(*args, **kwargs):
    pytest.fail("隔离测试不允许真实授权、浏览器、网盘或未指定的子进程")


def process(*, popen=forbidden, run=forbidden):
    return SimpleNamespace(Popen=popen, run=run, DEVNULL=subprocess.DEVNULL, STDOUT=subprocess.STDOUT,
                           PIPE=subprocess.PIPE, SubprocessError=subprocess.SubprocessError,
                           TimeoutExpired=subprocess.TimeoutExpired)


def isolated_env(root):
    system = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}
    return {**system, **dict.fromkeys(("APPDATA", "LOCALAPPDATA", "USERPROFILE", "TEMP", "TMP"), str(root))}


_LOCAL = "http://127.0.0.1:53682/auth?state=synthetic-approval"
_TOKEN = {"access_token": "synthetic-access", "refresh_token": "synthetic-refresh", "token_type": "Bearer",
          "expiry": "2099-01-01T00:00:00Z", "expires_in": 3600}
_CONNECTION = "1" * 32
_USER_DATA = "synthetic-never-echo"


def envelope(payload):
    return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")


def authorize_line():
    return envelope({"scope": "drive.file", "token": json.dumps({**_TOKEN, "extra": _USER_DATA})})


class MemoryVault:
    def __init__(self):
        self.saved = None
        self.writes = 0

    def get_credential(self, key):
        assert key == drive._AUTH
        return self.saved

    def set_credential(self, key, value):
        assert key == drive._AUTH
        self.writes += 1
        self.saved = value

    def delete_credential(self, key):
        assert key == drive._AUTH
        self.saved = None

    def connect(self, ident=_CONNECTION):
        self.saved = json.dumps({"id": ident, "token": _TOKEN})


class Child:
    def __init__(self, *lines, exit_code=0, on_wait=None):
        self.stdout = io.BytesIO(("\n".join(lines) + "\n").encode())
        self.exit_code = exit_code
        self.on_wait = on_wait
        self.code = None
        self.stopped = threading.Event()

    def wait(self, timeout):
        assert timeout == 5
        if self.code is None:
            if self.on_wait:
                self.on_wait()
            self.code = self.exit_code
        return self.code

    def poll(self):
        return self.code

    def terminate(self):
        self.code = -1
        self.stopped.set()


@pytest.fixture
def local(tmp_path, monkeypatch):
    env = dict(isolated_env(tmp_path), RCLONE_CONFIG="untrusted", RCLONE_LOG_FILE="untrusted",
               RCLONE_CONFIG_PMOSDRIVE_TOKEN=_USER_DATA, GITHUB_TOKEN=_USER_DATA, OPENAI_API_KEY=_USER_DATA,
               PMOS_DRIVE_API_KEY=_USER_DATA, RCLONE_CONFIG_OTHER_TYPE="other")
    monkeypatch.setattr(drive, "os", SimpleNamespace(environ=env))
    monkeypatch.setattr(drive, "subprocess", process())
    monkeypatch.setattr(drive, "tempfile", SimpleNamespace(
        TemporaryDirectory=lambda **opts: tempfile.TemporaryDirectory(dir=tmp_path, **opts)))
    bundled = tmp_path / "private-tools" / "rclone.exe"
    monkeypatch.setattr(drive, "_bundled_executable", lambda: bundled)
    binary = tmp_path / "ProjectMemoryOS" / "tools" / f"rclone-{drive._VERSION}" / "rclone.exe"
    assert binary.is_relative_to(tmp_path)
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"fake non-executable for mock tests")
    monkeypatch.setattr(drive, "_EXE_SHA256", hashlib.sha256(binary.read_bytes()).hexdigest())
    cfg = SimpleNamespace(data_dir=tmp_path / "isolated-data")
    rt = SimpleNamespace(config=cfg)
    vault = MemoryVault()

    def isolated_vault(*, vault_path, allow_env_fallback):
        assert vault_path == cfg.data_dir / "security/google-drive.dpapi.json"
        assert not allow_env_fallback
        return vault

    monkeypatch.setattr(drive, "CredentialManager", isolated_vault)
    return SimpleNamespace(root=tmp_path, rt=rt, vault=vault, env=env, exe=binary, bundled=bundled)


def test_binary_integrity_and_read_only_connection_state(local):
    assert drive._verified_executable() == str(local.exe)
    assert drive.status(local.rt)["available"] and not drive.status(local.rt)["connected"]
    local.vault.connect()
    state = drive.status(local.rt.config)
    assert state["connected"] and state["connection_id"] == _CONNECTION
    assert "token" not in str(state) and local.vault.writes == 0
    drive.disconnect(local.rt)
    assert not drive.status(local.rt)["connected"]
    local.exe.write_bytes(b"unverified")
    assert not drive.status(local.rt)["available"]
    with pytest.raises(drive.DriveError, match="校验"):
        drive.authorize(local.rt, forbidden, threading.Event())
    local.exe.unlink()
    assert not drive.status(local.rt)["available"]
    with pytest.raises(drive.DriveError):
        drive._verified_executable()


def test_bundled_fallback_requires_absent_user_copy_and_matching_digest(local):
    # 临时库内的两份组件都是替身，只有专门的本地复制测试允许启动真程序。
    local.bundled.parent.mkdir()
    local.bundled.write_bytes(local.exe.read_bytes())
    assert drive._verified_executable() == str(local.exe)
    local.exe.write_bytes(b"local-copy-hash-mismatch")
    assert not drive.status(local.rt)["available"]
    with pytest.raises(drive.DriveError, match="校验"):
        drive._verified_executable()
    local.exe.unlink()
    assert drive._verified_executable() == str(local.bundled)
    local.vault.connect()
    assert drive.status(local.rt)["connected"]
    local.bundled.write_bytes(b"not-the-pinned-binary")
    unavailable = drive.status(local.rt)
    assert not unavailable["available"] and not unavailable["connected"] and not unavailable["connection_id"]
    with pytest.raises(drive.DriveError, match="校验"):
        drive.authorize(local.rt, forbidden, threading.Event())
    assert local.vault.writes == 0 and local.vault.saved


@pytest.mark.parametrize("directory", [None, "relative"])
def test_missing_or_relative_local_appdata_only_checks_private_component(local, directory):
    local.env.pop("LOCALAPPDATA")
    if directory:
        local.env["LOCALAPPDATA"] = directory
    assert drive._executable() == local.bundled and not drive.status(local.rt)["available"]
    local.bundled.parent.mkdir()
    local.bundled.write_bytes(local.exe.read_bytes())
    assert drive._verified_executable() == str(local.bundled)
    assert drive.status(local.rt)["available"]


@pytest.mark.parametrize("saved", ["{", "null", "[]", '{"id":"bad"}', '{"token":{}}'])
def test_broken_private_store_only_exposes_safe_status(local, saved):
    local.vault.saved = saved
    assert drive.status(local.rt)["connected"] is False
    assert drive.status(local.rt)["connection_id"] == ""
    with pytest.raises(drive.DriveError, match="重新连接"):
        drive._connection(local.rt)


@pytest.mark.parametrize("outer,inner", [
    ("drive", "drive.file"), ("drive.file", "drive"), ("drive.file", "drive.readonly"),
    ("drive.file", "drive.file drive"), ("", "drive.file"), ("drive.file", None),
])
def test_scope_is_checked_in_outer_and_inner_authorization(outer, inner):
    data = {"scope": outer, "token": json.dumps({**_TOKEN, "scope": inner})}
    assert drive._decode_authorization(envelope(data)) is None
    assert drive._decode_authorization(json.dumps(data)) is None


def test_authorization_decoder_accepts_minimal_scope_and_rejects_incomplete_responses():
    assert drive._decode_authorization(authorize_line()) == _TOKEN
    assert drive._decode_authorization(json.dumps({**_TOKEN, "scope": "https://www.googleapis.com/auth/drive.file"})) == _TOKEN
    assert drive._decode_authorization(envelope({"scope": "drive.file", "token": _TOKEN})) == _TOKEN
    for data in ("bogus", "x" * 65537, "{}", envelope({"token": "{bad-json"}),
                 envelope({"access_token": "test"}), envelope({"refresh_token": "test"}), envelope([])):
        assert drive._decode_authorization(data) is None


def test_approval_uses_minimal_scope_no_inherited_credentials_and_one_callback(local, monkeypatch):
    browser = []
    before = local.env.copy()
    child = Child(authorize_line(), "https://invalid.invalid/auth", "Visit " + _LOCAL, _LOCAL, authorize_line())
    started = []

    def start(command, **opts):
        started.append(True)
        assert command[:3] == [str(local.exe), "authorize", "drive"]
        assert json.loads(base64.urlsafe_b64decode(command[3] + "===")) == {"scope": "drive.file"}
        assert command[4:] == ["--auth-no-open-browser", "--config", "NUL"]
        assert opts["env"] == isolated_env(local.root) and not opts.get("shell")
        assert opts["stdin"] == subprocess.DEVNULL and opts["stdout"] == subprocess.PIPE
        assert opts["stderr"] == subprocess.STDOUT
        return child

    monkeypatch.setattr(drive, "subprocess", process(popen=start))
    drive.authorize(local.rt, browser.append, threading.Event())
    assert started == [True] and browser == [_LOCAL]
    connection = drive._connection(local.rt)
    assert connection["token"] == _TOKEN and len(connection["id"]) == 32 and local.vault.writes == 1
    assert _USER_DATA not in local.vault.saved and child.stdout.closed
    assert before == local.env


@pytest.mark.parametrize("point", ["before", "during", "wait", "expired", "late", "failure", "no_callback", "no_token"])
def test_cancelled_expired_incomplete_and_late_authorization_never_replaces_existing(local, monkeypatch, point):
    local.vault.connect()
    saved = local.vault.saved
    cancelled = threading.Event()
    clock = [0]
    monkeypatch.setattr(drive, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    if point == "before":
        cancelled.set()

    def waited():
        if point == "wait":
            cancelled.set()
        elif point == "late":
            clock[0] = 300

    child = Child(_LOCAL if point != "no_callback" else "https://invalid.invalid/auth",
                  authorize_line() if point != "no_token" else "{}", on_wait=waited,
                  exit_code=1 if point == "failure" else 0)
    if point != "before":
        monkeypatch.setattr(drive, "subprocess", process(popen=lambda *a, **kw: child))
    calls = []

    def opened(url):
        calls.append(url)
        if point == "during":
            cancelled.set()

    with pytest.raises(drive.DriveError):
        drive.authorize(local.rt, opened, cancelled, timeout=0 if point == "expired" else 300)
    assert calls == ([] if point in ("before", "expired", "no_callback") else [_LOCAL])
    assert local.vault.writes == 0 and local.vault.saved == saved
    if point != "before":
        assert child.stdout.closed and child.poll() is not None


def test_blocked_authorization_worker_is_terminated_on_cancellation(local, monkeypatch):
    cancelled = threading.Event()
    child = Child()

    class WaitingInput(io.BytesIO):
        def __iter__(self):
            cancelled.set()
            assert child.stopped.wait(3)
            return iter(())

    child.stdout = WaitingInput()
    monkeypatch.setattr(drive, "subprocess", process(popen=lambda *a, **kw: child))
    with pytest.raises(drive.DriveError, match="取消"):
        drive.authorize(local.rt, forbidden, cancelled)
    assert child.stopped.is_set() and local.vault.writes == 0


@pytest.mark.parametrize("step", ["start", "browser", "vault"])
def test_local_authorization_error_is_redacted_and_child_is_reaped(local, monkeypatch, step):
    child = Child(_LOCAL, authorize_line())

    def fail(*args, **kwargs):
        raise OSError(_USER_DATA)

    monkeypatch.setattr(drive, "subprocess", process(popen=fail if step == "start" else lambda *a, **k: child))
    if step == "vault":
        monkeypatch.setattr(local.vault, "set_credential", fail)
    with pytest.raises(drive.DriveError) as exc:
        drive.authorize(local.rt, fail if step == "browser" else lambda _: None, threading.Event())
    assert _USER_DATA not in str(exc.value) and not local.vault.saved
    if step != "start":
        assert child.stdout.closed and child.poll() is not None


@pytest.fixture
def archive(local):
    local.vault.connect()
    folder = local.root / "local-only"
    folder.mkdir()
    file = folder / "synthetic.pmosbak.enc"
    blob = drive.MAGIC_HEADER + bytes(range(256)) * 4100
    file.write_bytes(blob)
    sidecar = folder / "synthetic.manifest.json"
    sidecar.write_text(_USER_DATA, encoding="utf-8")
    digest = hashlib.sha256(blob).hexdigest()
    rec = BackupRecord(id="fake", backup_type="synthetic", created_at="2026-01-01T00:00:00Z",
                       backup_path=str(file), manifest_path=str(sidecar), archive_sha256=digest,
                       total_size_bytes=len(blob), encrypted=True, status="completed", verification_status="verified")
    manager = SimpleNamespace(record=rec, _config=local.rt.config, get_default_backup_dir=lambda: folder)
    manager.get_backup = lambda key: manager.record if key == rec.id else None
    local.rt.backups = manager
    local.receipt = dict(ID="synthetic-remote-id", Size=len(blob), Hashes={"sha256": digest})
    local.file, local.blob, local.manager = file, blob, manager
    return local


def upload(a, *, expected=_CONNECTION, key="fake"):
    return drive.upload_verified(a.rt, key, expected_connection_id=expected)


@pytest.mark.parametrize("error", [
    "unknown", "unencrypted", "failed", "unverified", "invalid_digest", "wrong_dir", "wrong_suffix",
    "symlink", "removed", "bad_magic", "digest", "size", "account", "disconnected", "missing_expected",
])
def test_rejected_local_inputs_never_start_transfer(archive, monkeypatch, error):
    a = archive
    patch = {
        "unencrypted": {"encrypted": False}, "failed": {"status": "failed"},
        "unverified": {"verification_status": "pending"}, "invalid_digest": {"archive_sha256": "invalid"},
        "size": {"total_size_bytes": len(a.blob) - 1},
    }.get(error, {})
    if error in ("wrong_dir", "wrong_suffix"):
        other = a.root / a.file.name if error == "wrong_dir" else a.file.with_suffix(".txt")
        other.write_bytes(a.blob)
        patch.update(backup_path=str(other))
    elif error == "symlink":
        # 无需 Windows 创建符号链接的额外权限，也不指向任何外部文件。
        original = Path.is_symlink
        monkeypatch.setattr(Path, "is_symlink", lambda path: path == a.file or original(path))
    elif error == "removed":
        a.file.unlink()
    elif error == "bad_magic":
        changed = b"not-encrypted"
        a.file.write_bytes(changed)
        patch.update(total_size_bytes=len(changed), archive_sha256=hashlib.sha256(changed).hexdigest())
    elif error == "digest":
        a.file.write_bytes(a.blob[:-1] + b"x")
    elif error == "account":
        a.vault.connect("2" * 32)
    elif error == "disconnected":
        a.vault.saved = None
    a.manager.record = a.manager.record.model_copy(update=patch)
    with pytest.raises(drive.DriveError) as exc:
        upload(a, expected="" if error == "missing_expected" else _CONNECTION,
               key="unknown" if error == "unknown" else "fake")
    assert str(a.root) not in str(exc.value) and not list(a.root.glob("pmos-drive-*"))


def test_verified_upload_uses_one_snapshot_and_only_child_environment(archive, monkeypatch):
    a = archive
    actions, snapshots, original = [], [], a.env.copy()
    destination = f"pmosdrive:Project Memory OS/pmos-{a.manager.record.archive_sha256}.pmosbak.enc"

    def run(command, **opts):
        actions.append(command[1])
        assert command[0] == str(a.exe) and not opts.get("shell")
        assert opts["stdin"] == subprocess.DEVNULL and opts["stdout"] == opts["stderr"] == subprocess.PIPE
        assert command[command.index("--config") + 1] == "NUL" and "--drive-skip-shortcuts" in command
        assert command[command.index("--drive-root-folder-id") + 1] == "root"
        assert _USER_DATA not in str(command) and _USER_DATA not in str(opts)
        assert all(_TOKEN[key] not in str(command) for key in ("access_token", "refresh_token"))
        assert opts["env"]["RCLONE_CONFIG_PMOSDRIVE_SCOPE"] == "drive.file"
        assert opts["env"]["RCLONE_CONFIG_PMOSDRIVE_TYPE"] == "drive"
        assert json.loads(opts["env"]["RCLONE_CONFIG_PMOSDRIVE_TOKEN"]) == _TOKEN
        if command[1] == "copyto":
            path = Path(command[2])
            snapshots.append(path)
            assert path != a.file and path.is_relative_to(a.root)
            assert list(path.parent.iterdir()) == [path]
            assert command[3:6] == [destination, "--immutable", "--checksum"]
            # 在完成本机校验后模拟原件发生变化，子进程仍只能读到已验证快照。
            a.file.write_bytes(b"changed")
            assert path.read_bytes() == a.blob
            return SimpleNamespace(returncode=0, stdout=b"")
        assert command[1:6] == ["lsjson", destination, "--stat", "--hash-type", "SHA-256"]
        assert opts["timeout"] == 90
        return SimpleNamespace(returncode=0, stdout=json.dumps(a.receipt).encode())

    monkeypatch.setattr(drive, "subprocess", process(run=run))
    result = drive.upload_verified(a.manager, "fake", expected_connection_id=_CONNECTION)
    assert result == {"remote_id": a.receipt["ID"], "size_bytes": len(a.blob)}
    assert actions == ["copyto", "lsjson"] and a.env == original
    assert len(snapshots) == 1 and not snapshots[0].parent.exists()


@pytest.mark.parametrize("switch_after", [1, 2])
def test_account_rechecked_before_copy_and_cloud_receipt(archive, monkeypatch, switch_after):
    calls, accesses = [], []

    def read_account(key):
        accesses.append(key)
        if len(accesses) > switch_after:
            archive.vault.connect("2" * 32)
        return archive.vault.saved

    def run(command, **opts):
        calls.append(command[1])
        return SimpleNamespace(returncode=0, stdout=b"")

    monkeypatch.setattr(archive.vault, "get_credential", read_account)
    monkeypatch.setattr(drive, "subprocess", process(run=run))
    with pytest.raises(drive.DriveError, match="授权已变更"):
        upload(archive)
    assert calls == ([] if switch_after == 1 else ["copyto"])
    assert not list(archive.root.glob("pmos-drive-*"))


@pytest.mark.parametrize("error", [
    "no_id", "blank_id", "object_id", "size", "float_size", "digest", "missing_hash",
    "malformed", "io", "exit", "timeout",
])
def test_failed_transfer_or_invalid_receipt_is_redacted_and_cleans_snapshot(archive, monkeypatch, error):
    a = archive
    calls = []

    def run(command, **opts):
        calls.append(command[1])
        if error == "io":
            raise OSError(_USER_DATA)
        if error == "timeout":
            raise subprocess.TimeoutExpired([_USER_DATA], 3)
        if error == "exit":
            return SimpleNamespace(returncode=3, stdout=_USER_DATA.encode())
        receipt = a.receipt.copy()
        if error == "no_id":
            receipt.pop("ID")
        elif error == "blank_id":
            receipt["ID"] = "   "
        elif error == "object_id":
            receipt["ID"] = {"payload": _USER_DATA}
        elif error == "size":
            receipt["Size"] += 1
        elif error == "float_size":
            receipt["Size"] = float(receipt["Size"])
        elif error == "digest":
            receipt["Hashes"] = {"sha256": "0" * 64}
        elif error == "missing_hash":
            receipt.pop("Hashes")
        return SimpleNamespace(returncode=0, stdout=(_USER_DATA if error == "malformed" else json.dumps(receipt)).encode())

    monkeypatch.setattr(drive, "subprocess", process(run=run))
    with pytest.raises(drive.DriveError) as exc:
        upload(a)
    assert calls == (["copyto"] if error in {"io", "exit", "timeout"} else ["copyto", "lsjson"])
    assert _USER_DATA not in str(exc.value) and str(a.root) not in str(exc.value)
    assert not list(a.root.glob("pmos-drive-*")) and a.file.read_bytes() == a.blob


@pytest.mark.skipif(sys.platform != "win32", reason="本机可选的 Windows 传输组件检查")
def test_pinned_rclone_only_copies_between_absolute_local_paths(tmp_path, monkeypatch):
    # 不安装组件、不访问任何已配置的远端，不读取真实应用配置。只允许校验通过的本机程序。
    try:
        exe = Path(drive._verified_executable())
    except drive.DriveError:
        pytest.skip("当前没有通过固定摘要校验的可选 rclone 组件")
    root = tmp_path.resolve()
    if not root.is_absolute() or str(root).startswith("\\\\") or not exe.is_absolute():
        pytest.skip("本项必须使用本机绝对路径")
    start, end = root / "测试原件.pmosbak.enc", root / "本机副本.pmosbak.enc"
    blob = drive.MAGIC_HEADER + bytes(range(256)) * 5
    start.write_bytes(blob)
    env = isolated_env(root)
    monkeypatch.setattr(drive, "os", SimpleNamespace(environ=env))
    executed = []

    def local_run(args, **kwargs):
        assert args[0] == str(exe) and args[1] in {"copyto", "lsjson"}
        allowed = {"copyto": [str(start), str(end)], "lsjson": [str(end)]}[args[1]]
        assert args[2:2 + len(allowed)] == allowed
        assert all(Path(p).is_absolute() and Path(p).parent == root for p in allowed)
        assert not any("pmosdrive:" in arg.lower() for arg in args)
        assert args[args.index("--config") + 1] == "NUL" and kwargs["env"] == env
        assert not kwargs.get("shell") and kwargs["stdin"] == subprocess.DEVNULL
        executed.append(args[1])
        return subprocess.run(args, cwd=root, **kwargs)

    monkeypatch.setattr(drive, "subprocess", process(run=local_run))
    drive._run(str(exe), None, "copyto", str(start), str(end), "--immutable", "--checksum", timeout=30)
    receipt = json.loads(drive._run(str(exe), None, "lsjson", str(end), "--stat", "--hash-type", "SHA-256",
                                    timeout=30))
    assert executed == ["copyto", "lsjson"] and end.read_bytes() == blob == start.read_bytes()
    assert receipt["Size"] == len(blob) and receipt["Hashes"]["sha256"] == hashlib.sha256(blob).hexdigest()
