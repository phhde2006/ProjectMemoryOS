"""本机知识页，所有样例均位于 pytest 的临时目录。"""

import pytest

from app.core.models import AssetType, ValidationStatus
from app.workbench.api import Host


@pytest.fixture
def host(runtime):
    h = Host(runtime, debug_errors=True)
    ok(h, "open_session", body={"protocol": 1, "build": "knowledge-qa"})
    return h


def ok(h, op, **kw):
    r = h.call(op, **kw)
    assert r["status"] in (200, 201, 202), (op, r)
    return r["data"]


def make_note(host, title, body, **kwargs):
    return ok(host, "write_article", body=dict(
        title=title, content=body, source_citations=["观测手册"], **kwargs,
    ))


def test_catalogue_and_version_pinned_references(host, runtime):
    imported = runtime.assets.import_bytes(b"first", name="bay.txt", asset_type=AssetType.SOURCE_CODE)
    asset, version = imported.asset, imported.version.id
    project = runtime.projects.create_project(name="图鉴")
    person = runtime.people.create_person(name="小周")
    note = ok(host, "write_article", body={
        "title": "图例", "content": "首行\n次行", "knowledge_type": "draft",
        "source_asset_ids": [asset.id], "source_project_id": project.id,
        "source_citations": [f"pmos:asset/{asset.id}/version/{version}", f"pmos:person/{person.id}",
                             "pmos:asset/bad/version/missing"],
    })
    rows = ok(host, "articles", q={"knowledge_type": "draft"})["items"]
    assert rows[0]["lead"] == "首行" and rows[0]["citation_count"] == 3
    assert sorted(x["kind"] for x in note["references"]) == ["asset", "person", "project"]
    assert next(x for x in note["references"] if x["kind"] == "asset")["version_id"] == version


def test_markdown_tasks_only_mutate_the_checked_revision(host):
    content = "先读手册\n- [ ] 修订图例\n~~~\n- [ ] 示例\n~~~\n### AI 推断补充\n- [ ] 待确认"
    note = make_note(host, "任务", content)
    tasks = ok(host, "article_tasks")
    assert tasks["total"] == 1 and tasks["items"][0]["text"] == "修订图例"
    path = {"knowledge_id": note["id"]}
    kw = dict(path=path, body={"action": "done", "line": 1}, rev=1)
    assert ok(host, "task_choice", **kw)["state"] == "done"
    assert host.call("task_choice", **kw)["status"] == 412
    updated = ok(host, "article", path=path)
    assert "- [x] 修订图例" in updated["content"] and updated["rev"] == 2
    assert "待确认" in updated["inferred_notes"][0]
    assert host.call("task_choice", path=path, body={"action": "ignored", "line": 3}, rev=2)["status"] == 404


def test_candidate_needs_confirmation_and_only_applies_once(host, runtime):
    rec = runtime.knowledge.create_knowledge(title="候选", content="试读",
        source_citations=["手册"], validation_status=ValidationStatus.CANDIDATE)
    kw = dict(path={"knowledge_id": rec.id}, rev=1, body={"decision": "verified"})
    assert host.call("check_candidate", **kw)["status"] == 403
    assert ok(host, "check_candidate", approved=True, **kw)["validation_status"] == "verified"
    assert not ok(host, "articles", q={"validation_status": "candidate"})["total"]
    assert host.call("check_candidate", approved=True, **kw)["status"] == 412


@pytest.mark.parametrize("choice", ["keep", "source", "merge"])
def test_user_resolves_one_disagreement_atomically(host, runtime, choice):
    a = make_note(host, "潮汐", "A\n### AI 推断补充\n请核对")
    b = make_note(host, "参考表", "B\n### AI 推断补充\n这段推断不采用")
    runtime.knowledge.record_conflict(entity_a_type="knowledge", entity_a_id=a["id"],
        entity_b_type="knowledge", entity_b_id=b["id"], conflict_summary="对照潮时")
    clash = ok(host, "conflicts")["items"][0]
    body = dict(status="resolved", choice=choice, resolution_note="逐项校对", a_rev=1, b_rev=1)
    if choice == "merge":
        body["merged_content"] = "合并"
    kw = dict(path={"conflict_id": clash["id"]}, body=body, rev=clash["rev"])
    assert host.call("resolve", **kw)["status"] == 403
    assert host.call("resolve", **{**kw, "body": {**body, "b_rev": 2}}, approved=True)["status"] == 409
    assert ok(host, "conflicts")["total"] == 1
    ok(host, "resolve", **kw, approved=True)
    assert ok(host, "conflicts")["total"] == 0
    result = ok(host, "article", path={"knowledge_id": a["id"]})
    assert result["content"].strip() == {"source": "B", "keep": "A", "merge": "合并"}[choice]
    assert "请核对" in result["inferred_notes"][0]
    assert result["rev"] == (1 if choice == "keep" else 2)
    assert runtime.knowledge.get_knowledge(b["id"]).current_revision == 1
