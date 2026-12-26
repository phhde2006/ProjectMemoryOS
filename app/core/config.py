"""Project Memory OS 配置管理模块。

负责加载与校验 config/*.yaml 配置文件，支持环境变量覆盖与路径解析。
严禁在本模块或 YAML 配置中保存任何明文凭据或 API 密钥。
"""

from __future__ import annotations

import os
import shutil
import string
import sys
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError as PydanticValidationError

from app import __version__
from app.core.exceptions import ConfigurationError


class PathsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_dir: str = "data"
    logs_dir: str = "logs"
    backups_dir: str = "backups"
    migrations_dir: str = "migrations"
    prefer_non_system_drive_suggestion: bool = True


class DatabaseConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = "project_memory_os.db"
    wal_mode: bool = True
    foreign_keys: bool = True
    busy_timeout_ms: int = Field(default=5000, ge=100, le=120000)
    synchronous: Literal["OFF", "NORMAL", "FULL", "EXTRA"] = "NORMAL"


class StorageConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cas_subdir: str = "assets/objects"
    default_import_mode: Literal["reference", "managed_copy"] = "reference"
    large_file_threshold_mb: int = Field(default=50, ge=1)
    hash_chunk_size_bytes: int = Field(default=1024 * 1024, ge=4096)


class LoggingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    json_format: bool = True
    filename: str = "project_memory_os.jsonl"
    max_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)
    backup_count: int = Field(default=5, ge=1, le=50)
    console_output: bool = False


class APIConfig(BaseModel):
    """本地 REST API 服务配置（默认仅绑定本机回环并强制鉴权）。"""

    model_config = ConfigDict(extra="forbid")

    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1024, le=65535)
    require_auth: bool = True
    allow_non_loopback: bool = False
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://127.0.0.1", "http://localhost"]
    )


class JobsConfig(BaseModel):
    """持久化后台任务调度配置（独立限制昂贵 AI 任务并发）。"""

    model_config = ConfigDict(extra="forbid")

    max_concurrent_jobs: int = Field(default=3, ge=1, le=16)
    max_concurrent_ai_jobs: int = Field(default=1, ge=1, le=4)
    default_max_retries: int = Field(default=3, ge=0, le=10)
    base_retry_delay_seconds: float = Field(default=2.0, ge=0.05, le=300.0)
    poll_interval_seconds: float = Field(default=0.2, ge=0.02, le=10.0)


class NotionConfig(BaseModel):
    """Notion 云端镜像同步配置（严禁写入任何 Token，凭据仅存 Windows DPAPI）。"""

    model_config = ConfigDict(extra="forbid")

    api_base_url: str = "https://api.notion.com/v1"
    notion_version: str = "2022-06-28"
    parent_page_id: str = ""
    database_ids: dict[str, str] = Field(default_factory=dict)
    max_attachment_size_mb: int = Field(default=5, ge=1, le=50)
    max_retries: int = Field(default=3, ge=0, le=10)


class BackupConfig(BaseModel):
    """3-2-1 备份与加密归档配置（加密主密钥独立保存于 Windows DPAPI 或外部密钥文件）。"""

    model_config = ConfigDict(extra="forbid")

    secondary_backup_dir: str = ""
    offsite_encrypted_dir: str = ""
    encrypt_backups: bool = True
    include_cas_assets: bool = True
    include_configs: bool = True
    include_inbox: bool = False
    retention_count: int = Field(default=20, ge=1, le=500)


class ObsidianConfig(BaseModel):
    """Obsidian Vault 集成与 Markdown 双向同步配置（v2.0）。"""

    model_config = ConfigDict(extra="forbid")

    vault_dir: str = ""  # 留空时默认映射至 <data_dir>/vault，可通过 PMOS_VAULT_DIR 覆盖
    auto_sync_on_write: bool = True
    auto_update_homepage: bool = True
    inbox_watch_enabled: bool = True


class MemoryConfig(BaseModel):
    """Personal Knowledge Model 个人长期记忆策略配置（v2.0）。"""

    model_config = ConfigDict(extra="forbid")

    require_confirmation_for_user_stated_edits: bool = True
    default_ai_inferred_confidence: float = Field(default=0.6, ge=0.0, le=0.75)
    auto_check_knowledge_impact_on_correction: bool = True


class AutomationConfig(BaseModel):
    """低风险自动运行与高风险操作保护策略配置（v2.0）。"""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    auto_process_inbox: bool = True
    auto_notion_sync_interval_minutes: int = Field(default=180, ge=5, le=10080)
    auto_backup_interval_minutes: int = Field(default=1440, ge=30, le=43200)
    auto_daily_summary: bool = True
    protect_high_risk_operations: bool = True


class SettingsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app_name: str = "Project Memory OS"
    version: str = __version__
    environment: str = "development"
    paths: PathsConfig = Field(default_factory=PathsConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    api: APIConfig = Field(default_factory=APIConfig)
    jobs: JobsConfig = Field(default_factory=JobsConfig)
    notion: NotionConfig = Field(default_factory=NotionConfig)
    backup: BackupConfig = Field(default_factory=BackupConfig)
    obsidian: ObsidianConfig = Field(default_factory=ObsidianConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    automation: AutomationConfig = Field(default_factory=AutomationConfig)


class ScanOptionsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    initial_scan_read_only: bool = True
    large_file_metadata_only: bool = True
    follow_symlinks: bool = False


class SourcesConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    local_directories: list[str] = Field(default_factory=list)
    github_repositories: list[str] = Field(default_factory=list)
    scan_options: ScanOptionsConfig = Field(default_factory=ScanOptionsConfig)


class ExclusionsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    excluded_directory_names: list[str] = Field(default_factory=list)
    excluded_file_patterns: list[str] = Field(default_factory=list)
    excluded_path_fragments: list[str] = Field(default_factory=list)


class ProviderEndpointConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    enabled: bool = False
    default_model: str = ""
    embedding_model: str = ""


class BudgetConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    monthly_spending_limit_usd: float = Field(default=10.0, ge=0.0)
    daily_spending_limit_usd: float = Field(default=2.0, ge=0.0)
    per_task_max_tokens: int = Field(default=32000, ge=256)
    auto_pause_on_budget_reached: bool = True
    allow_automatic_budget_increase: bool = False
    allow_silent_paid_fallback: bool = False


class AIRoutingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    providers: dict[str, ProviderEndpointConfig] = Field(default_factory=dict)
    task_routing: dict[str, str] = Field(default_factory=dict)
    budget: BudgetConfig = Field(default_factory=BudgetConfig)


class AdmissionPolicyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    auto_archive_verified_high_value: bool = True
    min_reusability_score_for_auto_archive: float = Field(default=70.0, ge=0.0, le=100.0)
    allow_archiving_unverified_as_marked: bool = True
    exclude_low_value_temporary_files: bool = True
    block_sensitive_from_ai: bool = True
    block_sensitive_from_cloud_sync: bool = True


class VersioningPolicyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    immutable_versions: bool = True
    reset_validation_on_new_version: bool = True
    suppress_identical_hash_versions: bool = True


class DestructiveOpsPolicyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    require_explicit_user_authorization: bool = True
    never_modify_original_project_files: bool = True
    never_auto_execute_external_code: bool = True


class PoliciesConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    admission: AdmissionPolicyConfig = Field(default_factory=AdmissionPolicyConfig)
    versioning: VersioningPolicyConfig = Field(default_factory=VersioningPolicyConfig)
    destructive_operations: DestructiveOpsPolicyConfig = Field(
        default_factory=DestructiveOpsPolicyConfig
    )


class AppConfig(BaseModel):
    """聚合后的运行时强类型配置对象。"""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    project_root: Path
    config_dir: Path
    settings: SettingsConfig = Field(default_factory=SettingsConfig)
    sources: SourcesConfig = Field(default_factory=SourcesConfig)
    exclusions: ExclusionsConfig = Field(default_factory=ExclusionsConfig)
    ai_routing: AIRoutingConfig = Field(default_factory=AIRoutingConfig)
    policies: PoliciesConfig = Field(default_factory=PoliciesConfig)
    db_path_override: Path | None = None

    def _resolve_path(self, raw_path: str) -> Path:
        path = Path(raw_path).expanduser()
        if path.is_absolute():
            return path.resolve()
        return (self.project_root / path).resolve()

    @property
    def data_dir(self) -> Path:
        return self._resolve_path(self.settings.paths.data_dir)

    @property
    def logs_dir(self) -> Path:
        return self._resolve_path(self.settings.paths.logs_dir)

    @property
    def backups_dir(self) -> Path:
        raw = (self.settings.paths.backups_dir or "").strip()
        if not raw or raw.lower() in {"auto", "auto_non_system"}:
            return suggest_default_backups_dir(self.project_root)
        candidate = self._resolve_path(raw)
        # 若配置的盘符在当前 Windows 主机上不存在，自动回退至可用非系统盘或项目 backups 目录
        if os.name == "nt" and candidate.drive and not Path(f"{candidate.drive}\\").exists():
            return suggest_default_backups_dir(self.project_root)
        return candidate

    @property
    def migrations_dir(self) -> Path:
        candidate = self._resolve_path(self.settings.paths.migrations_dir)
        if candidate.is_dir():
            return candidate
        bundled = (get_bundle_root() / "migrations").resolve()
        if bundled.is_dir():
            return bundled
        return candidate

    @property
    def database_dir(self) -> Path:
        return self.data_dir / "database"

    @property
    def db_path(self) -> Path:
        if self.db_path_override is not None:
            return self.db_path_override.resolve()
        return self.database_dir / self.settings.database.filename

    @property
    def cas_dir(self) -> Path:
        return self.data_dir / self.settings.storage.cas_subdir

    @property
    def log_file_path(self) -> Path:
        return self.logs_dir / self.settings.logging.filename

    @property
    def vault_dir(self) -> Path:
        raw = self.settings.obsidian.vault_dir.strip()
        if raw:
            return self._resolve_path(raw)
        return (self.data_dir / "vault").resolve()

    def ensure_runtime_directories(self) -> None:
        """按需创建所有运行时目录（幂等，不影响已有文件）。"""
        required_dirs = [
            self.data_dir,
            self.database_dir,
            self.data_dir / "assets",
            self.cas_dir,
            self.data_dir / "projects",
            self.data_dir / "knowledge",
            self.data_dir / "indexes",
            self.data_dir / "staging",
            self.logs_dir,
            self.backups_dir,
        ]
        if self.db_path_override is not None:
            required_dirs.append(self.db_path_override.parent)
        for directory in required_dirs:
            directory.mkdir(parents=True, exist_ok=True)


def _read_yaml_file(path: Path, required: bool = False) -> dict[str, Any]:
    if not path.exists():
        if required:
            raise ConfigurationError(f"必需的配置文件不存在: {path}")
        return {}
    try:
        raw_text = path.read_text(encoding="utf-8")
        data = yaml.safe_load(raw_text)
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigurationError(f"读取配置文件失败 ({path}): {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigurationError(f"配置文件顶层必须为键值映射对象: {path}")
    return data


def suggest_default_data_dir(
    project_root: Path,
    folder_name: str = "ProjectMemoryOSData",
) -> Path:
    """根据当前系统可用盘符给出建议的数据目录。

    遵循架构约束：若存在非系统盘（如 D:）则优先建议，但绝不假设特定盘符必然存在。
    """
    if os.name == "nt":
        system_drive = os.environ.get("SystemDrive", "C:").rstrip("\\").upper()
        for letter in string.ascii_uppercase:
            drive = f"{letter}:"
            if drive == system_drive:
                continue
            drive_root = Path(f"{drive}\\")
            try:
                if drive_root.exists() and drive_root.is_dir():
                    return drive_root / folder_name
            except OSError:
                continue
    return (project_root / "data").resolve()


def suggest_default_backups_dir(
    project_root: Path,
    folder_name: str = "ProjectMemoryOSBackups",
) -> Path:
    """优先返回 D:\\ProjectMemoryOSBackups；若无 D 盘则顺延其他非系统盘，最后回退项目 backups 目录。"""
    if os.name == "nt":
        d_root = Path("D:\\")
        try:
            if d_root.exists() and d_root.is_dir():
                return d_root / folder_name
        except OSError:
            pass
        system_drive = os.environ.get("SystemDrive", "C:").rstrip("\\").upper()
        for letter in string.ascii_uppercase:
            drive = f"{letter}:"
            if drive in (system_drive, "D:"):
                continue
            drive_root = Path(f"{drive}\\")
            try:
                if drive_root.exists() and drive_root.is_dir():
                    return drive_root / folder_name
            except OSError:
                continue
    return (project_root / "backups").resolve()


PORTABLE_MARKER_FILENAME = "PORTABLE_MODE"


def is_frozen_bundle() -> bool:
    """判断当前是否运行在 PyInstaller 等冻结打包二进制中。"""
    return bool(getattr(sys, "frozen", False))


def get_bundle_root() -> Path:
    """返回只读程序资源根目录（冻结模式指向 _MEIPASS/程序目录，源码模式指向项目根目录）。"""
    if is_frozen_bundle():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def get_frozen_runtime_root(env: dict[str, str] | None = None) -> Path:
    """解析冻结二进制模式下的可写运行根目录（优先 PMOS_PROJECT_ROOT -> 便携模式 -> %LOCALAPPDATA%）。"""
    environ = os.environ if env is None else env
    env_root = (environ.get("PMOS_PROJECT_ROOT") or "").strip()
    if env_root:
        return Path(env_root).expanduser().resolve()

    exe_dir = Path(sys.executable).resolve().parent
    if (exe_dir / PORTABLE_MARKER_FILENAME).is_file():
        return exe_dir

    if os.name == "nt":
        local_app_data = (environ.get("LOCALAPPDATA") or "").strip()
        base = Path(local_app_data) if local_app_data else (Path.home() / "AppData" / "Local")
        return (base / "ProjectMemoryOS").resolve()

    return (Path.home() / ".local" / "share" / "ProjectMemoryOS").resolve()


def seed_default_configs_if_missing(target_config_dir: Path, bundle_root: Path | None = None) -> None:
    """冻结版首次启动时，将只读默认 YAML 配置模板复制到可写配置目录（绝不覆盖已有配置）。"""
    source_dir = ((bundle_root or get_bundle_root()) / "config").resolve()
    if not source_dir.is_dir():
        return
    target_config_dir.mkdir(parents=True, exist_ok=True)
    for yaml_file in sorted(source_dir.glob("*.yaml")):
        dest = target_config_dir / yaml_file.name
        if not dest.exists():
            shutil.copy2(yaml_file, dest)


class ConfigManager:
    """负责加载、校验并解析 Project Memory OS 配置。"""

    @staticmethod
    def default_project_root() -> Path:
        if is_frozen_bundle():
            return get_frozen_runtime_root()
        return Path(__file__).resolve().parents[2]

    @classmethod
    def load(
        cls,
        project_root: Path | str | None = None,
        config_dir: Path | str | None = None,
        env: dict[str, str] | None = None,
    ) -> AppConfig:
        environ = dict(os.environ) if env is None else dict(env)
        if project_root is not None:
            root = Path(project_root).expanduser().resolve()
        elif is_frozen_bundle():
            root = get_frozen_runtime_root(environ)
        else:
            root = cls.default_project_root()

        if config_dir is not None:
            resolved_config_dir = Path(config_dir).expanduser().resolve()
        elif environ.get("PMOS_CONFIG_DIR"):
            resolved_config_dir = Path(environ["PMOS_CONFIG_DIR"]).expanduser().resolve()
        else:
            resolved_config_dir = (root / "config").resolve()

        if is_frozen_bundle() and not (resolved_config_dir / "settings.yaml").is_file():
            seed_default_configs_if_missing(resolved_config_dir)

        settings_data = _read_yaml_file(resolved_config_dir / "settings.yaml", required=False)
        sources_data = _read_yaml_file(resolved_config_dir / "sources.yaml", required=False)
        exclusions_data = _read_yaml_file(resolved_config_dir / "exclusions.yaml", required=False)
        ai_routing_data = _read_yaml_file(resolved_config_dir / "ai_routing.yaml", required=False)
        policies_data = _read_yaml_file(resolved_config_dir / "policies.yaml", required=False)

        try:
            # 旧版安装保留用户的 YAML。版本始终来自当前程序，不覆写用户文件。
            settings = SettingsConfig.model_validate({**settings_data, "version": __version__})
            sources = SourcesConfig.model_validate(sources_data)
            exclusions = ExclusionsConfig.model_validate(exclusions_data)
            ai_routing = AIRoutingConfig.model_validate(ai_routing_data)
            policies = PoliciesConfig.model_validate(policies_data)
        except PydanticValidationError as exc:
            raise ConfigurationError(f"配置校验失败: {exc}") from exc

        # 环境变量覆盖（优先级高于 YAML 文件）
        if environ.get("PMOS_DATA_DIR"):
            settings.paths.data_dir = environ["PMOS_DATA_DIR"]
        if environ.get("PMOS_LOGS_DIR"):
            settings.paths.logs_dir = environ["PMOS_LOGS_DIR"]
        if environ.get("PMOS_BACKUPS_DIR"):
            settings.paths.backups_dir = environ["PMOS_BACKUPS_DIR"]
        if environ.get("PMOS_MIGRATIONS_DIR"):
            settings.paths.migrations_dir = environ["PMOS_MIGRATIONS_DIR"]
        if environ.get("PMOS_VAULT_DIR"):
            settings.obsidian.vault_dir = environ["PMOS_VAULT_DIR"]
        if environ.get("PMOS_LOG_LEVEL"):
            level_upper = environ["PMOS_LOG_LEVEL"].strip().upper()
            if level_upper not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
                raise ConfigurationError(f"无效的日志级别 PMOS_LOG_LEVEL={level_upper!r}")
            settings.logging.level = level_upper  # type: ignore[assignment]
        if environ.get("PMOS_API_HOST"):
            settings.api.host = environ["PMOS_API_HOST"].strip()
        if environ.get("PMOS_API_PORT"):
            try:
                port_val = int(environ["PMOS_API_PORT"])
            except ValueError as exc:
                raise ConfigurationError(f"无效的端口号 PMOS_API_PORT={environ['PMOS_API_PORT']!r}") from exc
            if not (1024 <= port_val <= 65535):
                raise ConfigurationError(f"端口号超出允许范围 (1024-65535): {port_val}")
            settings.api.port = port_val

        db_path_override: Path | None = None
        if environ.get("PMOS_DB_PATH"):
            db_path_override = Path(environ["PMOS_DB_PATH"]).expanduser().resolve()

        return AppConfig(
            project_root=root,
            config_dir=resolved_config_dir,
            settings=settings,
            sources=sources,
            exclusions=exclusions,
            ai_routing=ai_routing,
            policies=policies,
            db_path_override=db_path_override,
        )
