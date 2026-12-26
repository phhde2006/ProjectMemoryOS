"""冻结版命令行和启动器的配置探测入口。"""

import multiprocessing
import sys


def main() -> int:
    if sys.argv[1:] in (["--launch-info"], ["--launch-info", "--classic"]):
        from app.core.config import ConfigManager
        from app.desktop.night_preferences import read_preferences

        cfg = ConfigManager.load()
        skip = read_preferences(cfg.data_dir)["skip_splash"]
        sys.stdout.buffer.write((("1" if skip else "0") + "\n" + str(cfg.db_path)).encode("utf-8"))
        return 0
    from app.cli import unified_main

    return unified_main()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
