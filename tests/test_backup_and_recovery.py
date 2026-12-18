"""Milestone 7 测试：3-2-1 AES-256-GCM 加密备份、密钥分离、防篡改校验与全量灾难恢复演练（规范第 15 节）。"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from app.classification.validation_manager import ValidationEvidenceType, ValidationOutcome
from app.core.config import ConfigManager
from app.core.container import MemoryOSRuntime
from app.core.exceptions import IntegrityError, SecurityPolicyError, ValidationError
from app.core.models import AssetType, ImportMode, SearchQuery
from tests.conftest import PROJECT_ROOT


def test_encrypted_321_backup_key_separation_tamper_detection_and_full_restore_drill(
    isolated_env: dict[str, str],
    sample_workspace: dict[str, Path],
    tmp_path: Path,
) -> None:
    """Milestone 7 核心验收演练：
    1) 写入项目、多版本 CAS 资产、版本验证、知识库与审计日志；
    2) 创建 3-2-1 AES-256-GCM 加密备份（Primary + Secondary + Off-site）；
    3) 确认密钥严格与备份归档分离（禁止导出密钥至备份目录、备份密文不含明文内容）；
    4) 篡改密文 1 字节被 GCM 认证校验立即拦截；
    5) 仅使用异地加密备份 + 独立导出密钥文件，向全新隔离目录完整恢复并重启 Runtime，
       校验所有项目、资产、多版本历史、CAS 物理内容、验证记录、知识库与检索 100% 字节级还原！
    """
    secondary_dir = tmp_path / "disk2_secondary_backups"
    offsite_dir = tmp_path / "cloud_offsite_encrypted"
    separate_key_file = tmp_path / "offline_usb_keys" / "pmos_master.key"
    restore_data_dir = tmp_path / "disaster_recovered_data"
    restore_config_dir = tmp_path / "disaster_recovered_config"

    v1_bytes = sample_workspace["reconstruct_script"].read_bytes()
    v2_bytes = v1_bytes + b"\n# V2 verified pipeline upgrade\n"

    cfg1 = ConfigManager.load(project_root=PROJECT_ROOT, env=isolated_env)
    with MemoryOSRuntime(cfg1, logger_name=f"pmos.bak1.{uuid.uuid4().hex[:6]}") as rt1:
        proj = rt1.projects.create_project(
            name="灾备演练核心项目",
            description="用于端到端验证加密备份与完整灾难恢复",
            tech_stack=["Python", "SQLite", "AES-256-GCM"],
        )
        imp = rt1.assets.import_file(
            sample_workspace["reconstruct_script"],
            project_id=proj.id,
            asset_type=AssetType.SCRIPT,
            description="灾备测试脚本独特标记_PMOS_DRILL_MARKER_2026",
            import_mode=ImportMode.MANAGED_COPY,
            usage_instructions="python reconstruct_3d_character.py",
            tags=["灾备", "核心脚本"],
        )
        v2 = rt1.assets.add_version_from_bytes(
            imp.asset.id,
            v2_bytes,
            change_description="升级 V2 并加入验证证据",
        )
        rt1.validations.record_validation(
            asset_version_id=v2.version.id,
            validation_type=ValidationEvidenceType.PYTHON_TEST_RESULT,
            result=ValidationOutcome.PASSED,
            details="V2 灾备演练测试全过",
        )
        know = rt1.knowledge.create_knowledge(
            title="3-2-1 灾备恢复最佳实践",
            content="始终先校验加密备份完整性再执行隔离目录恢复。",
            source_project_id=proj.id,
            source_asset_ids=[imp.asset.id],
        )

        # 安全策略检查 1：异地备份绝不允许关闭加密
        with pytest.raises(SecurityPolicyError):
            rt1.backups.create_backup(encrypt=False, offsite_dir=offsite_dir)

        # 执行完整 3-2-1 加密备份
        rec = rt1.backups.create_backup(
            encrypt=True,
            secondary_dir=secondary_dir,
            offsite_dir=offsite_dir,
            verify_after_create=True,
            actor="drill_operator",
        )
        assert rec.status == "completed"
        assert rec.encrypted is True
        assert rec.verification_status == "verified"
        assert Path(rec.backup_path).is_file()
        assert Path(rec.secondary_path).is_file()
        assert Path(rec.offsite_path).is_file()
        assert rec.key_fingerprint != ""

        # 安全策略检查 2：密文归档内部绝不能以明文出现敏感/业务标记字符串
        raw_encrypted_bytes = Path(rec.offsite_path).read_bytes()
        assert b"PMOS_DRILL_MARKER_2026" not in raw_encrypted_bytes
        assert b"reconstruct_3d_character" not in raw_encrypted_bytes

        # 安全策略检查 3：禁止将加密主密钥导出至任何备份目录内部
        with pytest.raises(SecurityPolicyError):
            rt1.backups.crypto.export_key_to_separate_file(
                Path(rec.backup_path).parent / "bad_same_dir.key",
                forbidden_backup_dirs=[rt1.config.backups_dir, secondary_dir, offsite_dir],
            )

        # 导出至独立离线密钥介质
        exported_fp = rt1.backups.crypto.export_key_to_separate_file(
            separate_key_file,
            forbidden_backup_dirs=[rt1.config.backups_dir, secondary_dir, offsite_dir],
        )
        assert exported_fp == rec.key_fingerprint

        # 防篡改校验：复制一份加密归档并翻转末尾 1 字节，验证认证加密立即拦截
        tampered_archive = tmp_path / "tampered_backup.pmosbak.enc"
        tampered_data = bytearray(raw_encrypted_bytes)
        tampered_data[-1] ^= 0xFF
        tampered_archive.write_bytes(bytes(tampered_data))

        bad_verify = rt1.backups.verify_backup(tampered_archive, key_file=separate_key_file)
        assert bad_verify.valid is False
        assert any("篡改" in e or "认证" in e or "校验" in e for e in bad_verify.errors)
        with pytest.raises(IntegrityError):
            rt1.backups.restore_backup(
                tampered_archive, restore_data_dir, key_file=separate_key_file
            )

        # 执行完整灾难恢复（仅使用异地加密备份 + 独立密钥文件，恢复至全新隔离目录）
        restore_report = rt1.backups.restore_backup(
            rec.offsite_path,
            restore_data_dir,
            target_config_dir=restore_config_dir,
            key_file=separate_key_file,
            overwrite=False,
        )
        assert restore_report.db_integrity == "ok"
        assert restore_report.restored_cas_files >= 2
        assert restore_report.restored_config_files >= 5

        # 防止误覆盖已有非空数据库（overwrite=False 时拒绝）
        with pytest.raises(ValidationError):
            rt1.backups.restore_backup(
                rec.offsite_path,
                restore_data_dir,
                key_file=separate_key_file,
                overwrite=False,
            )

        saved_proj_id = proj.id
        saved_asset_id = imp.asset.id
        saved_v1_id = imp.version.id
        saved_v2_id = v2.version.id
        saved_know_id = know.id

    # 在全新恢复目录独立拉起一套 MemoryOSRuntime，校验 100% 数据与 CAS 字节还原
    restored_env = {
        "PMOS_DATA_DIR": str(restore_data_dir),
        "PMOS_LOGS_DIR": str(tmp_path / "restored_logs"),
        "PMOS_BACKUPS_DIR": str(tmp_path / "restored_backups"),
        "PMOS_CONFIG_DIR": str(restore_config_dir),
        "PMOS_MIGRATIONS_DIR": str(PROJECT_ROOT / "migrations"),
    }
    cfg_restored = ConfigManager.load(project_root=PROJECT_ROOT, env=restored_env)
    with MemoryOSRuntime(cfg_restored, logger_name=f"pmos.restored.{uuid.uuid4().hex[:6]}") as rt_new:
        assert rt_new.applied_migrations == []  # 恢复的数据库已是最新迁移状态

        p = rt_new.projects.get_project(saved_proj_id)
        assert p is not None and p.name == "灾备演练核心项目"

        a = rt_new.assets.get_asset(saved_asset_id)
        assert a is not None and a.current_version == 2
        assert a.validation_status.value == "verified"

        # 逐字节校验不可变历史版本 V1 & V2 完整恢复
        assert rt_new.versions.recover_version_content(saved_v1_id) == v1_bytes
        assert rt_new.versions.recover_version_content(saved_v2_id) == v2_bytes

        # 校验知识库与全文检索索引完整还原
        k = rt_new.knowledge.get_knowledge(saved_know_id)
        assert k is not None and k.title == "3-2-1 灾备恢复最佳实践"

        search_res = rt_new.search.search(SearchQuery(text="PMOS_DRILL_MARKER_2026"))
        assert search_res.total_count == 1
        assert search_res.items[0].asset_id == saved_asset_id


def test_default_backup_dir_on_d_drive_and_custom_target_dir(
    isolated_env: dict[str, str],
    tmp_path: Path,
) -> None:
    """验证默认备份路径指向 D 盘（若存在）以及按需自定义目录与持久化切换默认位置。"""
    # 1. 默认配置（无 PMOS_BACKUPS_DIR 覆盖）在存在 D 盘的 Windows 上默认指向 D:\ProjectMemoryOSBackups
    default_cfg = ConfigManager.load(project_root=PROJECT_ROOT, env={})
    if Path("D:\\").exists():
        assert str(default_cfg.backups_dir).lower() == r"d:\projectmemoryosbackups"

    # 2. 在隔离 config_dir 中验证 set_default_backup_dir 持久化 + 单次 target_dir 定向备份
    isolated_cfg_dir = tmp_path / "isolated_config"
    isolated_cfg_dir.mkdir(parents=True, exist_ok=True)
    for yaml_file in (PROJECT_ROOT / "config").glob("*.yaml"):
        (isolated_cfg_dir / yaml_file.name).write_bytes(yaml_file.read_bytes())

    env = dict(isolated_env)
    env["PMOS_CONFIG_DIR"] = str(isolated_cfg_dir)

    new_default_dir = tmp_path / "user_selected_default_backups"
    one_off_custom_dir = tmp_path / "usb_one_off_backup"

    cfg = ConfigManager.load(project_root=PROJECT_ROOT, env=env)
    with MemoryOSRuntime(cfg, logger_name=f"pmos.bakdir.{uuid.uuid4().hex[:6]}") as rt:
        # 切换并持久化默认备份目录
        saved_dir = rt.backups.set_default_backup_dir(
            new_default_dir,
            persist_to_settings=True,
            actor="test_user",
        )
        assert saved_dir == new_default_dir.resolve()
        assert rt.backups.get_default_backup_dir() == new_default_dir.resolve()

        # 不传 target_dir -> 写入新的默认备份目录
        rec_default = rt.backups.create_backup(encrypt=True, verify_after_create=True)
        assert Path(rec_default.backup_path).parent == new_default_dir.resolve()
        assert rec_default.verification_status == "verified"

        # 显式传 target_dir -> 写入用户单次选择的目录，不影响默认目录
        rec_custom = rt.backups.create_backup(
            target_dir=one_off_custom_dir,
            encrypt=True,
            verify_after_create=True,
        )
        assert Path(rec_custom.backup_path).parent == one_off_custom_dir.resolve()
        assert Path(rec_custom.manifest_path).parent == one_off_custom_dir.resolve()
        assert rec_custom.verification_status == "verified"
        assert rt.backups.get_default_backup_dir() == new_default_dir.resolve()

    # 3. 模拟重启后（不再强制 PMOS_BACKUPS_DIR）验证 settings.yaml 已持久记住新目录
    reload_env = {k: v for k, v in env.items() if k != "PMOS_BACKUPS_DIR"}
    reloaded_cfg = ConfigManager.load(project_root=PROJECT_ROOT, env=reload_env)
    assert reloaded_cfg.backups_dir == new_default_dir.resolve()

