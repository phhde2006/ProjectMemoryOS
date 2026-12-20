"""端到端核对收件箱原稿是否确实进入加密包并能在隔离目录恢复。"""

import hashlib
import json
import os
import tarfile
from pathlib import Path

import pytest

from app.backup.inbox import check_name
from app.core.exceptions import IntegrityError, SecurityPolicyError, ValidationError
from app.workbench.api import Host


def test_inbox_scope_and_restore(runtime, tmp_path):
    host = Host(runtime, debug_errors=True)
    assert host.call("open_session", body={"protocol": 1, "build": "bk-test"})["status"] == 200
    scope = host.call("backup_scope")["data"]
    assert scope["include_inbox"] is False
    root = runtime.config.vault_dir / "00-Inbox"
    directory = root / "还没整理"
    directory.mkdir(parents=True, exist_ok=True)
    original = directory / "一份手稿.md"
    raw = "私人原稿\r\n未经整理\r\n".encode()
    original.write_bytes(raw)
    (root / "附件.bin").write_bytes(bytes(range(256)))
    (root / ".env").write_text("only-test")
    (root / "test.key").write_bytes(b"test")
    (root / "work.tmp").touch()
    foreign = tmp_path / "outside"
    foreign.write_bytes(b"outside")
    os.link(foreign, root / "hardlink")
    mgr = runtime.backups
    k = os.urandom(32)
    first = mgr.create_backup(key_bytes=k)
    assert not first.includes_inbox and first.inbox_file_count == 0
    command = dict(body={"include_inbox": True}, rev=scope["rev"])
    assert host.call("set_backup_scope", **command)["status"] == 403
    assert host.call("set_backup_scope", approved=True, **command)["data"]["include_inbox"]
    assert host.call("set_backup_scope", approved=True, **command)["status"] == 412
    with pytest.raises(SecurityPolicyError):
        mgr.create_backup(encrypt=False)
    with pytest.raises(SecurityPolicyError):
        mgr.create_backup(target_dir=root / "backups", key_bytes=k)
    assert not (root / "backups").exists()
    rec = mgr.create_backup(key_bytes=k, offsite_dir=tmp_path / "copy")
    assert rec.verification_status == "verified"
    assert rec.includes_inbox and rec.inbox_file_count == 2 and rec.inbox_skipped_count == 4
    assert original.read_bytes() == raw
    assert host.call("backups")["data"]["items"][0]["inbox_file_count"] == 2
    assert mgr.list_backups()[0].inbox_skipped_count == 4
    for side in [Path(rec.manifest_path), tmp_path / "copy" / Path(rec.manifest_path).name]:
        meta = side.read_text(encoding="utf8")
        assert "还没整理" not in meta and "一份手稿" not in meta and "附件.bin" not in meta
        assert hashlib.sha256(raw).hexdigest() not in meta
        assert json.loads(meta)["inbox_file_count"] == 2
    recovered = tmp_path / "restored"
    restored = mgr.restore_backup(rec.offsite_path, recovered, key_bytes=k)
    assert restored.restored_inbox_files == restored.verification.verified_inbox_files == 2
    out = recovered / "vault" / "00-Inbox"
    assert (out / "还没整理" / original.name).read_bytes() == raw
    assert (out / "附件.bin").read_bytes() == bytes(range(256))
    assert not (out / ".env").exists() and not (out / "hardlink").exists()
    (out / "附件.bin").write_bytes(b"new")
    with pytest.raises(ValidationError):
        mgr.restore_backup(rec.backup_path, recovered, key_bytes=k, overwrite=True)
    assert (out / "附件.bin").read_bytes() == b"new"
    assert not mgr.create_backup(include_inbox=False, key_bytes=k).includes_inbox
    assert mgr.include_inbox and original.read_bytes() == raw


@pytest.mark.parametrize("name", ["../file", "/outside", "a:b", "X:/foo", "x\\y", "dir/CON.txt", "a./b"])
def test_windows_archive_name(name):
    with pytest.raises(IntegrityError):
        check_name(name)


def test_unlisted_file_in_archive(runtime, tmp_path):
    rec = runtime.backups.create_backup(encrypt=False, include_inbox=False)
    src = tmp_path / "x"
    src.write_bytes(b"not in manifest")
    suspect = tmp_path / "unlisted.tar.gz"
    with tarfile.open(rec.backup_path, "r:gz") as original, tarfile.open(suspect, "w:gz") as out:
        for member in original:
            out.addfile(member, original.extractfile(member))
        out.add(src, arcname="vault/00-Inbox/unlisted.md")
    assert not runtime.backups.verify_backup(suspect).valid
    with pytest.raises(IntegrityError):
        runtime.backups.restore_backup(suspect, tmp_path / "no")
    assert not (tmp_path / "no").exists()
