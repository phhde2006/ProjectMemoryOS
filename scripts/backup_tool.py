"""Project Memory OS 3-2-1 加密备份、校验、密钥导出与灾难恢复命令行工具。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.container import MemoryOSRuntime


def main() -> int:
    parser = argparse.ArgumentParser(description="Project Memory OS 3-2-1 加密备份与恢复工具")
    sub = parser.add_subparsers(dest="command", required=True)

    p_create = sub.add_parser("create", help="执行 SQLite 在线热备 + 3-2-1 加密归档与校验")
    p_create.add_argument(
        "-o",
        "--output-dir",
        default=None,
        help="自定义主备份输出目录（可选，默认 D:\\ProjectMemoryOSBackups 或 settings.yaml 配置）",
    )
    p_create.add_argument("--no-encrypt", action="store_true", help="禁用加密（不允许与 --offsite-dir 同用）")
    p_create.add_argument(
        "--include-inbox",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="本次加密备份包含收件箱原稿，默认沿用本机设置",
    )
    p_create.add_argument("--secondary-dir", default=None, help="第二本地盘或外接盘副本目录")
    p_create.add_argument("--offsite-dir", default=None, help="异地/云盘加密副本目录")

    p_verify = sub.add_parser("verify", help="深度核验备份包认证加密、逐文件哈希与数据库完整性")
    p_verify.add_argument("--archive", required=True, help="待核验的备份归档文件路径")
    p_verify.add_argument("--key-file", default=None, help="可选：独立离线密钥文件路径")

    p_restore = sub.add_parser("restore", help="从备份归档完整恢复数据库、CAS 对象与配置")
    p_restore.add_argument("--archive", required=True, help="备份归档文件路径")
    p_restore.add_argument("--target-data-dir", required=True, help="恢复目标数据目录")
    p_restore.add_argument("--target-config-dir", default=None, help="可选：恢复 YAML 配置的目标目录")
    p_restore.add_argument("--key-file", default=None, help="可选：独立离线密钥文件路径")
    p_restore.add_argument("--overwrite", action="store_true", help="允许覆盖已有非空目标数据库")

    p_export = sub.add_parser("export-key", help="将 AES-256 备份主密钥导出到独立离线介质（禁止写入备份目录）")
    p_export.add_argument("--output", required=True, help="独立离线密钥文件输出路径")

    args = parser.parse_args()

    with MemoryOSRuntime.from_root(PROJECT_ROOT, start_jobs=False) as rt:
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


if __name__ == "__main__":
    raise SystemExit(main())
