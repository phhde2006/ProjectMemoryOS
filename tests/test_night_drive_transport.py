"""传输层只接触合成密文和子进程替身。全程不读本机授权，不打开网络。"""

import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.backup import google_drive as drive


_CONNECTION = "a" * 32
_PRIVATE = "PRIVATE-DIAGNOSTIC-MUST-NOT-LEAVE"


@pytest.fixture
def local(tmp_path, monkeypatch):
    blob = drive.MAGIC_HEADER + bytes(range(256)) * 10
    file = tmp_path / "模拟归档.pmosbak.enc"
    file.write_bytes(blob)
    digest = hashlib.sha256(blob).hexdigest()
    record = SimpleNamespace(
        id="sample", encrypted=True, status="completed", verification_status="verified",
        backup_path=str(file), archive_sha256=digest, total_size_bytes=len(blob),
    )
    manager = SimpleNamespace(get_backup=lambda key: record if key == record.id else None,
                              get_default_backup_dir=lambda: tmp_path)
    exe = tmp_path / "never-run.exe"
    exe.write_bytes(b"offline fixture only")
    account = {"id": _CONNECTION, "token": {"access_token": "test-only"}}
    connection = Mock(return_value=account)
    monkeypatch.setattr(drive, "_connection", connection)
    monkeypatch.setattr(drive, "_executable", lambda: exe)
    monkeypatch.setattr(drive, "_EXE_SHA256", hashlib.sha256(exe.read_bytes()).hexdigest())
    monkeypatch.setattr(drive, "os", SimpleNamespace(environ={"TEMP": str(tmp_path)}))
    monkeypatch.setattr(drive, "tempfile", SimpleNamespace(
        TemporaryDirectory=lambda **opts: tempfile.TemporaryDirectory(dir=tmp_path, **opts)))
    run = Mock(side_effect=AssertionError("必须明确指定本机返回值"))
    monkeypatch.setattr(drive, "subprocess", SimpleNamespace(
        run=run, PIPE=subprocess.PIPE, DEVNULL=subprocess.DEVNULL,
        TimeoutExpired=subprocess.TimeoutExpired, SubprocessError=subprocess.SubprocessError,
    ))
    sleep = Mock()
    monkeypatch.setattr(drive, "time", SimpleNamespace(sleep=sleep))
    receipt = dict(ID="synthetic-id", Size=len(blob), Hashes={"sha256": digest}, IsDir=False,
                   Name=f"pmos-{digest}.pmosbak.enc")
    return SimpleNamespace(
        root=tmp_path, file=file, record=record, exe=exe, run=run, account=account, connection=connection,
        sleep=sleep, receipt=receipt, destination=f"pmosdrive:Project Memory OS/{receipt['Name']}",
        verify=lambda: drive.verify_remote(manager, record.id, expected_connection_id=_CONNECTION),
        upload=lambda: drive.upload_verified(manager, record.id, expected_connection_id=_CONNECTION),
    )


def _reply(status=0, error="", output=b""):
    return SimpleNamespace(returncode=status, stderr=(error + " " + _PRIVATE).encode(), stdout=output)


def _commands(local):
    return [item.args[0][1] for item in local.run.call_args_list]


@pytest.mark.parametrize("status,reason,category", [
    (3, "googleapi: Error 403: Quota exceeded, quotaExceeded. Directory not found", "quota"),
    (3, "Error 403: Quota exceeded for quota metric 'Queries' and limit 'Queries per minute per user'", "rate_limit"),
    (1, "googleapi: Error 403: User Rate Limit Exceeded, userRateLimitExceeded", "rate_limit"),
    (1, "googleapi: Error 403: storageQuotaExceeded", "storage_full"),
    (1, "The user's Drive storage quota has been exceeded", "storage_full"),
    (1, "HTTP 429: Too Many Requests", "rate_limit"),
    (1, "googleapi: Error 403: Daily Limit Exceeded, dailyLimitExceeded", "quota"),
    (1, "googleapi: Error 403: downloadQuotaExceeded", "quota"),
    (1, "googleapi: Error 403: insufficientFilePermissions", "access_denied"),
    (1, "googleapi: Error 403: forbidden", "access_denied"),
    (1, "googleapi: Error 401: Invalid Credentials", "authorization"),
    (1, "oauth2: invalid_grant, Token has been expired or revoked", "authorization"),
    (1, "HTTP 503: backendError", "network"),
    (1, "dial tcp: i/o timeout", "network"),
    (1, "x509: certificate has expired", "network"),
    (1, "googleapi: Error 404: File not found", "not_found"),
    (3, "NOTICE: client_id rate limit https://rclone.org/drive/#client-id\nDirectory not found", "not_found"),
    (1, "NOTICE: client_id rate limit https://rclone.org/drive/#client-id\n403 userRateLimitExceeded", "rate_limit"),
    (1, "NOTICE: client_id rate limit https://rclone.org/drive/#client-id\n403 forbidden", "access_denied"),
    (1, "NOTICE: client_id rate limit https://rclone.org/drive/#client-id", "transfer"),
    (3, "", "not_found"), (4, "", "not_found"),
    (1, "corrupted on transfer", "checksum"), (1, "unknown", "transfer"),
])
def test_single_upload_and_redacted_failure(local, status, reason, category):
    local.run.side_effect = [_reply(status, reason + " " + str(local.root))]
    with pytest.raises(drive.DriveError) as exc:
        local.upload()
    assert exc.value.code == category
    assert _PRIVATE not in str(exc.value) and str(local.root) not in str(exc.value)
    assert exc.value.__context__ is None and exc.value.__cause__ is None
    assert _commands(local) == ["copyto"] and not local.sleep.called
    args, kwargs = local.run.call_args
    command = args[0]
    assert command[3:6] == [local.destination, "--immutable", "--checksum"]
    assert all(command[command.index(flag) + 1] == "1" for flag in ("--retries", "--low-level-retries"))
    assert kwargs["stderr"] == subprocess.PIPE and kwargs["stdin"] == subprocess.DEVNULL
    assert not Path(command[2]).exists() and not list(local.root.glob("pmos-drive-*"))


@pytest.mark.parametrize("call", ["verify", "upload"])
def test_command_timeout_is_sanitized_and_not_restarted(local, call):
    local.run.side_effect = subprocess.TimeoutExpired([_PRIVATE], 90, stderr=_PRIVATE.encode())
    with pytest.raises(drive.DriveError) as exc:
        getattr(local, call)()
    assert exc.value.code == "network" and _PRIVATE not in str(exc.value)
    assert exc.value.__context__ is None and local.run.call_count == 1 and not local.sleep.called


def test_read_only_stat_targets_one_verified_object(local):
    local.run.side_effect = [_reply(output=json.dumps(local.receipt).encode())]
    assert local.verify() == {"remote_id": local.receipt["ID"], "size_bytes": local.receipt["Size"]}
    args, kwargs = local.run.call_args
    assert args[0][1:6] == ["lsjson", local.destination, "--stat", "--hash-type", "SHA-256"]
    assert kwargs["timeout"] == 90 and local.run.call_count == 1
    assert kwargs["env"]["RCLONE_CONFIG_PMOSDRIVE_SCOPE"] == "drive.file"
    assert not list(local.root.glob("pmos-drive-*"))


@pytest.mark.parametrize("patch,category", [
    ({"ID": ""}, "receipt"), ({"ID": ["unexpected"]}, "receipt"), ({"ID": "   "}, "receipt"),
    ({"Name": "other.enc"}, "receipt"), ({"IsDir": True}, "receipt"), ({"Size": True}, "receipt"),
    ({"Size": -1}, "checksum"), ({"Hashes": None}, "receipt"), ({"Hashes": {"md5": "1"}}, "receipt"),
    ({"Hashes": {"sha256": 7}}, "receipt"), ({"Hashes": {"sha256": "0" * 64}}, "checksum"),
])
def test_rejects_wrong_receipt_and_never_uploads(local, patch, category):
    local.run.side_effect = [_reply(output=json.dumps({**local.receipt, **patch}).encode())]
    with pytest.raises(drive.DriveError) as exc:
        local.verify()
    assert exc.value.code == category and _commands(local) == ["lsjson"]


@pytest.mark.parametrize("raw", [b"not-json", b"[]", b"null", b"{}", b"false", b"\xff"])
def test_malformed_receipt_is_redacted(local, raw):
    local.run.side_effect = [_reply(output=raw)]
    with pytest.raises(drive.DriveError) as exc:
        local.verify()
    assert exc.value.code == "receipt" and _PRIVATE not in str(exc.value)
    assert exc.value.__context__ is None and _commands(local) == ["lsjson"]


def test_only_stat_backs_off_after_upload(local):
    local.run.side_effect = [
        _reply(), _reply(1, "HTTP 429"), _reply(1, "503 backendError"), _reply(output=json.dumps(local.receipt).encode()),
    ]
    assert local.upload()["remote_id"] == local.receipt["ID"]
    assert _commands(local) == ["copyto", "lsjson", "lsjson", "lsjson"]
    assert [call.args[0] for call in local.sleep.call_args_list] == [2, 6]
    assert local.connection.call_count == 5


def test_read_only_backoff_is_bounded(local):
    local.run.side_effect = [_reply(1, "HTTP 429")] * 3
    with pytest.raises(drive.DriveError) as exc:
        local.verify()
    assert exc.value.code == "rate_limit" and _commands(local) == ["lsjson"] * 3
    assert local.sleep.call_count == 2


@pytest.mark.parametrize("change", ["account", "executable"])
def test_retry_rechecks_identity_and_program_digest(local, change):
    local.run.side_effect = [_reply(1, "HTTP 429")]

    def invalidate(seconds):
        if change == "account":
            local.account["id"] = "b" * 32
        else:
            local.exe.write_bytes(b"changed")

    local.sleep.side_effect = invalidate
    with pytest.raises(drive.DriveError) as exc:
        local.verify()
    assert _commands(local) == ["lsjson"]
    if change == "account":
        assert exc.value.code == "authorization"
    else:
        assert "校验" in str(exc.value)


@pytest.mark.parametrize("condition", ["wrong_account", "unverified", "injection", "plaintext"])
def test_unsafe_targets_never_reach_child_process(local, condition):
    if condition == "wrong_account":
        local.account["id"] = "b" * 32
    elif condition == "unverified":
        local.record.verification_status = "pending"
    elif condition == "injection":
        local.record.archive_sha256 = "../other"
    else:
        local.record.encrypted = False
    with pytest.raises(drive.DriveError) as exc:
        local.verify()
    assert exc.value.code == ("authorization" if condition == "wrong_account" else "checksum")
    local.run.assert_not_called()


def test_unknown_error_codes_cannot_be_forwarded():
    assert drive.DriveError("未知错误").code == "transfer"
    assert drive.DriveError("未知错误", code=_PRIVATE).code == "transfer"
