"""Project Memory OS 结构化日志与敏感信息脱敏模块。

所有运行日志默认以 JSON Lines 格式写入 logs/ 目录，并自动拦截常见 API 密钥与 Token 模式。
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from app.core.config import AppConfig

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"), "[REDACTED_PRIVATE_KEY]"),
    (re.compile(r"(?<![A-Za-z0-9_])sk-[A-Za-z0-9_\-]{12,}"), "sk-[REDACTED]"),
    (re.compile(r"(?<![A-Za-z0-9_])gh[pousr]_[A-Za-z0-9]{16,}"), "gh_token_[REDACTED]"),
    (re.compile(r"(?<![A-Za-z0-9_])github_pat_[A-Za-z0-9_]{16,}"), "github_pat_[REDACTED]"),
    (re.compile(r"(?<![A-Za-z0-9_])AIza[0-9A-Za-z_\-]{20,}"), "AIza[REDACTED]"),
    (re.compile(r"(?<![A-Za-z0-9_])ntn_[A-Za-z0-9_\-]{16,}"), "notion_token_[REDACTED]"),
    (re.compile(r"(?<![A-Za-z0-9_])secret_[A-Za-z0-9]{20,}"), "notion_token_[REDACTED]"),
    (re.compile(r"(?<![A-Za-z0-9_])pmos_[A-Za-z0-9_\-]{16,}"), "pmos_[REDACTED]"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9_\-\.=]{12,}"), "Bearer [REDACTED]"),
    (
        re.compile(
            r"(?i)\b(api[_-]?key|access[_-]?token|token|secret[_-]?key|password|authorization)\s*([:=])\s*['\"]?([^\s,'\"}{]+)"
        ),
        r"\1\2[REDACTED]",
    ),
)

_NON_SECRET_META_KEY_SUFFIXES: tuple[str, ...] = (
    "_status",
    "_configured",
    "_count",
    "_preview",
    "_source",
    "_tokens",
    "_limit",
    "_limits",
)

_SENSITIVE_KEY_MARKERS: tuple[str, ...] = (
    "api_key",
    "apikey",
    "x-api-key",
    "secret",
    "password",
    "passwd",
    "token",
    "credential",
    "authorization",
    "private_key",
)

_RESERVED_LOG_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)


def redact_text(value: str) -> str:
    """对文本中的常见敏感凭据模式进行脱敏替换。"""
    sanitized = value
    for pattern, replacement in _SECRET_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    return sanitized


def _is_sensitive_key(key_lower: str) -> bool:
    if any(key_lower.endswith(suffix) for suffix in _NON_SECRET_META_KEY_SUFFIXES):
        return False
    return any(marker in key_lower for marker in _SENSITIVE_KEY_MARKERS)


def redact_value(value: Any) -> Any:
    """递归脱敏嵌套字典、列表与字符串中的敏感信息。"""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        sanitized_dict: dict[str, Any] = {}
        for key, item in value.items():
            key_lower = str(key).lower()
            if _is_sensitive_key(key_lower):
                sanitized_dict[str(key)] = "[REDACTED]"
            else:
                sanitized_dict[str(key)] = redact_value(item)
        return sanitized_dict
    if isinstance(value, (list, tuple)):
        return [redact_value(item) for item in value]
    return value


class StructuredJsonFormatter(logging.Formatter):
    """输出结构化 JSON Lines 日志，并对消息与附加字段自动脱敏。"""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
        }

        extra_fields: dict[str, Any] = {}
        for key, val in record.__dict__.items():
            if key not in _RESERVED_LOG_ATTRS and not key.startswith("_"):
                extra_fields[key] = val
        if extra_fields:
            payload["context"] = redact_value(extra_fields)

        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))

        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(config: AppConfig, logger_name: str = "pmos") -> logging.Logger:
    """按配置初始化结构化日志器，支持安全重建与文件轮转。"""
    config.logs_dir.mkdir(parents=True, exist_ok=True)
    log_file: Path = config.log_file_path

    logger = logging.getLogger(logger_name)
    level = getattr(logging, config.settings.logging.level, logging.INFO)
    logger.setLevel(level)
    logger.propagate = False

    # 清理旧 handler，防止多实例初始化或测试重启时句柄泄漏（Windows 文件锁尤为关键）
    close_logger_handlers(logger)

    file_handler = RotatingFileHandler(
        filename=log_file,
        maxBytes=config.settings.logging.max_bytes,
        backupCount=config.settings.logging.backup_count,
        encoding="utf-8",
    )
    if config.settings.logging.json_format:
        file_handler.setFormatter(StructuredJsonFormatter())
    else:
        file_handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(name)s - %(message)s")
        )
    logger.addHandler(file_handler)

    if config.settings.logging.console_output:
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(name)s - %(message)s")
        )
        logger.addHandler(console_handler)

    return logger


def close_logger_handlers(logger: logging.Logger) -> None:
    """安全关闭并移除日志器上所有句柄，确保 Windows 环境下不残留文件锁。"""
    for handler in list(logger.handlers):
        try:
            handler.flush()
            handler.close()
        finally:
            logger.removeHandler(handler)
