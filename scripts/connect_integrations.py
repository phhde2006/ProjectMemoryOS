"""Project Memory OS 外部集成安全接入与连通验证脚本（Antigravity / Notion / GitHub）。

安全原则：
- 所有密钥/Token 仅经由隐藏终端输入（getpass）或经用户显式参数确认的本机授权源导入 Windows DPAPI 加密库。
- 绝不在终端、日志、YAML 或数据库打印任何明文密钥。
- 支持一键验证 Notion API 连通性并执行增量同步，以及同步公开/授权私有 GitHub 仓库（严格只读、绝不执行外部代码）。
"""

from __future__ import annotations

import argparse
import getpass
import json
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import httpx  # noqa: E402

from app.core.container import MemoryOSRuntime  # noqa: E402
from app.notion.schemas import NotionEntityType  # noqa: E402


def _ensure_utf8() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass


def _verify_github_token(token: str) -> dict[str, str]:
    with httpx.Client(timeout=15.0) as client:
        resp = client.get(
            "https://api.github.com/user",
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token.strip()}",
                "User-Agent": "ProjectMemoryOS/1.0",
            },
        )
    if resp.status_code != 200:
        raise RuntimeError(f"GitHub Token 校验失败 (HTTP {resp.status_code})")
    data = resp.json()
    return {"login": str(data.get("login", "")), "name": str(data.get("name") or "")}


def _verify_notion_token(token: str) -> dict[str, str]:
    with httpx.Client(timeout=15.0) as client:
        resp = client.get(
            "https://api.notion.com/v1/users/me",
            headers={
                "Authorization": f"Bearer {token.strip()}",
                "Notion-Version": "2022-06-28",
            },
        )
    if resp.status_code != 200:
        raise RuntimeError(f"Notion Integration Token 校验失败 (HTTP {resp.status_code})")
    data = resp.json()
    return {"name": str(data.get("name") or ""), "type": str(data.get("type") or "")}


def main() -> int:
    _ensure_utf8()
    parser = argparse.ArgumentParser(
        description="安全配置并实测验证 Project Memory OS 的 GitHub 与 Notion 集成（凭据仅存 Windows DPAPI）"
    )
    parser.add_argument("--status", action="store_true", help="查看当前集成脱敏状态与已登记数据源")
    parser.add_argument(
        "--github-interactive",
        action="store_true",
        help="通过隐藏输入录入 GitHub 最小只读 PAT 并加密写入 Windows DPAPI",
    )
    parser.add_argument(
        "--github-from-gh",
        action="store_true",
        help="经用户显式授权，从本机已登录 gh CLI 导入 Token 至 Windows DPAPI（零明文输出）",
    )
    parser.add_argument(
        "--skip-remote-check",
        action="store_true",
        help="离线模式：跳过立即联网校验 Token，仅安全加密写入 Windows DPAPI",
    )
    parser.add_argument(
        "--link-projects",
        action="store_true",
        help="同步 GitHub 仓库后，自动在本地项目库（projects）中幂等建档并关联",
    )
    parser.add_argument(
        "--sync-github",
        nargs="*",
        default=None,
        help="登记并只读同步指定 GitHub 仓库（格式 owner/repo；留空则同步已注册的 GitHub 源）",
    )
    parser.add_argument(
        "--analysis-level",
        type=int,
        default=2,
        choices=[1, 2, 3],
        help="GitHub 选择性分析层级（默认 2：元数据+README+关键工程文件清单）",
    )
    parser.add_argument(
        "--notion-interactive",
        action="store_true",
        help="通过隐藏输入录入 Notion Internal Integration Token（ntn_...）至 DPAPI 并可选立即全量同步",
    )
    parser.add_argument(
        "--notion-parent-page-id",
        type=str,
        default=None,
        help="可选：指定 Notion 根页面 ID 用于建库/登记",
    )
    parser.add_argument(
        "--sync-notion",
        action="store_true",
        help="执行 Notion 六库云端镜像同步（需已配置 Notion Token 并将页面 Connect 给该集成）",
    )
    args = parser.parse_args()

    with MemoryOSRuntime.from_root(PROJECT_ROOT, start_jobs=False) as rt:
        # 1. GitHub 凭据录入
        if args.github_interactive:
            token = getpass.getpass("请输入 GitHub 只读 Token（输入不回显）: ").strip()
            if not token:
                print("[取消] 未输入 Token。")
                return 1
            if not args.skip_remote_check:
                info = _verify_github_token(token)
                who = f"账号：{info['login']}"
            else:
                who = "已跳过在线校验"
            rt.credentials.set_credential("github", token)
            st = rt.credentials.get_status("github")
            print(f"[OK] GitHub 凭据已加密保存至 Windows DPAPI（{who}，预览：{st['masked_preview']}）")

        elif args.github_from_gh:
            proc = subprocess.run(
                ["gh", "auth", "token"],
                capture_output=True,
                text=True,
                check=False,
            )
            token = (proc.stdout or "").strip()
            if proc.returncode != 0 or not token:
                print("[错误] 无法从 gh CLI 获取已登录凭据，请先执行 gh auth login 或使用 --github-interactive。")
                return 1
            if not args.skip_remote_check:
                info = _verify_github_token(token)
                who = f"账号：{info['login']}"
            else:
                who = "已跳过在线校验"
            rt.credentials.set_credential("github", token)
            st = rt.credentials.get_status("github")
            print(f"[OK] 已按用户显式授权导入 gh 凭据至 Windows DPAPI（{who}，预览：{st['masked_preview']}）")

        # 2. GitHub 仓库登记与只读同步
        if args.sync_github is not None:
            from app.core.models import ProjectOrigin

            targets = list(args.sync_github)
            if not targets:
                targets = [
                    s.source_location
                    for s in rt.sources.list_sources(enabled_only=True)
                    if s.source_type.value == "github_repo"
                ]
            ok_cnt = 0
            fail_cnt = 0
            for full_name in targets:
                rt.sources.register_github_source(full_name, actor="cli_connect")
                if args.skip_remote_check:
                    print(f"  [GitHub 已登记源] {full_name}（离线登记，待网络恢复后同步）")
                    continue
                try:
                    res = rt.github.sync_repository(
                        full_name,
                        analysis_level=args.analysis_level,
                        actor="cli_connect",
                    )
                    ok_cnt += 1
                    linked_proj_id = res.repo.local_project_id
                    if args.link_projects and not linked_proj_id:
                        existing_proj = rt.projects.get_project_by_name(res.repo.full_name)
                        if existing_proj is None:
                            tech = [res.repo.language] if res.repo.language else []
                            proj = rt.projects.create_project(
                                name=res.repo.full_name,
                                description=res.repo.description or f"GitHub 仓库 {res.repo.full_name}（{res.repo.html_url}）",
                                project_type="github_repository",
                                tech_stack=tech,
                                origin=ProjectOrigin.GITHUB,
                                actor="cli_connect",
                            )
                            linked_proj_id = proj.id
                        else:
                            linked_proj_id = existing_proj.id
                        rt.db.write_transaction(
                            lambda conn, pid=linked_proj_id, rid=res.repo.id: conn.execute(
                                "UPDATE github_repositories SET local_project_id = ? WHERE id = ?",
                                (pid, rid),
                            )
                        )
                    print(
                        f"  [GitHub OK] {res.repo.full_name} (ID={res.repo.github_repo_id}, "
                        f"private={res.repo.is_private}, lang={res.repo.language or 'N/A'}, "
                        f"tier={res.repo.verification_tier.value}, skipped={res.skipped_unchanged})"
                    )
                except Exception as exc:  # noqa: BLE001
                    fail_cnt += 1
                    print(f"  [GitHub 失败] {full_name}: {exc}")
            if not args.skip_remote_check:
                print(f"[汇总] GitHub 同步完成：成功 {ok_cnt} 个，失败 {fail_cnt} 个")
                if fail_cnt > 0 and ok_cnt == 0:
                    return 2

        # 3. Notion 凭据录入与同步
        if args.notion_interactive:
            token = getpass.getpass("请输入 Notion Internal Integration Token（ntn_...，输入不回显）: ").strip()
            if not token:
                print("[取消] 未输入 Token。")
                return 1
            info = _verify_notion_token(token)
            rt.credentials.set_credential("notion", token)
            st = rt.credentials.get_status("notion")
            print(f"[OK] Notion 集成认证通过（{info['name']} / {info['type']}），已加密保存至 DPAPI（预览：{st['masked_preview']}）")

        if args.sync_notion:
            dbs = rt.notion_sync.get_registered_databases()
            if len(dbs) < len(NotionEntityType):
                if not args.notion_parent_page_id:
                    print("[提示] Notion 六库尚未全部登记，请传入 --notion-parent-page-id。")
                    return 2
                rt.notion_sync.setup_databases(parent_page_id=args.notion_parent_page_id)
            report = rt.notion_sync.sync_all(full_sync=False, actor="cli_connect")
            print("[OK] Notion 同步完成：")
            print(json.dumps(report.model_dump(), ensure_ascii=False, indent=2))

        # 4. 默认或 --status 输出脱敏总览
        if args.status or not (
            args.github_interactive
            or args.github_from_gh
            or args.sync_github is not None
            or args.notion_interactive
            or args.sync_notion
        ):
            summary = {
                "credentials": {
                    k: rt.credentials.get_status(k)
                    for k in ("github", "notion", "openai", "gemini", "local_api")
                },
                "notion_sync_summary": rt.notion_sync.get_sync_summary(),
                "github_repos_synced": [
                    {
                        "full_name": r.full_name,
                        "github_repo_id": r.github_repo_id,
                        "is_private": r.is_private,
                        "language": r.language,
                        "verification_tier": r.verification_tier.value,
                    }
                    for r in rt.github.list_repositories()
                ],
                "registered_sources_count": len(rt.sources.list_sources()),
            }
            print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
