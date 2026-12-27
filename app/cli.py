"""Project Memory OS 统一命令行入口（用于 pyproject.toml `[project.scripts]` 打包分发）。"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Sequence

from app import __version__
from app.core.config import get_frozen_runtime_root, is_frozen_bundle, suggest_default_data_dir
from app.core.container import MemoryOSRuntime
from app.core.models import SearchQuery


def resolve_project_root() -> Path:
    """按优先级解析 Project Memory OS 项目根目录（兼容源码模式、安装版与便携版）。"""
    if is_frozen_bundle():
        return get_frozen_runtime_root()

    env_root = os.environ.get("PMOS_PROJECT_ROOT", "").strip()
    if env_root:
        candidate = Path(env_root).expanduser().resolve()
        if (candidate / "config").is_dir():
            return candidate

    cwd = Path.cwd().resolve()
    if (cwd / "config" / "settings.yaml").is_file():
        return cwd

    pkg_root = Path(__file__).resolve().parents[1]
    if (pkg_root / "config").is_dir():
        return pkg_root

    return cwd


def _ensure_utf8_stdout() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass


def init_main(argv: Sequence[str] | None = None) -> int:
    """`pmos-init`：初始化运行时目录、SQLite 数据库与版本迁移。"""
    _ensure_utf8_stdout()
    parser = argparse.ArgumentParser(description="初始化 Project Memory OS 运行时与 SQLite 数据库")
    parser.add_argument(
        "--data-dir",
        type=str,
        default=None,
        help="覆盖数据目录路径（可选，默认读取 config/settings.yaml 或 PMOS_DATA_DIR）",
    )
    args = parser.parse_args(argv)

    root = resolve_project_root()
    env_override: dict[str, str] | None = None
    if args.data_dir:
        env_override = dict(os.environ)
        env_override["PMOS_DATA_DIR"] = args.data_dir

    with MemoryOSRuntime.from_root(root, env=env_override) as runtime:
        pragmas = runtime.db.get_pragmas()
        applied = [
            {"version": m.version, "name": m.name, "applied_at": m.applied_at}
            for m in runtime.migrations.get_applied_migrations()
        ]
        summary = {
            "app_name": runtime.config.settings.app_name,
            "version": runtime.config.settings.version,
            "project_root": str(root),
            "data_dir": str(runtime.config.data_dir),
            "suggested_non_system_data_dir": str(suggest_default_data_dir(root)),
            "db_path": str(runtime.config.db_path),
            "cas_dir": str(runtime.config.cas_dir),
            "log_file": str(runtime.config.log_file_path),
            "pragmas": pragmas,
            "applied_migrations": applied,
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def doctor_main(argv: Sequence[str] | None = None) -> int:
    """`pmos-doctor`：执行系统健康检查、12 步首次运行清单检查与脱敏诊断导出。"""
    _ensure_utf8_stdout()
    parser = argparse.ArgumentParser(description="Project Memory OS 系统健康检查与诊断导出工具")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出完整健康报告")
    parser.add_argument("--export", action="store_true", help="导出全脱敏诊断报告 JSON 至日志诊断目录")
    parser.add_argument("--output", type=str, default=None, help="自定义脱敏诊断报告输出路径（配合 --export）")
    parser.add_argument("--skip-integrity", action="store_true", help="跳过 SQLite PRAGMA integrity_check")
    args = parser.parse_args(argv)

    root = resolve_project_root()
    with MemoryOSRuntime.from_root(root, start_jobs=False) as runtime:
        report = runtime.diagnostics.collect_health_report(
            check_db_integrity=not args.skip_integrity
        )
        exported_path: Path | None = None
        if args.export or args.output:
            exported_path = runtime.diagnostics.export_diagnostic_bundle(
                output_path=args.output,
                actor="cli_doctor",
            )

        if args.json:
            payload = report.model_dump()
            if exported_path is not None:
                payload["exported_diagnostic_bundle"] = str(exported_path)
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"=== {report.app_name} v{report.version} 系统健康诊断 ===")
            print(f"综合状态：{report.overall_status}  |  SQLite 完整性：{report.db_integrity}")
            print(f"已应用迁移：{', '.join(report.applied_migrations)}")
            print(
                f"核心数据：项目 {report.entity_counts.get('projects', 0)} 个，"
                f"资产 {report.entity_counts.get('assets', 0)} 条（已验证 {report.entity_counts.get('verified_assets', 0)} 条），"
                f"知识 {report.entity_counts.get('knowledge', 0)} 条，备份 {report.entity_counts.get('backup_records', 0)} 份"
            )
            print(f"数据库路径：{report.paths['db_path']}")
            print(f"本地 API 安全策略：http://{report.security_posture['api_host']}:{report.security_posture['api_port']}/api/v1 "
                  f"(鉴权={'开启' if report.security_posture['api_require_auth'] else '关闭'}, 本地LLM=禁用)")
            print("\n--- 凭据配置状态（仅脱敏状态，永不打印明文） ---")
            for provider, st in report.credentials_status.items():
                flag = f"已配置 ({st['masked_preview']}, 来源={st['source']})" if st["configured"] else "未配置"
                print(f"  - {provider:22s}: {flag}")

            print("\n--- 首次运行 12 步就绪清单 ---")
            icon = {"completed": "[已完成]", "optional_pending": "[可选待配]", "pending": "[待完成]"}
            for step in report.first_run_checklist:
                print(f"  {step.step:02d}. {icon.get(step.status, step.status)} {step.title}")
                print(f"      {step.detail}")

            if report.warnings:
                print("\n--- 注意事项 ---")
                for w in report.warnings:
                    print(f"  ! {w}")

            if exported_path is not None:
                print(f"\n已导出全脱敏诊断报告：{exported_path}")

        return 0 if report.db_integrity in ("ok", "skipped") else 2


def api_main(argv: Sequence[str] | None = None) -> int:
    """`pmos-api`：启动本地受控 REST API 服务（仅允许回环监听）。"""
    import uvicorn

    from app.api.auth import LocalAPIAuthManager, validate_bind_host
    from app.api.server import create_app

    _ensure_utf8_stdout()
    parser = argparse.ArgumentParser(description="启动 Project Memory OS 本地 REST API 服务")
    parser.add_argument("--host", default=None, help="监听主机地址（默认读取 settings.yaml，仅限回环）")
    parser.add_argument("--port", type=int, default=None, help="监听端口（默认 8765）")
    parser.add_argument("--no-worker", action="store_true", help="只提供回环 API，保留桌面端的任务调度权")
    parser.add_argument(
        "--init-token",
        action="store_true",
        help="若 DPAPI 中尚未存在 local_api Token，则自动生成并加密保存",
    )
    args = parser.parse_args(argv)

    root = resolve_project_root()
    runtime = MemoryOSRuntime.from_root(root, start_jobs=not args.no_worker)
    try:
        api_cfg = runtime.config.settings.api
        host = validate_bind_host(
            args.host or api_cfg.host,
            allow_non_loopback=api_cfg.allow_non_loopback,
        )
        if host != "127.0.0.1" or api_cfg.allow_non_loopback or not api_cfg.require_auth:
            raise ValueError("仅支持已鉴权的 127.0.0.1 服务")
        port = args.port or api_cfg.port
        auth = LocalAPIAuthManager(runtime.credentials)
        if args.init_token and not auth.get_active_token(auto_generate=False):
            auth.get_active_token(auto_generate=True)
            print("本机 API 鉴权已初始化，凭据由 Windows DPAPI 加密保存。")
        app = create_app(runtime, auto_generate_token=args.init_token)
        print(f"Project Memory OS Local REST API 启动于 http://{host}:{port}/api/v1/health")
        uvicorn.run(app, host=host, port=port, log_level="info", proxy_headers=False, access_log=False)
    finally:
        runtime.close()
    return 0


def mcp_main(argv: Sequence[str] | None = None) -> int:
    """`pmos-mcp`：启动受控 MCP Server（stdio 模式下严禁污染 stdout）。"""
    from app.api.auth import validate_bind_host
    from app.mcp.server import create_mcp_server
    from app.mcp.private_identity import attach_reader
    from app.security.private_identity import GRANT_ENV

    # 仅本次 stdio 进程使用，不把加密授权继续传播给子进程。
    profile_grant = os.environ.pop(GRANT_ENV, "")
    parser = argparse.ArgumentParser(description="启动 Project Memory OS MCP Server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http", "sse"],
        default=os.environ.get("PMOS_MCP_TRANSPORT", "stdio"),
    )
    parser.add_argument(
        "--permission-level",
        default=os.environ.get("PMOS_MCP_PERMISSION_LEVEL", "read"),
        choices=["read", "candidate_submission", "metadata_update", "admin"],
    )
    parser.add_argument(
        "--profile",
        default=os.environ.get("PMOS_MCP_PROFILE", "full"),
        choices=["readonly", "core", "full"],
        help="MCP 工具暴露档位：readonly（3只读工具）| core（3读+1提议）| full（按权限过滤完整39工具）",
    )
    parser.add_argument(
        "--client-name",
        default=os.environ.get("PMOS_MCP_CLIENT_NAME", "mcp_client"),
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--start-jobs", action="store_true")
    args = parser.parse_args(argv)

    if args.transport != "stdio":
        validate_bind_host(args.host, allow_non_loopback=False)

    root = resolve_project_root()
    runtime = MemoryOSRuntime.from_root(root, start_jobs=args.start_jobs)
    try:
        mcp_server, _ = create_mcp_server(
            runtime,
            permission_level=args.permission_level,
            profile=args.profile,
            client_name=args.client_name,
            host=args.host,
            port=args.port,
        )
        attach_reader(
            mcp_server, runtime, client=args.client_name, grant=profile_grant,
            transport=args.transport, profile=args.profile, permission=args.permission_level,
        )
        mcp_server.run(transport=args.transport)
    finally:
        runtime.close()
    return 0


def desktop_main(argv: Sequence[str] | None = None) -> int:
    """`pmos-desktop`：启动 PySide6 Windows 桌面客户端。"""
    import ctypes
    import traceback
    from datetime import datetime, timezone

    root = resolve_project_root()
    try:
        from PySide6.QtGui import QIcon
        from PySide6.QtWidgets import QApplication

        from app.desktop.icons import RESOURCES_DIR
        from app.desktop.main_window import ProjectMemoryMainWindow
        from app.desktop.service_bridge import DesktopServiceBridge

        if sys.platform == "win32":
            try:
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ProjectMemoryOS.Desktop")
            except Exception:  # noqa: BLE001
                pass

        qt_args = [sys.argv[0], *(list(argv) if argv is not None else sys.argv[1:])]
        use_workbench = "--classic" not in qt_args and (RESOURCES_DIR / "workbench.rcc").is_file()
        qt_args = [arg for arg in qt_args if arg != "--classic"]
        if use_workbench:
            from PySide6.QtCore import QCoreApplication, Qt
            QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
        app = QApplication(qt_args)
        app.setApplicationName("Project Memory OS")
        app.setApplicationVersion(__version__)

        icon_path = RESOURCES_DIR / "pmos.ico"
        if not icon_path.is_file():
            icon_path = root / "app" / "desktop" / "resources" / "pmos.ico"
        app_icon = QIcon(str(icon_path)) if icon_path.is_file() else None
        if app_icon is not None:
            app.setWindowIcon(app_icon)

        runtime = MemoryOSRuntime.from_root(root, start_jobs=True)
        try:
            window = None
            fallback = False
            if use_workbench:
                try:
                    from app.desktop.workbench import WorkbenchWindow
                    window = WorkbenchWindow(runtime)
                except Exception as exc:
                    fallback = True
                    runtime.logger.warning("工作台加载失败 · %s", type(exc).__name__)
            if window is None:
                bridge = DesktopServiceBridge(runtime)
                window = ProjectMemoryMainWindow(bridge, enable_auto_refresh=True)
                if fallback:
                    window.show_visible_error("离线工作台加载失败，请检查 WebEngine 组件。已进入经典界面。")
            if app_icon is not None:
                window.setWindowIcon(app_icon)
            window.showMaximized()
            return int(app.exec())
        finally:
            runtime.close()
    except Exception as exc:  # noqa: BLE001
        log_dir = root / "logs"
        log_file = log_dir / "desktop_launch_error.log"
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).isoformat()
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write(f"\n[{stamp}] 桌面端启动异常:\n{traceback.format_exc()}\n")
        except Exception:  # noqa: BLE001
            pass
        msg = f"Project Memory OS 桌面端启动失败：\n{exc}\n\n详细堆栈已记录至：\n{log_file}"
        if sys.platform == "win32" and is_frozen_bundle():
            try:
                ctypes.windll.user32.MessageBoxW(0, msg, "Project Memory OS 启动失败", 0x10)
            except Exception:  # noqa: BLE001
                pass
        if sys.stderr is not None:
            sys.stderr.write(msg + "\n")
        return 1


def search_main(argv: Sequence[str] | None = None) -> int:
    """`pmos-search`：中文/英文资产命令行快速检索。"""
    _ensure_utf8_stdout()
    parser = argparse.ArgumentParser(description="检索 Project Memory OS 本地资产库")
    parser.add_argument("query", nargs="?", default=None, help="自然语言或关键词（支持中英文）")
    parser.add_argument("--project", type=str, default=None, help="按项目名称筛选")
    parser.add_argument("--tag", action="append", default=[], help="按标签筛选（可重复）")
    parser.add_argument("--filename", type=str, default=None, help="按文件名或路径关键词筛选")
    parser.add_argument("--limit", type=int, default=15, help="返回条数上限（默认 15）")
    args = parser.parse_args(argv)

    root = resolve_project_root()
    with MemoryOSRuntime.from_root(root) as runtime:
        res = runtime.search.search(
            SearchQuery(
                text=args.query,
                project_name=args.project,
                tags=args.tag,
                filename=args.filename,
                limit=args.limit,
            )
        )
        print(f"共命中 {res.total_count} 条资产（展示前 {len(res.items)} 条）：\n")
        for idx, item in enumerate(res.items, 1):
            proj_name = item.project.name if item.project else "未归属项目"
            status_mark = "有效" if item.source_path_exists else "断链"
            print(f"{idx:2d}. [{item.asset_type.value}] {item.asset_name}")
            print(f"    专题: {proj_name} | 评分: {item.reusability_info.score:.0f} | 路径状态: {status_mark}")
            print(f"    说明: {item.description}")
            print(f"    路径: {item.source_location}")
            if item.tags:
                print(f"    标签: {', '.join(item.tags[:8])}")
            print()
    return 0


def backup_main(argv: Sequence[str] | None = None) -> int:
    """`pmos-backup`：3-2-1 加密备份、校验、离线密钥导出与灾难恢复 CLI。"""
    _ensure_utf8_stdout()
    parser = argparse.ArgumentParser(description="Project Memory OS 3-2-1 加密备份与恢复工具")
    sub = parser.add_subparsers(dest="command", required=True)

    p_create = sub.add_parser("create", help="执行 SQLite 在线热备 + 3-2-1 加密归档与校验")
    p_create.add_argument(
        "-o",
        "--output-dir",
        default=None,
        help="自定义主备份输出目录（可选，默认使用 D:\\ProjectMemoryOSBackups 或 settings.yaml 配置）",
    )
    p_create.add_argument("--no-encrypt", action="store_true", help="禁用加密（禁止与 --offsite-dir 同用）")
    p_create.add_argument(
        "--include-inbox",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="本次加密备份包含收件箱原稿，默认沿用本机设置",
    )
    p_create.add_argument("--secondary-dir", default=None, help="第二本地盘或外接盘副本目录")
    p_create.add_argument("--offsite-dir", default=None, help="异地/云盘加密副本目录")

    p_verify = sub.add_parser("verify", help="深度核验备份包加密认证、文件哈希与数据库完整性")
    p_verify.add_argument("--archive", required=True, help="待核验备份归档文件路径")
    p_verify.add_argument("--key-file", default=None, help="可选：独立离线密钥文件路径")

    p_restore = sub.add_parser("restore", help="从备份归档完整恢复数据库、CAS 对象与配置")
    p_restore.add_argument("--archive", required=True, help="备份归档文件路径")
    p_restore.add_argument("--target-data-dir", required=True, help="恢复目标数据目录")
    p_restore.add_argument("--target-config-dir", default=None, help="可选：恢复 YAML 配置的目标目录")
    p_restore.add_argument("--key-file", default=None, help="可选：独立离线密钥文件路径")
    p_restore.add_argument("--overwrite", action="store_true", help="允许覆盖已有非空目标数据库")

    p_export = sub.add_parser("export-key", help="将 AES-256 备份主密钥导出到独立离线介质")
    p_export.add_argument("--output", required=True, help="独立离线密钥文件输出路径")

    args = parser.parse_args(argv)
    root = resolve_project_root()

    with MemoryOSRuntime.from_root(root, start_jobs=False) as rt:
        if args.command == "create":
            rec = rt.backups.create_backup(
                target_dir=args.output_dir,
                encrypt=not args.no_encrypt,
                include_inbox=args.include_inbox,
                secondary_dir=args.secondary_dir,
                offsite_dir=args.offsite_dir,
                actor="cli_backup_tool",
            )
            print(json.dumps(rec.model_dump(), indent=2, ensure_ascii=False))
            return 0 if rec.verification_status == "verified" else 2

        if args.command == "verify":
            rep = rt.backups.verify_backup(args.archive, key_file=args.key_file)
            print(json.dumps(rep.model_dump(), indent=2, ensure_ascii=False))
            return 0 if rep.valid else 2

        if args.command == "restore":
            rep = rt.backups.restore_backup(
                args.archive,
                args.target_data_dir,
                target_config_dir=args.target_config_dir,
                key_file=args.key_file,
                overwrite=args.overwrite,
                actor="cli_backup_tool",
            )
            print(json.dumps(rep.model_dump(), indent=2, ensure_ascii=False))
            return 0

        if args.command == "export-key":
            forbidden = [rt.config.backups_dir]
            if rt.config.settings.backup.secondary_backup_dir:
                forbidden.append(Path(rt.config.settings.backup.secondary_backup_dir))
            if rt.config.settings.backup.offsite_encrypted_dir:
                forbidden.append(Path(rt.config.settings.backup.offsite_encrypted_dir))
            fp = rt.backups.crypto.export_key_to_separate_file(
                args.output, forbidden_backup_dirs=forbidden
            )
            print(
                json.dumps(
                    {"exported_to": str(Path(args.output).resolve()), "key_fingerprint": fp},
                    indent=2,
                    ensure_ascii=False,
                )
            )
            return 0
    return 0


def unified_main(argv: Sequence[str] | None = None) -> int:
    """`pmos` 统一多命令分发入口（供独立打包二进制 `pmos.exe` 使用）。"""
    _ensure_utf8_stdout()
    raw = list(sys.argv[1:] if argv is None else argv)
    commands = {
        "desktop": desktop_main,
        "init": init_main,
        "doctor": doctor_main,
        "api": api_main,
        "mcp": mcp_main,
        "search": search_main,
        "backup": backup_main,
    }
    if not raw or raw[0] in {"-h", "--help"}:
        print(f"Project Memory OS CLI v{__version__}")
        print("用法：pmos <command> [args...]")
        print("可用命令：")
        print("  desktop   启动 PySide6 原生中文桌面端")
        print("  init      初始化数据目录与 SQLite 数据库迁移")
        print("  doctor    运行系统健康检查与脱敏诊断导出")
        print("  api       启动本机受控 REST API（127.0.0.1:8765）")
        print("  mcp       启动 FastMCP Server（39 工具，默认 stdio）")
        print("  search    中文/英文快速检索本地记忆与资产")
        print("  backup    创建/核验/恢复 AES-256-GCM 加密备份与导出离线密钥")
        print("  --version 显示当前版本号")
        return 0
    if raw[0] == "--render-workbench":
        from app.workbench.render import main as render
        return render(raw[1:])
    if raw[0] in {"-V", "--version", "version"}:
        print(__version__)
        return 0
    cmd = raw[0].lower()
    handler = commands.get(cmd)
    if handler is None:
        print(f"未知命令：{raw[0]}。请运行 `pmos --help` 查看可用命令。", file=sys.stderr)
        return 2
    return int(handler(raw[1:]))
