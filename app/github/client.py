"""GitHub REST API 选择性分析与仓库身份同步模块（Milestone 2）。

遵循规范第 6 节核心安全与产品规则：
- 仅使用只读最小权限访问公开或授权私有仓库，绝不将 Token 写入代码、SQLite、日志或 YAML。
- 按 GitHub Repository ID 作为唯一身份标识（而非仅按仓库名），避免改名或重复记录。
- 严格区分外部参考与本地验证状态（external_reference / locally_inspected / locally_installed /
  locally_verified / used_in_actual_project），热门仓库绝不自动标记为已验证。
- 实现 Level 1（清单）/ Level 2（关键文件选择性分析）/ Level 3（显式按需深度分析标记），
  默认不对所有仓库执行深度分析，绝不自动执行下载的任何外部代码。
"""

from __future__ import annotations

import base64
import json
import logging
import os
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field

from app.core.audit import AuditManager
from app.core.exceptions import MemoryOSError, ValidationError
from app.discovery.source_manager import SourceRegistryManager
from app.security.credentials import CredentialManager
from app.storage.database import DatabaseManager

_IMPORTANT_FILENAMES = frozenset(
    {
        "pyproject.toml",
        "requirements.txt",
        "package.json",
        "cargo.toml",
        "go.mod",
        "dockerfile",
        "docker-compose.yml",
        "docker-compose.yaml",
    }
)


class GitHubVerificationTier(StrEnum):
    EXTERNAL_REFERENCE = "external_reference"
    LOCALLY_INSPECTED = "locally_inspected"
    LOCALLY_INSTALLED = "locally_installed"
    LOCALLY_VERIFIED = "locally_verified"
    USED_IN_ACTUAL_PROJECT = "used_in_actual_project"


class GitHubRepoRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    github_repo_id: int
    full_name: str
    name: str
    owner: str
    description: str = ""
    language: str = ""
    license_name: str = ""
    default_branch: str = "main"
    html_url: str = ""
    clone_url: str = ""
    is_private: bool = False
    analysis_level: int = 1
    verification_tier: GitHubVerificationTier = GitHubVerificationTier.EXTERNAL_REFERENCE
    local_project_id: str | None = None
    readme_excerpt: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
    last_pushed_at: str | None = None
    synced_at: str


class GitHubSyncResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    repo: GitHubRepoRecord
    skipped_unchanged: bool
    important_files_detected: list[str] = Field(default_factory=list)


class GitHubDiscoveryService:
    """基于 GitHub REST API 的只读分层选择性分析客户端。"""

    API_BASE = "https://api.github.com"

    def __init__(
        self,
        db: DatabaseManager,
        sources: SourceRegistryManager,
        audit: AuditManager,
        *,
        credentials: CredentialManager | None = None,
        http_client: httpx.Client | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._sources = sources
        self._audit = audit
        self._credentials = credentials
        self._external_client = http_client
        self._logger = logger or logging.getLogger("pmos.github")

    def _build_headers(self, token: str | None) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "ProjectMemoryOS/1.0",
        }
        resolved_token = token
        if not resolved_token and self._credentials is not None:
            resolved_token = self._credentials.get_credential("github")
        if not resolved_token:
            resolved_token = os.environ.get("GITHUB_TOKEN") or os.environ.get("PMOS_GITHUB_TOKEN")
        if resolved_token:
            headers["Authorization"] = f"Bearer {resolved_token.strip()}"
        return headers

    def _get_json(
        self,
        path: str,
        *,
        token: str | None = None,
        allow_404: bool = False,
    ) -> Any:
        url = f"{self.API_BASE}{path}"
        headers = self._build_headers(token)
        last_exc: Exception | None = None
        resp: httpx.Response | None = None
        max_attempts = 1 if self._external_client is not None else 3
        for attempt in range(max_attempts):
            try:
                if self._external_client is not None:
                    resp = self._external_client.get(url, headers=headers)
                else:
                    with httpx.Client(timeout=20.0, follow_redirects=True) as client:
                        resp = client.get(url, headers=headers)
                break
            except (httpx.ConnectError, httpx.TimeoutException, httpx.RemoteProtocolError) as exc:
                last_exc = exc
                if attempt + 1 < max_attempts:
                    time.sleep(0.6 * (attempt + 1))
                    continue
                raise MemoryOSError(
                    f"连接 GitHub API 失败（网络/TLS 中断，请检查网络或代理设置）: {exc}"
                ) from exc

        assert resp is not None
        if resp.status_code == 404 and allow_404:
            return None
        if resp.status_code in (401, 403):
            raise MemoryOSError(
                f"GitHub API 访问受限或需要授权 (HTTP {resp.status_code})，请通过安全凭据机制配置只读 Token。"
            )
        if resp.status_code >= 400:
            raise MemoryOSError(f"GitHub API 请求失败 (HTTP {resp.status_code}): {path}")
        return resp.json()

    @staticmethod
    def _row_to_repo(row: sqlite3.Row) -> GitHubRepoRecord:
        return GitHubRepoRecord(
            id=row["id"],
            github_repo_id=int(row["github_repo_id"]),
            full_name=row["full_name"],
            name=row["name"],
            owner=row["owner"],
            description=row["description"],
            language=row["language"],
            license_name=row["license_name"],
            default_branch=row["default_branch"],
            html_url=row["html_url"],
            clone_url=row["clone_url"],
            is_private=bool(row["is_private"]),
            analysis_level=int(row["analysis_level"]),
            verification_tier=GitHubVerificationTier(row["verification_tier"]),
            local_project_id=row["local_project_id"],
            readme_excerpt=row["readme_excerpt"],
            metadata=json.loads(row["metadata_json"] or "{}"),
            last_pushed_at=row["last_pushed_at"],
            synced_at=row["synced_at"],
        )

    def sync_repository(
        self,
        full_name: str,
        *,
        analysis_level: int = 1,
        token: str | None = None,
        local_project_id: str | None = None,
        force: bool = False,
        actor: str = "system",
    ) -> GitHubSyncResult:
        """按 Level 1 / Level 2 / Level 3 选择性同步 GitHub 仓库元数据（严格只读，不执行代码）。"""
        cleaned = full_name.strip().strip("/")
        if "/" not in cleaned or len(cleaned.split("/")) != 2:
            raise ValidationError(f"仓库名必须为 'owner/repo': {full_name!r}")
        if analysis_level not in (1, 2, 3):
            raise ValidationError("analysis_level 必须为 1、2 或 3")

        repo_payload = self._get_json(f"/repos/{cleaned}", token=token)
        github_repo_id = int(repo_payload["id"])
        pushed_at = repo_payload.get("pushed_at")

        # 增量同步判定：若同一 Repository ID 的 pushed_at 与分析深度未变化，跳过重复拉取
        existing_row = self._db.query_one(
            "SELECT * FROM github_repositories WHERE github_repo_id = ?",
            (github_repo_id,),
        )
        if (
            not force
            and existing_row is not None
            and existing_row["last_pushed_at"] == pushed_at
            and int(existing_row["analysis_level"]) >= analysis_level
        ):
            rec = self._row_to_repo(existing_row)
            return GitHubSyncResult(
                repo=rec,
                skipped_unchanged=True,
                important_files_detected=rec.metadata.get("important_files", []),
            )

        # Level 1：仓库清单（README、目录树顶层、Release 元数据、License）
        readme_excerpt = ""
        readme_payload = self._get_json(f"/repos/{cleaned}/readme", token=token, allow_404=True)
        if isinstance(readme_payload, dict) and readme_payload.get("content"):
            try:
                decoded = base64.b64decode(readme_payload["content"]).decode("utf-8", errors="replace")
                readme_excerpt = decoded[:2000]
            except Exception:
                readme_excerpt = ""

        default_branch = str(repo_payload.get("default_branch") or "main")
        tree_payload = self._get_json(
            f"/repos/{cleaned}/git/trees/{default_branch}", token=token, allow_404=True
        )
        top_entries: list[str] = []
        if isinstance(tree_payload, dict) and isinstance(tree_payload.get("tree"), list):
            top_entries = [str(item.get("path", "")) for item in tree_payload["tree"][:100]]

        release_payload = self._get_json(
            f"/repos/{cleaned}/releases/latest", token=token, allow_404=True
        )
        latest_release = (
            release_payload.get("tag_name") if isinstance(release_payload, dict) else None
        )

        # Level 2：关键依赖清单与工程配置选择性识别（只读）
        important_files: list[str] = []
        if analysis_level >= 2:
            for entry in top_entries:
                low = entry.lower()
                if low in _IMPORTANT_FILENAMES or low.startswith(".github/workflows"):
                    important_files.append(entry)

        # Level 3：仅显式请求时标记深度分析元信息（不默认触发，也不自动执行代码）
        deep_analysis_ready = analysis_level == 3

        metadata: dict[str, Any] = {
            "stargazers_count": int(repo_payload.get("stargazers_count") or 0),
            "forks_count": int(repo_payload.get("forks_count") or 0),
            "topics": list(repo_payload.get("topics") or []),
            "top_level_entries": top_entries,
            "latest_release": latest_release,
            "important_files": important_files,
            "deep_analysis_requested": deep_analysis_ready,
            "auto_execution_disabled": True,
        }

        license_obj = repo_payload.get("license")
        license_name = str(license_obj.get("spdx_id") or license_obj.get("name") or "") if isinstance(license_obj, dict) else ""
        synced_at = datetime.now(timezone.utc).isoformat()
        owner_login = str((repo_payload.get("owner") or {}).get("login") or cleaned.split("/")[0])
        actual_full_name = str(repo_payload.get("full_name") or cleaned)
        actual_name = str(repo_payload.get("name") or cleaned.split("/")[1])

        def _upsert(conn: sqlite3.Connection) -> GitHubRepoRecord:
            row = conn.execute(
                "SELECT * FROM github_repositories WHERE github_repo_id = ?",
                (github_repo_id,),
            ).fetchone()
            if row is None:
                rec_id = str(uuid.uuid4())
                # 严格规则：任何新同步的 GitHub 仓库一律标记为 external_reference，绝不因 star 高而标为 verified
                conn.execute(
                    """
                    INSERT INTO github_repositories (
                        id, github_repo_id, full_name, name, owner, description,
                        language, license_name, default_branch, html_url, clone_url,
                        is_private, analysis_level, verification_tier, local_project_id,
                        readme_excerpt, metadata_json, last_pushed_at, synced_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rec_id,
                        github_repo_id,
                        actual_full_name,
                        actual_name,
                        owner_login,
                        str(repo_payload.get("description") or ""),
                        str(repo_payload.get("language") or ""),
                        license_name,
                        default_branch,
                        str(repo_payload.get("html_url") or ""),
                        str(repo_payload.get("clone_url") or ""),
                        1 if repo_payload.get("private") else 0,
                        analysis_level,
                        GitHubVerificationTier.EXTERNAL_REFERENCE.value,
                        local_project_id,
                        readme_excerpt,
                        json.dumps(metadata, ensure_ascii=False),
                        pushed_at,
                        synced_at,
                    ),
                )
            else:
                rec_id = row["id"]
                conn.execute(
                    """
                    UPDATE github_repositories
                    SET full_name = ?, name = ?, owner = ?, description = ?,
                        language = ?, license_name = ?, default_branch = ?,
                        html_url = ?, clone_url = ?, is_private = ?,
                        analysis_level = MAX(analysis_level, ?),
                        local_project_id = COALESCE(?, local_project_id),
                        readme_excerpt = ?, metadata_json = ?,
                        last_pushed_at = ?, synced_at = ?
                    WHERE github_repo_id = ?
                    """,
                    (
                        actual_full_name,
                        actual_name,
                        owner_login,
                        str(repo_payload.get("description") or ""),
                        str(repo_payload.get("language") or ""),
                        license_name,
                        default_branch,
                        str(repo_payload.get("html_url") or ""),
                        str(repo_payload.get("clone_url") or ""),
                        1 if repo_payload.get("private") else 0,
                        analysis_level,
                        local_project_id,
                        readme_excerpt,
                        json.dumps(metadata, ensure_ascii=False),
                        pushed_at,
                        synced_at,
                        github_repo_id,
                    ),
                )

            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="github.sync_repository",
                target_type="github_repo",
                target_id=str(github_repo_id),
                details={
                    "full_name": actual_full_name,
                    "analysis_level": analysis_level,
                    "verification_tier": GitHubVerificationTier.EXTERNAL_REFERENCE.value,
                },
            )
            final_row = conn.execute(
                "SELECT * FROM github_repositories WHERE github_repo_id = ?",
                (github_repo_id,),
            ).fetchone()
            assert final_row is not None
            return self._row_to_repo(final_row)

        saved = self._db.write_transaction(_upsert)
        # 确保该仓库在 source_registry 中有同步游标记录
        reg = self._sources.register_github_source(actual_full_name, actor=actor)
        self._sources.update_scan_cursor(reg.id, sync_cursor=pushed_at, scanned_at=synced_at)

        return GitHubSyncResult(
            repo=saved,
            skipped_unchanged=False,
            important_files_detected=important_files,
        )

    def get_by_repo_id(self, github_repo_id: int) -> GitHubRepoRecord | None:
        row = self._db.query_one(
            "SELECT * FROM github_repositories WHERE github_repo_id = ?",
            (github_repo_id,),
        )
        return self._row_to_repo(row) if row is not None else None

    def list_repositories(self) -> list[GitHubRepoRecord]:
        rows = self._db.query_all(
            "SELECT * FROM github_repositories ORDER BY synced_at DESC"
        )
        return [self._row_to_repo(row) for row in rows]
