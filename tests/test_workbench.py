import uuid
import pytest
from fastapi.testclient import TestClient
from app.workbench.api import Host, events_after
from app.workbench.steps import drain


@pytest.fixture
def host(runtime):
    h = Host(runtime, debug_errors=True)
    assert h.call("open_session", body=dict(protocol=1, build="qa"))["status"] == 200
    return h


def ok(host, op, **kw):
    res = host.call(op, **kw)
    assert res["status"] in (200, 201, 202), (op, res)
    return res["data"]


def test_private_boundary(host):
    assert (
        TestClient(host.app)
        .post("/api/v1/session/open", json={"protocol": 1, "build": "qa"}, headers={"workbench": "true"})
        .status_code
        == 403
    )
    assert (
        host.call(
            "add_memory", body=dict(content="test", category="identity", verification_status="user_stated")
        )["status"]
        == 422
    )
    assert host.call("find", body={"text": "Bearer abcdefghijklmnop"})["status"] == 403
    host.revoke()
    assert host.call("projects")["status"] == 401


def test_read_spaces(host):
    for op in (
        "orrery projects memories approvals assets people articles graph conflicts materials inbox vault reports "
        "suite notion mirror_conflicts backups jobs agents tools activity health sources rules system usage logs diagnostics"
    ).split():
        ok(host, op)
    assert len(ok(host, "tools")) == 39


@pytest.mark.parametrize(
    ("client_name", "label"),
    [
        ("codex", "ChatGPT"),
        ("ChatGPT", "ChatGPT"),
        ("Gemini", "Antigravity"),
        ("claude", "Claude"),
        ("Claude Desktop", "Claude"),
        ("antigravity", "Antigravity"),
        ("unknown-client", "其他来源"),
    ],
)
def test_signal_bridge_readonly_mcp_client(runtime, host, client_name, label):
    """真实只读检索应能按客户端筛选，足迹里不写入检索内容。"""
    from app.mcp.server import create_mcp_server

    _, tools = create_mcp_server(
        runtime, profile="core", permission_level="read", client_name=client_name
    )
    query = "本机测试用的检索内容"
    tools.pmos_search(kind="project", q=query, limit=1)
    events = ok(host, "activity", q={"client": label})["items"]
    assert len(events) == 1
    assert events[0]["client"] == label
    assert events[0]["tool"] == "pmos_search"
    assert events[0]["granted"] == events[0]["action"] == "read"
    assert events[0]["decision"] == "allowed"
    assert query not in str(events)


def test_single_confirmation(runtime, host):
    mid = runtime.memories.create_memory(
        content="校对样张", category="preferences", verification_status="ai_inferred", is_ai_inferred=True
    ).memory_id
    path = dict(memory_id=mid)
    assert ok(host, "memory", path=path)["verification_grade"] == "C"
    kw = dict(
        path=path,
        body=dict(intent="confirm_this_memory", reason="已核对"),
        rev=1,
        requestId=str(uuid.uuid4()),
    )
    assert host.call("confirm_memory", **kw)["status"] == 403
    for _ in range(2):
        assert ok(host, "confirm_memory", **kw, approved=True)["grade"] == "A"
    assert ok(host, "receipt", path={"request_id": kw["requestId"]})["state"] == "committed"
    assert (
        host.call("edit_memory", path=path, body=dict(content="更新", reason="检查"), rev=1)["status"]
        == 412
    )
    update = ok(host, "edit_memory", path=path, body=dict(content="更新", reason="检查"), rev=2)
    app = dict(approval_id=update["approval_id"])
    rev = ok(host, "approval", path=app)["rev"]
    assert ok(host, "memory", path=path)["content"] == "校对样张"
    ok(host, "decide", path=app, body={"decision": "approved"}, approved=True, rev=rev)
    assert ok(host, "memory", path=path)["content"] == "更新"
    assert events_after(runtime, 0)


def test_notes(runtime, host):
    p = ok(host, "create_project", body={"name": "燕子", "description": "测试"})
    ok(host, "edit_project", path=dict(project_id=p["id"]), rev=p["rev"], body=dict(goals="试做"))
    m = ok(host, "add_memory", body=dict(content="日光", category="goals"))
    assert m["verification_grade"] == "D"
    a = ok(
        host,
        "write_article",
        body=dict(title="说明", content="核对来源。", source_citations=["手册第六页"]),
    )
    ok(host, "graph")
    ok(host, "article", path=dict(knowledge_id=a["id"]))
    ok(host, "daily", body={"save_to_vault": False})
    ok(host, "weekly", body={"save_to_vault": False})
    drain(runtime)
    assert not runtime.db.query_all("SELECT * FROM mirror_outbox WHERE state='failed'")


def test_timeline(host):
    p = ok(host, "add_person", body=dict(name="样例", contact_info="仅本机可见", likes="雨天"))
    path = dict(person_id=p["id"])
    assert "仅本机可见" not in str(ok(host, "person", path=path))
    assert host.call("contact", path=path)["status"] == 403
    ok(host, "people", q={"q": "样例"})
    change = ok(
        host,
        "add_interaction",
        path=path,
        rev=p["rev"],
        body=dict(interaction_date="2022-01-01", summary="讨论展览"),
    )
    assert change["last_contact_date"] == "2022-01-01"
    i = change["interaction"]
    res = ok(
        host,
        "archive_interaction",
        path={**path, "interaction_id": i["id"]},
        rev=i["rev"],
        body={"archived": True},
        approved=True,
    )
    assert res["last_contact_date"] == "" and ok(host, "interactions", path=path)["total"] == 0


def test_wiki(host, runtime):
    body = dict(title="铅字", text="本次计划先印制样张。手稿需要核对。", use_ai=False)
    t = ok(host, "run_wiki", body=body)
    assert t == ok(host, "run_wiki", body=body)
    job = runtime.jobs.run_job_now(t["job_id"])
    assert job.status == "completed", job.error_message
    r = ok(host, "wiki_run", path={"job_id": job.id})
    assert r["knowledge_id"] and all(x["state"] == "done" for x in r["stages"])
    ok(host, "article", path=dict(knowledge_id=r["knowledge_id"]))
    ok(host, "materials")
    ok(host, "graph", q={"include_sources": True})


def test_control(host):
    lane = ok(host, "suite")["items"][0]
    ok(
        host,
        "schedule",
        path={"rule_id": lane["rule_id"]},
        body={"enabled": False},
        rev=lane["rev"],
        approved=True,
    )
    r = ok(
        host,
        "run_suite",
        body=dict(include_notion=False, include_backup=False, include_obsidian=True),
        approved=True,
    )
    assert r["items"][0]["status"] == "queued"
    j = ok(host, "job", path=dict(job_id=r["items"][0]["job_id"]))
    ok(host, "cancel", path={"job_id": j["id"]}, rev=j["rev"])
    u = ok(host, "usage")
    ok(
        host,
        "budget",
        body=dict(daily_limit_usd=0, monthly_limit_usd=0, per_task_max_tokens=512),
        rev=u["rev"],
        approved=True,
    )
    ok(host, "export", approved=True)
