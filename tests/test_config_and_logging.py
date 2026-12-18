"""配置管理与结构化脱敏日志单元测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.config import ConfigManager, suggest_default_data_dir
from app.core.exceptions import ConfigurationError
from app.core.logging_config import close_logger_handlers, configure_logging, redact_text, redact_value

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_load_default_configs() -> None:
    config = ConfigManager.load(project_root=PROJECT_ROOT, env={})
    assert config.settings.app_name == "Project Memory OS"
    assert config.settings.database.wal_mode is True
    assert config.settings.database.foreign_keys is True
    assert config.ai_routing.budget.monthly_spending_limit_usd == 10.0
    assert config.ai_routing.budget.allow_silent_paid_fallback is False
    assert "node_modules" in config.exclusions.excluded_directory_names
    assert ".env" in config.exclusions.excluded_file_patterns
    assert config.policies.versioning.immutable_versions is True
    assert config.policies.versioning.reset_validation_on_new_version is True


def test_env_overrides_and_directory_creation(tmp_path: Path) -> None:
    custom_data = tmp_path / "custom_data"
    custom_logs = tmp_path / "custom_logs"
    custom_db = tmp_path / "custom_db" / "override.db"
    config = ConfigManager.load(
        project_root=PROJECT_ROOT,
        env={
            "PMOS_DATA_DIR": str(custom_data),
            "PMOS_LOGS_DIR": str(custom_logs),
            "PMOS_DB_PATH": str(custom_db),
            "PMOS_LOG_LEVEL": "DEBUG",
        },
    )
    config.ensure_runtime_directories()

    assert config.data_dir == custom_data.resolve()
    assert config.logs_dir == custom_logs.resolve()
    assert config.db_path == custom_db.resolve()
    assert config.settings.logging.level == "DEBUG"
    assert config.cas_dir.is_dir()
    assert config.database_dir.is_dir()


def test_invalid_log_level_raises_configuration_error() -> None:
    with pytest.raises(ConfigurationError):
        ConfigManager.load(project_root=PROJECT_ROOT, env={"PMOS_LOG_LEVEL": "VERBOSE"})


def test_invalid_yaml_raises_configuration_error(tmp_path: Path) -> None:
    bad_cfg_dir = tmp_path / "bad_cfg"
    bad_cfg_dir.mkdir()
    (bad_cfg_dir / "settings.yaml").write_text("paths:\n  unknown_key: 123\n", encoding="utf-8")
    with pytest.raises(ConfigurationError):
        ConfigManager.load(project_root=PROJECT_ROOT, config_dir=bad_cfg_dir, env={})


def test_suggest_default_data_dir_returns_valid_path(tmp_path: Path) -> None:
    suggested = suggest_default_data_dir(tmp_path)
    assert isinstance(suggested, Path)
    assert suggested.name in ("ProjectMemoryOSData", "data")


def test_structured_logging_redacts_secrets(tmp_path: Path) -> None:
    config = ConfigManager.load(
        project_root=PROJECT_ROOT,
        env={
            "PMOS_DATA_DIR": str(tmp_path / "data"),
            "PMOS_LOGS_DIR": str(tmp_path / "logs"),
            "PMOS_BACKUPS_DIR": str(tmp_path / "backups"),
        },
    )
    logger = configure_logging(config, logger_name="pmos.test.redaction")
    try:
        logger.info(
            "测试凭据脱敏 sk-secret" "1234567890abcd ghp_" "1234567890abcdef1234 AIzaSy" "TestKeyValue1234567890",
            extra={"api_key": "should-never-appear", "safe_field": "ok"},
        )
    finally:
        close_logger_handlers(logger)

    raw_log = config.log_file_path.read_text(encoding="utf-8").strip()
    record = json.loads(raw_log)
    assert "sk-secret" "1234567890abcd" not in raw_log
    assert "ghp_" "1234567890abcdef1234" not in raw_log
    assert "AIzaSy" "TestKeyValue1234567890" not in raw_log
    assert "should-never-appear" not in raw_log
    assert record["context"]["api_key"] == "[REDACTED]"
    assert record["context"]["safe_field"] == "ok"
    assert "[REDACTED]" in redact_text("token=my_super_secret_token_999")
    assert redact_value({"password": "123", "ok": "val"}) == {"password": "[REDACTED]", "ok": "val"}
