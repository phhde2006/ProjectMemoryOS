"""Project Memory OS 系统健康诊断、首次运行 12 步清单与脱敏诊断包导出（规范第 20 & 23 节）。

安全边界：
- 严禁在诊断报告或导出文件中包含任何明文 API Key、Token、凭据密文、备份主密钥或敏感源文件内容。
- 所有日志摘录与配置摘要均强制经过 `redact_value` / `redact_text` 二次脱敏。
"""

from __future__ import annotations

import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from app.core.config import suggest_default_data_dir
from app.core.logging_config import redact_text, redact_value
from app.core.models import ValidationStatus

if TYPE_CHECKING:
    from app.core.container import MemoryOSRuntime


class FirstRunStepStatus(BaseModel):
    """主规范第 23 节 12 步首次运行体验检查项。"""

    step: int
    title: str
    status: str  # completed | optional_pending | pending
    required_for_local_core: bool = True
    detail: str = ""


class SystemHealthReport(BaseModel):
    """结构化脱敏系统健康诊断报告。"""

    app_name: str
    version: str
    environment: str
    generated_at: str
    platform_info: dict[str, str]
    overall_status: str  # healthy | degraded | attention_needed
    db_integrity: str
    db_pragmas: dict[str, Any] = Field(default_factory=dict)
    applied_migrations: list[str] = Field(default_factory=list)
    paths: dict[str, Any] = Field(default_factory=dict)
    entity_counts: dict[str, int] = Field(default_factory=dict)
    credentials_status: dict[str, dict[str, Any]] = Field(default_factory=dict)
    ai_budget: dict[str, Any] = Field(default_factory=dict)
    notion_summary: dict[str, Any] = Field(default_factory=dict)
    backup_summary: dict[str, Any] = Field(default_factory=dict)
    security_posture: dict[str, Any] = Field(default_factory=dict)
    first_run_checklist: list[FirstRunStepStatus] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class DiagnosticService:
    """集中收集系统运行健康指标并支持导出全脱敏诊断包。"""

    def __init__(self, runtime: MemoryOSRuntime) -> None:
        self._runtime = runtime

    def build_first_run_checklist(self) -> list[FirstRunStepStatus]:
        """按规范第 23 节生成 12 步首次运行渐进式就绪清单（不强制配置外部服务）。"""
        rt = self._runtime
        cfg = rt.config

        migrations = [m.version for m in rt.migrations.get_applied_migrations()]
        creds = {
            name: rt.credentials.get_status(name)
            for name in ("openai", "gemini", "github", "notion", "local_api")
        }
        sources = rt.sources.list_sources()
        local_sources = [s for s in sources if s.source_type.value == "local_directory"]
        scanned_sources = [s for s in local_sources if s.last_scanned_at]

        with rt.db.read_connection() as conn:
            project_count = int(conn.execute("SELECT COUNT(*) AS c FROM projects").fetchone()["c"])
            asset_count = int(conn.execute("SELECT COUNT(*) AS c FROM assets").fetchone()["c"])
            candidate_count = int(
                conn.execute("SELECT COUNT(*) AS c FROM discovery_candidates").fetchone()["c"]
            )
            mcp_activity = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM audit_logs WHERE actor LIKE 'mcp:%' OR action LIKE 'mcp.%'"
                ).fetchone()["c"]
            )

        notion_summary = rt.notion_sync.get_sync_summary()
        mcp_example_dir = cfg.config_dir / "mcp_examples"

        steps: list[FirstRunStepStatus] = [
            FirstRunStepStatus(
                step=1,
                title="选择 Project Memory OS 数据目录",
                status="completed" if cfg.data_dir.is_dir() else "pending",
                required_for_local_core=True,
                detail=f"当前数据目录：{cfg.data_dir}（推荐大容量目录：{suggest_default_data_dir(cfg.project_root)}）",
            ),
            FirstRunStepStatus(
                step=2,
                title="初始化 SQLite 数据库与版本迁移",
                status="completed" if (cfg.db_path.is_file() and len(migrations) >= 5) else "pending",
                required_for_local_core=True,
                detail=f"已应用迁移 {len(migrations)} 项：{', '.join(migrations) or '无'}",
            ),
            FirstRunStepStatus(
                step=3,
                title="配置 OpenAI API 凭据（可选外部授权）",
                status="completed" if creds["openai"]["configured"] else "optional_pending",
                required_for_local_core=False,
                detail=(
                    f"已就绪（{creds['openai']['masked_preview']}）"
                    if creds["openai"]["configured"]
                    else "未配置（受外部授权阻塞；不影响本地索引与检索）"
                ),
            ),
            FirstRunStepStatus(
                step=4,
                title="配置 Gemini API 凭据（可选外部授权）",
                status="completed" if creds["gemini"]["configured"] else "optional_pending",
                required_for_local_core=False,
                detail=(
                    f"已就绪（{creds['gemini']['masked_preview']}）"
                    if creds["gemini"]["configured"]
                    else "未配置（受外部授权阻塞；不影响本地索引与检索）"
                ),
            ),
            FirstRunStepStatus(
                step=5,
                title="配置 GitHub 只读访问授权（可选外部授权）",
                status="completed" if creds["github"]["configured"] else "optional_pending",
                required_for_local_core=False,
                detail=(
                    f"已就绪（{creds['github']['masked_preview']}）"
                    if creds["github"]["configured"]
                    else "未配置只读 PAT（可选）"
                ),
            ),
            FirstRunStepStatus(
                step=6,
                title="连接 Notion 云端镜像（可选外部授权）",
                status=(
                    "completed"
                    if (creds["notion"]["configured"] and int(notion_summary["databases_configured"]) >= 6)
                    else "optional_pending"
                ),
                required_for_local_core=False,
                detail=(
                    f"已登记 {notion_summary['databases_configured']}/6 个 Notion 数据库"
                    if creds["notion"]["configured"]
                    else "未配置 Notion Integration Token（Notion 仅作云端镜像，非必需）"
                ),
            ),
            FirstRunStepStatus(
                step=7,
                title="注册至少一个本地受信任目录",
                status="completed" if local_sources else "pending",
                required_for_local_core=True,
                detail=f"已注册本地目录 {len(local_sources)} 个（总注册源 {len(sources)} 个）",
            ),
            FirstRunStepStatus(
                step=8,
                title="检查并确认排除规则（exclusions.yaml）",
                status=(
                    "completed"
                    if (
                        len(cfg.exclusions.excluded_directory_names) > 0
                        and len(cfg.exclusions.excluded_file_patterns) > 0
                    )
                    else "pending"
                ),
                required_for_local_core=True,
                detail=(
                    f"已启用 {len(cfg.exclusions.excluded_directory_names)} 条排除目录与 "
                    f"{len(cfg.exclusions.excluded_file_patterns)} 条敏感文件模式"
                ),
            ),
            FirstRunStepStatus(
                step=9,
                title="执行首次只读发现扫描",
                status="completed" if (scanned_sources or asset_count > 0) else "pending",
                required_for_local_core=True,
                detail=f"已完成扫描源 {len(scanned_sources)} 个，当前已索引资产 {asset_count} 条",
            ),
            FirstRunStepStatus(
                step=10,
                title="审阅发现的项目与候选资产",
                status="completed" if (project_count > 0 and asset_count > 0) else "pending",
                required_for_local_core=True,
                detail=f"已建档项目 {project_count} 个，已入库资产 {asset_count} 条，候选队列记录 {candidate_count} 条",
            ),
            FirstRunStepStatus(
                step=11,
                title="按需启用 Watchdog 持续只读监控",
                status="completed" if rt.monitor.is_running else "optional_pending",
                required_for_local_core=False,
                detail="运行中" if rt.monitor.is_running else "当前待机（启动桌面端或服务后可按需开启）",
            ),
            FirstRunStepStatus(
                step=12,
                title="接入支持的 MCP 客户端（Codex / OpenCode / Gemini / Antigravity）",
                status="completed" if mcp_activity > 0 else "optional_pending",
                required_for_local_core=False,
                detail=(
                    f"已记录 {mcp_activity} 条 MCP 客户端调用审计"
                    if mcp_activity > 0
                    else (
                        f"已内置配置模板：{mcp_example_dir}（参见 docs/MCP_SETUP.md）"
                        if mcp_example_dir.is_dir()
                        else "待在外部 IDE / CLI 中按 docs/MCP_SETUP.md 配置"
                    )
                ),
            ),
        ]
        return steps

    def collect_health_report(self, *, check_db_integrity: bool = True) -> SystemHealthReport:
        """汇总全系统只读运行健康状态，绝不泄露任何明文凭据。"""
        rt = self._runtime
        cfg = rt.config
        warnings: list[str] = []

        db_integrity = "skipped"
        if check_db_integrity:
            row = rt.db.query_one("PRAGMA integrity_check")
            db_integrity = str(row[0]) if row else "unknown"
            if db_integrity.lower() != "ok":
                warnings.append(f"SQLite 完整性检查异常: {db_integrity}")

        pragmas = rt.db.get_pragmas()
        migrations = [m.version for m in rt.migrations.get_applied_migrations()]

        with rt.db.read_connection() as conn:
            entity_counts = {
                "projects": int(conn.execute("SELECT COUNT(*) AS c FROM projects").fetchone()["c"]),
                "assets": int(conn.execute("SELECT COUNT(*) AS c FROM assets").fetchone()["c"]),
                "verified_assets": int(
                    conn.execute(
                        "SELECT COUNT(*) AS c FROM assets WHERE validation_status = ?",
                        (ValidationStatus.VERIFIED.value,),
                    ).fetchone()["c"]
                ),
                "asset_versions": int(
                    conn.execute("SELECT COUNT(*) AS c FROM asset_versions").fetchone()["c"]
                ),
                "knowledge": int(conn.execute("SELECT COUNT(*) AS c FROM knowledge").fetchone()["c"]),
                "registered_sources": int(
                    conn.execute("SELECT COUNT(*) AS c FROM source_registry").fetchone()["c"]
                ),
                "discovery_candidates": int(
                    conn.execute("SELECT COUNT(*) AS c FROM discovery_candidates").fetchone()["c"]
                ),
                "jobs": int(conn.execute("SELECT COUNT(*) AS c FROM jobs").fetchone()["c"]),
                "audit_logs": int(conn.execute("SELECT COUNT(*) AS c FROM audit_logs").fetchone()["c"]),
                "backup_records": int(
                    conn.execute("SELECT COUNT(*) AS c FROM backup_records").fetchone()["c"]
                ),
            }

        credentials_status = {
            provider: rt.credentials.get_status(provider)
            for provider in (
                "openai",
                "gemini",
                "github",
                "notion",
                "figma",
                "local_api",
                "backup_encryption_key",
            )
        }

        usage = rt.cost_controller.get_usage_summary()
        notion_summary = rt.notion_sync.get_sync_summary()
        backups = rt.backups.list_backups(limit=10)
        latest_backup = backups[0] if backups else None
        if latest_backup is None:
            warnings.append("尚未生成加密备份，建议运行 scripts/backup_tool.py create 或在桌面端备份中心执行首份备份。")

        if cfg.settings.api.allow_non_loopback:
            warnings.append("检测到 allow_non_loopback=true，请确认网络防火墙与鉴权策略。")
        if not cfg.settings.api.require_auth:
            warnings.append("本地 REST API 鉴权已关闭，强烈建议恢复 require_auth=true。")

        cas_files = sum(1 for p in cfg.cas_dir.rglob("*") if p.is_file()) if cfg.cas_dir.is_dir() else 0
        db_size = cfg.db_path.stat().st_size if cfg.db_path.is_file() else 0

        overall = "healthy"
        if db_integrity not in ("ok", "skipped"):
            overall = "degraded"
        elif warnings:
            overall = "attention_needed"

        return SystemHealthReport(
            app_name=cfg.settings.app_name,
            version=cfg.settings.version,
            environment=cfg.settings.environment,
            generated_at=datetime.now(timezone.utc).isoformat(),
            platform_info={
                "os": platform.platform(),
                "python": sys.version.split()[0],
                "architecture": platform.machine(),
            },
            overall_status=overall,
            db_integrity=db_integrity,
            db_pragmas=pragmas,
            applied_migrations=migrations,
            paths={
                "project_root": str(cfg.project_root),
                "data_dir": str(cfg.data_dir),
                "db_path": str(cfg.db_path),
                "db_size_bytes": db_size,
                "cas_dir": str(cfg.cas_dir),
                "cas_object_count": cas_files,
                "logs_dir": str(cfg.logs_dir),
                "backups_dir": str(cfg.backups_dir),
                "suggested_non_system_dir": str(suggest_default_data_dir(cfg.project_root)),
            },
            entity_counts=entity_counts,
            credentials_status=credentials_status,
            ai_budget={
                "daily_spend_usd": usage.daily_spend_usd,
                "daily_actual_usd": usage.daily_actual_usd,
                "daily_estimated_usd": usage.daily_estimated_usd,
                "daily_limit_usd": usage.daily_limit_usd,
                "monthly_spend_usd": usage.monthly_spend_usd,
                "monthly_actual_usd": usage.monthly_actual_usd,
                "monthly_estimated_usd": usage.monthly_estimated_usd,
                "monthly_limit_usd": usage.monthly_limit_usd,
                "budget_paused": usage.budget_paused,
                "allow_silent_paid_fallback": cfg.ai_routing.budget.allow_silent_paid_fallback,
                "per_task_max_tokens": cfg.ai_routing.budget.per_task_max_tokens,
            },
            notion_summary=notion_summary,
            backup_summary={
                "total_records": len(backups),
                "encrypt_backups_default": cfg.settings.backup.encrypt_backups,
                "latest_backup_id": latest_backup.id if latest_backup else None,
                "latest_backup_at": latest_backup.created_at if latest_backup else None,
                "latest_verification_status": (
                    latest_backup.verification_status if latest_backup else "none"
                ),
            },
            security_posture={
                "api_host": cfg.settings.api.host,
                "api_port": cfg.settings.api.port,
                "api_require_auth": cfg.settings.api.require_auth,
                "api_allow_non_loopback": cfg.settings.api.allow_non_loopback,
                "immutable_versions": cfg.policies.versioning.immutable_versions,
                "reset_validation_on_new_version": cfg.policies.versioning.reset_validation_on_new_version,
                "excluded_dir_rules": len(cfg.exclusions.excluded_directory_names),
                "excluded_file_rules": len(cfg.exclusions.excluded_file_patterns),
                "local_llm_enabled": False,
            },
            first_run_checklist=self.build_first_run_checklist(),
            warnings=warnings,
        )

    def export_diagnostic_bundle(
        self,
        output_path: Path | str | None = None,
        *,
        include_recent_logs: int = 80,
        include_recent_audits: int = 50,
        actor: str = "system",
    ) -> Path:
        """导出经严格脱敏处理的 JSON 系统诊断快照，便于排障与健康归档。"""
        rt = self._runtime
        report = self.collect_health_report(check_db_integrity=True)

        recent_logs: list[Any] = []
        log_file = rt.config.log_file_path
        if include_recent_logs > 0 and log_file.is_file():
            raw_lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
            for line in raw_lines[-include_recent_logs:]:
                sanitized_line = redact_text(line)
                try:
                    recent_logs.append(redact_value(json.loads(sanitized_line)))
                except json.JSONDecodeError:
                    recent_logs.append(sanitized_line)

        recent_audits = [
            redact_value(entry.model_dump())
            for entry in rt.audit.list_logs(limit=max(0, include_recent_audits))
        ]

        bundle_payload = redact_value(
            {
                "bundle_schema_version": "1.0",
                "exported_at": datetime.now(timezone.utc).isoformat(),
                "health_report": report.model_dump(),
                "recent_audit_logs": recent_audits,
                "recent_structured_logs": recent_logs,
            }
        )

        if output_path is None:
            diag_dir = rt.config.logs_dir / "diagnostics"
            diag_dir.mkdir(parents=True, exist_ok=True)
            ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            target = diag_dir / f"pmos_diagnostics_{ts}.json"
        else:
            target = Path(output_path).resolve()
            target.parent.mkdir(parents=True, exist_ok=True)

        serialized = redact_text(json.dumps(bundle_payload, ensure_ascii=False, indent=2, default=str))
        target.write_text(serialized, encoding="utf-8")

        rt.audit.record(
            actor=actor,
            action="diagnostics.exported",
            target_type="diagnostic_bundle",
            target_id=target.name,
            details={"path": str(target), "size_bytes": target.stat().st_size},
        )
        return target
