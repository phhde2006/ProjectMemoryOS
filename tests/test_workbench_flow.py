import pytest
from app.core.models import AssetType, ImportMode
from app.workbench.api import Host


@pytest.fixture
def run(runtime):
    host = Host(runtime, debug_errors=True)

    def call(op, **kw):
        result = host.call(op, **kw)
        assert 200 <= result["status"] < 300, (op, result)
        return result["data"]

    call("open_session", body=dict(protocol=1, build="qa"))
    call.host = host
    return call


def test_real_preview_and_evidence(run, runtime, tmp_path):
    pytest.importorskip("resvg_py")
    raw = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="50" height="50" fill="red"/></svg>'
    file = tmp_path / "test.svg"
    file.write_bytes(raw)
    a = runtime.assets.import_file(file, asset_type=AssetType.SVG, import_mode=ImportMode.REFERENCE)
    p = dict(asset_id=a.asset.id)
    q = dict(version_id=a.version.id)
    assert run("preview", path=p, q=q)["url"].startswith("data:image/webp;base64,")
    assert run("thumbnail", path=p, q=q)["url"]
    assert run("reference", path=p, q=q)["text"].endswith(a.version.id)
    runtime.assets.add_version_from_bytes(a.asset.id, raw.replace(b"red", b"blue"))
    item = run("asset", path=p)
    assert item["version_number"] == 2
    item = run("edit_asset", path=p, body={"description": "试样", "add_tags": ["图样"]}, rev=item["rev"])
    run(
        "validate_asset",
        path=p,
        rev=item["rev"],
        body={
            "asset_version_id": a.version.id,
            "validation_type": "rendered_image",
            "result": "passed",
            "details": "原版印刷样张已通过",
        },
        approved=True,
    )
    versions = run("versions", path=p)["items"]
    assert [v["evidence_count"] for v in versions] == [0, 1]
    assert run("evidence", path={**p, **q})["items"][0]["result"] == "passed"
    assert file.read_bytes() == raw
    file.write_bytes(raw + b"\n")
    assert run.host.call("preview", path=p, q=q)["status"] == 409
    assert (
        run.host.call("preview", path=p, q={"version_id": "bad", "path": "not-allowed"})["status"] == 422
    )
    assert run("assets", q={"facet": ["svg"], "q": "图样"})["total"] == 1


def test_curated_search_and_history(run, runtime):
    a = run("write_article", body=dict(title="铅字", content="正文", source_citations=["手册"]))
    b = run("write_article", body=dict(title="试样", content="图样", source_citations=["材料"]))
    assert run("find", body=dict(text="铅字"))[0]["label"] == "铅字"
    link = dict(
        source_knowledge_id=a["id"],
        target_knowledge_id=b["id"],
        relation_type="SUPPORTS",
        evidence="样张编号相同",
    )
    run("link", body=link)
    assert run("graph", q={"relation_types": ["SUPPORTS"]})["edges"][0]["evidence"] == "样张编号相同"
    p = {"knowledge_id": a["id"]}
    run("article_revision", path={**p, "number": 1})
    run("edit_article", path=p, rev=a["rev"], body=dict(content="再印", reason="修订"))
    run("articles", q={"query": "印"})
    m = run("add_memory", body=dict(title="偏好", content="简洁", category="preferences"))
    run("memories", q={"query": "简洁"})
    run("memory_revision", path=dict(memory_id=m["id"], number=1))
    run("orrery")
    run("edit_memory", path=dict(memory_id=m["id"]), rev=1, body=dict(title="习惯", reason="更正"))
    run(
        "retire_memory",
        path=dict(memory_id=m["id"]),
        rev=2,
        body=dict(mode="archived", reason="已不用"),
        approved=True,
    )


def test_cursor_and_boundary(run, runtime):
    for name in ["晨间", "正午", "傍晚"]:
        run("create_project", body={"name": name})
    page = run("projects", q={"limit": 1})
    q = {"limit": 1, "cursor": page["next_cursor"]}
    assert run("projects", q=q)["items"] != page["items"]
    run("create_project", body={"name": "夜间"})
    assert run.host.call("projects", q=q)["status"] == 409
    assert run.host.call("projects", q={"limit": 101})["status"] == 422
    ok = run("projects", q={"q": "晨间"})
    assert ok["items"][0]["label"] == "晨间"
    assert run.host.call("projects", q={"q": "sk-" + "X" * 28})["status"] == 403


def test_vault_manual_change(run, runtime):
    runtime.vault.initialize_vault()
    m = runtime.memories.create_memory(
        title="纸张",
        content="棉纸",
        category="preferences",
        verification_status="user_stated",
        actor="user",
        explicit_user_confirmation=True,
    )
    path = runtime.vault.vault_dir / runtime.vault.write_memory_note(m)
    body = path.read_text(encoding="utf8").replace("棉纸", "宣纸")
    path.write_text(body, encoding="utf8")
    rep = runtime.vault.sync_from_vault()
    assert rep.conflicts_detected == 1
    runtime.vault.sync_all_to_vault()
    assert path.read_text(encoding="utf8") == body
    assert runtime.memories.get_memory(m.memory_id).content == "棉纸"
    assert run("approvals")["total"] == 1
    assert run("mirror_conflicts", q={"provider": "vault"})["total"] == 1


def test_person_edit_and_archive(run, runtime):
    p = run("add_person", body={"name": "样例", "closeness": 4})
    path = {"person_id": p["id"]}
    p = run("edit_person", body={"likes": "印刷", "closeness": 2}, path=path, rev=p["rev"])
    i = run(
        "add_interaction",
        path=path,
        rev=p["rev"],
        body=dict(interaction_date="2023-01-01", summary="看展"),
    )["interaction"]
    run(
        "edit_interaction",
        path={**path, "interaction_id": i["id"]},
        rev=i["rev"],
        body={"follow_up": "再约"},
    )
    p = run("person", path=path)
    run("archive_person", path=path, rev=p["rev"], body={"archived": True}, approved=True)
    assert run("people")["total"] == 0
    assert run("people", q={"include_archived": True})["total"] == 1


def test_inbox_ingest(run, runtime):
    runtime.vault.initialize_vault()
    original = runtime.vault.vault_dir / "00-Inbox" / "手稿.md"
    original.write_text("# 手稿\n先做一张样品。", encoding="utf8")
    b = original.read_bytes()
    r = run("inbox")["items"][0]
    job = run("run_wiki", body={"inbox_id": r["id"]})
    end = runtime.jobs.run_job_now(job["job_id"])
    assert end.status == "completed", end.error_message
    assert original.read_bytes() == b
    assert run("inbox")["total"] == 0
