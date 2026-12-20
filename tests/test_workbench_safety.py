"""Regressions for partial writes, history and two independent Obsidian edit streams."""

import uuid

import pytest

from app.workbench.api import Host
from app.workbench.steps import drain


@pytest.fixture()
def client(runtime):
    h = Host(runtime, debug_errors=True)

    def send(op, expected=200, **kwargs):
        res = h.call(op, **kwargs)
        assert res["status"] == expected, (op, res)
        return res["data"]

    send("open_session", body={"protocol": 1, "build": "safety"})
    return send


def test_project_private_delta(runtime, client):
    f = r"D:\Example\draft.md"
    project = runtime.projects.create_project(name="标本", description="引言", tech_stack=["甲，乙", "丙"])
    project = runtime.projects.update_project(
        project.id, goals="目标", technical_notes=f, retrospective="password=sample", plan_summary="先付印"
    )
    path = {"project_id": project.id}
    view = client("project", path=path)
    assert "technical_notes" in view["protected_fields"] and "retrospective" in view["protected_fields"]
    assert view["technical_notes"] != f
    client("edit_project", path=path, rev=view["rev"], body={"description": "新引言"})
    actual = runtime.projects.get_project(project.id)
    for k in ("tech_stack", "goals", "technical_notes", "retrospective", "plan_summary", "vault_note_path"):
        assert getattr(actual, k) == getattr(project, k)
    assert actual.description == "新引言"
    latest = client("project", path=path)
    client("edit_project", 412, path=path, rev=view["rev"], body={"description": "旧表单"})
    client("edit_project", 422, path=path, rev=latest["rev"], body={"technical_notes": "本地文件"})
    client("edit_project", 403, path=path, rev=latest["rev"], body={"technical_notes": "伪造"})
    client("edit_project", path=path, rev=latest["rev"], body={"description": "", "retrospective": ""})
    reloaded = runtime.projects.get_project(project.id)
    assert reloaded.description == "" and reloaded.retrospective == project.retrospective


def test_knowledge_revision_and_duplicate_receipt(runtime, client):
    initial = {"title": "第一份记录", "content": "最早正文", "source_citations": ["测试来源"]}
    rid = str(uuid.uuid4())
    first = client("write_article", 201, body=initial, requestId=rid)
    assert client("write_article", 201, body=initial, requestId=rid)["id"] == first["id"]
    assert runtime.db.query_one("SELECT COUNT(*) FROM knowledge")[0] == 1
    path = {"knowledge_id": first["id"]}
    edited = client(
        "edit_article", path=path, body={"content": "新正文", "reason": "修订"}, rev=first["rev"]
    )
    old = client("article_revision", path={**path, "number": 1})
    assert old["content"] == "最早正文"
    restored = client(
        "rollback_article",
        path=path,
        rev=edited["rev"],
        body={"target_revision": 1, "reason": "恢复第一版"},
        approved=True,
    )
    assert restored["content"] == "最早正文" and restored["rev"] == 3


def seed(runtime, kind="knowledge", grade="unconfirmed"):
    if kind == "knowledge":
        obj = runtime.knowledge.create_knowledge(
            title="日光", content="初稿", core_concepts=["角度"], source_citations=["日光记录"]
        )
        key = obj.id
        path = runtime.vault.write_knowledge_note(obj)
    else:
        obj = runtime.memories.create_memory(
            title="日光",
            content="初稿",
            category="preferences",
            verification_status=grade,
            actor="user",
            explicit_user_confirmation=True,
        )
        key = obj.memory_id
        path = runtime.vault.write_memory_note(obj)
    assert path
    return key, runtime.vault.vault_dir / path


def edit(file, before="初稿", after="纸上改动"):
    raw = file.read_text(encoding="utf8")
    assert before in raw
    file.write_text(raw.replace(before, after), encoding="utf8")


def read_conflict(client):
    page = client("mirror_conflicts", q={"provider": "vault"})
    assert page["total"] == 1
    path = {"conflict_id": page["items"][0]["id"]}
    item = client("vault_comparison", path=path)
    return item, dict(
        path=path, rev=item["rev"], body={"comparison": item["comparison"], "resolution": "accept_remote"}
    )


@pytest.mark.parametrize("kind", ["knowledge", "memory"])
@pytest.mark.parametrize("choice", ["accept_remote", "keep_local"])
def test_vault_two_edits_and_single_decision(runtime, client, kind, choice):
    key, file = seed(runtime, kind)
    edit(file)
    manager = runtime.knowledge if kind == "knowledge" else runtime.memories
    get = getattr(manager, "get_" + kind)
    getattr(manager, "update_" + kind)(key, content="本机改动", actor="user")
    # Do not forge vault_checksum: normal local edits leave that old checksum untouched.
    rep = runtime.vault.sync_from_vault()
    assert rep.conflicts_detected == 1 and not rep.imported_from_vault
    assert get(key).content == "本机改动"
    assert runtime.vault.sync_all_to_vault().conflicts_detected == 1
    assert "纸上改动" in file.read_text(encoding="utf8")
    item, args = read_conflict(client)
    assert item["local"] == "本机改动" and item["remote"] == "纸上改动"
    assert item["base_revision"] == 1 and item["local_revision"] == 2
    args["body"]["resolution"] = choice
    client("resolve_vault", 403, **args)
    result = client("resolve_vault", 202, approved=True, **args)
    record = runtime.jobs.run_job_now(result["job_id"])
    assert record.status.value == "completed", record
    chosen = "纸上改动" if choice == "accept_remote" else "本机改动"
    assert get(key).content == chosen
    assert chosen in file.read_text(encoding="utf8")
    assert not runtime.vault.sync_from_vault().conflicts_detected
    assert client("mirror_conflicts")["total"] == 0
    history = runtime.db.query_one("SELECT * FROM vault_resolution_history")
    assert history["local_body"] == "本机改动" and "纸上改动" in history["mirror_body"]
    assert history["decision"] == choice
    summary = client("vault_history")["items"][0]
    assert "local" not in summary and "remote" not in summary
    view = client("vault_record", path={"resolution_id": summary["id"]})
    assert view["local"] == "本机改动" and view["remote"] == "纸上改动"
    assert "mirror_body" not in view and "pmos_id" not in view["remote"]


def test_vault_accepts_only_body_without_stacking_headers(runtime):
    key, file = seed(runtime)
    for original, updated in (("初稿", "纸上改动"), ("纸上改动", "保留用户的二级标题\n\n## 灵感\n\n正文")):
        edit(file, original, updated)
        assert runtime.vault.sync_from_vault().imported_from_vault == 1
        assert runtime.knowledge.get_knowledge(key).content == updated
        runtime.vault.sync_all_to_vault()
        assert file.read_text(encoding="utf8").count("## 来源引用") == 1
        assert not runtime.vault.sync_from_vault().imported_from_vault
    with file.open("a", encoding="utf8") as out:
        out.write("\n最后再记一行\n")
    assert runtime.vault.sync_from_vault().imported_from_vault == 1
    assert runtime.knowledge.get_knowledge(key).content.endswith("最后再记一行")


def test_vault_stale_choice_before_and_after_enqueue(runtime, client):
    key, file = seed(runtime)
    edit(file)
    runtime.knowledge.update_knowledge(key, content="本机")
    assert not runtime.vault.write_knowledge_note(runtime.knowledge.get_knowledge(key))
    _, args = read_conflict(client)
    edit(file, "纸上改动", "第三次改动")
    client("resolve_vault", 409, approved=True, **args)
    _, args = read_conflict(client)
    record = client("resolve_vault", 202, approved=True, **args)
    runtime.knowledge.update_knowledge(key, content="第四次改动")
    assert runtime.jobs.run_job_now(record["job_id"]).status.value == "failed"
    assert runtime.knowledge.get_knowledge(key).content == "第四次改动"
    assert "第三次改动" in file.read_text(encoding="utf8")
    assert client("mirror_conflicts")["total"] == 1


def test_vault_a_grade_single_approval(runtime, client):
    key, file = seed(runtime, "memory", "user_stated")
    edit(file)
    for _ in range(2):
        assert runtime.vault.sync_from_vault().conflicts_detected == 1
    assert client("approvals")["total"] == 1
    view, args = read_conflict(client)
    assert view["awaiting_approval"] and not view["can_accept_remote"]
    client("resolve_vault", 403, approved=True, **args)
    a = client("approvals")["items"][0]
    client(
        "decide", approved=True, path={"approval_id": a["id"]}, rev=a["rev"], body={"decision": "approved"}
    )
    drain(runtime)
    assert runtime.memories.get_memory(key).content == "纸上改动"
    assert client("mirror_conflicts")["total"] == 0
    assert client("approvals")["total"] == 0


def test_vault_protected_metadata_and_legacy_no_baseline(runtime, client):
    key, file = seed(runtime)
    runtime.db.write_transaction(
        lambda c: c.execute(
            "UPDATE vault_sync_state SET base_revision=NULL,file_digest='',layout_digest=''"
        )
    )
    edit(file)
    assert runtime.vault.sync_from_vault().conflicts_detected == 1
    assert runtime.knowledge.get_knowledge(key).content == "初稿"
    view, _ = read_conflict(client)
    assert not view["can_accept_remote"]
    edit(file, "纸上改动", "password=sample")
    view, _ = read_conflict(client)
    assert not view["can_keep_local"] and view["remote"] == "内容已隐藏"


@pytest.mark.parametrize("kind", ["memory", "knowledge"])
def test_genuine_legacy_obsidian_message(runtime, client, kind):
    from app.vault.markdown_io import parse_markdown_note, compute_body_checksum, render_markdown_note
    from app.vault.versions import END

    key, file = seed(runtime, kind)
    previous = parse_markdown_note(file.read_text(encoding="utf8"))
    body = previous.body.replace(END.format(key) + "\n", "")
    digest = compute_body_checksum(body)
    file.write_text(
        render_markdown_note({**previous.frontmatter, "pmos_checksum": digest}, body), encoding="utf8"
    )
    table = "personal_memories" if kind == "memory" else "knowledge"

    def upgrade(conn):
        conn.execute(f"UPDATE {table} SET vault_checksum=?", (digest,))
        conn.execute(
            """UPDATE vault_sync_state SET file_checksum=?,db_checksum=?,base_revision=NULL,
                   file_digest='', layout_digest='', tail_size=0""",
            (digest, digest),
        )

    runtime.db.write_transaction(upgrade)
    edit(file)
    manager = runtime.memories if kind == "memory" else runtime.knowledge
    getattr(manager, "update_" + kind)(key, content="本机另写", actor="user")
    assert runtime.vault.sync_from_vault().conflicts_detected == 1
    view, command = read_conflict(client)
    assert view["can_accept_remote"] and view["remote"] == "纸上改动"
    receipt = client("resolve_vault", 202, approved=True, **command)
    assert runtime.jobs.run_job_now(receipt["job_id"]).status.value == "completed"
    assert getattr(manager, "get_" + kind)(key).content == "纸上改动"
    assert END.format(key) in file.read_text(encoding="utf8")


def test_recheck_a_grade_source_at_approval(runtime, client):
    from app.core.exceptions import PermissionDeniedError

    key, file = seed(runtime, "memory", "user_stated")
    edit(file)
    runtime.vault.sync_from_vault()
    row = client("approvals")["items"][0]
    path = dict(approval_id=row["id"])
    assert client("approval", path=path)["can_approve"]
    edit(file, "纸上改动", "再次改动")
    assert not client("approval", path=path)["can_approve"]
    with pytest.raises(PermissionDeniedError):
        runtime.memories.decide_approval(row["id"], decision="approved", actor="user")
    assert runtime.memories.get_memory(key).content == "初稿"
    view, command = read_conflict(client)
    assert view["can_accept_remote"] and view["needs_approval"]
    ticket = client("resolve_vault", 202, approved=True, **command)
    assert runtime.jobs.run_job_now(ticket["job_id"]).status.value == "completed"
    assert client("approvals")["total"] == 1
    assert client("approvals")["items"][0]["id"] != row["id"]


def test_home_recent_work_and_memory_counts(runtime, client):
    from app.memory.models import MemoryExpirationStatus

    assert client("memory_counts") == {"unverified": 0, "approvals": 0}
    mid, file = seed(runtime, "memory", "user_stated")
    edit(file)
    runtime.vault.sync_from_vault()
    for v in ("ai_inferred", "unconfirmed", "unconfirmed"):
        obj = runtime.memories.create_memory(
            title=v, content="待核对", category="preferences", verification_status=v
        )
    runtime.memories.update_memory(
        obj.memory_id, expiration_status=MemoryExpirationStatus.REVOKED, actor="user"
    )
    proj = runtime.projects.create_project(name="装帧")
    runtime.projects.update_project(proj.id, progress_summary="打样", plan_summary="送印")
    data = client("orrery")
    assert data["recent_work"][0]["progress"] == "打样"
    assert data["recent_work"][0]["next_action"] == "送印"
    assert client("memory_counts") == {"unverified": 2, "approvals": 1}
    queue = client("memories", q={"needs_verification": "true", "include_inactive": "true"})
    assert {o["verification_grade"] for o in queue["items"]} == {"C", "D"}
    assert data["unverified"] == queue["total"] == 2
    assert data["approvals"] == client("approvals")["total"] == 1
    runtime.projects.update_project(proj.id, progress_summary="private_key=sample")
    assert client("orrery")["recent_work"][0]["progress"] == "内容已隐藏"


def test_last_moment_save_keeps_both_sides(runtime, client, monkeypatch):
    from app.vault import versions

    key, file = seed(runtime)
    original = versions._swap_windows if versions.os.name == "nt" else versions.os.rename
    calls = []

    def race(*args):
        if not calls:
            edit(file, "初稿", "检查后才保存")
        calls.append(1)
        return original(*args)

    if versions.os.name == "nt":
        monkeypatch.setattr(versions, "_swap_windows", race)
    else:
        monkeypatch.setattr(versions.os, "rename", race)
    updated = runtime.knowledge.update_knowledge(key, content="本机刚保存")
    assert not runtime.vault.write_knowledge_note(updated)
    assert calls and "检查后才保存" in file.read_text(encoding="utf8")
    assert runtime.knowledge.get_knowledge(key).content == "本机刚保存"
    view, _ = read_conflict(client)
    assert view["remote"] == "检查后才保存" and view["local"] == "本机刚保存"


def test_project_mirror_does_not_clobber_a_frontmatter_edit(runtime):
    obj = runtime.projects.create_project(name="编辑试验", description="旧简介")
    name = runtime.vault.write_project_note(obj)
    file = runtime.vault.vault_dir / name
    text = file.read_text(encoding="utf8").replace("tags:", "comment: 手动批注\ntags:", 1)
    file.write_text(text, encoding="utf8")
    obj = runtime.projects.update_project(obj.id, description="修改简介")
    assert not runtime.vault.write_project_note(obj)
    assert file.read_text(encoding="utf8") == text
    assert (
        runtime.db.query_one("SELECT sync_status FROM vault_sync_state WHERE entity_id=?", (obj.id,))[0]
        == "conflict"
    )
