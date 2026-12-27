"""隔离模式下只启动交互终端，不打开个人资料库、外部接口或网页。"""
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app.desktop.terminal_window import run_terminal

    raise SystemExit(run_terminal(sys.argv[1:]))
