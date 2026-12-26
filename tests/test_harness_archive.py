"""隔离的三端归档索引，验证归档集合、项目状态和来源不互相覆盖。"""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from app.core.models import ProjectStatus
from app.workbench import harness_archive as archive
from app.workbench.api import Host


def write_db(path, sql, args=()):
    path.parent.mkdir(exist_ok=True, parents=True)
    with closing(sqlite3.connect(path)) as db:
        db.execute(sql, args)
        db.commit()


def bind(runtime, links):
    projects = {
        pid: {source: [archive.fingerprint(source, sid) for sid in ids] for source, ids in clients.items()}
        for pid, clients in links.items()
    }
    path = runtime.config.data_dir / archive.LINK_FILE
    path.write_text(json.dumps(dict(version=1, projects=projects)), encoding="utf8")
    return path


@pytest.fixture
def setup(runtime, tmp_path, monkeypatch):
    home = tmp_path / "模拟用户"
    local = home / "本机"
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("APPDATA", str(home / "漫游"))
    monkeypatch.setenv("CODEX_HOME", str(home / "自定义 Codex"))
    codex = home / "自定义 Codex/state_5.sqlite"
    write_db(codex, "CREATE TABLE threads(id,archived,agent_role,agent_path,source)")
    write_db(codex, """INSERT INTO threads VALUES
        ('codex_first',1,NULL,NULL,'vscode'), ('codex_again',1,NULL,'/root','cli'),
        ('not_archived',0,NULL,NULL,'vscode'), ('child_role',1,'worker',NULL,'vscode'),
        ('child_path',1,NULL,'/root/worker','cli'), ('child_source',1,NULL,NULL,'subAgent'),
        ('unrelated',1,NULL,NULL,'vscode')""")
    ag = home / ".gemini/antigravity"
    write_db(ag / "conversation_summaries.db",
             "CREATE TABLE conversation_summaries(conversation_id,nesting_depth)")
    write_db(ag / "conversation_summaries.db", """INSERT INTO conversation_summaries VALUES
        ('ag_first',0), ('ag_other',0), ('ag_nested',1), ('ag_no_tag',0)""")
    annotations = ag / "annotations"
    annotations.mkdir()
    (annotations / "ag_first.pbtxt").write_text('title:"旧标题" archived:true time:{seconds:123}', "utf8")
    (annotations / "ag_other.pbtxt").write_text('title:"archived:true" archived:false', "utf8")
    (annotations / "ag_nested.pbtxt").write_text('archived:true', "utf8")
    claude = local / "Claude-3p/claude-code-sessions/test/profile/local_one.json"
    claude.parent.mkdir(parents=True)
    claude.write_text(json.dumps({"sessionId": "local_one", "isArchived": True,
                                  "title": "hidden private metadata"}), "utf8")
    host = Host(runtime, debug_errors=True)
    assert host.call("open_session", body={"protocol": 1, "build": "archive-qa"})["status"] == 200
    return host, codex, annotations, claude


def get(host, **q):
    result = host.call("directory", q=q)
    assert result["status"] == 200, result
    return result["data"]


def test_union_local_status_sources_search_and_deduplication(runtime, setup):
    host, codex, annotations, claude = setup
    make = runtime.projects.create_project
    working = make(name="协作中的团队系统", project_type="团队系统")
    done = make(name="独立作品", project_type="竞赛", status=ProjectStatus.COMPLETED)
    other = make(name="已完成但未归档", status=ProjectStatus.COMPLETED)
    manual = make(name="本机手动", status=ProjectStatus.ARCHIVED)
    retired = make(name="旧项目", status=ProjectStatus.DEPRECATED)
    links = bind(runtime, {
        working.id: {"codex": ["codex_first", "codex_first", "codex_again"], "claude": ["local_one"],
                     "antigravity": ["ag_first"]},
        done.id: {"codex": ["codex_first"]},
        other.id: {"codex": ["not_archived"], "antigravity": ["ag_other", "ag_no_tag"]},
        retired.id: {"codex": ["codex_first"]},
        manual.id: {"claude": ["local_one"]},
        "deleted": {"codex": ["unrelated"]},
    })
    files = [links, codex, claude, annotations / "ag_first.pbtxt"]
    before = [f.read_bytes() for f in files]
    rev = [tuple(row) for row in runtime.db.query_all("SELECT id,status,updated_at FROM projects ORDER BY id")]
    full = get(host)
    assert full["total"] == full["all_count"] == 4
    assert full["counts"] == {"active": 1, "paused": 0, "completed": 2, "archived": 3, "deprecated": 1}
    data = get(host, status="archived")
    assert data["total"] == 3 and data["archive_counts"] == {
        "codex": 2, "antigravity": 1, "claude": 2, "local": 1}
    assert data["archive_health"] == {s: "ok" for s in archive.SOURCES}
    results = {p["id"]: p for p in data["items"]}
    assert set(results) == {working.id, done.id, manual.id}
    assert results[working.id]["archive_sources"] == ["codex", "antigravity", "claude"]
    assert results[working.id]["status"] == "active" and results[done.id]["status"] == "completed"
    assert results[manual.id]["archive_sources"] == ["claude", "local"]
    for s, n in data["archive_counts"].items():
        scoped = get(host, status="archived", archive_source=s)
        assert scoped["total"] == n and scoped["counts"]["archived"] == 3
        assert all(s in x["archive_sources"] for x in scoped["items"])
    assert get(host, status="archived", project_type="团队系统", q="协作")["total"] == 1
    assert get(host, status="archived", archive_source="claude", q="独立")["total"] == 0
    assert get(host, status="completed")["total"] == 2
    assert get(host, status="deprecated")["items"][0]["archive_sources"] == []
    assert host.call("directory", q={"archive_source": "local"})["status"] == 422
    assert host.call("directory", q={"status": "archived", "archive_source": "fake"})["status"] == 422
    assert before == [f.read_bytes() for f in files]
    assert rev == [tuple(row) for row in runtime.db.query_all("SELECT id,status,updated_at FROM projects ORDER BY id")]
    response = json.dumps(data)
    assert all(secret not in response for secret in ("codex_first", "local_one", "hidden private metadata",
                                                     archive.fingerprint("antigravity", "ag_first")))
    assert "codex_first" not in links.read_text("utf8")


def test_live_unarchive_rearchive_and_rename(runtime, setup):
    host, codex, annotations, claude = setup
    p = runtime.projects.create_project(name="首次命名")
    bind(runtime, {p.id: {"codex": ["codex_first", "codex_again"], "antigravity": ["ag_first"],
                         "claude": ["local_one"]}})
    def sources():
        items = get(host, status="archived")["items"]
        return items[0]["archive_sources"] if items else []
    assert sources() == ["codex", "antigravity", "claude"]
    write_db(codex, "UPDATE threads SET archived=0 WHERE id='codex_first'")
    assert "codex" in sources()
    write_db(codex, "UPDATE threads SET archived=0 WHERE id='codex_again'")
    assert sources() == ["antigravity", "claude"]
    (annotations / "ag_first.pbtxt").unlink()
    assert sources() == ["claude"]
    claude.write_text('{"sessionId":"local_one","isArchived":false}', "utf8")
    assert get(host, status="archived")["total"] == 0
    runtime.projects.update_project(p.id, name="后来改名")
    write_db(codex, "UPDATE threads SET archived=1 WHERE id='codex_first'")
    assert sources() == ["codex"]
    assert get(host, status="archived")["items"][0]["label"] == "后来改名"


def test_partial_missing_corrupt_and_untrusted_sources(runtime, setup):
    host, codex, annotations, claude = setup
    p = runtime.projects.create_project(name="主项目")
    local = runtime.projects.create_project(name="仍显示", status=ProjectStatus.ARCHIVED)
    links = bind(runtime, {p.id: {"codex": ["codex_first", "child_role", "child_path", "child_source"],
                                  "antigravity": ["ag_other", "ag_nested"], "claude": ["local_one"]}})
    claude.write_text('{"sessionId":"other","isArchived":true}', "utf8")
    data = get(host, status="archived")
    assert data["archive_health"] == {"codex": "partial", "antigravity": "partial", "claude": "unavailable"}
    assert data["archive_counts"] == {"codex": 1, "antigravity": 0, "claude": 0, "local": 1}
    codex.unlink()
    claude.write_text('{"sessionId":"local_one","isArchived":"true"}', "utf8")
    (annotations / "ag_other.pbtxt").write_text("archived:tru", "utf8")
    data = get(host, status="archived")
    assert not codex.exists() and data["total"] == 1 and data["items"][0]["id"] == local.id
    assert set(data["archive_health"].values()) == {"unavailable"}
    links.write_text('{"version":1,"projects":[]}', "utf8")
    assert get(host, status="archived")["archive_health"] == {"links": "unavailable"}
    links.unlink()
    assert get(host, status="archived")["archive_health"] == {}


def test_pagination_counts_projects_not_sessions_and_updates_live(runtime, setup):
    host, codex, *_ = setup
    ids = [runtime.projects.create_project(name=f"测试记录 {n}").id for n in range(23)]
    bind(runtime, {pid: {"codex": ["codex_first", "codex_again"]} for pid in ids})
    first = get(host, status="archived", archive_source="codex")
    last = get(host, status="archived", page=99)
    assert first["archive_counts"]["codex"] == first["all_count"] == last["total"] == 23
    assert len(first["items"]) == 20 and len(last["items"]) == 3 and last["page"] == 2
    assert {p["id"] for p in first["items"] + last["items"]} == set(ids)
    # 升级后旧索引仍在磁盘，不能让旧标记覆盖新版本的取消归档。
    new = codex.with_name("state_10.sqlite")
    write_db(new, "CREATE TABLE threads(id,archived,agent_role,agent_path,source)")
    write_db(new, "INSERT INTO threads VALUES ('codex_first',0,NULL,NULL,'cli'), ('codex_again',0,NULL,NULL,'cli')")
    empty = get(host, status="archived", page=2)
    assert empty["archive_health"] == {"codex": "ok"} and empty["total"] == 0 and empty["page"] == 1


def test_explicit_mcp_project_session_ids_without_local_mapping(runtime, setup):
    host, *_ = setup
    pid = runtime.projects.create_project(name="新项目").id
    assert not get(host, status="archived")["items"]
    def connect(conn):
        for n, (agent, meta) in enumerate([
            ("ChatGPT", '{"thread_id":"codex_first"}'),
            ("Gemini", '{"conversation_id":"ag_first"}'),
            ("Claude Desktop", '{"sessionId":"local_one"}'),
            ("Claude", '{"harness_session_id":"local_one"}'),
            ("Codex", '{"archived":true,"session_id":"not_a_client_id"}'),
            ("Claude", "broken"),
            ("Unknown", '{"thread_id":"codex_first"}'),
        ]):
            conn.execute("""INSERT INTO agent_sessions(id,agent_name,project_id,session_metadata,started_at)
                            VALUES (?,?,?,?,?)""", (str(n), agent, pid, meta, "2026-01-02T00:00:00Z"))
    runtime.db.atomic(connect)
    result = get(host, status="archived")
    assert result["archive_health"] == {s: "ok" for s in archive.SOURCES}
    assert result["items"][0]["archive_sources"] == list(archive.SOURCES)
    assert result["total"] == 1


@pytest.mark.parametrize("text,flag", [
    ('title:"archived:true" custom:{archived:true}', False),
    ('title:"this is \\"archived:true\\"" # archived:true', False),
    ('title:"x" archived: true archival_status_timestamp:{seconds:10}', True),
    ('// archived:true\n archived:false', False),
    ('value:<archived:false> archived:true', True),
    ('archived:false archived:true', None),
    ('archived:"true"', None),
    ('archived:true title:"unfinished', None),
])
def test_annotation_reads_only_real_boolean_flag(text, flag):
    if flag is None:
        with pytest.raises(ValueError):
            archive._annotation(text)
    else:
        assert archive._annotation(text) is flag
