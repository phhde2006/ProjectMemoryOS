"""桌面粒子渲染的默认选择、严格类型和失败恢复。所有写入限定在临时目录。"""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.desktop.night_preferences import read_preferences, set_preference
from app.desktop.workbench import Channel


def _pipe(root):
    updates = []
    return SimpleNamespace(
        window=SimpleNamespace(
            runtime=SimpleNamespace(config=SimpleNamespace(data_dir=root)),
            tool_origin=None,
            tool_panel=Mock(),
        ),
        host=SimpleNamespace(state=SimpleNamespace(valid=True)),
        closed=False,
        changed=SimpleNamespace(emit=lambda msg: updates.append(json.loads(msg))),
        updates=updates,
    )


def test_automatic_gpu_by_default_and_cpu_mode_survives_other_preferences(tmp_path):
    target = tmp_path / "desktop_preferences.json"
    pipe = _pipe(tmp_path)
    assert read_preferences(tmp_path).get("gpu_acceleration", True)
    assert not target.exists()
    Channel.native(pipe, "preference:gpu_acceleration:0")
    assert pipe.updates[-1]["display"]["gpu_acceleration"] is False
    assert not pipe.updates[-1]["failed"]
    for action in ("skip_splash:1", "rail_width:244", "simple:1", "simple:0"):
        Channel.native(pipe, "preference:" + action)
        assert read_preferences(tmp_path)["gpu_acceleration"] is False
    assert json.loads(target.read_bytes()) == {
        "gpu_acceleration": False, "simple": False, "skip_splash": True, "rail_width": 244
    }
    Channel.native(pipe, "preference:gpu_acceleration:1")
    assert read_preferences(tmp_path) == {"simple": False, "skip_splash": True, "rail_width": 244}
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("invalid", [0, 1, None, "false", "0", -1, [], {}])
def test_invalid_gpu_mode_is_not_interpreted_as_a_boolean(tmp_path, invalid):
    target = tmp_path / "desktop_preferences.json"
    target.write_text(json.dumps({"gpu_acceleration": invalid}), encoding="utf8")
    assert read_preferences(tmp_path).get("gpu_acceleration", True)
    with pytest.raises(ValueError):
        set_preference(tmp_path, "gpu_acceleration", invalid)


def test_rejected_or_failed_gpu_selection_preserves_previous_backend(tmp_path, monkeypatch):
    pipe = _pipe(tmp_path)
    previous = set_preference(tmp_path, "gpu_acceleration", False)
    for encoded in ("true", "1:force", "2", "01", "-1", "1\n"):
        Channel.native(pipe, "preference:gpu_acceleration:" + encoded)
    assert not pipe.updates
    pipe.host.state.valid = False
    Channel.native(pipe, "preference:gpu_acceleration:1")
    assert not pipe.updates
    pipe.host.state.valid = True
    monkeypatch.setattr("app.desktop.workbench.set_preference", Mock(side_effect=OSError("拒绝写入")))
    Channel.native(pipe, "preference:gpu_acceleration:1")
    assert pipe.updates == [{"display": previous, "failed": True}]
    assert read_preferences(tmp_path)["gpu_acceleration"] is False
