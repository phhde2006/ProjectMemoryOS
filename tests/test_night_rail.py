"""在临时数据目录回归可调导航栏、本机显示偏好和原生面板位置。"""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.desktop.night_preferences import RAIL_MAX, RAIL_MIN, read_preferences, set_preference
from app.desktop.workbench import Channel


def _channel(tmp_path):
    notices = []
    window = SimpleNamespace(
        runtime=SimpleNamespace(config=SimpleNamespace(data_dir=tmp_path)),
        tool_origin=None, tool_panel=Mock(),
    )
    return SimpleNamespace(
        window=window, closed=False, host=SimpleNamespace(state=SimpleNamespace(valid=True)),
        changed=SimpleNamespace(emit=lambda value: notices.append(json.loads(value))), notices=notices,
    )


@pytest.mark.parametrize("width", [RAIL_MIN, 112, 167, 184, 261, RAIL_MAX])
def test_local_width_survives_display_changes_and_reset_preserves_booleans(tmp_path, width):
    pipe = _channel(tmp_path)
    path = tmp_path / "desktop_preferences.json"
    assert not path.exists()
    Channel.native(pipe, f"preference:rail_width:{width}")
    assert pipe.notices == [{"display": {"simple": False, "skip_splash": False, "rail_width": width}, "failed": False}]
    Channel.native(pipe, "preference:skip_splash:1")
    Channel.native(pipe, "preference:simple:1")
    expected = {"simple": True, "skip_splash": True, "rail_width": width}
    assert json.loads(path.read_bytes()) == read_preferences(tmp_path) == expected
    Channel.native(pipe, "preference:rail_width:auto")
    expected.pop("rail_width")
    assert json.loads(path.read_bytes()) == read_preferences(tmp_path) == expected
    assert pipe.notices[-1] == {"display": expected, "failed": False}
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("width", [False, True, "120", "auto", 0, 55, 321, 175.5, [], {}])
def test_only_valid_integer_overrides_are_stored(tmp_path, width):
    path = tmp_path / "desktop_preferences.json"
    path.write_text(json.dumps({"rail_width": width, "simple": True, "draft": "测试正文"}), encoding="utf8")
    expected = {"simple": True, "skip_splash": False}
    assert read_preferences(tmp_path) == expected
    with pytest.raises(ValueError):
        set_preference(tmp_path, "rail_width", width)
    set_preference(tmp_path, "simple", True)
    assert json.loads(path.read_bytes()) == expected
    for name in ("simple", "skip_splash"):
        with pytest.raises(ValueError):
            set_preference(tmp_path, name, 184)


def test_locked_or_invalid_requests_cannot_change_preferences(tmp_path):
    pipe = _channel(tmp_path)
    set_preference(tmp_path, "rail_width", 211)
    path = tmp_path / "desktop_preferences.json"
    before = path.read_bytes()
    for arg in ("", "true", "184.5", "-56", "0320", "320\n", "999", "55", "auto:1"):
        Channel.native(pipe, "preference:rail_width:" + arg)
        assert path.read_bytes() == before
    assert all(item["failed"] and item["display"]["rail_width"] == 211 for item in pipe.notices)
    pipe.notices.clear()
    pipe.host.state.valid = False
    Channel.native(pipe, "preference:rail_width:auto")
    pipe.closed = True
    pipe.host.state.valid = True
    Channel.native(pipe, "preference:rail_width:280")
    assert not pipe.notices and path.read_bytes() == before


def test_failed_write_notifies_the_previous_width(tmp_path, monkeypatch):
    pipe = _channel(tmp_path)
    original = set_preference(tmp_path, "rail_width", 214)
    monkeypatch.setattr("app.desktop.workbench.set_preference", Mock(side_effect=OSError("临时测试目录只读")))
    Channel.native(pipe, "preference:rail_width:235")
    assert pipe.notices == [{"display": original, "failed": True}]
    assert read_preferences(tmp_path) == original


def test_native_tools_follow_the_measured_rail_without_accepting_an_arbitrary_offset(tmp_path):
    pipe = _channel(tmp_path)
    for left in (56, 96, 145, 184, 201, 320):
        Channel.setToolOrigin(pipe, left, 56)
        assert pipe.window.tool_origin == (left, 56)
    for left, top in ((-1, 56), (55, 56), (321, 56), (184, 55), (184, 100)):
        Channel.setToolOrigin(pipe, left, top)
    pipe.closed = True
    Channel.setToolOrigin(pipe, 184, 56)
    assert pipe.window.tool_origin == (320, 56)
    assert pipe.window.tool_panel.reposition.call_count == 6
