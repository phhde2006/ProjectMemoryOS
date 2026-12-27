"""以临时原件和隔离工作台验证技能展示、筛选及预览边界。"""

import json

import pytest

from app.core.models import AssetType, ImportMode
from app.workbench.api import Host


@pytest.fixture
def desk(runtime):
    host = Host(runtime, debug_errors=True)
    assert host.call("open_session", body={"protocol": 1, "build": "qa"})["status"] == 200
    return host


def read(desk, op, **kwargs):
    result = desk.call(op, **kwargs)
    assert result["status"] == 200, result
    return result["data"]


def test_skill_scope_and_search_before_paging(desk, runtime):
    for name, scopes in {
        "通用排版": ["通用"],
        "代码排版": ["Codex 专用"],
        "审阅": ["Claude Code 专用"],
        "绘图": ["Antigravity 专用"],
        "双端排版": ["Claude Code", "Codex"],
        "未标注": [],
        "冲突": ["通用", "Claude Code 专用"],
    }.items():
        runtime.assets.import_bytes(
            name.encode(), name=name, asset_type=AssetType.AGENT_WORKFLOW, tags=["Skill", *scopes]
        )
    runtime.assets.import_bytes(
        b"workflow", name="普通流程", asset_type=AssetType.AGENT_WORKFLOW, tags=["项目:Skill", "通用"]
    )
    runtime.assets.import_bytes(b"doc", name="文档", asset_type=AssetType.DOCUMENT, tags=["Skill", "通用"])

    def names(scope):
        page = read(desk, "assets", q={"skill_scope": scope})
        assert page["total"] == len(page["items"])
        return {item["name"] for item in page["items"]}

    assert len(names("skills")) == 7
    assert names("universal") == {"通用排版"}
    assert names("codex") == {"通用排版", "代码排版", "双端排版"}
    assert names("codex_only") == {"代码排版"}
    assert names("claude_code") == {"通用排版", "审阅", "双端排版"}
    assert names("claude_code_only") == {"审阅"}
    assert names("antigravity") == {"通用排版", "绘图"}
    assert names("antigravity_only") == {"绘图"}
    assert names("other") == {"普通流程"}
    assert desk.call("assets", q={"skill_scope": "unknown"})["status"] == 422
    query = {"q": "排版", "facet": ["skill_code"], "skill_scope": "claude_code", "limit": 1}
    first = read(desk, "assets", q=query)
    assert first["total"] == 2 and first["next_cursor"]
    query["cursor"] = first["next_cursor"]
    second = read(desk, "assets", q=query)
    assert second["total"] == 2 and second["next_cursor"] is None
    assert {row["name"]: row["skill_scope"] for row in first["items"] + second["items"]} == {
        "通用排版": "通用", "双端排版": "Codex、Claude Code",
    }
    assert desk.call("assets", q={**query, "skill_scope": "codex"})["status"] == 422


def test_skill_reference_is_metadata_only(desk, runtime, tmp_path):
    source = tmp_path / "SKILL.md"
    source.write_text("仅原件中可见的操作步骤", encoding="utf-8")
    linked = runtime.assets.import_file(
        source, name="字体搭配", description="设计科普图表", asset_type=AssetType.AGENT_WORKFLOW,
        import_mode=ImportMode.REFERENCE, tags=["Skill", "Codex 专用"],
    )
    path = {"asset_id": linked.asset.id}
    version = {"version_id": linked.version.id}
    tile = read(desk, "assets", q={"q": "科普", "skill_scope": "codex"})["items"][0]
    detail = read(desk, "asset", path=path)
    state = read(desk, "asset_source", path={**path, **version})
    assert state["state"] == "ok" and state["can_folder"] and not state["can_open"]
    assert not state["archived_copy"]
    assert detail["description"] == "设计科普图表"
    assert tile["skill_scope"] == detail["skill_scope"] == "Codex 专用"
    assert tile["skill_intro"] == detail["skill_intro"] == "设计科普图表"
    assert tile["preview"] == detail["preview"] == "none"
    assert read(desk, "versions", path=path)["items"][0]["preview"] == "none"
    assert read(desk, "reference", path=path, q=version)["text"].endswith(linked.version.id)
    payload = json.dumps([tile, detail, state], ensure_ascii=False)
    assert "仅原件" not in payload and "SKILL.md" not in payload and "source_location" not in payload
    for op in ("preview", "thumbnail"):
        assert desk.call(op, path=path, q=version)["status"] == 415
    updated = read(desk, "edit_asset", path=path, rev=detail["rev"], body={"remove_tags": ["Skill"]})
    assert updated["skill_scope"] is None
    assert desk.call("preview", path=path, q=version)["status"] == 415


def test_skill_intro_uses_only_safe_metadata_and_follows_edits(desk, runtime):
    item = runtime.assets.import_bytes(
        b"do not display skill code", name="template-maker", asset_type=AssetType.AGENT_WORKFLOW,
        description="制作可复用模板\n这行是详细说明。", tags=["Skill", "通用"],
        usage_instructions="单独的使用说明",
    ).asset

    def card():
        return read(desk, "assets", q={"skill_scope": "skills"})["items"][0]

    start = card()
    assert start["skill_intro"] == "制作可复用模板"
    assert not {"description", "_intro_source", "usage_instructions"} & start.keys()
    assert "详细说明" not in str(start) and "单独的使用说明" not in str(start)
    runtime.assets.update_metadata(item.id, description="制作演示文稿。含版式和配色。")
    assert card()["skill_intro"] == "制作演示文稿"
    runtime.assets.update_metadata(item.id, description="公开部分。\n本地 C:\\private-dir\\sample.md")
    assert card()["skill_intro"] is None
    runtime.assets.update_metadata(item.id, description="")
    assert card()["skill_intro"] is None
    runtime.assets.update_metadata(item.id, description="文档" * 100)
    assert len(card()["skill_intro"]) == 64


def test_old_skill_edition_has_no_preview_after_replacing_the_source():
    from app.workbench.assets import preview_kind

    current = {"source_location": "new.py", "facet": "skill_code", "asset_type": "agent_workflow"}
    assert preview_kind(current, {"storage_uri": "file:///x/SKILL.md"}) == "none"
    assert preview_kind(current, {"storage_uri": "file:///x/%53kill%2Emd?old=1"}) == "none"
    assert preview_kind(current, {"storage_uri": "file://[invalid"}) == "none"
    assert preview_kind(current, {"storage_uri": "file:///x/new.py"}) == "excerpt"


def test_script_keeps_excerpt_without_skill_badge(desk, runtime):
    script = runtime.assets.import_bytes(
        b"print(42)", name="skill.py", asset_type=AssetType.SCRIPT, tags=["Skill", "Codex 专用"]
    )
    page = read(desk, "assets", q={"facet": ["skill_code"]})
    assert page["total"] == 1 and page["items"][0]["skill_scope"] is None
    assert page["items"][0]["skill_intro"] is None
    assert read(desk, "assets", q={"skill_scope": "codex"})["total"] == 0
    assert read(desk, "assets", q={"skill_scope": "other"})["total"] == 1
    preview = read(desk, "preview", path={"asset_id": script.asset.id}, q={"version_id": script.version.id})
    assert preview["text"] == "print(42)"
