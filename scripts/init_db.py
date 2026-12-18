"""初始化 Project Memory OS 本地数据库与运行时目录的命令行工具。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import suggest_default_data_dir  # noqa: E402
from app.core.container import MemoryOSRuntime  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="初始化 Project Memory OS 运行时与 SQLite 数据库")
    parser.add_argument(
        "--data-dir",
        type=str,
        default=None,
        help="覆盖数据目录路径（可选，默认读取 config/settings.yaml 或 PMOS_DATA_DIR）",
    )
    args = parser.parse_args()

    env_override: dict[str, str] | None = None
    if args.data_dir:
        import os

        env_override = dict(os.environ)
        env_override["PMOS_DATA_DIR"] = args.data_dir

    with MemoryOSRuntime.from_root(PROJECT_ROOT, env=env_override) as runtime:
        pragmas = runtime.db.get_pragmas()
        applied = [
            {"version": m.version, "name": m.name, "applied_at": m.applied_at}
            for m in runtime.migrations.get_applied_migrations()
        ]
        summary = {
            "app_name": runtime.config.settings.app_name,
            "version": runtime.config.settings.version,
            "data_dir": str(runtime.config.data_dir),
            "suggested_non_system_data_dir": str(suggest_default_data_dir(PROJECT_ROOT)),
            "db_path": str(runtime.config.db_path),
            "cas_dir": str(runtime.config.cas_dir),
            "log_file": str(runtime.config.log_file_path),
            "pragmas": pragmas,
            "applied_migrations": applied,
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
