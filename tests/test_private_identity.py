"""私密资料端到端验证。测试只使用虚构样本，不调用真实账户凭据界面。"""
from __future__ import annotations

import ctypes as ct
import json
import os
from pathlib import Path
from types import SimpleNamespace
import tarfile

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import app.security.private_identity as private
from app.backup.private_identity import ARCHIVE_NAME, unpack_identity
from app.core.exceptions import IntegrityError, SecurityPolicyError, ValidationError
from app.mcp.private_identity import attach_reader
from app.security.windows_account import AccountCheck, _challenge
from app.workbench.api import Host


SAMPLE = dict(name="示例测试员", class_name="虚构班级092", student_id="SAMPLE00087",
              github_login="fixture-test-person", github_noreply="559+fixture-test-person@users.noreply.github.com")


@pytest.fixture(autouse=True)
def local_only(monkeypatch):
    # Windows 走真实 DPAPI，其他测试环境使用仅在本次测试内有效的模拟账户。
    if os.name != "nt":
        cipher = AESGCM(os.urandom(32))

        def protect(raw):
            nonce = os.urandom(12)
            return nonce + cipher.encrypt(nonce, raw, b"fixture")

        monkeypatch.setattr(private, "_dpapi_protect", protect)
        monkeypatch.setattr(private, "_dpapi_unprotect", lambda blob: cipher.decrypt(blob[:12], blob[12:], b"fixture"))


def test_grants_are_distinct_local_readonly_and_revision_bound(tmp_path):
    store = private.PrivateIdentity(tmp_path)
    grants = {client: private.issue_read_grant(client) for client in private.CLIENTS}
    rev = store.initialize(SAMPLE, {c: g[1] for c, g in grants.items()})
    assert not any(v.encode() in store.path.read_bytes() for v in SAMPLE.values())
    for client, (token, digest) in grants.items():
        assert store.for_client(client, token, ["name"]) == {"name": SAMPLE["name"]}
        for bad in [[], ["email"], ["student_id"] * 2, ["name", "access"]]:
            with pytest.raises(private.ProfileError):
                store.for_client(client, token, bad)
        for other in (private.CLIENTS - {client}) | {"wrong"}:
            with pytest.raises(private.ProfileError):
                store.for_client(other, token, ["name"])
        with pytest.raises(private.ProfileError):
            store.for_client(client, digest, ["name"])
    with pytest.raises(private.ProfileError):
        store.initialize(SAMPLE)
    with pytest.raises(private.ProfileError):
        store.update({**SAMPLE, "github_noreply": "unverified@example.com"}, rev)
    updated = {**SAMPLE, "name": "测试新名称"}
    new = store.update(updated, rev)
    with pytest.raises(private.ProfileError):
        store.update(SAMPLE, rev)
    assert new != rev and store.for_desktop() == (updated, new)
    assert store.for_client("codex", grants["codex"][0], ["name"]) == {"name": updated["name"]}


def test_explicit_stdio_only(tmp_path):
    token, verifier = private.issue_read_grant("codex")
    store = private.PrivateIdentity(tmp_path)
    store.initialize(SAMPLE, {"codex": verifier})
    server = SimpleNamespace(tool=lambda **kw: lambda fn: setattr(server, "method", fn))
    rt = SimpleNamespace(config=SimpleNamespace(data_dir=tmp_path))
    kwargs = dict(client="codex", grant=token, transport="stdio", profile="core", permission="read")
    for changes in [dict(grant=""), dict(transport="streamable-http"), dict(transport="sse"),
                    dict(profile="full"), dict(permission="admin"), dict(client="claude-desktop")]:
        assert not attach_reader(server, rt, **(kwargs | changes))
        assert not hasattr(server, "method")
    assert attach_reader(server, rt, **kwargs)
    assert server.method(["class_name"]) == {"class_name": SAMPLE["class_name"]}
    with pytest.raises(ValueError):
        server.method(["__dict__"])


def test_profile_encrypted_backup_restore_no_secrets(runtime, tmp_path, monkeypatch):
    store = private.PrivateIdentity(runtime.config.data_dir)
    mgr = runtime.backups
    master = os.urandom(32)
    monkeypatch.setattr(mgr, "_resolve_decryption_key", lambda *, key_bytes, key_file: key_bytes or master)
    old = mgr.create_backup(key_bytes=master, include_configs=False)
    assert not mgr.verify_backup(old.backup_path).verified_private_identity
    token, verifier = private.issue_read_grant("codex")
    store.initialize(SAMPLE, {"codex": verifier})
    with pytest.raises(SecurityPolicyError):
        mgr.create_backup(encrypt=False)
    with pytest.raises(IntegrityError):
        mgr.private_fields_for_restore(Path(old.backup_path))
    rec = mgr.create_backup(key_bytes=master, include_configs=False, primary_only=True)
    assert rec.includes_private_identity and mgr.get_backup(rec.id).includes_private_identity
    path = Path(rec.backup_path)
    assert mgr.verify_backup(path, update_record_id=rec.id).verified_private_identity
    assert mgr.get_backup(rec.id).includes_private_identity
    assert not mgr.verify_backup(path, key_bytes=os.urandom(32)).valid
    assert mgr.private_fields_for_restore(path) == SAMPLE
    outer = tmp_path / "checked.tar.gz"
    mgr._crypto.decrypt_file(path, outer, key_bytes=master)
    with tarfile.open(outer, "r:gz") as tar:
        names = tar.getnames()
        assert ARCHIVE_NAME in names and all("security" not in n and ".dpapi" not in n for n in names)
        contents = {n: tar.extractfile(n).read() for n in names}
    forbidden = [v.encode() for v in (*SAMPLE.values(), token, verifier, master.hex())] + [master]
    for raw in (*contents.values(), path.read_bytes(), Path(rec.manifest_path).read_bytes()):
        assert not any(v in raw for v in forbidden)
    blob = contents[ARCHIVE_NAME]
    assert unpack_identity(blob, master, rec.id) == SAMPLE
    for wrong, identifier in [(blob, old.id), (blob[:-1] + bytes([blob[-1] ^ 1]), rec.id)]:
        with pytest.raises(IntegrityError):
            unpack_identity(wrong, master, identifier)
    target = tmp_path / "independent"
    report = mgr.restore_backup(path, target)
    assert report.restored_private_identity and report.verification.valid
    other = private.PrivateIdentity(target)
    assert other.for_desktop()[0] == SAMPLE
    with pytest.raises(private.ProfileError):
        other.for_client("codex", token, ["name"])
    with pytest.raises(ValidationError):
        mgr.restore_backup(path, target, overwrite=True)
    assert store.for_client("codex", token, ["name"]) == {"name": SAMPLE["name"]}
    host = Host(runtime, debug_errors=True)
    assert host.call("open_session", body={"protocol": 1, "build": "profile-test"})["status"] == 200
    assert host.call("backup_scope")["data"]["include_private_identity"]
    for op in ["backup_scope", "drive", "memories", "backups"]:
        raw = json.dumps(host.call(op), ensure_ascii=False)
        assert not any(v in raw for v in (*SAMPLE.values(), token, verifier))


def test_rejected_inbox_restore_does_not_publish_private_profile(runtime, tmp_path):
    store = private.PrivateIdentity(runtime.config.data_dir)
    store.initialize(SAMPLE)
    inbox = runtime.config.vault_dir / "00-Inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    (inbox / "example.md").write_text("合成原稿", encoding="utf-8")
    key = os.urandom(32)
    archive = runtime.backups.create_backup(key_bytes=key, include_configs=False, include_inbox=True)
    target = tmp_path / "restore-with-inbox"
    (target / "vault" / "00-Inbox").mkdir(parents=True)
    with pytest.raises(ValidationError, match="收件箱"):
        runtime.backups.restore_backup(archive.backup_path, target, key_bytes=key)
    assert not private.PrivateIdentity(target).path.exists()
    assert store.for_desktop()[0] == SAMPLE


@pytest.mark.parametrize("answer,same,expected", [
    (1223, False, AccountCheck.CANCELLED), (1234, True, AccountCheck.UNAVAILABLE),
    (0, False, AccountCheck.DENIED), (0, True, AccountCheck.VERIFIED),
])
def test_windows_only_verifies_current_user_and_wipes_buffers(answer, same, expected):
    packed = ct.create_string_buffer(b"fixture")
    closed, freed = [], []

    def prompt(info, err, package, blob, size, out, length, save, flags):
        assert save is None and flags & 0x1000 and flags & 0x0200
        if not answer:
            out._obj.value = ct.addressof(packed)
            length._obj.value = ct.sizeof(packed)
        return answer

    def unpack(flag, src, length, user, nuser, domain, ndomain, secret, nsecret):
        user.value = "test"
        domain.value = "unit"
        secret.value = "fixture"
        return True

    def logon(user, realm, secret, method, provider, out):
        assert user == "test" and realm == "unit" and method == 2
        out._obj.value = 123
        return True

    fake = SimpleNamespace(prompt=prompt, unpack=unpack, logon=logon, is_current_user=lambda _: same,
                           close=closed.append, free=freed.append)
    assert _challenge(fake, 1, "查看") == expected
    if not answer:
        assert closed and freed and not any(packed.raw)
    else:
        assert not closed and not freed
