"""Google 云端硬盘工作台和调度测试。仅本机临时库，替身传输层不联网。"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets
import uuid

import pytest

import app.backup
from app.backup import drive_workflow
from app.core.exceptions import ValidationError
from app.core.job_manager import JobType
from app.security.private_identity import PrivateIdentity
from app.workbench.api import Host


class SimulatedDrive:
    def __init__(self):
        self.connected = True
        self.connection_id = uuid.uuid4().hex
        self.uploads = []
        self.fail = False

    def status(self, rt):
        return dict(available=True, connected=self.connected, connection_id=self.connection_id,
                    reason="本机模拟授权")

    def upload_verified(self, rt, backup_id, *, expected_connection_id):
        assert self.connected and expected_connection_id == self.connection_id
        row = rt.backups.get_backup(backup_id)
        assert row.encrypted and row.verification_status == "verified"
        assert row.status == "completed" and row.backup_path.endswith(".enc")
        assert not row.secondary_path and not row.offsite_path
        assert Path(row.backup_path).resolve().is_relative_to(rt.config.backups_dir.resolve())
        self.uploads.append(backup_id)
        if self.fail:
            raise RuntimeError("模拟外部失败，私有回执不得跨边界")
        return {"remote_id": "mock-remote-identifier", "size_bytes": row.total_size_bytes}


@pytest.fixture
def drive(runtime, tmp_path, monkeypatch):
    for path in (runtime.config.db_path, runtime.config.backups_dir, runtime.config.logs_dir):
        assert path.resolve().is_relative_to(tmp_path.resolve())
    client = SimulatedDrive()
    monkeypatch.setattr(app.backup, "google_drive", client, raising=False)
    key = secrets.token_bytes(32)
    monkeypatch.setattr(runtime.backups.crypto, "get_or_create_key", lambda: (key, "local-test"))
    monkeypatch.setattr(runtime.backups.crypto, "get_key_if_present", lambda: (key, "local-test"))
    assert not runtime.jobs.is_running
    return client


@pytest.fixture
def request_drive(runtime, drive):
    host = Host(runtime, debug_errors=True)
    assert host.call("open_session", body={"protocol": 1, "build": "drive-test"})["status"] == 200

    def call(op="drive", expected=200, **kwargs):
        reply = host.call(op, **kwargs)
        assert reply["status"] == expected, (op, reply["status"], reply["data"].get("code"))
        return reply["data"]

    return call


def run(call, **kwargs):
    state = call()
    return call("drive_backup", 202, body=dict(backup_scope_rev=state["backup_scope_rev"], **kwargs),
                approved=True, rev=state["rev"])


def enable(call, value=True):
    state = call()
    return call("drive_schedule", body=dict(enabled=value, interval_minutes=60,
                  backup_scope_rev=state["backup_scope_rev"]), approved=True, rev=state["rev"])


def make_due(runtime):
    stamp = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    runtime.db.write_transaction(lambda conn: conn.execute(
        """UPDATE automation_rules SET config_json=json_set(config_json,'$.approved_at',?),last_run_at=NULL
        WHERE rule_id=?""", (stamp, drive_workflow.RULE)))


def add_test_profile(runtime, monkeypatch):
    # 只模拟本机资料的读入，走正常的加密、校验及模拟传输流程。
    store = PrivateIdentity(runtime.config.data_dir)
    store.path.parent.mkdir(parents=True, exist_ok=True)
    store.path.touch(exist_ok=False)
    monkeypatch.setattr(PrivateIdentity, "backup_fields", lambda self: dict(
        name="测试用户", class_name="测试班", student_id="test-12", github_login="test-user",
        github_noreply="123+test-user@users.noreply.github.com",
    ))


def test_private_profile_requires_new_scope_for_legacy_plan_and_pending_job(runtime, drive, request_drive, monkeypatch):
    enable(request_drive)
    runtime.db.write_transaction(lambda conn: conn.execute(
        "UPDATE automation_rules SET config_json=json_remove(config_json,'$.include_private_identity') WHERE rule_id=?",
        (drive_workflow.RULE,)))
    assert not request_drive()["scope_changed"]
    pending = run(request_drive)["job_id"]
    add_test_profile(runtime, monkeypatch)
    assert request_drive()["scope_changed"] and request_drive()["include_private_identity"]
    assert runtime.jobs.run_job_now(pending).status.value == "failed"
    make_due(runtime)
    assert not runtime.automation.poll_due_sync_and_backup().executed_rules
    assert not drive.uploads and not runtime.backups.list_backups()
    assert not enable(request_drive)["scope_changed"]
    make_due(runtime)
    job = runtime.jobs.run_job_now(drive_workflow.submit_due(runtime, actor="desktop_auto").id)
    assert job.status.value == "completed" and job.payload["include_private_identity"]
    assert request_drive()["latest"]["include_private_identity"] and len(drive.uploads) == 1


def test_repair_keeps_original_scope_after_profile_added(runtime, drive, request_drive, monkeypatch):
    from app.backup.google_drive import DriveError

    drive.fail = True
    previous = runtime.jobs.run_job_now(run(request_drive)["job_id"])
    original = runtime.backups.get_backup(previous.result["backup_id"])
    contents = Path(original.backup_path).read_bytes()
    add_test_profile(runtime, monkeypatch)
    drive.fail = False

    def missing(*args, **kwargs):
        raise DriveError("模拟远端没有文件", code="not_found")

    monkeypatch.setattr(drive, "verify_remote", missing, raising=False)
    retry = runtime.jobs.run_job_now(run(request_drive, retry_of=previous.id)["job_id"])
    assert retry.status.value == "completed" and not retry.payload["include_private_identity"]
    assert not retry.result["includes_private_identity"] and drive.uploads == [original.id, original.id]
    assert len(runtime.backups.list_backups()) == 1 and Path(original.backup_path).read_bytes() == contents


def test_verified_scope_must_match_approval(runtime, drive, request_drive, monkeypatch):
    original = runtime.backups.create_backup

    def different_scope(**params):
        assert params["expected_private_identity"] is False
        rec = original(**params)
        return rec.model_copy(update={"verification_details": "identity=1"})

    monkeypatch.setattr(runtime.backups, "create_backup", different_scope)
    job = runtime.jobs.run_job_now(run(request_drive)["job_id"])
    assert job.status.value == "failed" and job.result["stage"] == "verify_failed"
    assert not drive.uploads


def test_private_manual_repair_uses_checked_record_not_current_profile(runtime, drive, request_drive, monkeypatch):
    add_test_profile(runtime, monkeypatch)
    drive.fail = True
    previous = runtime.jobs.run_job_now(run(request_drive)["job_id"])
    assert previous.payload["include_private_identity"] and previous.result["includes_private_identity"]
    original = runtime.backups.get_backup(previous.result["backup_id"])
    monkeypatch.setattr(drive_workflow, "has_private_identity", lambda _: False)
    drive.fail = False
    monkeypatch.setattr(drive, "verify_remote", lambda *a, **k: {
        "remote_id": "already-present", "size_bytes": original.total_size_bytes,
    }, raising=False)
    retry = runtime.jobs.run_job_now(run(request_drive, retry_of=previous.id)["job_id"])
    assert retry.status.value == "completed" and retry.payload["include_private_identity"]
    assert retry.result["verified_existing"] and retry.result["includes_private_identity"]
    assert drive.uploads == [original.id] and len(runtime.backups.list_backups()) == 1


def test_unconnected_and_unconfirmed_requests_never_queue(runtime, drive, request_drive):
    call = request_drive
    drive.connected = False
    row = call()
    assert not row["connected"] and not row["enabled"] and row["latest"] is None
    assert "connection_id" not in row and not drive.uploads
    body = {"backup_scope_rev": row["backup_scope_rev"]}
    for op, args in (("drive_backup", body), ("drive_schedule", dict(body, enabled=True, interval_minutes=60))):
        call(op, 403, body=args, rev=row["rev"])
        call(op, 409, body=args, rev=row["rev"], approved=True)
        call(op, 412, body=args, rev=row["rev"] + 1, approved=True)
        call(op, 422, body=dict(args, target_dir="unsafe"), rev=row["rev"], approved=True)
    call("drive_backup", 422, body=dict(body, include_inbox_once=None), rev=row["rev"], approved=True)
    call("drive_backup", 422, body=dict(body, include_inbox_once=1), rev=row["rev"], approved=True)
    call("drive_backup", 412, body={"backup_scope_rev": row["backup_scope_rev"]+1}, rev=row["rev"], approved=True)
    assert not runtime.jobs.list_jobs() and not drive.uploads


def test_verified_ciphertext_only_and_history_separate(runtime, drive, request_drive, tmp_path):
    call = request_drive
    runtime.config.settings.backup.secondary_backup_dir = str(tmp_path / "secondary")
    runtime.config.settings.backup.offsite_encrypted_dir = str(tmp_path / "old-mirror")
    state = call()
    body = dict(backup_scope_rev=state["backup_scope_rev"], include_inbox_once=False)
    req = str(uuid.uuid4())
    item = call("drive_backup", 202, body=body, approved=True, rev=state["rev"], requestId=req)
    assert item == call("drive_backup", 202, body=body, approved=True, rev=state["rev"], requestId=req)
    call("drive_backup", 409, body=body, approved=True, rev=state["rev"])
    assert call()["active_job_id"] == item["job_id"]
    assert not drive.uploads and not runtime.backups.list_backups()
    job = runtime.jobs.run_job_now(item["job_id"])
    assert job.status.value == "completed", job.error_message
    assert job.max_retries == 0
    assert len(drive.uploads) == 1 and not job.payload["include_configs"]
    assert not (tmp_path / "secondary").exists() and not (tmp_path / "old-mirror").exists()
    view = call()
    assert view["last_success_at"] and view["latest"]["stage"] == "uploaded"
    assert not view["active_job_id"] and view["latest"]["backup_id"] == drive.uploads[0]
    rows = call("drive_receipts")
    assert rows["total"] == 1 and rows["items"][0]["same_connection"]
    assert not any(text in str(rows) for text in (str(tmp_path), drive.connection_id, "mock-remote-identifier"))
    assert call("jobs", q={"current_only": True})["items"][0]["google_drive"] is True
    drive.connection_id = uuid.uuid4().hex
    assert not call()["latest"] and not call()["last_success_at"]
    assert not call("drive_receipts")["items"][0]["same_connection"]


def test_legacy_automatic_rules_and_stale_jobs_never_upload(runtime, drive, request_drive):
    old = ("rule-vault-sync", "rule-notion-sync", "rule-encrypted-backup")
    for key in old:
        runtime.automation.set_rule_enabled(key, True)
    tick = runtime.automation.poll_due_sync_and_backup()
    assert set(old).issubset(tick.skipped_rules) and not tick.executed_rules
    runtime.automation.set_rule_enabled("rule-inbox-auto", False)
    runtime.automation.set_rule_enabled("rule-daily-summary", False)
    tick = runtime.automation.run_due_rules(force_all=True)
    assert set(old).issubset(tick.skipped_rules) and not tick.executed_rules
    assert not drive.uploads and not runtime.jobs.list_jobs()
    for job_type in (JobType.BACKUP, JobType.NOTION_SYNC, JobType.VAULT_SYNC):
        old_job = runtime.jobs.submit_job(job_type, {"actor": "desktop_auto"}, actor="desktop_auto")
        assert runtime.jobs.run_job_now(old_job.id).status.value == "cancelled"
    assert request_drive("drive_receipts")["total"] == 0
    assert request_drive("jobs", q={"current_only": True})["total"] == 0
    assert request_drive("jobs")["total"] == 3
    assert not runtime.backups.list_backups() and not drive.uploads


def test_archived_tasks_and_rules_cannot_restart_from_inspection(runtime, drive, request_drive):
    call = request_drive
    archived = {"rule-vault-sync", "rule-notion-sync", "rule-encrypted-backup"}
    for rule in runtime.automation.list_rules():
        if rule.rule_id in archived:
            with pytest.raises(ValidationError):
                runtime.automation.run_rule(rule, actor="automation")
    for rule in call("rules"):
        if rule["rule_id"] in archived:
            for op in ("schedule", "toggle"):
                call(op, 409, path={"rule_id": rule["rule_id"]}, approved=True, rev=rule["rev"],
                     body={"enabled": True})
    for job_type in (JobType.BACKUP, JobType.NOTION_SYNC, JobType.VAULT_SYNC):
        item = runtime.jobs.submit_job(job_type, {"actor": "user"}, actor="user")
        runtime.jobs.cancel_job(item.id)
        path = {"job_id": item.id}
        row = call("job", path=path)
        assert not row["can_retry"]
        call("retry", 409, path=path, approved=True, rev=row["rev"], body={})
    assert call("jobs", q={"current_only": True})["total"] == 0
    assert call("jobs")["total"] == 3 and not drive.uploads
    assert not runtime.backups.list_backups() and not runtime.automation.poll_due_sync_and_backup().executed_rules


def test_automatic_schedule_scope_and_connection_binding(runtime, drive, request_drive):
    call = request_drive
    view = enable(call)
    assert view["enabled"] and view["next_due_at"] and not view["scope_changed"]
    assert not runtime.automation.poll_due_sync_and_backup().executed_rules
    with pytest.raises(ValidationError):
        runtime.automation.set_rule_enabled(drive_workflow.RULE, True)
    with pytest.raises(ValidationError):
        runtime.automation.update_rule_schedule(drive_workflow.RULE, interval_minutes=1)
    make_due(runtime)
    tick = runtime.automation.poll_due_sync_and_backup()
    assert tick.executed_rules == [drive_workflow.RULE]
    job_id = tick.details[drive_workflow.RULE]["job_id"]
    assert not runtime.automation.poll_due_sync_and_backup().executed_rules
    drive.connection_id = uuid.uuid4().hex
    assert call()["scope_changed"]
    assert runtime.jobs.run_job_now(job_id).status.value == "failed"
    assert not drive.uploads and not runtime.backups.list_backups()
    view = enable(call)
    make_due(runtime)
    call("set_backup_scope", body={"include_inbox": not view["include_inbox"]},
         approved=True, rev=view["backup_scope_rev"])
    assert call()["scope_changed"] and not runtime.automation.poll_due_sync_and_backup().executed_rules
    assert not enable(call, False)["enabled"]


def test_automatic_transfer_needs_active_plan_until_upload(runtime, drive, request_drive, monkeypatch):
    call = request_drive
    original = call()
    enabled = enable(call)
    assert enabled["rev"] > original["rev"]
    call("drive_schedule", 412, rev=original["rev"], approved=True,
         body=dict(enabled=True, interval_minutes=360, backup_scope_rev=original["backup_scope_rev"]))
    make_due(runtime)
    first = runtime.automation.poll_due_sync_and_backup()
    row = runtime.jobs.run_job_now(first.details[drive_workflow.RULE]["job_id"])
    assert row.status.value == "completed" and len(drive.uploads) == 1
    assert call()["latest"]["automatic"] and call()["latest"]["stage"] == "uploaded"
    assert not runtime.automation.poll_due_sync_and_backup().executed_rules
    make_due(runtime)
    second = runtime.automation.poll_due_sync_and_backup()
    create = runtime.backups.create_backup

    def cancel_after_verify(**params):
        rec = create(**params)
        assert rec.encrypted and rec.verification_status == "verified"
        assert not enable(call, False)["enabled"]
        return rec

    monkeypatch.setattr(runtime.backups, "create_backup", cancel_after_verify)
    blocked = runtime.jobs.run_job_now(second.details[drive_workflow.RULE]["job_id"])
    assert blocked.status.value == "failed" and len(drive.uploads) == 1
    assert call()["latest"]["stage"] == "authorization"
    assert datetime.fromisoformat(call()["last_success_at"]) == datetime.fromisoformat(row.completed_at)
    assert len(runtime.backups.list_backups()) == 2


def test_untrusted_cloud_receipt_cannot_mark_backup_success(runtime, drive, request_drive, monkeypatch):
    def mismatched(rt, backup_id, *, expected_connection_id):
        assert expected_connection_id == drive.connection_id
        return dict(remote_id="untrusted", size_bytes=rt.backups.get_backup(backup_id).total_size_bytes+1)

    monkeypatch.setattr(drive, "upload_verified", mismatched)
    job = runtime.jobs.run_job_now(run(request_drive)["job_id"])
    assert job.status.value == "failed" and request_drive()["latest"]["stage"] == "upload_failed"
    assert not request_drive()["last_success_at"] and len(runtime.backups.list_backups()) == 1
    assert "untrusted" not in str(request_drive("drive_receipts"))


@pytest.mark.parametrize("remote", ["not_found", "existing", "quota", "checksum", "rate_limit", "authorization", "network"])
def test_confirmed_repair_only_uploads_missing_original(runtime, drive, request_drive, monkeypatch, remote):
    from app.backup.google_drive import DriveError
    from app.desktop.night_actions import drive_confirmation

    drive.fail = True
    previous = runtime.jobs.run_job_now(run(request_drive, include_inbox_once=False)["job_id"])
    assert previous.status.value == "failed" and len(drive.uploads) == 1
    drive.fail = False
    checks = []
    original = runtime.backups.get_backup(previous.result["backup_id"])
    state = request_drive()
    body = {"retry_of": previous.id, "backup_scope_rev": state["backup_scope_rev"]}
    request_drive("drive_backup", 403, body=body, rev=state["rev"])
    request_drive("drive_backup", 422, body=dict(body, include_inbox_once=True), rev=state["rev"], approved=True)
    title, detail, verb = drive_confirmation(runtime, "drive_backup", body)
    assert "不含收件箱原稿" in detail and previous.id[:8] in detail
    assert "补传" in title and "不覆盖" in detail and "补传" in verb

    def lookup(rt, backup_id, *, expected_connection_id):
        assert expected_connection_id == drive.connection_id and backup_id == original.id
        checks.append(backup_id)
        if remote == "existing":
            return {"remote_id": "private-cloud-id", "size_bytes": original.total_size_bytes}
        raise DriveError("private-test-path", code=remote)

    monkeypatch.setattr(drive, "verify_remote", lookup, raising=False)
    monkeypatch.setattr(runtime.backups, "create_backup", lambda **kw: pytest.fail("不允许重做归档"))
    req = str(uuid.uuid4())
    item = request_drive("drive_backup", 202, body=body, rev=state["rev"], approved=True, requestId=req)
    assert request_drive("drive_backup", 202, body=body, rev=state["rev"], approved=True, requestId=req) == item
    result = runtime.jobs.run_job_now(item["job_id"])
    assert result.max_retries == 0 and result.result["backup_id"] == original.id
    assert checks == [original.id] and drive.uploads == [original.id] * (2 if remote == "not_found" else 1)
    assert previous == runtime.jobs.get_job(previous.id)
    assert len(runtime.backups.list_backups()) == 1
    receipts = request_drive("drive_receipts")["items"]
    assert len(receipts) == 2 and receipts[0]["retry_of"] == previous.id
    assert all(s not in str(receipts) for s in ("private-", drive.connection_id, original.archive_sha256))
    if remote in ("existing", "not_found"):
        assert result.status.value == "completed" and request_drive()["last_success_at"]
        assert receipts[0]["verified_existing"] is (remote == "existing")
        assert receipts[1]["recovered_at"]
        request_drive("drive_backup", 409, body=body, rev=request_drive()["rev"], approved=True)
    else:
        assert result.status.value == "failed" and not request_drive()["last_success_at"]
        assert result.result["issue_code"] == remote and receipts[0]["issue_message"]
        assert "private-" not in result.error_message and not receipts[1]["recovered_at"]


def test_repair_cannot_switch_account_or_approve_changed_copy(runtime, drive, request_drive, monkeypatch):
    drive.fail = True
    previous = runtime.jobs.run_job_now(run(request_drive)["job_id"])
    state = request_drive()
    body = {"retry_of": previous.id, "backup_scope_rev": state["backup_scope_rev"]}
    old_id = drive.connection_id
    drive.connection_id = uuid.uuid4().hex
    request_drive("drive_backup", 409, body=body, rev=state["rev"], approved=True)
    drive.connection_id = old_id
    queued = run(request_drive, retry_of=previous.id)
    rec = runtime.backups.get_backup(previous.result["backup_id"])
    monkeypatch.setattr(runtime.backups, "get_backup", lambda _: rec.model_copy(update={"archive_sha256":"a"*64}))
    monkeypatch.setattr(drive, "verify_remote", lambda *a, **k: pytest.fail("不能读取其他归档"), raising=False)
    assert runtime.jobs.run_job_now(queued["job_id"]).status.value == "failed"
    assert drive.uploads == [rec.id]


def test_forced_generic_job_cannot_upload_and_failed_upload_keeps_local_copy(runtime, drive, request_drive):
    call = request_drive
    forged = runtime.jobs.submit_job(JobType.BACKUP, {"destination":"google_drive"}, max_retries=0)
    assert runtime.jobs.run_job_now(forged.id).status.value == "failed" and not drive.uploads
    assert call("drive_receipts")["total"] == 0
    assert call("jobs", q={"current_only": True})["total"] == 0
    assert not call("job", path={"job_id": forged.id})["google_drive"]
    drive.fail = True
    job = runtime.jobs.run_job_now(run(call)["job_id"])
    assert job.status.value == "failed" and len(drive.uploads) == 1
    assert "私有回执" not in job.error_message
    assert call()["latest"]["stage"] == "upload_failed" and not call()["last_success_at"]
    assert runtime.backups.get_backup(job.result["backup_id"]).verification_status == "verified"
    assert not call("job", path={"job_id": job.id})["can_retry"]


@pytest.mark.parametrize("verification,encrypted", [("pending", True), ("failed", True), ("verified", False)])
def test_unverified_or_unencrypted_archive_never_leaves_machine(runtime, drive, request_drive, monkeypatch,
                                                               verification, encrypted):
    from app.backup.manager import BackupRecord
    record = BackupRecord(id="placeholder", backup_type="test", backup_path="unused", encrypted=encrypted,
                          verification_status=verification, created_at=datetime.now(timezone.utc).isoformat())
    monkeypatch.setattr(runtime.backups, "create_backup", lambda **_: record)
    job = runtime.jobs.run_job_now(run(request_drive)["job_id"])
    assert job.status.value == "failed" and not drive.uploads
    assert request_drive()["latest"]["stage"] == "verify_failed"
