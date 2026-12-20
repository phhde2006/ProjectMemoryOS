"""PyInstaller 统一命令行入口（`pmos.exe`：init / doctor / api / mcp / desktop / search / backup）。"""

from __future__ import annotations

import multiprocessing

from app.cli import unified_main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(unified_main())
