"""只保存显示选项和手动设置的侧栏宽度，不记录页面、检索词或正文。"""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

OPTIONS = ("simple", "skip_splash")
RAIL_MIN, RAIL_MAX = 56, 320


def _rail_width(value: object) -> bool:
    return type(value) is int and RAIL_MIN <= value <= RAIL_MAX


def read_preferences(data_dir: Path) -> dict[str, bool | int]:
    target = data_dir / "desktop_preferences.json"
    try:
        if target.stat().st_size > 4096 or target.is_symlink():
            raise ValueError()
        data = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError()
    except (OSError, ValueError, UnicodeError):
        data = {}
    options: dict[str, bool | int] = {k: data.get(k) is True for k in OPTIONS}
    # 默认自动选择硬件。仅保存明确关闭的选择，兼容旧版偏好文件。
    if data.get("gpu_acceleration") is False:
        options["gpu_acceleration"] = False
    if _rail_width(data.get("rail_width")):
        options["rail_width"] = data["rail_width"]
    return options


def set_preference(data_dir: Path, key: str, value: bool | int | None) -> dict[str, bool | int]:
    options = read_preferences(data_dir)
    if key == "rail_width" and value is None:
        # 恢复自动布局时移除覆盖值，保留旧版偏好文件的默认结构。
        options.pop(key, None)
    elif key == "gpu_acceleration" and isinstance(value, bool):
        if value:
            options.pop(key, None)
        else:
            options[key] = False
    elif (key in OPTIONS and isinstance(value, bool)) or (key == "rail_width" and _rail_width(value)):
        options[key] = value
    else:
        raise ValueError("不支持的显示选项")
    target = data_dir / "desktop_preferences.json"
    with NamedTemporaryFile(dir=data_dir, delete=False, suffix=".tmp", mode="w", encoding="utf-8") as tmp:
        tmp_path = Path(tmp.name)
        try:
            json.dump(options, tmp, separators=(",", ":"))
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            os.replace(tmp_path, target)
        finally:
            tmp.close()
            tmp_path.unlink(missing_ok=True)
    return options
