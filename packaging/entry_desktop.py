"""PyInstaller 独立桌面端入口（无控制台 GUI，启动 Project Memory OS 原生中文工作台）。"""

from __future__ import annotations

import multiprocessing

from app.cli import desktop_main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(desktop_main())
