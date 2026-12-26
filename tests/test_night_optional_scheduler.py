"""可选备份方式只在临时库运行。Notion、Obsidian、Google 和本机凭据均由替身接管。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.automation import scheduler
from app.backup import google_drive, optional_channels as channels
from app.core.exceptions import ValidationError
from app.core.job_manager import JobContext, JobStatus, JobType
from app.notion.client import NotionAuthError
from app.notion.schemas import NotionEntityType


IDS = tuple(channels.CHANNELS)


@pytest.fixture
def sample(runtime, tmp_path, monkeypatch):
    for path in (runtime.config.db_path, runtime.config.backups_dir, runtime.config.vault_dir):
        assert path.resolve().is_relative_to(tmp_path.resolve())
    assert not runtime.jobs.is_running
    state = SimpleNamespace(
        rt=runtime, manager=runtime.automation, root=tmp_path, notion=True,
        now=datetime(2030, 5, 1, 8, tzinfo=timezone.utc),
    )
    monkeypatch.setattr(scheduler, "_utc_now", lambda: state.now)
    monkeypatch.setattr(runtime.credentials, "has_credential", lambda name: name == "notion" and state.notion)
    forbidden = Mock(side_effect=AssertionError("不得访问网盘或真实凭据"))
    for name in ("_connection", "_vault", "upload_verified", "authorize", "_run"):
        monkeypatch.setattr(google_drive, name, forbidden)
    state.pull = Mock(return_value=SimpleNamespace(imported_from_vault=1, conflict_paths=[]))
    state.push = Mock(return_value=SimpleNamespace(
        exported_knowledge=1, exported_memories=0, exported_projects=0, exported_people=0, conflict_paths=[],
    ))
    state.mirror = Mock(return_value=SimpleNamespace(
        synced_count=1, skipped_unchanged=0, conflict_count=0, model_dump=lambda: {"synced_count": 1},
    ))
    monkeypatch.setattr(runtime.vault, "sync_from_vault", state.pull)
    monkeypatch.setattr(runtime.vault, "sync_all_to_vault", state.push)
    monkeypatch.setattr(runtime.notion_sync, "sync_all", state.mirror)
    state.databases = {kind: f"isolated-{kind.value}" for kind in NotionEntityType}
    monkeypatch.setattr(runtime.notion_sync, "get_registered_databases", lambda: dict(state.databases))
    monkeypatch.setattr(runtime.notion_sync, "setup_databases", forbidden)
    monkeypatch.setattr(runtime.backups.crypto, "get_or_create_key", lambda: (bytes(range(32)), "isolated"))
    monkeypatch.setattr(runtime.backups.crypto, "get_key_if_present", lambda: (bytes(range(32)), "isolated"))
    runtime.config.settings.backup.secondary_backup_dir = str(tmp_path / "secondary")
    runtime.config.settings.backup.offsite_encrypted_dir = str(tmp_path / "offsite")
    runtime.config.settings.backup.include_configs = True
    for rid in ("rule-inbox-auto", "rule-daily-summary"):
        state.manager.set_rule_enabled(rid, False)
    yield state
    forbidden.assert_not_called()
    assert not (tmp_path / "secondary").exists() and not (tmp_path / "offsite").exists()


def lane(s, rule_id):
    return next(row for row in s.manager.get_sync_backup_suite()["items"] if row["rule_id"] == rule_id)


def record(s, rule_id):
    return next(rule for rule in s.manager.list_rules() if rule.rule_id == rule_id)


def start(s, rid, interval=5):
    s.manager.set_channel_added(rid, True)
    return s.manager.configure_channel(rid, enabled=True, interval_minutes=interval)


def enqueue(s, rid):
    start(s, rid)
    s.now += timedelta(minutes=5)
    tick = s.manager.poll_due_sync_and_backup(actor="synthetic_scheduler")
    assert not tick.failed_rules and tick.executed_rules == [rid]
    return s.rt.jobs.get_job(tick.details[rid]["job_id"])


def set_inbox(s, enabled):
    s.rt.db.write_transaction(lambda db: db.execute(
        """INSERT INTO backup_preferences(id,include_inbox) VALUES(1,?)
           ON CONFLICT(id) DO UPDATE SET include_inbox=excluded.include_inbox""", (int(enabled),),
    ))


@pytest.mark.parametrize("rid", IDS)
def test_legacy_bits_and_typeless_markers_never_activate_a_channel(sample, rid):
    s = sample
    assert not lane(s, rid)["added"] and not lane(s, rid)["enabled"]
    original = record(s, rid).config
    config = {**original, "other_setting": {"retained": 17}, "desktop_added": 1, "desktop_plan_id": "d" * 32,
              "desktop_approved_at": (s.now - timedelta(days=8)).isoformat()}
    s.rt.db.write_transaction(lambda db: db.execute(
        "UPDATE automation_rules SET enabled=1, config_json=? WHERE rule_id=?", (json.dumps(config), rid),
    ))
    s.manager.set_rule_enabled(rid, True)
    before = lane(s, rid)
    assert not before["added"] and not before["enabled"] and not before["next_due_at"] and not before["is_due"]
    assert not s.manager.run_due_rules(force_all=True).executed_rules
    with pytest.raises(ValidationError):
        s.manager.configure_channel(rid, enabled=True)
    with pytest.raises(ValidationError):
        s.manager.configure_channel(rid, interval_minutes=10)
    added = s.manager.set_channel_added(rid, True)
    assert added.config["desktop_added"] is True and not added.enabled
    assert added.config["other_setting"] == {"retained": 17}
    assert not {"desktop_plan_id", "desktop_approved_at", "desktop_scope"}.intersection(added.config)
    s.manager.update_rule_schedule(rid, enabled=True, interval_minutes=5)
    assert not lane(s, rid)["enabled"] and not s.manager.poll_due_sync_and_backup().executed_rules
    assert not s.rt.jobs.list_jobs()


@pytest.mark.parametrize("rid", IDS)
def test_add_remove_is_idempotent_and_does_not_rearm_old_plan(sample, rid):
    s = sample
    first = start(s, rid)
    s.now += timedelta(minutes=1)
    assert first == s.manager.set_channel_added(rid, True)
    assert first == s.manager.configure_channel(rid, enabled=True, interval_minutes=5)
    removed = s.manager.set_channel_added(rid, False)
    assert removed.config["desktop_added"] is False and not removed.enabled
    assert "desktop_plan_id" not in removed.config and "desktop_scope" not in removed.config
    s.now += timedelta(days=5)
    assert removed == s.manager.set_channel_added(rid, False)
    s.manager.set_channel_added(rid, True)
    s.manager.configure_channel(rid, interval_minutes=15)
    assert not lane(s, rid)["enabled"] and lane(s, rid)["next_due_at"] is None
    assert not s.manager.run_due_rules(force_all=True).executed_rules
    second = s.manager.configure_channel(rid, enabled=True)
    assert second.config["desktop_plan_id"] != first.config["desktop_plan_id"]
    assert lane(s, rid)["next_due_at"] == (s.now + timedelta(minutes=15)).isoformat()


@pytest.mark.parametrize("rid", IDS)
def test_explicit_removal_clears_a_legacy_enabled_bit_once(sample, rid):
    s = sample
    assert s.manager.set_rule_enabled(rid, True).enabled
    first = s.manager.set_channel_added(rid, False)
    assert first.config["desktop_added"] is False and not first.enabled
    s.now += timedelta(hours=1)
    assert first == s.manager.set_channel_added(rid, False)


@pytest.mark.parametrize("value", [0, 1, None, "true", [], {}])
def test_rejects_non_boolean_add_or_enable(sample, value):
    with pytest.raises(ValidationError):
        sample.manager.set_channel_added(channels.VAULT, value)
    if value is not None:
        sample.manager.set_channel_added(channels.VAULT, True)
        with pytest.raises(ValidationError):
            sample.manager.configure_channel(channels.VAULT, enabled=value)


@pytest.mark.parametrize("interval", [False, 4, 10081, "5", 5.2])
def test_interval_validation_is_strict(sample, interval):
    sample.manager.set_channel_added(channels.LOCAL, True)
    with pytest.raises(ValidationError):
        sample.manager.configure_channel(channels.LOCAL, enabled=True, interval_minutes=interval)
    assert not lane(sample, channels.LOCAL)["enabled"]


@pytest.mark.parametrize("rid", ["rule-google-drive", "rule-inbox-auto", "rule-daily-summary", "missing"])
def test_only_three_channel_ids_are_allowed(sample, rid):
    with pytest.raises(ValidationError):
        sample.manager.set_channel_added(rid, True)
    with pytest.raises(ValidationError):
        sample.manager.configure_channel(rid, enabled=True)


def test_channels_dispatch_at_independent_deadlines_and_do_not_duplicate(sample):
    s = sample
    for rid, minutes in zip(IDS, (5, 10, 15), strict=True):
        start(s, rid, minutes)
    assert not s.manager.run_due_rules(force_all=True).executed_rules
    for rid in IDS:
        s.now += timedelta(minutes=5)
        tick = s.manager.run_due_rules(force_all=True, actor="api_client")
        assert not tick.failed_rules and tick.executed_rules == [rid]
        job = s.rt.jobs.get_job(tick.details[rid]["job_id"])
        assert job.job_type == channels.CHANNELS[rid][1] and job.max_retries == 0
        assert job.payload["automatic"] is True and job.payload["rule_id"] == rid
        assert not s.manager.poll_due_sync_and_backup().executed_rules
    assert len(s.rt.jobs.list_jobs()) == 3
    for job in s.rt.jobs.list_jobs():
        outcome = s.rt.jobs.run_job_now(job.id)
        assert outcome.status is JobStatus.COMPLETED, outcome.error_message
    s.pull.assert_called_once()
    s.push.assert_called_once()
    s.mirror.assert_called_once()
    assert s.mirror.call_args.kwargs["full_sync"] is False
    assert s.mirror.call_args.kwargs["create_missing"] is False
    archive = s.rt.backups.list_backups()[0]
    assert archive.encrypted and archive.verification_status == "verified"
    assert not archive.offsite_path and not archive.secondary_path


def test_overlapping_polls_issue_a_single_audited_job(sample):
    s = sample
    start(s, channels.VAULT)
    s.now += timedelta(hours=1)
    with ThreadPoolExecutor(max_workers=4) as pool:
        reports = list(pool.map(lambda _: s.manager.poll_due_sync_and_backup(), range(4)))
    assert sum(len(t.executed_rules) for t in reports) == 1 and not any(t.failed_rules for t in reports)
    assert len(s.rt.jobs.list_jobs()) == 1
    assert s.rt.db.query_one("SELECT count(*) FROM audit_logs WHERE action='automation.channel_queued'")[0] == 1


@pytest.mark.parametrize("rid", IDS)
@pytest.mark.parametrize("reason", ["remove", "renew", "pause", "interval", "global", "legacy_toggle"])
def test_queued_job_rechecks_approval_before_execution(sample, rid, reason):
    s = sample
    job = enqueue(s, rid)
    if reason == "remove":
        s.manager.set_channel_added(rid, False)
    elif reason == "renew":
        s.manager.set_channel_added(rid, False)
        start(s, rid)
    elif reason == "pause":
        s.manager.configure_channel(rid, enabled=False)
    elif reason == "interval":
        s.manager.configure_channel(rid, interval_minutes=10)
    elif reason == "legacy_toggle":
        s.manager.set_rule_enabled(rid, False)
        s.manager.set_rule_enabled(rid, True)
        assert not lane(s, rid)["enabled"]
    else:
        s.rt.config.settings.automation.enabled = False
    assert s.rt.jobs.run_job_now(job.id).status is JobStatus.CANCELLED
    assert not s.pull.called and not s.push.called and not s.mirror.called and not s.rt.backups.list_backups()


@pytest.mark.parametrize("change", ["inbox", "revision", "cas"])
def test_changing_local_scope_pauses_existing_plan_until_explicit_reapproval(sample, change):
    s = sample
    rid = channels.LOCAL
    job = enqueue(s, rid)
    if change == "inbox":
        set_inbox(s, not s.rt.backups.include_inbox)
    elif change == "cas":
        settings = s.rt.config.settings.backup
        settings.include_cas_assets = not settings.include_cas_assets
    else:
        s.rt.db.write_transaction(lambda db: db.execute(
            """INSERT INTO entity_versions(kind,id,rev) VALUES('backup_scope','inbox',2)
               ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1""",
        ))
    assert s.rt.jobs.run_job_now(job.id).status is JobStatus.CANCELLED
    s.now += timedelta(days=1)
    s.manager.configure_channel(rid, interval_minutes=20)
    state = lane(s, rid)
    assert state["enabled"] and state["scope_changed"] and not state["is_due"] and not state["next_due_at"]
    assert not s.manager.run_due_rules(force_all=True).executed_rules
    s.manager.configure_channel(rid, enabled=True)
    assert not lane(s, rid)["scope_changed"]
    assert lane(s, rid)["next_due_at"] == (s.now + timedelta(minutes=20)).isoformat()
    assert not s.rt.backups.list_backups()


def test_replayed_or_modified_auto_payload_cannot_dispatch(sample):
    s = sample
    job = enqueue(s, channels.VAULT)
    s.rt.jobs.cancel_job(job.id)
    duplicate = s.rt.jobs.submit_job(job.job_type, job.payload, actor="user")
    assert s.rt.jobs.run_job_now(duplicate.id).status is JobStatus.CANCELLED
    s.now += timedelta(hours=1)
    fresh = s.manager.poll_due_sync_and_backup().details[channels.VAULT]["job_id"]
    s.rt.db.write_transaction(lambda db: db.execute(
        "UPDATE jobs SET payload=? WHERE id=?", (json.dumps({"actor": "user"}), fresh),
    ))
    assert s.rt.jobs.run_job_now(fresh).status is JobStatus.CANCELLED
    assert not s.pull.called and not s.push.called


def test_manual_override_is_bound_to_one_primary_only_backup(sample, monkeypatch):
    s = sample
    s.manager.set_channel_added(channels.LOCAL, True)
    create = Mock(wraps=s.rt.backups.create_backup)
    monkeypatch.setattr(s.rt.backups, "create_backup", create)
    result = s.manager.run_sync_backup_suite(include_notion=False, include_obsidian=False, include_inbox_once=True)
    job = s.rt.jobs.get_job(result["results"][channels.LOCAL]["job_id"])
    assert job.payload["rule_id"] == channels.LOCAL and job.payload["include_configs"] is False
    assert job.payload["scope_once"] is True and not job.payload.get("automatic")
    assert s.rt.jobs.run_job_now(job.id).status is JobStatus.COMPLETED
    details = create.call_args.kwargs
    assert details["primary_only"] and details["encrypt"] and details["verify_after_create"]
    assert details["include_configs"] is False and details["include_inbox"] is True
    assert not any(details[k] for k in ("target_dir", "offsite_dir", "secondary_dir"))
    assert not s.rt.backups.include_inbox and not lane(s, channels.LOCAL)["enabled"]
    assert not s.manager.poll_due_sync_and_backup().executed_rules


def test_missing_notion_credentials_does_not_block_other_channels(sample):
    s = sample
    start(s, channels.VAULT)
    start(s, channels.NOTION)
    s.notion = False
    s.now += timedelta(hours=1)
    report = s.manager.poll_due_sync_and_backup()
    assert report.executed_rules == [channels.VAULT] and channels.NOTION in report.skipped_rules
    assert not s.rt.jobs.list_jobs(job_type=JobType.NOTION_SYNC)
    assert lane(s, channels.NOTION)["last_status"] == "skipped_no_token"
    assert not lane(s, channels.NOTION)["enabled"] and lane(s, channels.NOTION)["added"]


@pytest.mark.parametrize("status", ["pending", "running", "retry_scheduled"])
def test_older_active_backup_blocks_manual_and_scheduled_local_queues(sample, status):
    s = sample
    start(s, channels.LOCAL)
    start(s, channels.VAULT)
    for _ in range(16):
        extra = s.rt.jobs.submit_job(JobType.BACKUP, {"verify_only": "synthetic"})
        s.rt.jobs.cancel_job(extra.id)
    # 先构造历史记录。队列管理器本身禁止在活动归档后提交其他校验。
    original = s.rt.jobs.submit_job(JobType.BACKUP, {"destination": "google_drive"}, actor="synthetic")
    s.rt.db.write_transaction(lambda db: db.execute(
        "UPDATE jobs SET status=?,created_at='2020-01-01T00:00:00Z' WHERE id=?", (status, original.id),
    ))
    s.now += timedelta(minutes=5)
    assert lane(s, channels.LOCAL)["active_job_running"]
    manual = s.manager.run_sync_backup_suite(include_obsidian=False, include_notion=False)
    assert manual["results"][channels.LOCAL]["status"] == "already_running"
    assert s.manager.poll_due_sync_and_backup().executed_rules == [channels.VAULT]
    assert len(s.rt.jobs.list_jobs(job_type=JobType.BACKUP)) == 17 and not s.rt.backups.list_backups()


def test_manual_and_scheduled_backup_submitted_at_same_time_do_not_duplicate(sample):
    s = sample
    start(s, channels.LOCAL)
    s.now += timedelta(minutes=5)
    with ThreadPoolExecutor(max_workers=5) as pool:
        def submit(i):
            if i % 2:
                return bool(s.manager.poll_due_sync_and_backup().executed_rules)
            r = s.manager.run_sync_backup_suite(include_obsidian=False, include_notion=False)
            return bool(r["results"][channels.LOCAL].get("job_id"))
        assert sum(pool.map(submit, range(5))) == 1
    assert len(s.rt.jobs.list_jobs(job_type=JobType.BACKUP)) == 1


@pytest.mark.parametrize("rid", IDS)
def test_cancel_after_first_progress_before_external_operation(sample, monkeypatch, rid):
    s = sample
    job = enqueue(s, rid)
    original = JobContext.report_progress
    def cancel(ctx, fraction, message):
        original(ctx, fraction, message)
        s.rt.jobs.cancel_job(job.id)
    monkeypatch.setattr(JobContext, "report_progress", cancel)
    assert s.rt.jobs.run_job_now(job.id).status is JobStatus.CANCELLED
    assert not s.pull.called and not s.push.called and not s.mirror.called and not s.rt.backups.list_backups()


def test_vault_cancel_between_pull_and_push_stops_the_export(sample):
    s = sample
    job = enqueue(s, channels.VAULT)
    def cancel_during_import(**kwargs):
        s.rt.jobs.cancel_job(job.id)
        return s.pull.return_value
    s.pull.side_effect = cancel_during_import
    assert s.rt.jobs.run_job_now(job.id).status is JobStatus.CANCELLED
    s.pull.assert_called_once()
    s.push.assert_not_called()


@pytest.mark.parametrize("failure", ["token", "missing", "blank", "auth"])
@pytest.mark.parametrize("automatic", [True, False])
def test_notion_rechecks_credentials_and_six_databases_at_execution(sample, automatic, failure):
    s = sample
    if automatic:
        job = enqueue(s, channels.NOTION)
    else:
        start(s, channels.NOTION)
        result = s.manager.run_sync_backup_suite(include_obsidian=False, include_backup=False)
        job = s.rt.jobs.get_job(result["results"][channels.NOTION]["job_id"])
    assert job.payload["rule_id"] == channels.NOTION
    if failure == "token":
        s.notion = False
    elif failure == "missing":
        s.databases.popitem()
    elif failure == "blank":
        s.databases[next(iter(s.databases))] = " "
    else:
        s.mirror.side_effect = NotionAuthError("仅供测试的服务端私有错误正文")
    outcome = s.rt.jobs.run_job_now(job.id)
    assert outcome.status is JobStatus.FAILED and outcome.retry_count == 0
    row = lane(s, channels.NOTION)
    assert row["added"] and row["enabled"] is not automatic
    assert "私有错误正文" not in str((outcome.error_message, row["last_error"]))
    if failure == "auth":
        s.mirror.assert_called_once()
        assert s.mirror.call_args.kwargs["create_missing"] is False
    else:
        s.mirror.assert_not_called()


def test_notion_missing_database_blocks_before_queuing_and_does_not_create_it(sample):
    s = sample
    start(s, channels.NOTION)
    s.databases.popitem()
    s.now += timedelta(minutes=5)
    assert channels.NOTION in s.manager.poll_due_sync_and_backup().skipped_rules
    assert not lane(s, channels.NOTION)["enabled"]
    result = s.manager.run_sync_backup_suite(include_obsidian=False, include_backup=False)
    assert result["results"][channels.NOTION]["status"] == "error"
    assert not s.rt.jobs.list_jobs() and not s.mirror.called


def test_notion_removed_after_manual_queue_cancels_that_job(sample):
    s = sample
    s.manager.set_channel_added(channels.NOTION, True)
    result = s.manager.run_sync_backup_suite(include_obsidian=False, include_backup=False)
    s.manager.set_channel_added(channels.NOTION, False)
    assert s.rt.jobs.run_job_now(result["results"][channels.NOTION]["job_id"]).status is JobStatus.CANCELLED
    s.mirror.assert_not_called()


def test_old_notion_failure_cannot_disable_a_newly_approved_plan(sample):
    s = sample
    job = enqueue(s, channels.NOTION)
    def auth_failure(**kwargs):
        s.manager.configure_channel(channels.NOTION, enabled=False)
        s.manager.configure_channel(channels.NOTION, enabled=True)
        raise NotionAuthError("模拟鉴权失败")
    s.mirror.side_effect = auth_failure
    assert s.rt.jobs.run_job_now(job.id).status is JobStatus.FAILED
    assert lane(s, channels.NOTION)["enabled"]
    assert record(s, channels.NOTION).config["desktop_plan_id"] != job.payload["desktop_plan_id"]
