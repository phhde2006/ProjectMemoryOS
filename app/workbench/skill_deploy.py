"""本地灯箱的单次技能部署。网页和外部只读 MCP 都拿不到安装路径或写入工具。"""
from __future__ import annotations

import asyncio
from contextlib import ExitStack
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import shutil
import tempfile
from typing import Any, Callable

from app.core.models import AssetType, ImportMode
from app.security.egress import EgressDestination, check_egress
from app.workbench.assets import _HARNESSES, _skill_info
from app.workbench.catalog import PUBLIC
from app.workbench.skill_agents import deployment_agents, run_with_agent
from app.workbench.skill_scope import deployment_scope as _declared_scope
from app.workbench.common import safe
from app.workbench.skill_intro import SkillIntroError, generate_intro, intro_options
from app.workbench.skill_sources import SkillCandidate, SkillSourceError, _local, read_skill_document, tree_digest

# Codex 独立目录只被本机 Codex 发现，避免写入多工具共享的 .agents。
ROOTS = {"codex": ".codex/skills", "claude_code": ".claude/skills", "antigravity": ".gemini/config/skills"}
_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_CONFLICT = "目标已有不同内容，已保留原文件。请先检查同名技能。"
_CHANGED = "预览后文件发生变化，请重新选择来源。"


class DeployError(ValueError):
    """不携带路径、原件内容或外部进程输出的操作提示。"""


@dataclass(frozen=True)
class InstallChoice:
    agent: str
    intro: str
    targets: tuple[str, ...] = tuple(ROOTS)


def _location(skill: SkillCandidate, key: str, *, create=False) -> Path:
    if key not in ROOTS or len(skill.name) > 64 or not _NAME.fullmatch(skill.name):
        raise DeployError("请选择有效的安装目标和技能。")
    base = Path.home() / ROOTS[key]
    return (_local(base, create=True) if create else base) / skill.name


def _check_parent(dest: Path):
    # 某些电脑仅安装了其中一种工具。查看预览不在磁盘创建其余工具目录。
    root = dest.parent
    while not os.path.lexists(root) and root != root.parent:
        root = root.parent
    _local(root)


def target_info(skill: SkillCandidate, key: str) -> dict:
    dest = _location(skill, key)
    state = "new"
    try:
        _check_parent(dest)
        if os.path.lexists(dest):
            state = "same" if tree_digest(dest) == skill.digest else "conflict"
    except (SkillSourceError, OSError):
        state = "conflict"
    return dict(key=key, label=_HARNESSES[key], state=state, path="~/" + ROOTS[key] + "/" + skill.name)


def _screen(rt, *texts: str, outbound=False):
    dest = EgressDestination.CLOUD_LLM if outbound else EgressDestination.MCP_AGENT
    if (not check_egress(rt.screener, destination=dest, texts=texts).allowed
            or any(safe(rt, value) != value for value in texts)):
        raise DeployError("名称或说明包含敏感信息，已停止操作。请检查来源。")


def _check_snapshot(skill: SkillCandidate, active: Callable[[], bool]):
    if not active():
        raise DeployError("本次操作已取消。")
    if tree_digest(skill.directory) != skill.digest:
        raise DeployError(_CHANGED)


def _registered(rt, digest):
    # 同一份 SKILL.md 可在多端出现，灯箱只保存一张卡。不要把同名的其他技能当成同一件。
    rows = rt.db.query_all(
        f"""SELECT a.id,a.asset_type,t.tag,t.category FROM assets a
            JOIN asset_tags t ON t.asset_id=a.id
            WHERE {PUBLIC} AND a.asset_type='agent_workflow' AND a.content_hash=?
            AND t.category='general' ORDER BY a.id""", (digest,)
    )
    by_id = {}
    for row in rows:
        by_id.setdefault(row["id"], []).append(row)
    for asset_id, tags in by_id.items():
        label, scopes = _skill_info(tags[0], tags)
        if not label:
            continue
        exclusive = {t["tag"].strip().casefold() for t in tags if t["tag"].strip().endswith("专用")}
        keys = set(scopes).intersection(ROOTS)
        # 无范围标注时沿用技能声明。含相互冲突的专用标注时，不能降级成通用技能。
        if exclusive and (len(exclusive) != 1 or label.casefold() not in exclusive):
            keys = set()
        elif not keys:
            keys = set(ROOTS)
        yield asset_id, label, keys


def deployment_scope(skill: SkillCandidate, rt=None) -> dict:
    """已登记的专用限制与快照声明取交集，切换执行器不会扩大范围。"""
    try:
        document = read_skill_document(skill.directory)
    except (OSError, SkillSourceError):
        return dict(keys=(), locked=True, reason="无法核对技能说明，请重新选择来源。")
    policy = _declared_scope(skill, document=document)
    if rt is None or not policy["keys"]:
        return policy
    allowed = set(policy["keys"])
    digest = hashlib.sha256(document).hexdigest()
    for _, _, keys in _registered(rt, digest):
        allowed.intersection_update(keys)
    if not allowed:
        return dict(keys=(), locked=True, reason="灯箱登记与技能声明的适用范围冲突，请先核对。")
    if allowed != set(policy["keys"]):
        keys = tuple(k for k in ROOTS if k in allowed)
        return dict(keys=keys, locked=True, reason="依照灯箱登记，仅适用于 " + "、".join(_HARNESSES[k] for k in keys))
    return policy


def _register(rt, skill: SkillCandidate, choice: InstallChoice, paths, active) -> dict:
    doc = paths[choice.targets[0]] / "SKILL.md"
    digest = hashlib.sha256(read_skill_document(doc.parent)).hexdigest()
    labels = [_HARNESSES[k] for k in choice.targets]
    tags = ["通用"] if len(labels) == len(ROOTS) else ([labels[0] + " 专用"] if len(labels) == 1 else labels)
    actor = "desktop:skill-install:" + choice.agent

    def apply(conn):
        if not active():
            raise DeployError("会话已结束，本次部署已取消。")
        existing = None
        for path in paths.values():
            row = conn.execute(
                "SELECT id,content_hash,asset_type,security_classification FROM assets "
                "WHERE source_location=? COLLATE NOCASE", (str(path / "SKILL.md"),)
            ).fetchone()
            if row:
                if (row["content_hash"] != digest or row["asset_type"] != "agent_workflow"
                        or row["security_classification"] not in ("public", "internal")):
                    raise DeployError("灯箱里已有此路径的其他版本，请先核对原件。")
                existing = existing or row["id"]
        previous = list(_registered(rt, digest))
        for _, _, keys in previous:
            if not set(choice.targets).issubset(keys):
                raise DeployError("灯箱的适用范围已经变化，请重新预览。")
        if previous:
            return dict(asset_id=previous[0][0], linked=False)
        if existing:
            rt.assets.add_tags(existing, ["Skill", *tags], actor=actor)
            return dict(asset_id=existing, linked=True)
        result = rt.assets.import_file(
            doc, name=skill.name, asset_type=AssetType.AGENT_WORKFLOW,
            description=choice.intro + "\n" + skill.description, import_mode=ImportMode.REFERENCE,
            tags=["Skill", *tags], usage_instructions="已部署到 " + "、".join(labels) + "。使用前请检查技能说明及所需依赖。",
            change_description="从灯箱部署后关联本机技能", actor=actor,
        )
        if result.stored_in_cas or result.asset.content_hash != digest or not active():
            raise DeployError(_CHANGED)
        return dict(asset_id=result.asset.id, linked=True)

    return rt.db.atomic(apply)


def _preflight(rt, skill, choice, active):
    if (not isinstance(choice.intro, str) or not 1 <= len(choice.intro.strip()) <= 28
            or choice.intro != choice.intro.strip() or not choice.intro.isprintable()):
        raise DeployError("请填写一行 1 到 28 个字符的简介。")
    if not choice.targets or choice.targets != tuple(key for key in ROOTS if key in choice.targets):
        raise DeployError("请核对需要部署的适用工具。")
    _screen(rt, skill.name, skill.description, choice.intro)
    _check_snapshot(skill, active)
    scope = deployment_scope(skill, rt)
    if not set(choice.targets).issubset(scope["keys"]) or (scope["locked"] and choice.targets != scope["keys"]):
        raise DeployError(scope["reason"] or "请核对技能适用范围。")
    states = {key: target_info(skill, key)["state"] for key in choice.targets}
    conflicts = [_HARNESSES[k] for k, state in states.items() if state == "conflict"]
    if conflicts:
        raise DeployError("、".join(conflicts) + " " + _CONFLICT)
    return states


def _install(rt, skill: SkillCandidate, choice: InstallChoice, active) -> dict:
    # 在 Agent 真正调用工具的时刻重新核对。先完成整批暂存，再逐端发布，最后只登记一次。
    states = _preflight(rt, skill, choice, active)
    paths, stages, published = {}, {}, {}
    try:
        with ExitStack() as temps:
            for key, state in states.items():
                dest = paths[key] = _location(skill, key, create=True)
                if state == "same":
                    continue
                work = temps.enter_context(tempfile.TemporaryDirectory(prefix=".pmos-stage-", dir=dest.parent))
                stage = stages[key] = Path(work) / skill.name
                shutil.copytree(skill.directory, stage, symlinks=True, copy_function=shutil.copyfile)
                if tree_digest(stage) != skill.digest:
                    raise DeployError(_CHANGED)
            _check_snapshot(skill, active)
            for key, stage in stages.items():
                dest = paths[key]
                _check_parent(dest)
                if not active():
                    raise DeployError("本次部署已取消。")
                if os.path.lexists(dest):
                    raise DeployError(_CONFLICT)
                original = stage.stat()
                stage.rename(dest)
                published[dest] = original
        if any(tree_digest(path) != skill.digest for path in paths.values()):
            raise DeployError(_CHANGED)
        result = _register(rt, skill, choice, paths, active)
    except Exception:
        # 只回收本次创建且内容仍完全相同的目录，不碰复用项和用户在此期间修改的文件。
        preserved = []
        for dest, original in reversed(published.items()):
            try:
                _check_parent(dest)
                if os.path.lexists(dest):
                    if not os.path.samestat(original, dest.lstat()) or tree_digest(dest) != skill.digest:
                        preserved.append(dest)
                        continue
                    shutil.rmtree(dest)
            except (SkillSourceError, OSError):
                preserved.append(dest)
        if preserved:
            raise DeployError("部署中断，有文件被修改或占用，已保留。请重新预览核对各工具状态。") from None
        raise
    return dict(installed=bool(stages), targets=list(paths), created=list(stages), **result)


async def _tool_call(name: str, description: str, execute: Callable[[], dict], *, write=False, external=False) -> dict:
    """仅原生窗口确认后创建一次内存 MCP 会话。该工具没有可由调用方替换的参数。"""
    from mcp.server.fastmcp import FastMCP
    from mcp.shared.memory import create_connected_server_and_client_session
    from mcp.types import ToolAnnotations

    # 避免 SDK 在没有根日志处理器的桌面宿主中打开全局 INFO 请求日志。
    app = FastMCP("Project Memory OS · 灯箱", log_level="WARNING")
    used = False
    result = None

    @app.tool(name=name, description=description, structured_output=True, annotations=ToolAnnotations(
        readOnlyHint=not write, destructiveHint=False, idempotentHint=not external, openWorldHint=external,
    ))
    async def run() -> dict[str, Any]:
        nonlocal used
        if used:
            return {"error": "本次授权已使用。"}
        used = True
        try:
            return {"value": execute()}
        except (SkillSourceError, SkillIntroError, DeployError) as error:
            return {"error": str(error)}
        except Exception:
            return {"error": "未完成操作，请检查目录权限、磁盘空间及灯箱登记状态。"}

    async with create_connected_server_and_client_session(app) as client:
        result = await client.call_tool(name, {})
    if result.isError or not isinstance(result.structuredContent, dict):
        raise DeployError("本机 MCP 工具没有返回有效结果，请检查灯箱。")
    response = result.structuredContent
    if "error" in response:
        raise DeployError(response["error"])
    return response["value"]


def request_install(rt, skill: SkillCandidate, choice: InstallChoice, active: Callable[[], bool]) -> dict:
    if not any(item["id"] == choice.agent and item["available"] for item in deployment_agents()):
        raise DeployError("所选部署 Agent 当前不可用，请重新选择。")
    _preflight(rt, skill, choice, active)

    def deploy():
        return _install(rt, skill, choice, active)

    if choice.agent == "local":
        return asyncio.run(_tool_call(
            "pmos_deploy_confirmed", "将已确认的快照部署到全部适用工具，按内容在灯箱登记一次。", deploy, write=True,
        ))
    try:
        return asyncio.run(run_with_agent(choice.agent, deploy, active))
    except (SkillSourceError, SkillIntroError, DeployError):
        raise
    except Exception:
        raise DeployError("未能完成本次 MCP 部署，请重新预览核对各工具状态。") from None


def request_intro(rt, skill: SkillCandidate, provider: str, active: Callable[[], bool]) -> str:
    option = next((p for p in intro_options() if p["id"] == provider and p["available"]), None)
    if not option:
        raise DeployError("所选生成工具当前不可用，请检查安装或选择本地提炼。")

    def generate():
        _check_snapshot(skill, active)
        _screen(rt, skill.name, skill.description, outbound=option["external"])
        intro = generate_intro(provider, skill.name, skill.description[:480])
        _screen(rt, intro)
        return {"intro": intro}

    result = asyncio.run(_tool_call(
        "pmos_describe_skill_" + provider, "为已确认的技能名称与说明生成一行简介。",
        generate, external=option["external"],
    ))
    return result["intro"]
