"""Notion 六大云端镜像数据库 Schema 与属性序列化工具（规范第 11 节）。

管理以下 6 个规范数据库：
1. Projects
2. Assets
3. Versions
4. Knowledge
5. Validation Records
6. Sources

安全约束：
- 大二进制文件绝不直接上传字节内容，仅同步元数据、SHA-256 哈希、本地引用与备份参考。
- 文本字段严格截断至 Notion 单块 2000 字符安全上限，避免 API 400 校验错误。
"""

from __future__ import annotations

import hashlib
import json
from enum import StrEnum
from typing import Any


class NotionEntityType(StrEnum):
    PROJECTS = "projects"
    ASSETS = "assets"
    VERSIONS = "versions"
    KNOWLEDGE = "knowledge"
    VALIDATION_RECORDS = "validation_records"
    SOURCES = "sources"


NOTION_DATABASE_TITLES: dict[NotionEntityType, str] = {
    NotionEntityType.PROJECTS: "PMOS - Projects（项目库）",
    NotionEntityType.ASSETS: "PMOS - Assets（资产库）",
    NotionEntityType.VERSIONS: "PMOS - Versions（不可变版本历史）",
    NotionEntityType.KNOWLEDGE: "PMOS - Knowledge（可复用知识库）",
    NotionEntityType.VALIDATION_RECORDS: "PMOS - Validation Records（版本验证记录）",
    NotionEntityType.SOURCES: "PMOS - Sources（注册数据源）",
}


def _rt(text: str, *, max_len: int = 1900) -> dict[str, Any]:
    cleaned = (text or "")[:max_len]
    return {"rich_text": [{"type": "text", "text": {"content": cleaned}}] if cleaned else []}


def _title(text: str, *, max_len: int = 200) -> dict[str, Any]:
    cleaned = (text or "Untitled")[:max_len]
    return {"title": [{"type": "text", "text": {"content": cleaned}}]}


def _select(value: str) -> dict[str, Any]:
    cleaned = (value or "").strip()
    return {"select": {"name": cleaned[:100]} if cleaned else None}


def _multi_select(values: list[str]) -> dict[str, Any]:
    cleaned = [v.strip().replace(",", " ")[:90] for v in values if v and v.strip()]
    seen: list[str] = []
    for item in cleaned:
        if item not in seen:
            seen.append(item)
    return {"multi_select": [{"name": v} for v in seen[:20]]}


def build_database_schema(entity_type: NotionEntityType) -> dict[str, Any]:
    """返回指定 Notion 数据库的标准 properties 定义。"""
    if entity_type == NotionEntityType.PROJECTS:
        return {
            "Name": {"title": {}},
            "InternalUUID": {"rich_text": {}},
            "ProjectType": {"select": {}},
            "Status": {"select": {}},
            "Origin": {"select": {}},
            "TechStack": {"multi_select": {}},
            "Description": {"rich_text": {}},
            "UpdatedAt": {"rich_text": {}},
        }
    if entity_type == NotionEntityType.ASSETS:
        return {
            "Name": {"title": {}},
            "InternalUUID": {"rich_text": {}},
            "ProjectUUID": {"rich_text": {}},
            "AssetType": {"select": {}},
            "ValidationStatus": {"select": {}},
            "ReusabilityScore": {"number": {"format": "number"}},
            "SecurityClassification": {"select": {}},
            "CurrentVersion": {"number": {"format": "number"}},
            "ContentHash": {"rich_text": {}},
            "SourceLocation": {"rich_text": {}},
            "StorageLocation": {"rich_text": {}},
            "BackupReference": {"rich_text": {}},
            "AttachmentPolicy": {"select": {}},
            "Tags": {"multi_select": {}},
            "RelatedAssets": {"rich_text": {}},
            "Summary": {"rich_text": {}},
            "UsageInstructions": {"rich_text": {}},
            "UpdatedAt": {"rich_text": {}},
        }
    if entity_type == NotionEntityType.VERSIONS:
        return {
            "Name": {"title": {}},
            "InternalUUID": {"rich_text": {}},
            "AssetUUID": {"rich_text": {}},
            "VersionNumber": {"number": {"format": "number"}},
            "ContentHash": {"rich_text": {}},
            "FileSize": {"number": {"format": "number"}},
            "StorageURI": {"rich_text": {}},
            "ChangeDescription": {"rich_text": {}},
            "CreatedAt": {"rich_text": {}},
        }
    if entity_type == NotionEntityType.KNOWLEDGE:
        return {
            "Title": {"title": {}},
            "InternalUUID": {"rich_text": {}},
            "SourceProjectUUID": {"rich_text": {}},
            "ValidationStatus": {"select": {}},
            "Confidence": {"number": {"format": "number"}},
            "ApplicableConditions": {"rich_text": {}},
            "Limitations": {"rich_text": {}},
            "SourceAssets": {"rich_text": {}},
            "Content": {"rich_text": {}},
            "UpdatedAt": {"rich_text": {}},
        }
    if entity_type == NotionEntityType.VALIDATION_RECORDS:
        return {
            "Name": {"title": {}},
            "InternalUUID": {"rich_text": {}},
            "AssetVersionUUID": {"rich_text": {}},
            "ValidationType": {"select": {}},
            "Result": {"select": {}},
            "Environment": {"rich_text": {}},
            "EvidenceURI": {"rich_text": {}},
            "Details": {"rich_text": {}},
            "CreatedAt": {"rich_text": {}},
        }
    # SOURCES
    return {
        "Location": {"title": {}},
        "InternalUUID": {"rich_text": {}},
        "SourceType": {"select": {}},
        "Enabled": {"checkbox": {}},
        "SyncCursor": {"rich_text": {}},
        "LastScannedAt": {"rich_text": {}},
    }


def serialize_project_properties(project: dict[str, Any]) -> dict[str, Any]:
    return {
        "Name": _title(project["name"]),
        "InternalUUID": _rt(project["id"]),
        "ProjectType": _select(project.get("project_type", "general")),
        "Status": _select(project.get("status", "active")),
        "Origin": _select(project.get("origin", "local")),
        "TechStack": _multi_select(list(project.get("tech_stack") or [])),
        "Description": _rt(project.get("description", "")),
        "UpdatedAt": _rt(project.get("updated_at", "")),
    }


def _redact_local_path_for_cloud(raw: str, *, fallback_prefix: str = "local") -> str:
    """脱敏本机绝对路径、file:// URI 与上级目录相对路径，避免向 Notion 云端外发目录结构。"""
    from app.security.egress import redact_local_path

    return redact_local_path(raw, fallback_prefix=fallback_prefix)


def _redact_cloud_text(raw: str, *, fallback_prefix: str = "local") -> str:
    """脱敏云端自由文本中嵌入的本机目录路径、file:// URI 与上级相对路径。"""
    from app.security.egress import redact_embedded_local_paths

    return redact_embedded_local_paths(str(raw or ""), fallback_prefix=fallback_prefix)


def serialize_asset_properties(
    asset: dict[str, Any],
    *,
    tags: list[str],
    related_summary: str,
    backup_reference: str,
    attachment_policy: str,
) -> dict[str, Any]:
    return {
        "Name": _title(asset["name"]),
        "InternalUUID": _rt(asset["id"]),
        "ProjectUUID": _rt(asset.get("project_id") or ""),
        "AssetType": _select(asset.get("asset_type", "other")),
        "ValidationStatus": _select(asset.get("validation_status", "unverified")),
        "ReusabilityScore": {"number": float(asset.get("reusability_score", 0.0))},
        "SecurityClassification": _select(asset.get("security_classification", "internal")),
        "CurrentVersion": {"number": int(asset.get("current_version", 1))},
        "ContentHash": _rt(asset.get("content_hash", "")),
        "SourceLocation": _rt(_redact_local_path_for_cloud(asset.get("source_location", ""))),
        "StorageLocation": _rt(_redact_local_path_for_cloud(asset.get("storage_location", ""))),
        "BackupReference": _rt(backup_reference),
        "AttachmentPolicy": _select(attachment_policy),
        "Tags": _multi_select(tags),
        "RelatedAssets": _rt(_redact_cloud_text(related_summary)),
        "Summary": _rt(_redact_cloud_text(asset.get("description", ""))),
        "UsageInstructions": _rt(_redact_cloud_text(asset.get("usage_instructions", ""))),
        "UpdatedAt": _rt(asset.get("updated_at", "")),
    }


def serialize_version_properties(version: dict[str, Any], *, asset_name: str) -> dict[str, Any]:
    return {
        "Name": _title(f"{asset_name} — v{version['version_number']}"),
        "InternalUUID": _rt(version["id"]),
        "AssetUUID": _rt(version["asset_id"]),
        "VersionNumber": {"number": int(version["version_number"])},
        "ContentHash": _rt(version.get("content_hash", "")),
        "FileSize": {"number": int(version.get("file_size", 0))},
        "StorageURI": _rt(_redact_local_path_for_cloud(version.get("storage_uri", ""))),
        "ChangeDescription": _rt(_redact_cloud_text(version.get("change_description", ""))),
        "CreatedAt": _rt(version.get("created_at", "")),
    }


def serialize_knowledge_properties(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "Title": _title(record["title"]),
        "InternalUUID": _rt(record["id"]),
        "SourceProjectUUID": _rt(record.get("source_project_id") or ""),
        "ValidationStatus": _select(record.get("validation_status", "unverified")),
        "Confidence": {"number": float(record.get("confidence", 0.0))},
        "ApplicableConditions": _rt(_redact_cloud_text(record.get("applicable_conditions", ""))),
        "Limitations": _rt(_redact_cloud_text(record.get("limitations", ""))),
        "SourceAssets": _rt(", ".join(record.get("source_asset_ids") or [])),
        "Content": _rt(_redact_cloud_text(record.get("content", ""))),
        "UpdatedAt": _rt(record.get("updated_at", "")),
    }


def serialize_validation_properties(rec: dict[str, Any]) -> dict[str, Any]:
    return {
        "Name": _title(f"{rec['validation_type']} [{rec['result']}]"),
        "InternalUUID": _rt(rec["id"]),
        "AssetVersionUUID": _rt(rec["asset_version_id"]),
        "ValidationType": _select(rec["validation_type"]),
        "Result": _select(rec["result"]),
        "Environment": _rt(_redact_cloud_text(rec.get("environment", ""))),
        "EvidenceURI": _rt(
            _redact_local_path_for_cloud(rec.get("evidence_uri", ""), fallback_prefix="evidence")
        ),
        "Details": _rt(_redact_cloud_text(rec.get("details", ""), fallback_prefix="evidence")),
        "CreatedAt": _rt(rec.get("created_at", "")),
    }


def serialize_source_properties(src: dict[str, Any]) -> dict[str, Any]:
    return {
        "Location": _title(_redact_local_path_for_cloud(src["source_location"])),
        "InternalUUID": _rt(src["id"]),
        "SourceType": _select(src["source_type"]),
        "Enabled": {"checkbox": bool(src.get("enabled", True))},
        "SyncCursor": _rt(src.get("sync_cursor") or ""),
        "LastScannedAt": _rt(src.get("last_scanned_at") or ""),
    }


def compute_payload_fingerprint(payload: dict[str, Any]) -> str:
    """对规范化 JSON 载荷计算确定性 SHA-256 指纹，用于增量变更检测。"""
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def extract_property_text(properties: dict[str, Any], key: str) -> str:
    """安全提取 Notion 页面属性中的 title / rich_text / select 纯文本。"""
    prop = properties.get(key)
    if not isinstance(prop, dict):
        return ""
    for list_key in ("title", "rich_text"):
        if list_key in prop and isinstance(prop[list_key], list):
            parts = [
                str(item.get("plain_text") or (item.get("text") or {}).get("content") or "")
                for item in prop[list_key]
                if isinstance(item, dict)
            ]
            return "".join(parts).strip()
    if "select" in prop and isinstance(prop["select"], dict):
        return str(prop["select"].get("name") or "").strip()
    return ""


def build_memories_database_schema() -> dict[str, Any]:
    """可选第 7 库：Personal Memories 个人长期记忆云端展示数据库 Schema。"""
    return {
        "Title": {"title": {}},
        "InternalUUID": {"rich_text": {}},
        "Category": {"select": {}},
        "VerificationStatus": {"select": {}},
        "ExpirationStatus": {"select": {}},
        "Confidence": {"number": {"format": "number"}},
        "SourceID": {"rich_text": {}},
        "Content": {"rich_text": {}},
        "UpdatedAt": {"rich_text": {}},
    }


def serialize_memory_properties(mem: dict[str, Any]) -> dict[str, Any]:
    return {
        "Title": _title(mem.get("title") or mem.get("content", "")[:60]),
        "InternalUUID": _rt(mem["memory_id"]),
        "Category": _select(mem.get("category", "experiences")),
        "VerificationStatus": _select(mem.get("verification_status", "unconfirmed")),
        "ExpirationStatus": _select(mem.get("expiration_status", "active")),
        "Confidence": {"number": float(mem.get("confidence", 0.6))},
        "SourceID": _rt(mem.get("source_id", "")),
        "Content": _rt(mem.get("content", "")),
        "UpdatedAt": _rt(mem.get("updated_at", "")),
    }
