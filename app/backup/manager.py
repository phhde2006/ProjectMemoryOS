"""3-2-1 加密备份、完整性校验与灾难恢复管理器（BackupManager，规范第 15 节）。

严格遵守以下核心原则：
1. SQLite 安全在线热备：始终通过 `DatabaseManager.backup_to()`（`sqlite3.Connection.backup()`）生成一致性快照，
   绝不直接拷贝正在写入的活跃数据库文件。
2. 完整恢复集：同步备份数据库快照、CAS 不可变对象库、无密钥 YAML 配置文件与逐文件 SHA-256 清单（manifest.json）。
3. 3-2-1 策略：支持本地主备份（Primary）、第二本地/外接磁盘副本（Secondary）与异地加密副本（Off-site，强制加密）。
4. 密钥分离：AES-256-GCM 加密密钥仅存于 Windows DPAPI 或用户独立介质，绝不随备份包存放。
5. 可验证的端到端恢复：恢复前先执行完整加密校验、逐文件 SHA-256 核验与数据库 `PRAGMA integrity_check`。
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sqlite3
import stat
import tarfile
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from pydantic import BaseModel, ConfigDict, Field

from app.backup.crypto import BackupCryptoManager
from app.backup.private_identity import ARCHIVE_NAME, pack_identity, read_checked
from app.security.private_identity import PrivateIdentity
from app.backup.inbox import INBOX_PREFIX, check_name, collect, restore_inbox
from app.core.audit import AuditManager
from app.core.config import AppConfig
from app.core.exceptions import (
    EntityNotFoundError,
    IntegrityError,
    SecurityPolicyError,
    ValidationError,
)
from app.security.credentials import CredentialManager
from app.storage.database import DatabaseManager
from app.storage.hashing import compute_file_sha256


class BackupRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    backup_type: str
    backup_path: str
    manifest_path: str = ""
    secondary_path: str = ""
    offsite_path: str = ""
    encrypted: bool = True
    key_fingerprint: str = ""
    archive_sha256: str = ""
    db_sha256: str = ""
    file_count: int = 0
    includes_inbox: bool = False
    inbox_file_count: int = 0
    inbox_skipped_count: int = 0
    total_size_bytes: int = 0
    verification_status: str = "pending"
    verification_details: str = ""
    status: str = "completed"
    error_message: str = ""
    created_at: str
    verified_at: str | None = None

    @property
    def includes_private_identity(self) -> bool:
        # 仅使用该归档的实测校验项。历史回执不能根据当前本机资料推断。
        return self.verification_status == "verified" and "identity=1" in self.verification_details.split(", ")


class BackupVerificationReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    backup_path: str
    valid: bool
    encrypted: bool
    key_fingerprint: str = ""
    archive_sha256: str = ""
    db_integrity: str = ""
    files_verified: int = 0
    verified_inbox_files: int = 0
    verified_private_identity: bool = False
    errors: list[str] = Field(default_factory=list)


class BackupCoverageReport(BaseModel):
    """备份与脱盘可恢复覆盖率审计报告（区分归档完整、当前可读与脱离原盘可恢复）。"""

    model_config = ConfigDict(frozen=True)

    scope: str = "curated"
    total_current_versions: int = 0
    cas_backed_count: int = 0
    reference_readable_count: int = 0
    reference_readable_unique_bytes: int = 0
    reference_drifted_count: int = 0
    reference_missing_count: int = 0
    high_rated_unprotected_ids: list[str] = Field(default_factory=list)
    drifted_asset_ids: list[str] = Field(default_factory=list)
    missing_asset_ids: list[str] = Field(default_factory=list)
    cas_corrupted_asset_ids: list[str] = Field(default_factory=list)
    latest_backup_at: str | None = None
    latest_verified_at: str | None = None
    primary_copy_present: bool = False
    has_secondary_copy: bool = False
    has_offsite_copy: bool = False
    distinct_media_count: int = 0
    meets_3_2_1: bool = False


class RestoreReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    backup_path: str
    target_data_dir: str
    target_config_dir: str | None = None
    restored_db_path: str
    restored_cas_files: int = 0
    restored_inbox_files: int = 0
    restored_private_identity: bool = False
    restored_config_files: int = 0
    offline_recoverable_versions: int = 0
    external_only_versions: int = 0
    db_integrity: str = ""
    verification: BackupVerificationReport


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _check_sqlite_integrity(db_path: Path) -> str:
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
        return str(row[0]) if row else "unknown"
    finally:
        conn.close()


def _safe_extract_tar(tar: tarfile.TarFile, dest: Path) -> None:
    """防止路径穿越攻击的安全解压。"""
    resolved_dest = dest.resolve()
    seen = set()
    for member in tar.getmembers():
        key = check_name(member.name).casefold()
        if key in seen or not member.isfile():
            raise IntegrityError("归档包含重复文件、链接或设备节点")
        seen.add(key)
        target = (resolved_dest / member.name).resolve()
        try:
            target.relative_to(resolved_dest)
        except ValueError as exc:
            raise IntegrityError(f"备份归档检测到路径穿越尝试: {member.name}") from exc
    tar.extractall(path=resolved_dest, filter="data")


class BackupManager:
    """负责创建、加密、校验、列举与全量恢复 Project Memory OS 备份归档。"""

    def __init__(
        self,
        config: AppConfig,
        db: DatabaseManager,
        credentials: CredentialManager,
        audit: AuditManager,
        logger: logging.Logger | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._credentials = credentials
        self._crypto = BackupCryptoManager(credentials)
        self._audit = audit
        self._logger = logger or logging.getLogger("pmos.backup")

    @property
    def crypto(self) -> BackupCryptoManager:
        return self._crypto

    @staticmethod
    def _validate_and_prepare_backup_dir(directory: Path | str) -> Path:
        raw = str(directory or "").strip()
        if not raw:
            raise ValidationError("备份目标目录不能为空")
        resolved = Path(raw).expanduser().resolve()
        if os.name == "nt":
            forbidden = {
                "windows",
                "program files",
                "program files (x86)",
                "programdata",
                "$recycle.bin",
                "system volume information",
            }
            parts_low = [p.lower() for p in resolved.parts]
            if len(parts_low) >= 2 and parts_low[1] in forbidden:
                raise SecurityPolicyError(f"禁止将操作系统核心目录设为备份位置: {resolved}")
        if resolved.exists() and not resolved.is_dir():
            raise ValidationError(f"指定的备份路径不是目录: {resolved}")
        try:
            resolved.mkdir(parents=True, exist_ok=True)
            probe = resolved / f".pmos_write_probe_{uuid.uuid4().hex[:8]}"
            probe.write_bytes(b"ok")
            probe.unlink()
        except OSError as exc:
            raise ValidationError(f"无法写入指定的备份目录 ({resolved}): {exc}") from exc
        return resolved

    def get_default_backup_dir(self) -> Path:
        """返回当前生效的默认主备份目录（Windows 默认 D:\\ProjectMemoryOSBackups）。"""
        return self._config.backups_dir

    def set_default_backup_dir(
        self,
        directory: Path | str,
        *,
        persist_to_settings: bool = True,
        actor: str = "system",
    ) -> Path:
        """修改默认主备份目录，可选持久化写回 settings.yaml（保留原有注释）。"""
        resolved = self._validate_and_prepare_backup_dir(directory)
        old_dir = str(self._config.backups_dir)
        self._config.settings.paths.backups_dir = str(resolved)

        persisted = False
        settings_path = self._config.config_dir / "settings.yaml"
        if persist_to_settings and settings_path.is_file():
            raw_text = settings_path.read_text(encoding="utf-8")
            escaped = str(resolved).replace("\\", "\\\\").replace('"', '\\"')
            pattern = re.compile(r'(?m)^(\s*backups_dir:\s*).*$')
            if pattern.search(raw_text):
                new_text = pattern.sub(lambda m: f'{m.group(1)}"{escaped}"', raw_text, count=1)
                settings_path.write_text(new_text, encoding="utf-8")
            else:
                data = yaml.safe_load(raw_text) or {}
                if not isinstance(data, dict):
                    data = {}
                paths_section = data.setdefault("paths", {})
                if isinstance(paths_section, dict):
                    paths_section["backups_dir"] = str(resolved)
                settings_path.write_text(
                    yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
                    encoding="utf-8",
                )
            persisted = True

        self._audit.record(
            actor=actor,
            action="backup.default_dir_updated",
            target_type="config",
            target_id="paths.backups_dir",
            details={
                "old_dir": old_dir,
                "new_dir": str(resolved),
                "persisted_to_settings": persisted,
            },
        )
        return resolved

    # ------------------------------------------------------------------
    # 创建 3-2-1 备份归档
    # ------------------------------------------------------------------
    @property
    def include_inbox(self) -> bool:
        row = self._db.query_one("SELECT include_inbox FROM backup_preferences WHERE id=1")
        return bool(row[0]) if row is not None else self._config.settings.backup.include_inbox

    def create_backup(
        self,
        *,
        target_dir: Path | str | None = None,
        encrypt: bool | None = None,
        include_cas: bool | None = None,
        include_configs: bool | None = None,
        include_inbox: bool | None = None,
        expected_private_identity: bool | None = None,
        secondary_dir: Path | str | None = None,
        offsite_dir: Path | str | None = None,
        key_bytes: bytes | None = None,
        verify_after_create: bool = True,
        primary_only: bool = False,
        actor: str = "system",
    ) -> BackupRecord:
        bcfg = self._config.settings.backup
        use_encrypt = bcfg.encrypt_backups if encrypt is None else bool(encrypt)
        do_cas = bcfg.include_cas_assets if include_cas is None else bool(include_cas)
        do_cfg = bcfg.include_configs if include_configs is None else bool(include_configs)
        do_inbox = self.include_inbox if include_inbox is None else include_inbox
        if not isinstance(do_inbox, bool) or (do_inbox and not use_encrypt):
            raise SecurityPolicyError("收件箱原稿仅可写入加密备份")
        identity = PrivateIdentity(self._config.data_dir)
        with_identity = identity.path.exists()
        if expected_private_identity is not None and expected_private_identity is not with_identity:
            raise SecurityPolicyError("个人资料备份范围已变化，请重新确认。")
        if with_identity and not use_encrypt:
            raise SecurityPolicyError("已设置私密个人资料，仅允许创建加密备份。")
        inbox_root = self._config.vault_dir / "00-Inbox"
        if do_inbox:
            for location in (
                target_dir or self._config.backups_dir,
                None if primary_only else secondary_dir or bcfg.secondary_backup_dir,
                None if primary_only else offsite_dir or bcfg.offsite_encrypted_dir,
                tempfile.gettempdir(),
            ):
                if location and Path(location).expanduser().resolve().is_relative_to(inbox_root.resolve()):
                    raise SecurityPolicyError("备份或临时目录不能位于收件箱内")

        primary_dir = (
            self._validate_and_prepare_backup_dir(target_dir)
            if target_dir is not None and str(target_dir).strip()
            else self._validate_and_prepare_backup_dir(self._config.backups_dir)
        )

        # 网盘任务只创建本机主副本。旧版多目录策略和未加密的旁附清单不能随任务外发。
        resolved_secondary = None if primary_only else (
            Path(secondary_dir).expanduser().resolve()
            if secondary_dir
            else (Path(bcfg.secondary_backup_dir).expanduser().resolve() if bcfg.secondary_backup_dir else None)
        )
        resolved_offsite = None if primary_only else (
            Path(offsite_dir).expanduser().resolve()
            if offsite_dir
            else (Path(bcfg.offsite_encrypted_dir).expanduser().resolve() if bcfg.offsite_encrypted_dir else None)
        )

        # 规范第 15 节强约束：异地/外部云端备份必须加密，严禁未加密归档写往异地目录
        if resolved_offsite is not None and not use_encrypt:
            raise SecurityPolicyError("安全策略禁止将未加密的备份归档输出至异地备份目录，请启用 encrypt=True")

        backup_id = str(uuid.uuid4())
        now_dt = datetime.now(timezone.utc)
        created_at = now_dt.isoformat()
        stamp = now_dt.strftime("%Y%m%d_%H%M%S") + f"_{backup_id[:6]}"
        primary_dir.mkdir(parents=True, exist_ok=True)

        chunk_size = self._config.settings.storage.hash_chunk_size_bytes

        try:
            with tempfile.TemporaryDirectory(prefix="pmos_bak_stage_") as tmp_dir_str:
                stage_dir = Path(tmp_dir_str)
                staged_db = stage_dir / "project_memory_os.db"

                # 1. SQLite 一致性在线热备（通过写队列调用 sqlite3.Connection.backup）
                self._db.backup_to(staged_db)
                db_integrity = _check_sqlite_integrity(staged_db)
                if db_integrity != "ok":
                    raise IntegrityError(f"在线热备数据库完整性检查失败: {db_integrity}")
                db_sha256, db_size = compute_file_sha256(staged_db, chunk_size=chunk_size)

                # 2. 组装待打包文件清单与 SHA-256
                manifest_files: list[dict[str, Any]] = [
                    {
                        "arcname": "database/project_memory_os.db",
                        "sha256": db_sha256,
                        "size_bytes": db_size,
                        "source_path": str(staged_db),
                    }
                ]

                if use_encrypt:
                    active_key = key_bytes if key_bytes is not None else self._crypto.get_or_create_key()[0]
                if with_identity:
                    packed = stage_dir / "identity.v1.enc"
                    packed.write_bytes(pack_identity(identity, active_key, backup_id))
                    digest, size = compute_file_sha256(packed, chunk_size=chunk_size)
                    manifest_files.append(dict(arcname=ARCHIVE_NAME, sha256=digest, size_bytes=size,
                                               source_path=str(packed)))

                if do_cas and self._config.cas_dir.is_dir():
                    for cas_file in sorted(self._config.cas_dir.rglob("*")):
                        if not cas_file.is_file():
                            continue
                        rel = cas_file.relative_to(self._config.cas_dir).as_posix()
                        fhash, fsize = compute_file_sha256(cas_file, chunk_size=chunk_size)
                        manifest_files.append(
                            {
                                "arcname": f"cas/objects/{rel}",
                                "sha256": fhash,
                                "size_bytes": fsize,
                                "source_path": str(cas_file),
                            }
                        )

                if do_cfg and self._config.config_dir.is_dir():
                    for yaml_file in sorted(self._config.config_dir.glob("*.yaml")):
                        if not yaml_file.is_file():
                            continue
                        fhash, fsize = compute_file_sha256(yaml_file, chunk_size=chunk_size)
                        manifest_files.append(
                            {
                                "arcname": f"config/{yaml_file.name}",
                                "sha256": fhash,
                                "size_bytes": fsize,
                                "source_path": str(yaml_file),
                            }
                        )

                originals, skipped = collect(inbox_root, stage_dir, chunk_size) if do_inbox else ([], 0)
                manifest_files.extend(originals)
                mig_rows = self._db.query_all(
                    "SELECT version FROM schema_migrations ORDER BY version ASC"
                )
                manifest_obj = {
                    "schema_version": "1.2" if with_identity else "1.1",
                    "includes_private_identity": with_identity,
                    "includes_inbox": do_inbox,
                    "inbox_file_count": len(originals),
                    "inbox_skipped_count": skipped,
                    "backup_id": backup_id,
                    "created_at": created_at,
                    "app_name": self._config.settings.app_name,
                    "app_version": self._config.settings.version,
                    "applied_migrations": [str(r["version"]) for r in mig_rows],
                    "db_sha256": db_sha256,
                    "encrypted": use_encrypt,
                    "file_count": len(manifest_files),
                    "files": [
                        {
                            "arcname": f["arcname"],
                            "sha256": f["sha256"],
                            "size_bytes": f["size_bytes"],
                        }
                        for f in manifest_files
                    ],
                }
                staged_manifest = stage_dir / "manifest.json"
                staged_manifest.write_text(
                    json.dumps(manifest_obj, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )

                # 3. 打包 tar.gz
                staged_tar = stage_dir / f"pmos_backup_{stamp}.tar.gz"
                with tarfile.open(staged_tar, "w:gz") as tar:
                    tar.add(staged_manifest, arcname="manifest.json")
                    for entry in manifest_files:
                        tar.add(entry["source_path"], arcname=entry["arcname"])

                # 4. 加密并落盘 Primary 副本（密钥独立于归档存放）
                key_fp = ""
                if use_encrypt:
                    final_primary = primary_dir / f"pmos_backup_{stamp}.pmosbak.enc"
                    key_fp = self._crypto.encrypt_file(
                        staged_tar, final_primary, key_bytes=active_key
                    )
                else:
                    final_primary = primary_dir / f"pmos_backup_{stamp}.tar.gz"
                    shutil.copy2(staged_tar, final_primary)

                archive_sha256, archive_size = compute_file_sha256(
                    final_primary, chunk_size=chunk_size
                )

                # 落盘不含任何密钥的外部摘要清单
                sidecar_manifest = primary_dir / f"pmos_backup_{stamp}.manifest.json"
                sidecar_data = {
                    **manifest_obj,
                    # 原稿的文件名、摘要和大小只保留在密文内。
                    "files": [
                        f for f in manifest_obj["files"]
                        if not f["arcname"].startswith(INBOX_PREFIX) and f["arcname"] != ARCHIVE_NAME
                    ],
                    "archive_filename": final_primary.name,
                    "archive_sha256": archive_sha256,
                    "archive_size_bytes": archive_size,
                    "key_fingerprint": key_fp,
                }
                sidecar_manifest.write_text(
                    json.dumps(sidecar_data, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )

                # 5. 3-2-1 策略：复制并校验 Secondary 副本与 Off-site 加密副本
                secondary_out = ""
                if resolved_secondary is not None:
                    resolved_secondary.mkdir(parents=True, exist_ok=True)
                    sec_target = resolved_secondary / final_primary.name
                    shutil.copy2(final_primary, sec_target)
                    shutil.copy2(sidecar_manifest, resolved_secondary / sidecar_manifest.name)
                    sec_hash, _ = compute_file_sha256(sec_target, chunk_size=chunk_size)
                    if sec_hash != archive_sha256:
                        raise IntegrityError("Secondary 副本哈希核验不一致")
                    secondary_out = str(sec_target)

                offsite_out = ""
                if resolved_offsite is not None:
                    resolved_offsite.mkdir(parents=True, exist_ok=True)
                    off_target = resolved_offsite / final_primary.name
                    shutil.copy2(final_primary, off_target)
                    shutil.copy2(sidecar_manifest, resolved_offsite / sidecar_manifest.name)
                    off_hash, _ = compute_file_sha256(off_target, chunk_size=chunk_size)
                    if off_hash != archive_sha256:
                        raise IntegrityError("Off-site 加密副本哈希核验不一致")
                    offsite_out = str(off_target)

            # 6. 写入 backup_records 历史表
            verification_status = "pending"
            verification_details = ""
            verified_at: str | None = None
            if verify_after_create:
                vrep = self.verify_backup(
                    final_primary,
                    key_bytes=key_bytes,
                    update_record_id=None,
                )
                verification_status = "verified" if vrep.valid else "failed"
                verification_details = (
                    f"db={vrep.db_integrity}, files={vrep.files_verified}"
                    + (", identity=1" if vrep.verified_private_identity else "")
                    if vrep.valid
                    else "; ".join(vrep.errors)
                )
                verified_at = _utc_iso()

            rec = BackupRecord(
                id=backup_id,
                backup_type="full_encrypted" if use_encrypt else "full_unencrypted",
                backup_path=str(final_primary),
                manifest_path=str(sidecar_manifest),
                secondary_path=secondary_out,
                offsite_path=offsite_out,
                encrypted=use_encrypt,
                key_fingerprint=key_fp,
                archive_sha256=archive_sha256,
                db_sha256=db_sha256,
                file_count=len(manifest_files),
                includes_inbox=do_inbox,
                inbox_file_count=len(originals),
                inbox_skipped_count=skipped,
                total_size_bytes=archive_size,
                verification_status=verification_status,
                verification_details=verification_details,
                status="failed" if verification_status == "failed" else "completed",
                error_message="",
                created_at=created_at,
                verified_at=verified_at,
            )
            self._insert_backup_record(rec, actor=actor)
            return rec

        except Exception as exc:
            failed_rec = BackupRecord(
                id=backup_id,
                backup_type="full_encrypted" if use_encrypt else "full_unencrypted",
                backup_path="",
                encrypted=use_encrypt,
                verification_status="failed",
                status="failed",
                error_message=str(exc),
                created_at=created_at,
            )
            self._insert_backup_record(failed_rec, actor=actor)
            raise

    # ------------------------------------------------------------------
    # 完整性校验
    # ------------------------------------------------------------------
    def verify_backup(
        self,
        backup_path: Path | str,
        *,
        key_bytes: bytes | None = None,
        key_file: Path | str | None = None,
        update_record_id: str | None = None,
    ) -> BackupVerificationReport:
        """深度核验备份包：解密认证 + 逐文件 SHA-256 核对 + SQLite integrity_check。"""
        target = Path(backup_path).expanduser().resolve()
        if not target.is_file():
            return BackupVerificationReport(
                backup_path=str(target),
                valid=False,
                encrypted=target.suffix == ".enc",
                errors=[f"备份文件不存在: {target}"],
            )

        chunk_size = self._config.settings.storage.hash_chunk_size_bytes
        archive_sha256, _ = compute_file_sha256(target, chunk_size=chunk_size)
        is_encrypted = target.name.endswith(".pmosbak.enc")
        errors: list[str] = []
        key_fp = ""
        db_integrity = ""
        files_verified = 0
        inbox_verified = 0
        identity_verified = False

        try:
            with tempfile.TemporaryDirectory(prefix="pmos_bak_verify_") as tmp_dir_str:
                tmp_dir = Path(tmp_dir_str)
                tar_path = target
                if is_encrypted:
                    active_key = self._resolve_decryption_key(key_bytes=key_bytes, key_file=key_file)
                    tar_path = tmp_dir / "decrypted.tar.gz"
                    key_fp = self._crypto.decrypt_file(target, tar_path, key_bytes=active_key)

                extract_dir = tmp_dir / "extracted"
                extract_dir.mkdir(parents=True, exist_ok=True)
                with tarfile.open(tar_path, "r:gz") as tar:
                    _safe_extract_tar(tar, extract_dir)

                manifest_path = extract_dir / "manifest.json"
                if not manifest_path.is_file():
                    raise IntegrityError("备份归档缺少 manifest.json 清单")
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

                items = manifest["files"]
                inventory = {
                    p.relative_to(extract_dir).as_posix() for p in extract_dir.rglob("*") if p.is_file()
                }
                names = {check_name(item["arcname"]) for item in items}
                if (
                    len(names) != len(items)
                    or manifest["file_count"] != len(items)
                    or inventory != names | {"manifest.json"}
                    or "manifest.json" in names
                ):
                    raise IntegrityError("备份清单与实际归档文件不一致")
                inbox_count = sum(name.startswith(INBOX_PREFIX) for name in names)
                if (
                    manifest.get("inbox_file_count", 0) != inbox_count
                    or (inbox_count and not manifest.get("includes_inbox"))
                    or (manifest.get("includes_inbox") and not is_encrypted)
                ):
                    raise IntegrityError("收件箱原稿数量或加密状态异常")
                for item in items:
                    arcname = item["arcname"]
                    expected_hash = item["sha256"]
                    extracted_file = extract_dir / arcname
                    if not extracted_file.is_file():
                        errors.append(f"清单文件缺失: {arcname}")
                        continue
                    actual_hash, actual_size = compute_file_sha256(extracted_file, chunk_size=chunk_size)
                    is_original = arcname.startswith(INBOX_PREFIX)
                    if actual_hash != expected_hash or item["size_bytes"] != actual_size:
                        errors.append(
                            "收件箱原稿校验失败" if is_original else f"文件哈希或大小不匹配: {arcname}"
                        )
                        continue
                    inbox_verified += int(is_original)
                    files_verified += 1

                identity_verified = read_checked(
                    extract_dir, manifest, active_key if is_encrypted else None
                ) is not None
                extracted_db = extract_dir / "database" / "project_memory_os.db"
                if not extracted_db.is_file():
                    errors.append("备份中缺少核心 SQLite 数据库文件")
                else:
                    db_integrity = _check_sqlite_integrity(extracted_db)
                    if db_integrity != "ok":
                        errors.append(f"备份数据库 integrity_check 异常: {db_integrity}")

        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))

        report = BackupVerificationReport(
            backup_path=str(target),
            valid=(len(errors) == 0),
            encrypted=is_encrypted,
            key_fingerprint=key_fp,
            archive_sha256=archive_sha256,
            db_integrity=db_integrity,
            files_verified=files_verified,
            verified_inbox_files=inbox_verified,
            verified_private_identity=identity_verified and not errors,
            errors=errors,
        )

        if update_record_id:
            now = _utc_iso()
            vstatus = "verified" if report.valid else "failed"
            vdetail = (
                f"db={report.db_integrity}, files={report.files_verified}"
                + (", identity=1" if report.verified_private_identity else "")
                if report.valid
                else "; ".join(report.errors)[:400]
            )
            self._db.write_transaction(
                lambda conn: conn.execute(
                    """
                    UPDATE backup_records
                    SET verification_status = ?, verification_details = ?, verified_at = ?
                    WHERE id = ?
                    """,
                    (vstatus, vdetail, now, update_record_id),
                )
            )
        return report

    # ------------------------------------------------------------------
    # 全量灾难恢复演练与执行
    # ------------------------------------------------------------------
    def private_fields_for_restore(self, backup_path: Path) -> dict[str, str]:
        """本机验证后单独读取个人资料，不覆盖项目或数据库，不经 Web 接口。"""
        target = Path(backup_path).resolve()
        report = self.verify_backup(target)
        if not (report.valid and report.encrypted and report.verified_private_identity):
            raise IntegrityError("请选择包含个人资料且可由本机密钥校验的备份。")
        master = self._resolve_decryption_key(key_bytes=None, key_file=None)
        with tempfile.TemporaryDirectory(prefix="pmos_local_profile_") as tmp:
            archive = Path(tmp) / "archive.tar.gz"
            self._crypto.decrypt_file(target, archive, key_bytes=master)
            if compute_file_sha256(target)[0] != report.archive_sha256:
                raise IntegrityError("备份文件已变化，未恢复个人资料。")
            with tarfile.open(archive, "r:gz") as tar:
                manifest = json.load(tar.extractfile("manifest.json"))
                blob = tar.extractfile(ARCHIVE_NAME).read(16385)
            from app.backup.private_identity import unpack_identity

            return unpack_identity(blob, master, manifest["backup_id"])

    def restore_backup(
        self,
        backup_path: Path | str,
        target_data_dir: Path | str,
        *,
        target_config_dir: Path | str | None = None,
        key_bytes: bytes | None = None,
        key_file: Path | str | None = None,
        overwrite: bool = False,
        actor: str = "system",
    ) -> RestoreReport:
        """从加密或标准备份归档完整恢复数据库、CAS 对象与 YAML 配置（先强校验再恢复）。"""
        target_archive = Path(backup_path).expanduser().resolve()
        dest_data = Path(target_data_dir).expanduser().resolve()
        dest_cfg = Path(target_config_dir).expanduser().resolve() if target_config_dir else None

        # 1. 先执行完整深度校验（任何损坏或错密钥立即中止）
        verification = self.verify_backup(
            target_archive, key_bytes=key_bytes, key_file=key_file
        )
        if not verification.valid:
            raise IntegrityError(
                f"备份校验未通过，拒绝执行恢复: {'; '.join(verification.errors)}"
            )

        dest_db = dest_data / "database" / self._config.settings.database.filename
        if dest_db.exists() and not overwrite:
            raise ValidationError(
                f"目标目录已存在数据库文件 ({dest_db})，为防止误覆盖，请指定空目录或显式授权 overwrite=True"
            )

        restored_identity = PrivateIdentity(dest_data)
        if verification.verified_private_identity and restored_identity.path.exists():
            raise ValidationError("目标已有加密个人资料，请选择空目录，避免覆盖原资料。")
        restored_cas = 0
        restored_cfg = 0

        with tempfile.TemporaryDirectory(prefix="pmos_bak_restore_") as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)
            tar_path = target_archive
            if verification.encrypted:
                active_key = self._resolve_decryption_key(key_bytes=key_bytes, key_file=key_file)
                tar_path = tmp_dir / "decrypted.tar.gz"
                self._crypto.decrypt_file(target_archive, tar_path, key_bytes=active_key)

            extract_dir = tmp_dir / "extracted"
            extract_dir.mkdir(parents=True, exist_ok=True)
            with tarfile.open(tar_path, "r:gz") as tar:
                _safe_extract_tar(tar, extract_dir)

            if compute_file_sha256(target_archive)[0] != verification.archive_sha256:
                raise IntegrityError("校验后的归档发生了变化，请重新选择")
            profile = read_checked(
                extract_dir, json.loads((extract_dir / "manifest.json").read_text(encoding="utf-8")),
                active_key if verification.encrypted else None,
            )
            if profile is not None:
                # 先在临时目录确认本机可以重新加密，不向目标目录提前写入个人资料。
                PrivateIdentity(tmp_dir).initialize(profile)
            restored_inbox = restore_inbox(
                extract_dir, dest_data, self._config.vault_dir, verification.verified_inbox_files
            )

            # 2. 还原数据库快照
            src_db = extract_dir / "database" / "project_memory_os.db"
            dest_db.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_db, dest_db)
            # 清理可能残留的旧 WAL/SHM
            for suffix in ("-wal", "-shm"):
                side = Path(str(dest_db) + suffix)
                if side.exists():
                    side.unlink()

            # 3. 还原 CAS 不可变对象库并恢复只读属性
            src_cas = extract_dir / "cas" / "objects"
            dest_cas = dest_data / self._config.settings.storage.cas_subdir
            if src_cas.is_dir():
                for obj in src_cas.rglob("*"):
                    if not obj.is_file():
                        continue
                    rel = obj.relative_to(src_cas)
                    out_obj = dest_cas / rel
                    out_obj.parent.mkdir(parents=True, exist_ok=True)
                    if out_obj.exists():
                        os.chmod(out_obj, stat.S_IWRITE | stat.S_IREAD)
                    shutil.copy2(obj, out_obj)
                    os.chmod(out_obj, stat.S_IREAD)
                    restored_cas += 1

            # 4. 可选还原无密钥 YAML 配置
            src_cfg = extract_dir / "config"
            if dest_cfg is not None and src_cfg.is_dir():
                dest_cfg.mkdir(parents=True, exist_ok=True)
                for yml in src_cfg.glob("*.yaml"):
                    shutil.copy2(yml, dest_cfg / yml.name)
                    restored_cfg += 1

        # 5. 恢复后终验（包含数据库完整性与脱离原盘可恢复版本清点）
        final_integrity = _check_sqlite_integrity(dest_db)
        if final_integrity != "ok":
            raise IntegrityError(f"恢复后目标数据库校验失败: {final_integrity}")

        dest_cas = dest_data / self._config.settings.storage.cas_subdir
        offline_ok = 0
        external_only = 0
        rconn = sqlite3.connect(f"file:{dest_db.as_posix()}?mode=ro", uri=True)
        try:
            vrows = rconn.execute(
                """
                SELECT av.content_hash
                FROM assets a
                JOIN asset_versions av
                  ON av.asset_id = a.id AND av.version_number = a.current_version
                """
            ).fetchall()
            for (sha,) in vrows:
                sha_str = str(sha or "").strip().lower()
                if len(sha_str) >= 4:
                    cand = dest_cas / sha_str[:2] / sha_str[2:4] / sha_str
                    if cand.is_file() and compute_file_sha256(cand)[0] == sha_str:
                        offline_ok += 1
                        continue
                external_only += 1
        finally:
            rconn.close()

        if profile is not None:
            # 收件箱、数据库与素材全部恢复并终验后才发布，不继承原设备的 AI 授权。
            restored_identity.initialize(profile)

        self._audit.record(
            actor=actor,
            action="backup.restore",
            target_type="backup",
            target_id=target_archive.name,
            details={
                "target_data_dir": str(dest_data),
                "restored_cas_files": restored_cas,
                "restored_inbox_files": restored_inbox,
                "restored_private_identity": profile is not None,
                "restored_config_files": restored_cfg,
                "offline_recoverable_versions": offline_ok,
                "external_only_versions": external_only,
                "db_integrity": final_integrity,
            },
        )
        return RestoreReport(
            backup_path=str(target_archive),
            target_data_dir=str(dest_data),
            target_config_dir=str(dest_cfg) if dest_cfg else None,
            restored_db_path=str(dest_db),
            restored_cas_files=restored_cas,
            restored_inbox_files=restored_inbox,
            restored_private_identity=profile is not None,
            restored_config_files=restored_cfg,
            offline_recoverable_versions=offline_ok,
            external_only_versions=external_only,
            db_integrity=final_integrity,
            verification=verification,
        )

    # ------------------------------------------------------------------
    # P0-04：脱盘可恢复覆盖率审计 & 选择性托管纯引用资产至 CAS
    # ------------------------------------------------------------------
    def audit_recovery_coverage(self, *, scope: str = "curated") -> BackupCoverageReport:
        """清点当前版本中已进 CAS（脱盘可恢复）、仅外部引用（可读/漂移/缺失）及 3-2-1 真实状态。"""
        from app.core.facets import AssetScope, is_bulk_archive_asset, parse_scope
        from app.core.version_manager import _uri_to_local_path
        from app.storage.cas import ContentAddressedStorage

        cas = ContentAddressedStorage(self._config.cas_dir)
        target_scope = parse_scope(scope, default=AssetScope.CURATED)
        cas_backed = 0
        ref_readable = 0
        ref_drifted = 0
        ref_missing = 0
        seen_ref_hashes: dict[str, int] = {}
        high_rated_unprotected: list[str] = []
        drifted_ids: list[str] = []
        missing_ids: list[str] = []
        cas_corrupted_ids: list[str] = []
        total = 0

        with self._db.read_connection() as conn:
            rows = conn.execute(
                """
                SELECT a.id AS asset_id, a.user_rating, a.source_location,
                       p.name AS project_name,
                       av.id AS version_id, av.content_hash, av.file_size, av.storage_uri
                FROM assets a
                JOIN asset_versions av
                  ON av.asset_id = a.id AND av.version_number = a.current_version
                LEFT JOIN projects p ON p.id = a.project_id
                """
            ).fetchall()
            tag_rows = conn.execute("SELECT asset_id, tag FROM asset_tags").fetchall()
            tags_by_asset: dict[str, list[str]] = {}
            for tr in tag_rows:
                tags_by_asset.setdefault(tr["asset_id"], []).append(tr["tag"])

            for r in rows:
                aid = r["asset_id"]
                is_bulk = is_bulk_archive_asset(r["project_name"], tags_by_asset.get(aid, ()))
                row_scope = AssetScope.PPT_LIBRARY if is_bulk else AssetScope.CURATED
                if target_scope != AssetScope.ALL and row_scope != target_scope:
                    continue
                total += 1
                sha = str(r["content_hash"] or "").strip().lower()
                blob = cas.get_blob_path(sha) if len(sha) >= 4 else None
                if blob is not None and blob.is_file():
                    try:
                        actual_cas_sha, _ = compute_file_sha256(blob)
                    except OSError:
                        actual_cas_sha = ""
                    if actual_cas_sha == sha:
                        cas_backed += 1
                        continue
                    # CAS 文件存在但内容哈希受损（含同长度字节篡改），绝不计作完好可恢复
                    ref_drifted += 1
                    drifted_ids.append(aid)
                    cas_corrupted_ids.append(aid)
                    if r["user_rating"] is not None and int(r["user_rating"]) >= 4:
                        high_rated_unprotected.append(aid)
                    continue

                # 尚未进 CAS，检查纯引用路径可读性与哈希匹配
                if r["user_rating"] is not None and int(r["user_rating"]) >= 4:
                    high_rated_unprotected.append(aid)

                uri = str(r["storage_uri"] or "")
                try:
                    local_path = _uri_to_local_path(uri) if uri and not uri.startswith("cas://") else Path(str(r["source_location"] or ""))
                except Exception:
                    local_path = Path(str(r["source_location"] or ""))

                if not str(local_path) or not local_path.is_file():
                    ref_missing += 1
                    missing_ids.append(aid)
                    continue
                try:
                    st = local_path.stat()
                    if int(r["file_size"] or 0) > 0 and st.st_size != int(r["file_size"]):
                        ref_drifted += 1
                        drifted_ids.append(aid)
                        continue
                    actual_sha, actual_size = compute_file_sha256(local_path)
                    if actual_sha != sha:
                        ref_drifted += 1
                        drifted_ids.append(aid)
                        continue
                    ref_readable += 1
                    seen_ref_hashes.setdefault(sha, actual_size)
                except OSError:
                    ref_missing += 1
                    missing_ids.append(aid)

        latest = self._db.query_one(
            """
            SELECT created_at, verified_at, backup_path, secondary_path, offsite_path,
                   archive_sha256, total_size_bytes, verification_status
            FROM backup_records
            WHERE status = 'completed'
            ORDER BY created_at DESC
            LIMIT 1
            """
        )

        expected_sha = str(latest["archive_sha256"] or "").strip().lower() if latest else ""
        expected_size = int(latest["total_size_bytes"] or 0) if latest else 0
        latest_verified_ok = bool(
            latest is not None
            and str(latest["verification_status"] or "").strip().lower() == "verified"
            and len(expected_sha) == 64
            and expected_size > 0
        )

        def _check_existing_local_copy(raw_path: str) -> tuple[bool, str, str]:
            text = (raw_path or "").strip()
            if not text or not latest_verified_ok:
                return False, "", ""
            lowered = text.lower()
            # 远程 URI 无法在本地离线读回核实，缺读回证据时不判为已核验存在
            if lowered.startswith(("s3://", "r2://", "oss://", "cos://", "http://", "https://")):
                return False, "", ""
            p = Path(text)
            try:
                if not p.is_file():
                    return False, "", ""
                st = p.stat()
                if st.st_size <= 0 or st.st_size != expected_size:
                    return False, "", ""
                actual_sha, actual_size = compute_file_sha256(p)
                if actual_size != expected_size or actual_sha != expected_sha:
                    return False, "", ""
                resolved = str(p.resolve()).lower()
                # 介质/卷标识：优先盘符/UNC 共享根，无盘符时取 st_dev
                drive = p.resolve().drive.upper()
                media_key = drive if drive else f"dev:{st.st_dev}"
                return True, resolved, media_key
            except OSError:
                return False, "", ""

        primary_ok, primary_res, primary_media = _check_existing_local_copy(
            str(latest["backup_path"] or "") if latest else ""
        )
        sec_ok, sec_res, sec_media = _check_existing_local_copy(
            str(latest["secondary_path"] or "") if latest else ""
        )
        off_ok, off_res, off_media = _check_existing_local_copy(
            str(latest["offsite_path"] or "") if latest else ""
        )

        distinct_paths: set[str] = set()
        distinct_media: set[str] = set()
        if primary_ok:
            distinct_paths.add(primary_res)
            distinct_media.add(primary_media)
        has_sec = bool(sec_ok and sec_res not in distinct_paths)
        if has_sec:
            distinct_paths.add(sec_res)
            distinct_media.add(sec_media)
        has_off = bool(off_ok and off_res not in distinct_paths and off_media != primary_media)
        if has_off:
            distinct_paths.add(off_res)
            distinct_media.add(off_media)

        # 3-2-1 硬标准：至少 3 份当前可读且路径互异的副本、至少 2 种独立介质/卷、含 1 份跨介质/异地副本
        meets_321 = bool(
            latest is not None
            and primary_ok
            and has_sec
            and has_off
            and len(distinct_paths) >= 3
            and len(distinct_media) >= 2
        )

        return BackupCoverageReport(
            scope=target_scope.value,
            total_current_versions=total,
            cas_backed_count=cas_backed,
            reference_readable_count=ref_readable,
            reference_readable_unique_bytes=sum(seen_ref_hashes.values()),
            reference_drifted_count=ref_drifted,
            reference_missing_count=ref_missing,
            high_rated_unprotected_ids=high_rated_unprotected,
            drifted_asset_ids=drifted_ids,
            missing_asset_ids=missing_ids,
            cas_corrupted_asset_ids=cas_corrupted_ids,
            latest_backup_at=str(latest["created_at"]) if latest else None,
            latest_verified_at=str(latest["verified_at"]) if (latest and latest["verified_at"]) else None,
            primary_copy_present=primary_ok,
            has_secondary_copy=has_sec,
            has_offsite_copy=has_off,
            distinct_media_count=len(distinct_media),
            meets_3_2_1=meets_321,
        )

    def protect_reference_assets_to_cas(
        self,
        *,
        asset_ids: list[str] | None = None,
        min_user_rating: int | None = None,
        actor: str = "user",
    ) -> dict[str, Any]:
        """选择性将指定纯引用当前版本安全复制进 CAS（原件只读不改），使其随备份脱盘可恢复。"""
        from app.core.version_manager import _uri_to_local_path
        from app.storage.cas import ContentAddressedStorage

        cas = ContentAddressedStorage(self._config.cas_dir)
        if asset_ids is None and min_user_rating is None:
            raise ValidationError("请显式指定 asset_ids 或 min_user_rating，禁止盲目全库复制大宗模板")

        clauses = []
        params: list[Any] = []
        if asset_ids is not None:
            clean_ids = [aid.strip() for aid in asset_ids if aid and aid.strip()]
            if not clean_ids:
                return {"protected": [], "already_in_cas": [], "skipped_drifted": [], "skipped_missing": []}
            clauses.append(f"a.id IN ({','.join('?' for _ in clean_ids)})")
            params.extend(clean_ids)
        if min_user_rating is not None:
            clauses.append("a.user_rating >= ?")
            params.append(int(min_user_rating))

        rows = self._db.query_all(
            f"""
            SELECT a.id AS asset_id, a.source_location,
                   av.id AS version_id, av.content_hash, av.file_size, av.storage_uri
            FROM assets a
            JOIN asset_versions av
              ON av.asset_id = a.id AND av.version_number = a.current_version
            WHERE {' AND '.join(clauses)}
            """,
            tuple(params),
        )

        protected: list[str] = []
        already_in_cas: list[str] = []
        skipped_drifted: list[str] = []
        skipped_missing: list[str] = []

        for r in rows:
            aid = r["asset_id"]
            sha = str(r["content_hash"] or "").strip().lower()
            if len(sha) >= 4 and cas.exists(sha):
                already_in_cas.append(aid)
                continue
            uri = str(r["storage_uri"] or "")
            try:
                local_path = _uri_to_local_path(uri) if uri and not uri.startswith("cas://") else Path(str(r["source_location"] or ""))
            except Exception:
                local_path = Path(str(r["source_location"] or ""))
            if not str(local_path) or not local_path.is_file():
                skipped_missing.append(aid)
                continue
            actual_sha, _ = compute_file_sha256(local_path)
            if actual_sha != sha:
                skipped_drifted.append(aid)
                continue
            cas.store_file(local_path)
            protected.append(aid)

        if protected:
            self._audit.record(
                actor=actor,
                action="backup.protect_to_cas",
                target_type="asset",
                target_id=",".join(protected[:10]),
                details={"protected_count": len(protected), "asset_ids": protected},
            )
        return {
            "protected": protected,
            "already_in_cas": already_in_cas,
            "skipped_drifted": skipped_drifted,
            "skipped_missing": skipped_missing,
        }

    # ------------------------------------------------------------------
    # 查询历史备份记录
    # ------------------------------------------------------------------
    def list_backups(self, *, limit: int = 50) -> list[BackupRecord]:
        rows = self._db.query_all(
            "SELECT * FROM backup_records ORDER BY created_at DESC LIMIT ?",
            (limit,),
        )
        return [self._row_to_record(r) for r in rows]

    def get_backup(self, backup_id: str) -> BackupRecord | None:
        row = self._db.query_one("SELECT * FROM backup_records WHERE id = ?", (backup_id,))
        return self._row_to_record(row) if row is not None else None

    def _resolve_decryption_key(
        self,
        *,
        key_bytes: bytes | None = None,
        key_file: Path | str | None = None,
    ) -> bytes:
        if key_bytes is not None:
            return key_bytes
        if key_file is not None:
            key, _ = self._crypto.load_key_from_file(key_file)
            return key
        stored = self._crypto.get_key_if_present()
        if stored is not None:
            return stored[0]
        raise ValidationError(
            "找不到用于解密备份的 AES-256 主密钥（请确认 Windows DPAPI 凭据或显式提供独立密钥文件）"
        )

    def _insert_backup_record(self, rec: BackupRecord, *, actor: str) -> None:
        def _write(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT INTO backup_records (
                    id, backup_type, backup_path, manifest_path, secondary_path, offsite_path,
                    encrypted, key_fingerprint, archive_sha256, db_sha256, file_count,
                    total_size_bytes, verification_status, verification_details, status,
                    error_message, created_at, verified_at, includes_inbox, inbox_file_count, inbox_skipped_count
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.id,
                    rec.backup_type,
                    rec.backup_path,
                    rec.manifest_path,
                    rec.secondary_path,
                    rec.offsite_path,
                    1 if rec.encrypted else 0,
                    rec.key_fingerprint,
                    rec.archive_sha256,
                    rec.db_sha256,
                    rec.file_count,
                    rec.total_size_bytes,
                    rec.verification_status,
                    rec.verification_details,
                    rec.status,
                    rec.error_message[:500],
                    rec.created_at,
                    rec.verified_at,
                    int(rec.includes_inbox),
                    rec.inbox_file_count,
                    rec.inbox_skipped_count,
                ),
            )
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="backup.create" if rec.status == "completed" else "backup.failed",
                target_type="backup",
                target_id=rec.id,
                details={
                    "backup_type": rec.backup_type,
                    "encrypted": rec.encrypted,
                    "file_count": rec.file_count,
                    "verification_status": rec.verification_status,
                    "status": rec.status,
                },
            )

        self._db.write_transaction(_write)

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> BackupRecord:
        return BackupRecord(
            id=row["id"],
            backup_type=row["backup_type"],
            backup_path=row["backup_path"],
            manifest_path=row["manifest_path"],
            secondary_path=row["secondary_path"],
            offsite_path=row["offsite_path"],
            encrypted=bool(row["encrypted"]),
            key_fingerprint=row["key_fingerprint"],
            archive_sha256=row["archive_sha256"],
            db_sha256=row["db_sha256"],
            file_count=int(row["file_count"]),
            includes_inbox=bool(row["includes_inbox"]),
            inbox_file_count=int(row["inbox_file_count"]),
            inbox_skipped_count=int(row["inbox_skipped_count"]),
            total_size_bytes=int(row["total_size_bytes"]),
            verification_status=row["verification_status"],
            verification_details=row["verification_details"],
            status=row["status"],
            error_message=row["error_message"],
            created_at=row["created_at"],
            verified_at=row["verified_at"],
        )
