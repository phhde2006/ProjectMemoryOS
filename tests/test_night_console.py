"""只在 pytest 的隔离运行目录核对工作台 07–09 页的本机契约。"""

import json
import uuid

import pytest

from app.core.job_manager import JobType
from app.mcp.server import create_mcp_server
from app.workbench.api import Host
from app.workbench.system import copy_log_text


@pytest.fixture
def client(runtime, tmp_path):
    for path in (runtime.config.db_path, runtime.config.backups_dir, runtime.config.logs_dir):
        assert path.resolve().is_relative_to(tmp_path.resolve())
    host = Host(runtime, debug_errors=True)
    assert host.call("open_session", body={"protocol": 1, "build": "console-test"})["status"] == 200

    def get(op, expected=200, **kwargs):
        reply = host.call(op, **kwargs)
        assert reply["status"] == expected, (op, reply)
        return reply["data"]

    return get


def test_activity_and_read_capabilities_are_distinct(runtime, client):
    before = client("system")
    assert len(client("tools")) == 39
    assert before["mcp_core_read_tools"] == ["pmos_brief", "pmos_search", "pmos_read"]
    assert [s["client"] for s in before["mcp_clients"]] == [
        "Antigravity", "ChatGPT", "Claude",
    ]
    assert not any(s["last_activity_at"] for s in before["mcp_clients"])
    _, tools = create_mcp_server(runtime, profile="core", permission_level="read", client_name="Claude Desktop")
    phrase = "活动记录里不应保存这份正文"
    tools.pmos_search(kind="project", q=phrase)
    data = client("system")
    claude = next(s for s in data["mcp_clients"] if s["client"] == "Claude")
    assert claude["last_activity_at"]
    assert claude["api_authorized"] is None and claude["read_configured"] is None
    assert data["database_size_bytes"] > 0 and data["database_under_data"]
    events = client("activity", q={"client": "Claude", "decision": "allowed", "limit": 100})
    assert events["items"][0]["tool"] == "pmos_search"
    assert phrase not in str((data, events))
    assert str(runtime.config.data_dir) not in str(data)


def test_shared_client_groups_preserve_source_and_filter_before_paging(runtime, client, monkeypatch):
    from app.workbench import mcp_status

    monkeypatch.setattr(mcp_status, "read_configured",
                        lambda cfg: {"Codex": True, "ChatGPT": False, "Antigravity": False,
                                     "Gemini": True, "Claude": None})
    labels = ["Codex", "ChatGPT", "Gemini", "Antigravity", "Claude Desktop", "private-unknown"]
    def seed(conn):
        for i, raw in enumerate(labels):
            at = f"2026-01-01T00:00:0{i}+00:00"
            conn.execute("INSERT INTO agent_sessions(id,agent_name,started_at) VALUES (?,?,?)",
                         (str(i), raw, at))
            conn.execute("INSERT INTO agent_activity VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (str(i), at, raw, "pmos_search", "read", "read", "allowed", "read", 1, None))

    runtime.db.write_transaction(seed)
    cards = {row["client"]: row for row in client("system")["mcp_clients"]}
    assert list(cards) == ["Antigravity", "ChatGPT", "Claude"]
    assert cards["ChatGPT"]["read_configured"] and cards["Antigravity"]["read_configured"]
    assert cards["Claude"]["read_configured"] is None
    for group, alias, expected in (("ChatGPT", "codex", ["1", "0"]),
                                   ("Antigravity", "Gemini Desktop", ["3", "2"])):
        assert cards[group]["last_activity_at"].startswith("2026-01-01T00:00:0" + expected[0])
        for op in ("agents", "activity"):
            first = client(op, q={"client": group, "limit": 1})
            assert first["total"] == 2 and first["items"][0]["id"] == expected[0]
            page = client(op, q={"client": alias})
            assert [row["id"] for row in page["items"]] == expected
            assert {row["client"] for row in page["items"]} == {group}
            assert "private-unknown" not in str(client(op))
            assert not client(op, q={"client": "private-unknown"})["items"]
    assert runtime.db.query_one("SELECT client FROM agent_activity WHERE call_id='0'")[0] == "Codex"
    assert runtime.db.query_one("SELECT agent_name FROM agent_sessions WHERE id='2'")[0] == "Gemini"


@pytest.mark.parametrize("initial", [False, True])
def test_once_only_backup_scope_and_replay(runtime, client, initial):
    default = client("backup_scope")
    assert default["include_inbox"] is False
    assert default["auto_verify"] is True and default["single_run_override"] is True
    if initial:
        default = client("set_backup_scope", body={"include_inbox": True}, rev=default["rev"], approved=True)
    req = str(uuid.uuid4())
    body = dict(include_notion=False, include_obsidian=False, include_backup=True,
                include_inbox_once=not initial, backup_scope_rev=default["rev"])
    client("run_suite", expected=403, body=body, requestId=req)
    assert not runtime.db.query_one("SELECT 1 FROM jobs")
    out = client("run_suite", approved=True, body=body, requestId=req)
    assert client("run_suite", approved=True, body=body, requestId=req) == out
    assert len(out["items"]) == 1 and out["items"][0]["status"] == "queued"
    ident = out["items"][0]["job_id"]
    job = runtime.jobs.get_job(ident)
    assert job.job_type == JobType.BACKUP
    assert job.payload["include_inbox"] is (not initial)
    assert job.payload["verify_after_create"] is job.payload["encrypt"] is True
    receipt = client("job", path={"job_id": ident})
    assert receipt["include_inbox_once"] is (not initial)
    assert receipt["request_short"] == req[:8] and receipt["operation"] == "backup"
    assert client("backup_scope") == default
    assert runtime.db.query_one("SELECT count(*) FROM jobs")[0] == 1
    assert client("backups")["total"] == 0


def test_backup_scope_rejects_stale_wrong_and_ambiguous_requests(runtime, client):
    scope = client("backup_scope")
    base = dict(include_notion=False, include_obsidian=False, include_backup=True)
    for val in (None, "false", 1):
        client("run_suite", expected=422, body=dict(base, include_inbox_once=val), approved=True)
        client("run_suite", expected=422, body=dict(base, include_backup=val), approved=True)
    client("run_suite", expected=422, approved=True,
           body=dict(base, include_backup=False, include_obsidian=True, include_inbox_once=True))
    client("set_backup_scope", body={"include_inbox": True}, rev=scope["rev"], approved=True)
    client("run_suite", expected=412, body=dict(base, backup_scope_rev=scope["rev"]), approved=True)
    assert not runtime.db.query_one("SELECT 1 FROM jobs")
    new = client("backup_scope")
    result = client("run_suite", body=dict(base, backup_scope_rev=new["rev"]), approved=True)
    job_id = result["items"][0]["job_id"]
    client("set_backup_scope", body={"include_inbox": False}, rev=new["rev"], approved=True)
    assert runtime.jobs.get_job(job_id).payload["include_inbox"] is True
    assert client("job", path={"job_id": job_id})["include_inbox_once"] is None
    assert client("backup_scope")["include_inbox"] is False


def test_receipts_never_return_raw_job_payload(runtime, client):
    note = "测试内容不应显示在回执中"
    item = runtime.jobs.submit_job(JobType.NOTION_SYNC, {"actor": note, "pull_only": True})
    runtime.db.write_transaction(lambda conn: conn.execute(
        "UPDATE jobs SET result=?,status='completed' WHERE id=?",
        (json.dumps(dict(errors=[note], conflicts_detected=1, pulled_updated=2, skipped_unchanged=3,
                         blocked_sensitive=0, private=note), ensure_ascii=False), item.id),
    ))
    runtime.jobs.submit_job(JobType.INCREMENTAL_SCAN, {"actor": note})
    payload = client("jobs", q={"lane_only": True, "limit": 50})
    assert payload["total"] == 1
    job = payload["items"][0]
    assert job["operation"] == "pull" and job["outcome"] == "warning"
    assert job["counts"] == {"blocked": 0, "failed": 1, "updated": 2, "conflicts": 1, "skipped": 3}
    assert note not in str(payload)


def test_log_copy_rebuilds_only_redacted_visible_lines(runtime, client):
    path = runtime.config.log_file_path
    with path.open("a", encoding="utf-8") as f:
        for n, message in enumerate([r"用户名=private_name，位置 C:\Users\private_name\test.txt",
                                     "authorization=untrusted_test_value", "校验完成"]):
            row = {"timestamp": f"2026-10-01T10:25:0{n}+00:00", "logger": "pmos.test",
                   "message": message, "level": "WARNING", "context": {"text": "private_body"}}
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    rows = client("logs", q={"level": "WARNING"})["items"][:3]
    assert len(rows) == 3
    assert "‹用户›" in rows[2]["message"] and "…" in rows[2]["message"]
    selected = ",".join(r["log_id"] for r in rows)
    text = copy_log_text(runtime, selected)
    assert text and len(text.splitlines()) == 3 and "校验完成" in text
    for raw in ("private_name", "untrusted_test_value", "private_body", "test.txt", "C:\\"):
        assert raw not in text and raw not in str(rows)
    for value in ("", "任意剪贴板数据", "0" * 16, selected + "," + selected, selected + ",secret"):
        assert copy_log_text(runtime, value) is None


def test_log_window_omits_private_text_and_bad_records(runtime, client):
    path = runtime.config.log_file_path
    with path.open("a", encoding="utf-8") as f:
        f.write("a" * (540 * 1024) + "\n")
        f.write("[]\n{bad_line\n")
        for n, message in enumerate([
            'username="private display name"|来源 /srv/private_body/example.txt',
            '{"prompt":"private_request","response":"private_answer"}',
            "refresh_token=synthetic_short_value",
            "请求正文：测试用私人内容",
            "回执已记录",
        ]):
            f.write(json.dumps({"timestamp": f"2026-10-01T10:20:0{n}+00:00",
                                "logger": "console.test", "message": message, "level": "WARNING"},
                               ensure_ascii=False) + "\n")
    rows = client("logs", q={"level": "WARNING"})["items"]
    assert len(rows) == 5 and rows[0]["message"] == "回执已记录"
    assert all(row["message"] == "内容已隐藏" for row in rows[1:4])
    text = copy_log_text(runtime, ",".join(row["log_id"] for row in rows))
    assert text and "…" in text and "‹用户›" in text
    for value in ("display name", "private_", "/srv/", "synthetic_short_value", "测试用私人内容"):
        assert value not in text and value not in str(rows)


def test_restore_points_expose_only_valid_short_checksums(runtime, client):
    def insert(conn):
        for i, checksum in enumerate(("Ab12" * 16, "x" * 64, "1" * 12)):
            conn.execute(
                """INSERT INTO backup_records (id,backup_type,backup_path,created_at,
                   archive_sha256,key_fingerprint,includes_inbox,inbox_file_count)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (f"point-{i}", "encrypted", "hidden-archive-location", f"2026-10-01T10:20:0{i}+00:00",
                 checksum, "hidden-key-reference", int(i == 0), int(i == 0)),
            )
    runtime.db.write_transaction(insert)
    payload = client("backups")
    assert [r["checksum_short"] for r in payload["items"]] == [None, None, "ab12" * 3]
    assert not any(word in str(payload) for word in ("hidden-", "Ab12" * 16))
    scope = client("backup_scope")
    client("set_backup_scope", body={"include_inbox": True}, approved=True, rev=scope["rev"])
    assert client("backups")["items"] == payload["items"]


def test_scope_count_is_registered_not_total(runtime, client):
    obj = runtime.knowledge.create_knowledge(title="仅用于临时库", content="一份测试", source_citations=["验收"])
    assert client("suite")["registered_counts"]["knowledge"] == 0
    runtime.vault.write_knowledge_note(obj)
    assert client("suite")["registered_counts"]["knowledge"] == 1


@pytest.mark.parametrize("override", [True, False, None])
def test_backup_retry_needs_new_confirmation(runtime, client, override):
    scope = client("backup_scope")
    body = dict(include_obsidian=False, include_notion=False, include_backup=True,
                backup_scope_rev=scope["rev"])
    if override is not None:
        body["include_inbox_once"] = override
    item = client("run_suite", body=body, approved=True)["items"][0]
    path = {"job_id": item["job_id"]}
    runtime.jobs.cancel_job(item["job_id"])
    receipt = client("job", path=path)
    assert receipt["status"] == "cancelled" and receipt["can_retry"] is False
    client("retry", path=path, approved=True, rev=receipt["rev"], expected=409)
    assert runtime.db.query_one("SELECT count(*) FROM jobs")[0] == 1


def test_legacy_suite_and_scheduler_keep_original_defaults(runtime, client):
    settings = client("backup_scope")
    result = client("run_suite", approved=True,
                    body=dict(include_notion=False, include_obsidian=False, include_backup=True))
    first = runtime.jobs.get_job(result["items"][0]["job_id"])
    assert first.payload == {"actor": "user", "verify_after_create": True, "encrypt": True}
    runtime.jobs.cancel_job(first.id)
    rule = next(r for r in runtime.automation.list_rules() if r.rule_id == "rule-encrypted-backup")
    # 旧计划仅保留显式手动调用，自动巡检不得再次触发。
    second = runtime.automation.run_rule(rule, via_job_queue=True, actor="user")
    assert runtime.jobs.get_job(second["job_id"]).payload == {
        "actor": "user", "verify_after_create": True, "encrypt": True,
    }
    assert client("backup_scope") == settings


def test_only_allowed_settings_are_exported(runtime, client):
    target = runtime.config.logs_dir / "diagnostics"
    client("export", expected=403, body={"kind": "settings"})
    for body in ({"kind": "paths"}, {"kind": "settings", "path": "unrequested"}):
        client("export", expected=422, body=body, approved=True)
    assert not target.exists() or not list(target.iterdir())
    scope = client("backup_scope")
    client("set_backup_scope", body=dict(include_inbox=True), rev=scope["rev"], approved=True)
    req = str(uuid.uuid4())
    result = client("export", expected=201, body={"kind": "settings"}, approved=True, requestId=req)
    assert client("export", expected=201, body={"kind": "settings"}, approved=True, requestId=req) == result
    path = target / result["filename"]
    assert path.stat().st_size == result["size_bytes"] and len(list(target.iterdir())) == 1
    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw)
    assert set(data) == {"version", "exported_at", "schedules", "backup", "runtime_budget"}
    assert data["backup"] == {"include_inbox": True}
    drive = client("drive")
    assert data["schedules"] == {
        "rule-google-drive": {"enabled": drive["enabled"], "interval_minutes": drive["interval_minutes"]}
    }
    usage = client("usage")
    assert data["runtime_budget"] == {
        k: usage[k] for k in ("daily_limit_usd", "monthly_limit_usd", "per_task_max_tokens")
    }
    for forbidden in ("token", "credential", "secret", str(runtime.config.data_dir), "api_key", "target_dir"):
        assert forbidden not in raw.replace("per_task_max_tokens", "")
    legacy = client("export", expected=201, approved=True, body={})
    report = json.loads((target / legacy["filename"]).read_text(encoding="utf-8"))
    assert set(report) == {"version", "checks", "exported_at"}
    assert any(row["name"] == "本机数据库" and row["state"] == "ok" for row in report["checks"])
