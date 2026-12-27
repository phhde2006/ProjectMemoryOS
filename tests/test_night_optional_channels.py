"""工作台备份方式的隔离契约与回执。全部外部服务用替身，文件只写入临时库。"""

import json
import secrets
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

import app.backup
from app.backup.optional_channels import LOCAL, NOTION, VAULT
from app.core.job_manager import JobType
from app.desktop.night_actions import channel_confirmation
from app.notion.client import NotionAuthError
from app.notion.schemas import NotionEntityType
from app.workbench.api import Host

GOOGLE = "rule-google-drive"
CHOICES = (VAULT, NOTION, LOCAL)


@pytest.fixture
def api(runtime, tmp_path, monkeypatch):
    for path in (runtime.config.db_path, runtime.config.logs_dir, runtime.config.backups_dir, runtime.vault.vault_dir):
        assert path.resolve().is_relative_to(tmp_path.resolve())
    assert not runtime.jobs.is_running
    fake = SimpleNamespace(connected=False, uploads=[], credential=False, registered={})

    def upload(rt, backup_id, **kwargs):
        fake.uploads.append(backup_id)
        return {"remote_id": "synthetic", "size_bytes": rt.backups.get_backup(backup_id).total_size_bytes}

    fake.status = lambda rt: dict(available=fake.connected, connected=fake.connected,
                                  connection_id="test-device" if fake.connected else "", reason="模拟连接")
    fake.upload_verified = upload
    monkeypatch.setattr(app.backup, "google_drive", fake, raising=False)
    monkeypatch.setattr(runtime.credentials, "has_credential", lambda n: n == "notion" and fake.credential)
    monkeypatch.setattr(runtime.notion_sync, "get_registered_databases", lambda: fake.registered)
    monkeypatch.setattr(runtime.notion_sync, "setup_databases", lambda **kw: pytest.fail("不得自动创建远端库"))
    key = secrets.token_bytes(32)
    monkeypatch.setattr(runtime.backups.crypto, "get_or_create_key", lambda: (key, "isolated"))
    monkeypatch.setattr(runtime.backups.crypto, "get_key_if_present", lambda: (key, "isolated"))
    host = Host(runtime, debug_errors=True)
    assert host.call("open_session", body={"protocol": 1, "build": "optional-channels-test"})["status"] == 200

    def call(op="suite", expected=200, **kwargs):
        reply = host.call(op, **kwargs)
        assert reply["status"] == expected, (op, reply)
        return reply["data"]

    def lane(rid):
        return next(r for r in call()["items"] if r["rule_id"] == rid)

    def write(rid, op, body, expected=200, **kwargs):
        kwargs.setdefault("approved", True)
        kwargs.setdefault("rev", lane(rid)["rev"])
        return call(op, expected, path={"rule_id": rid}, body=body, **kwargs)

    def membership(rid, added=True, expected=200, **kwargs):
        return write(rid, "set_channel", {"added": added}, expected, **kwargs)

    return SimpleNamespace(call=call, lane=lane, write=write, add=membership, fake=fake, rt=runtime)


@pytest.mark.parametrize("rid", CHOICES)
def test_add_and_remove_by_id_without_reactivating_legacy_rules(api, rid):
    s = api
    initial = s.call("drive")
    assert {row["rule_id"] for row in s.call()["items"]} == set(CHOICES)
    assert not any(row["added"] or row["enabled"] for row in s.call()["items"])
    old = s.lane(rid)
    s.add(rid, expected=403, approved=False)
    s.write(rid, "run_channel", {}, 409)
    s.write(rid, "schedule", {"enabled": True}, 409)
    s.write(rid, "schedule", {"enabled": False, "interval_minutes": 99}, 409)
    stopped = s.write(rid, "schedule", {"enabled": False})
    assert not stopped["enabled"] and not stopped["added"] and stopped["rev"] == old["rev"]
    req = str(uuid.uuid4())
    row = s.add(rid, requestId=req)
    assert s.add(rid, requestId=req, rev=old["rev"]) == row
    assert row["rev"] > old["rev"] and row["added"] and not row["enabled"] and not row["next_due_at"]
    assert [r["rule_id"] for r in s.call()["items"] if r["added"]] == [rid]
    s.add(rid, False, 412, rev=old["rev"])
    s.write(rid, "run_channel", {}, 403, approved=False)
    s.write(rid, "schedule", {"enabled": True}, 403, approved=False)
    result = s.write(rid, "schedule", {"interval_minutes": 45})
    assert result["interval_minutes"] == 45 and not result["enabled"]
    cleared = s.add(rid, False)
    assert not cleared["added"] and not cleared["enabled"]
    restored = s.add(rid)
    assert not restored["enabled"] and restored["interval_minutes"] == 45
    assert not s.call("jobs")["total"] and s.call("drive") == initial and not s.fake.uploads


@pytest.mark.parametrize("bad", ["true", "false", 0, 1, None, {}, []])
def test_membership_accepts_only_boolean(api, bad):
    api.add(VAULT, bad, 422)
    assert not api.lane(VAULT)["added"]


def test_invalid_fields_and_rule_cannot_configure_drive(api):
    old = api.call("drive")
    for rid in (GOOGLE, "rule-unknown"):
        result = api.call("set_channel", 422, path={"rule_id": rid}, body={"added": True}, rev=1, approved=True)
        assert result["code"]
    api.write(VAULT, "set_channel", {"added": True, "enabled": True}, 422)
    api.add(VAULT)
    for args in ({}, {"enabled": "true"}, {"interval_minutes": True}, {"interval_minutes": 4},
                 {"interval_minutes": 10081}, {"interval_minutes": None}, {"enabled": True, "added": True}):
        api.write(VAULT, "schedule", args, 422)
    for args in ({"include_inbox_once": True}, {"backup_scope_rev": 1}, {"include_inbox_once": 0},
                 {"include_inbox_once": None}, {"destination": "google_drive"}):
        api.write(VAULT, "run_channel", args, 422)
    assert api.call("drive") == old and not api.call("jobs")["total"]


def test_schedule_and_scope_require_distinct_approval(api):
    s = api
    s.add(VAULT)
    s.add(LOCAL)
    before = s.call("drive")
    rev = s.call("backup_scope")["rev"]
    s.write(LOCAL, "schedule", {"enabled": True}, 412)
    plan = s.write(LOCAL, "schedule", {"enabled": True, "backup_scope_rev": rev, "interval_minutes": 60})
    other = s.write(VAULT, "schedule", {"enabled": True, "interval_minutes": 30})
    assert plan["enabled"] and plan["next_due_at"] and other["enabled"] and other["next_due_at"]
    assert s.call("drive") == before
    changed = s.call("set_backup_scope", rev=rev, body={"include_inbox": not before["include_inbox"]}, approved=True)
    assert s.lane(LOCAL)["scope_changed"] and not s.lane(LOCAL)["next_due_at"]
    s.write(LOCAL, "run_channel", {"backup_scope_rev": rev}, 412)
    s.write(LOCAL, "schedule", {"enabled": True, "backup_scope_rev": rev}, 412)
    fresh = s.write(LOCAL, "schedule", {"enabled": True, "backup_scope_rev": changed["rev"]})
    assert not fresh["scope_changed"] and fresh["next_due_at"]
    s.add(LOCAL, False)
    assert s.lane(VAULT)["enabled"] and not s.add(LOCAL)["enabled"]
    assert not s.call("jobs")["total"] and not s.fake.uploads


def test_local_scope_checks_legacy_plan_and_queued_backup(api):
    from app.security.private_identity import PrivateIdentity

    api.add(LOCAL)
    rev = api.call("backup_scope")["rev"]
    api.write(LOCAL, "schedule", {"enabled": True, "backup_scope_rev": rev, "interval_minutes": 60})
    api.rt.db.write_transaction(lambda conn: conn.execute(
        "UPDATE automation_rules SET config_json=json_remove(config_json,'$.desktop_scope.include_private_identity') "
        "WHERE rule_id=?", (LOCAL,)))
    assert not api.lane(LOCAL)["scope_changed"]
    pending = api.write(LOCAL, "run_channel", {"backup_scope_rev": rev}, 202)
    path = PrivateIdentity(api.rt.config.data_dir).path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=False)
    assert api.lane(LOCAL)["scope_changed"]
    job = api.rt.jobs.run_job_now(pending["job_id"])
    assert job.payload["include_private_identity"] is False
    assert "个人资料备份范围已变化" in job.error_message
    assert not api.rt.backups.list_backups()


@pytest.mark.parametrize("rid", [LOCAL, VAULT])
def test_manual_run_preserves_and_filters_receipts_after_remove(api, rid):
    s = api
    s.add(rid)
    scope = s.call("backup_scope")
    assert not s.call("drive")["connected"]
    args = {"backup_scope_rev": scope["rev"], "include_inbox_once": True} if rid == LOCAL else {}
    item = s.write(rid, "run_channel", args, 202)
    assert s.lane(rid)["active_job_id"] == item["job_id"]
    s.add(rid, False, 409)
    s.write(rid, "run_channel", args, 409)
    job = s.rt.jobs.run_job_now(item["job_id"])
    assert job.status == "completed", job.error_message
    if rid == LOCAL:
        [saved] = s.rt.backups.list_backups()
        assert saved.encrypted and saved.verification_status == "verified" and saved.includes_inbox
        assert not saved.offsite_path and not saved.secondary_path
        assert Path(saved.backup_path).resolve().parent == s.rt.config.backups_dir.resolve()
        assert job.payload["include_configs"] is False and job.payload["primary_only"] is True
        assert s.call("backup_scope") == scope
    history = s.call("jobs", q={"channel": rid})
    assert history["total"] == 1 and history["items"][0]["id"] == item["job_id"]
    assert not history["items"][0]["google_drive"]
    assert s.call("jobs", q={"current_only": True})["total"] == 1
    assert not s.call("drive_receipts")["total"]
    s.add(rid, False)
    assert not s.call("jobs", q={"channel": rid})["total"]
    assert not s.call("jobs", q={"current_only": True})["total"]
    assert s.call("jobs")["total"] == 1
    s.add(rid)
    # as_of 每次读取都会刷新，逐条比较实际回执以及总条数。
    restored = s.call("jobs", q={"channel": rid})
    assert restored["items"] == history["items"] and restored["total"] == history["total"]
    assert not s.fake.uploads


def test_cloud_and_local_receipts_and_verify_are_separate(api):
    s = api
    s.fake.connected = True
    s.add(LOCAL)
    drive = s.call("drive")
    body = {"backup_scope_rev": drive["backup_scope_rev"]}
    plan = s.call("drive_schedule", rev=drive["rev"], body={**body, "enabled": True, "interval_minutes": 1440},
                  approved=True)
    assert plan["enabled"]
    cloud = s.call("drive_backup", 202, body=body, rev=plan["rev"], approved=True)
    assert not s.lane(LOCAL)["active_job_id"]
    assert s.rt.jobs.run_job_now(cloud["job_id"]).status == "completed"
    local = s.write(LOCAL, "run_channel", body, 202)
    assert s.rt.jobs.run_job_now(local["job_id"]).status == "completed"
    check = s.call("verify", 202, path={"backup_id": s.fake.uploads[0]}, body={}, approved=True)
    assert not s.lane(LOCAL)["active_job_id"]
    assert s.rt.jobs.run_job_now(check["job_id"]).status == "completed"
    assert [r["id"] for r in s.call("jobs", q={"channel": LOCAL})["items"]] == [local["job_id"]]
    assert [r["job_id"] for r in s.call("drive_receipts")["items"]] == [cloud["job_id"]]
    assert len(s.fake.uploads) == 1 and s.call("jobs", q={"current_only": True})["total"] == 3
    s.add(LOCAL, False)
    assert s.call("jobs", q={"current_only": True})["total"] == 2
    assert s.call("drive")["enabled"] and len(s.rt.backups.list_backups()) == 2


def test_notion_cannot_initialize_or_sync_during_add(api):
    s = api
    s.call("pull", 409, approved=True)
    s.add(NOTION)
    for code in ("not_configured", "not_initialized"):
        assert s.write(NOTION, "run_channel", {}, 409)["code"] == code
        assert s.write(NOTION, "schedule", {"enabled": True}, 409)["code"] == code
        assert s.call("pull", 409, approved=True)["code"] == code
        s.fake.credential = True
    assert not s.call("jobs")["total"]
    s.fake.registered = {k: "test-" + k.value for k in NotionEntityType}
    plan = s.write(NOTION, "schedule", {"enabled": True, "interval_minutes": 180})
    assert plan["enabled"] and not s.call("jobs")["total"]
    task = s.write(NOTION, "run_channel", {}, 202)
    assert s.rt.jobs.get_job(task["job_id"]).job_type == JobType.NOTION_SYNC
    s.call("pull", 409, approved=True)
    s.rt.jobs.cancel_job(task["job_id"])
    read = s.call("pull", 202, approved=True)
    assert s.rt.jobs.get_job(read["job_id"]).payload == {"pull_only": True}
    s.rt.jobs.cancel_job(read["job_id"])
    s.add(NOTION, False)
    s.call("pull", 409, approved=True)
    assert s.fake.credential and not s.lane(NOTION)["enabled"]


def test_missing_notion_databases_at_execution_time_never_created(api, monkeypatch):
    engine = api.rt.notion_sync
    monkeypatch.setattr(engine._client, "has_token", lambda: True)
    with pytest.raises(NotionAuthError, match="镜像库"):
        engine.sync_all(create_missing=False)


def test_export_contains_only_visible_plans_and_no_paths(api):
    def export():
        out = api.call("export", 201, body={"kind": "settings"}, approved=True)
        path = api.rt.config.logs_dir / "diagnostics" / out["filename"]
        saved = path.read_text(encoding="utf-8")
        assert "desktop_plan_id" not in saved and str(api.rt.config.data_dir) not in saved
        return json.loads(saved)["schedules"]

    assert set(export()) == {GOOGLE}
    api.add(VAULT)
    api.add(LOCAL)
    assert set(export()) == {GOOGLE, VAULT, LOCAL}
    api.add(VAULT, False)
    assert set(export()) == {GOOGLE, LOCAL}


@pytest.mark.parametrize("rid", CHOICES)
def test_channel_confirmation_explains_the_effect_without_ids(api, rid):
    path = {"rule_id": rid}
    title, detail, verb = channel_confirmation(api.rt, "set_channel", {"added": True}, path)
    assert rid not in title and "不会" in detail and verb == "添加"
    _, detail, verb = channel_confirmation(api.rt, "set_channel", {"added": False}, path)
    assert "暂停" in detail and "保留" in detail and verb == "移除"
    title, detail, verb = channel_confirmation(api.rt, "run_channel", {}, path)
    assert "只运行这一次" in detail and "自动计划" in detail and rid not in title
    if rid == LOCAL:
        assert "不向网盘上传" in detail
    elif rid == NOTION:
        assert "Notion 镜像库" in detail
    else:
        assert "Obsidian" in detail
