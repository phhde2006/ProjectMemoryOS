"""Project Memory OS 系统健康检查、首次运行清单与全脱敏诊断导出命令行工具。"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.cli import doctor_main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(doctor_main())
