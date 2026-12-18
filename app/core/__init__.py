"""Project Memory OS 核心应用层导出（采用 PEP 562 延迟导入以避免与 app.storage 形成循环依赖）。"""

from __future__ import annotations

from importlib import import_module
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "AssetManager": ("app.core.asset_manager", "AssetManager"),
    "AuditManager": ("app.core.audit", "AuditManager"),
    "AppConfig": ("app.core.config", "AppConfig"),
    "ConfigManager": ("app.core.config", "ConfigManager"),
    "suggest_default_data_dir": ("app.core.config", "suggest_default_data_dir"),
    "MemoryOSRuntime": ("app.core.container", "MemoryOSRuntime"),
    "Asset": ("app.core.models", "Asset"),
    "AssetImportResult": ("app.core.models", "AssetImportResult"),
    "AssetRelation": ("app.core.models", "AssetRelation"),
    "AssetTag": ("app.core.models", "AssetTag"),
    "AssetType": ("app.core.models", "AssetType"),
    "AssetVersion": ("app.core.models", "AssetVersion"),
    "AuditLogEntry": ("app.core.models", "AuditLogEntry"),
    "ImportMode": ("app.core.models", "ImportMode"),
    "PathHealthReport": ("app.core.models", "PathHealthReport"),
    "Project": ("app.core.models", "Project"),
    "ProjectOrigin": ("app.core.models", "ProjectOrigin"),
    "ProjectStatus": ("app.core.models", "ProjectStatus"),
    "RelatedAssetInfo": ("app.core.models", "RelatedAssetInfo"),
    "RelationType": ("app.core.models", "RelationType"),
    "SearchQuery": ("app.core.models", "SearchQuery"),
    "SearchResponse": ("app.core.models", "SearchResponse"),
    "SearchResultItem": ("app.core.models", "SearchResultItem"),
    "SecurityClassification": ("app.core.models", "SecurityClassification"),
    "SourceType": ("app.core.models", "SourceType"),
    "ValidationStatus": ("app.core.models", "ValidationStatus"),
    "VersionAddResult": ("app.core.models", "VersionAddResult"),
    "ProjectManager": ("app.core.project_manager", "ProjectManager"),
    "VersionManager": ("app.core.version_manager", "VersionManager"),
}

__all__ = list(_EXPORTS.keys())


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = target
    val = getattr(import_module(mod_name), attr_name)
    globals()[name] = val
    return val
