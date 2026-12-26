"""工作台原生标题栏的配色、平台回退和高对比度保护。"""

import ctypes
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.desktop import window_frame as frame


def test_native_frame_follows_the_workbench_palette():
    css = (Path(__file__).parents[1] / "workbench/src/ui.css").read_text(encoding="utf-8")
    assert f"--bg-rail:{frame.RAIL_COLOR}" in css
    assert f"--text:{frame.TEXT_COLOR}" in css
    assert dict(frame._frame_colors(False)) == {
        20: 1,
        34: 0x150A05,
        35: 0x150A05,
        36: 0xFFF7F4,
    }


def test_high_contrast_returns_caption_and_border_to_windows():
    assert dict(frame._frame_colors(True)) == {
        20: 0,
        34: 0xFFFFFFFF,
        35: 0xFFFFFFFF,
        36: 0xFFFFFFFF,
    }


@pytest.mark.parametrize("contrast, caption_result", [(False, 0), (True, 0), (False, -2147024809)])
def test_dwm_settings_only_affect_the_supplied_window(monkeypatch, contrast, caption_result):
    calls = []
    handle = 0x212345678 if ctypes.sizeof(ctypes.c_void_p) == 8 else 0x12345678

    def get_preferences(action, size, buffer, flags):
        assert (action, size, flags) == (0x42, ctypes.sizeof(frame._HighContrast), 0)
        settings = ctypes.cast(buffer, ctypes.POINTER(frame._HighContrast)).contents
        assert settings.cbSize == size
        settings.dwFlags = 0x80 | int(contrast)
        return True

    def set_attribute(hwnd, attribute, data, size):
        assert hwnd.value == handle and size == 4
        calls.append((attribute, ctypes.cast(data, ctypes.POINTER(ctypes.c_uint32)).contents.value))
        return caption_result if attribute == 35 else 0

    monkeypatch.setattr(frame, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(
        frame.ctypes,
        "windll",
        SimpleNamespace(
            user32=SimpleNamespace(SystemParametersInfoW=get_preferences),
            dwmapi=SimpleNamespace(DwmSetWindowAttribute=set_attribute),
        ),
        raising=False,
    )
    assert not frame.apply_workbench_frame(0)
    assert frame.apply_workbench_frame(handle) == (caption_result == 0)
    assert calls == list(frame._frame_colors(contrast))


def test_unsupported_platform_and_unavailable_dwm_are_safe(monkeypatch):
    monkeypatch.setattr(frame, "sys", SimpleNamespace(platform="linux"))
    assert not frame.apply_workbench_frame(1)
    monkeypatch.setattr(frame, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(frame.ctypes, "windll", SimpleNamespace(), raising=False)
    assert not frame.apply_workbench_frame(1)
