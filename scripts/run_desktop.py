"""启动 Project Memory OS Windows 桌面端客户端（PySide6，支持无控制台 pythonw 启动）。"""

from __future__ import annotations

import ctypes
import os
import site
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _ensure_venv_site_packages() -> None:
    """当由基础解释器 pythonw.exe 直接无黑框拉起时，自动挂载项目 .venv 依赖。"""
    venv_dir = PROJECT_ROOT / ".venv"
    site_packages = venv_dir / "Lib" / "site-packages"
    scripts_dir = venv_dir / "Scripts"
    if site_packages.is_dir():
        sp_str = str(site_packages)
        if sp_str not in sys.path:
            site.addsitedir(sp_str)
    if scripts_dir.is_dir():
        cur_path = os.environ.get("PATH", "")
        sc_str = str(scripts_dir)
        if sc_str.lower() not in cur_path.lower():
            os.environ["PATH"] = sc_str + os.pathsep + cur_path
    if venv_dir.is_dir():
        os.environ.setdefault("VIRTUAL_ENV", str(venv_dir))


_ensure_venv_site_packages()

APP_USER_MODEL_ID = "ProjectMemoryOS.Desktop"
APP_ICON_PATH = PROJECT_ROOT / "app" / "desktop" / "resources" / "pmos.ico"
# 启动器自行显示失败面板。只消费本次启动的标志，避免影响随后直接打开的脚本。
_MANAGED_LAUNCH = os.environ.pop("PMOS_LAUNCH_MANAGED", "") == "1"


def _set_windows_app_id() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:  # noqa: BLE001
        pass


def _notify_launch_error(exc: BaseException) -> None:
    """所有启动异常均记录日志，直接运行脚本时另弹窗提示。"""
    log_dir = PROJECT_ROOT / "logs"
    log_file = log_dir / "desktop_launch_error.log"
    detail = traceback.format_exc()
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).isoformat()
        with log_file.open("a", encoding="utf-8") as f:
            f.write(f"\n[{stamp}] 桌面端启动异常:\n{detail}\n")
    except Exception:  # noqa: BLE001
        pass

    msg = (
        f"Project Memory OS 桌面端启动失败：\n{exc}\n\n"
        f"详细堆栈已记录至：\n{log_file}"
    )
    if sys.platform == "win32" and not _MANAGED_LAUNCH:
        try:
            ctypes.windll.user32.MessageBoxW(
                0,
                msg,
                "Project Memory OS 启动失败",
                0x10,  # MB_ICONERROR
            )
            return
        except Exception:  # noqa: BLE001
            pass
    if sys.stderr is not None:
        sys.stderr.write(msg + "\n")


def _detach_console_if_requested(argv: list[str]) -> list[str]:
    """若由桌面快捷方式以 --no-console 启动，立即释放 uv 跳板可能误附着的控制台。"""
    cleaned = [a for a in argv if a != "--no-console"]
    if len(cleaned) != len(argv) and sys.platform == "win32":
        try:
            ctypes.windll.kernel32.FreeConsole()
        except Exception:  # noqa: BLE001
            pass
    return cleaned


def main() -> int:
    try:
        qt_argv = _detach_console_if_requested(sys.argv)
        from app.cli import desktop_main
        os.environ.setdefault("PMOS_PROJECT_ROOT", str(PROJECT_ROOT))
        return desktop_main(qt_argv[1:])
    except Exception as exc:  # noqa: BLE001
        _notify_launch_error(exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
