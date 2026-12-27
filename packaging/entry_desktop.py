"""冻结桌面宿主，与源码版共享启动页、单实例检查和首帧通知。"""

import mmap
import multiprocessing
import os
import re
import struct
import sys
from contextlib import ExitStack


def main() -> int:
    if sys.argv[1:2] == ["--workshop-terminal"]:
        from app.desktop.terminal_window import run_terminal

        return run_terminal(sys.argv[1:])

    from app.cli import desktop_main

    args = sys.argv[1:]
    if "--self-test" in args:
        from app.core.config import ConfigManager
        from app.desktop.main_window import ProjectMemoryMainWindow

        ConfigManager.load()
        if "--classic" not in args:
            from PySide6.QtCore import QFile, QResource
            from app.desktop.workbench import BUNDLE

            if not QResource.registerResource(str(BUNDLE)) or not all(
                QFile.exists(":/workbench/" + f) for f in ("index.html", "porcelain.js")
            ):
                return 3
        return 0 if ProjectMemoryMainWindow else 3

    with ExitStack() as stack:
        tag = os.environ.pop("PMOS_LAUNCH_INSTANCE", "")
        os.environ.pop("PMOS_LAUNCH_MANAGED", None)
        if tag:
            if not re.fullmatch("[A-F0-9]{32}", tag):
                return 3
            name = "Local\\ProjectMemoryOS.SourceLauncher." + tag + ".Host"
            handle = stack.enter_context(mmap.mmap(-1, 4, tagname=name))
            if handle[:4] != bytes(4):
                return 3
            handle[:4] = struct.pack("<I", os.getpid())
        return desktop_main([arg for arg in args if arg != "--desktop"])


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
