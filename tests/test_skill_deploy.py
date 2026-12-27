"""通过官方 MCP 内存传输测试部署，目标均为临时模拟的用户目录。"""
import shutil
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.workbench.api import Host
from app.workbench import skill_deploy as deploy
from app.workbench.skill_sources import prepare_skills, tree_digest

@pytest.fixture
def sample(tmp_path, runtime, monkeypatch):
    home = tmp_path / "模拟用户"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    src = tmp_path / "排版助手"
    src.mkdir()
    (src / "SKILL.md").write_text("---\nname: doc-review\ndescription: 核对排版规范并给出修改建议\n---\n不执行示例。\n", encoding="utf8")
    (src / "scripts").mkdir()
    (src / "scripts" / "example.py").write_text("raise RuntimeError('cannot execute')", encoding="utf8")
    item, = prepare_skills(src, tmp_path / "preview")
    return item, src, home


def ready():
    return True


@pytest.mark.parametrize("target", deploy.ROOTS)
def test_real_mcp_one_time_install_and_reference(sample, runtime, target):
    candidate, src, home = sample
    before = tree_digest(src)
    dest = home / deploy.ROOTS[target] / candidate.name
    assert deploy.target_info(candidate, target)["state"] == "new"
    assert not list(home.iterdir())
    suggestion = deploy.request_intro(runtime, candidate, "local", ready)
    assert "排版" in suggestion
    choice = deploy.InstallChoice("local", suggestion, (target,))
    receipt = deploy.request_install(runtime, candidate, choice, ready)
    assert receipt["linked"] and receipt["installed"]
    assert tree_digest(dest) == candidate.digest == tree_digest(src) == before
    assert deploy.target_info(candidate, target)["state"] == "same"
    asset = runtime.assets.get_asset(receipt["asset_id"])
    assert asset.name == candidate.name and asset.description.startswith(suggestion + "\n")
    assert not asset.storage_location and Path(asset.source_location) == dest / "SKILL.md"
    desk = Host(runtime, debug_errors=True)
    desk.call("open_session", body={"protocol":1, "build":"qa"})
    rows = desk.call("assets", q={"scope":"all", "skill_scope":target + "_only"})
    assert rows["data"]["items"][0]["skill_intro"] == suggestion
    repeat = deploy.request_install(runtime, candidate, choice, ready)
    assert repeat["asset_id"] == asset.id and not repeat["installed"] and not repeat["linked"]
    assert runtime.db.query_one("SELECT COUNT(*) AS n FROM assets")["n"] == 1


def test_existing_source_is_only_linked_and_never_overwritten(sample, runtime):
    candidate, _, home = sample
    dest = home / deploy.ROOTS["codex"] / candidate.name
    shutil.copytree(candidate.directory, dest)
    choice = deploy.InstallChoice("local", "整理文档", ("codex",))
    receipt = deploy.request_install(runtime, candidate, choice, ready)
    assert receipt["linked"] and not receipt["installed"]
    edited = dest / "scripts/example.py"
    edited.write_text("new material", encoding="utf8")
    assert deploy.target_info(candidate, "codex")["state"] == "conflict"
    with pytest.raises(deploy.DeployError, match="保留原文件"):
        deploy.request_install(runtime, candidate, choice, ready)
    assert edited.read_text(encoding="utf8") == "new material"


def test_failed_registration_rolls_back_own_files_only(sample, runtime, monkeypatch):
    candidate, src, home = sample
    root = home / deploy.ROOTS["claude_code"]
    root.mkdir(parents=True)
    (root / "kept.txt").write_bytes(b"keep")
    monkeypatch.setattr(runtime.assets, "import_file", Mock(side_effect=RuntimeError("not for UI")))
    with pytest.raises(deploy.DeployError, match="目录权限") as err:
        deploy.request_install(runtime, candidate, deploy.InstallChoice("local", "文字规范"), ready)
    assert "not for UI" not in str(err.value)
    assert tree_digest(src) == candidate.digest
    assert list(root.iterdir()) == [root / "kept.txt"]
    assert not any((home / base / candidate.name).exists() for base in deploy.ROOTS.values())


def test_no_install_on_expiry_or_edit(sample, runtime):
    item, _, home = sample
    for choice, active in (
        (deploy.InstallChoice("local", "短句"), lambda:False),
        (deploy.InstallChoice("bad/../cmd", "不写入"), ready),
        (deploy.InstallChoice("local", "超" * 29), ready),
        (deploy.InstallChoice("local", "多行\n文本"), ready),
    ):
        with pytest.raises(deploy.DeployError):
            deploy.request_install(runtime, item, choice, active)
    (item.directory / "scripts/example.py").write_bytes(b"different")
    with pytest.raises(deploy.DeployError, match="变化"):
        deploy.request_install(runtime, item, deploy.InstallChoice("local", "短句"), ready)
    assert not list(home.iterdir())


def test_selected_generator_receives_only_confirmed_name_and_description(sample, runtime, monkeypatch):
    item, _, _ = sample
    generate = Mock(return_value="给文档排版")
    monkeypatch.setattr(deploy, "generate_intro", generate)
    monkeypatch.setattr(deploy, "intro_options", lambda:[dict(id="codex",available=True,external=True)])
    with pytest.raises(deploy.DeployError):
        deploy.request_intro(runtime, item, "x", ready)
    with pytest.raises(deploy.DeployError):
        deploy.request_intro(runtime, item, "codex", lambda:False)
    generate.assert_not_called()
    assert deploy.request_intro(runtime, item, "codex", ready) == "给文档排版"
    generate.assert_called_once_with("codex", item.name, item.description)


def test_universal_three_installs_one_card_and_repeat(sample, runtime):
    item, _, home = sample
    roots = {key: home / base / item.name for key, base in deploy.ROOTS.items()}
    shutil.copytree(item.directory, roots["claude_code"])
    original = roots["claude_code"].stat()
    choice = deploy.InstallChoice("local", "文档排版")
    receipt = deploy.request_install(runtime, item, choice, ready)
    assert set(receipt["targets"]) == set(roots)
    assert set(receipt["created"]) == {"codex", "antigravity"}
    assert all(tree_digest(p) == item.digest for p in roots.values())
    assert roots["claude_code"].stat().st_ino == original.st_ino
    repeat = deploy.request_install(runtime, item, choice, ready)
    assert repeat["asset_id"] == receipt["asset_id"] and not repeat["installed"]
    assert runtime.db.query_one("SELECT count(*) FROM assets")[0] == 1
    assert {t.tag for t in runtime.assets.get_tags(receipt["asset_id"])} == {"Skill", "通用"}
    assert all(name in runtime.assets.get_asset(receipt["asset_id"]).usage_instructions
               for name in ("Codex", "Claude Code", "Antigravity"))


def test_same_name_conflict_in_last_target_prevents_every_write(sample, runtime):
    item, _, home = sample
    dest = home / deploy.ROOTS["antigravity"] / item.name
    dest.mkdir(parents=True)
    (dest / "SKILL.md").write_bytes(b"kept")
    with pytest.raises(deploy.DeployError, match="Antigravity"):
        deploy.request_install(runtime, item, deploy.InstallChoice("local", "不可覆盖"), ready)
    assert (dest / "SKILL.md").read_bytes() == b"kept"
    assert not (home / ".codex").exists() and not (home / ".claude").exists()
    assert runtime.db.query_one("SELECT count(*) FROM assets")[0] == 0


def test_scopes_and_agent_are_independent(sample, runtime, monkeypatch):
    item, src, home = sample
    doc = src / "SKILL.md"
    doc.write_text(doc.read_text(encoding="utf8").replace("description:", "harnesses: [claude_code, antigravity]\ndescription:"), encoding="utf8")
    item, = prepare_skills(src, src.parent / "new")
    policy = deploy.deployment_scope(item, runtime)
    assert policy["locked"] and policy["keys"] == ("claude_code", "antigravity")
    with pytest.raises(deploy.DeployError):
        deploy.request_install(runtime, item, deploy.InstallChoice("local", "禁止拓宽"), ready)
    assert not list(home.iterdir())
    monkeypatch.setattr(deploy, "deployment_agents", lambda: [{"id": "codex", "available": True}])
    async def call(agent, install, active):
        assert agent == "codex" and active()
        return install()
    monkeypatch.setattr(deploy, "run_with_agent", call)
    receipt = deploy.request_install(runtime, item, deploy.InstallChoice("codex", "受限技能", policy["keys"]), ready)
    assert set(receipt["created"]) == {"claude_code", "antigravity"}
    assert not (home / ".codex").exists()
    assert {t.tag for t in runtime.assets.get_tags(receipt["asset_id"])} == {"Skill", "Claude Code", "Antigravity"}


@pytest.mark.parametrize("conflict", ["通用", "Codex 专用", "Claude Code"])
def test_contradictory_old_tags_cannot_widen_deployment(sample, runtime, conflict):
    item, _, home = sample
    saved = deploy.request_install(runtime, item, deploy.InstallChoice("local", "专用工具", ("antigravity",)), ready)
    runtime.assets.add_tags(saved["asset_id"], [conflict], actor="test")
    policy = deploy.deployment_scope(item, runtime)
    assert policy["locked"] and not policy["keys"] and "冲突" in policy["reason"]
    with pytest.raises(deploy.DeployError, match="冲突"):
        deploy.request_install(runtime, item, deploy.InstallChoice("local", "核对范围"), ready)
    assert not (home / ".codex").exists() and not (home / ".claude").exists()


def test_old_lightbox_exclusive_cannot_be_widened_by_new_source(sample, runtime):
    item, _, home = sample
    saved = deploy.request_install(runtime, item, deploy.InstallChoice("local", "专用工具", ("antigravity",)), ready)
    assert deploy.deployment_scope(item, runtime)["keys"] == ("antigravity",)
    with pytest.raises(deploy.DeployError, match="灯箱"):
        deploy.request_install(runtime, item, deploy.InstallChoice("local", "专用工具"), ready)
    assert not (home / ".codex").exists() and not (home / ".claude").exists()
    assert saved["created"] == ["antigravity"]


def test_second_rename_failure_rolls_back_first_and_preserves_other_copy(sample, runtime, monkeypatch):
    item, _, home = sample
    reused = home / deploy.ROOTS["antigravity"] / item.name
    shutil.copytree(item.directory, reused)
    rename = Path.rename
    def fail_on_second(self, target):
        if target == home / deploy.ROOTS["claude_code"] / item.name:
            raise PermissionError("private path")
        return rename(self, target)
    monkeypatch.setattr(Path, "rename", fail_on_second)
    with pytest.raises(deploy.DeployError, match="目录权限"):
        deploy.request_install(runtime, item, deploy.InstallChoice("local", "整批回滚"), ready)
    assert tree_digest(reused) == item.digest
    assert not (home / deploy.ROOTS["codex"] / item.name).exists()
    assert runtime.db.query_one("SELECT count(*) FROM assets")[0] == 0


@pytest.mark.parametrize("targets", [(), ("other",), ("codex", "codex"), ("../",)])
def test_invalid_scope_never_creates_directories(sample, runtime, targets):
    item, _, home = sample
    with pytest.raises(deploy.DeployError):
        deploy.request_install(runtime, item, deploy.InstallChoice("local", "范围校验", targets), ready)
    assert not list(home.iterdir())
