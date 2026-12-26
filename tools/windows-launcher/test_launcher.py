"""在独立且不可见的临时 Windows 桌面检验启动器。只向测试桌面上的窗口发送关闭消息。"""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
import argparse
import json
import os
from pathlib import Path
import shutil
import sqlite3
import struct
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import uuid4
import win32api
import win32event
import win32gui
import win32process

ROOT = Path(__file__).resolve().parents[2]
EXE = ROOT / "ProjectMemoryOS.exe"
HOST = ROOT / "ProjectMemoryOS.Desktop.exe"
WORK = "记忆工坊 · Project Memory OS"
SPLASH = "Project Memory OS · 启动"
CLASSIC = "Project Memory OS v"
U = c.WinDLL("user32", use_last_error=True)
K = c.WinDLL("kernel32", use_last_error=True)
Callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)


def api(dll, name, arg, result=w.BOOL):
    f = getattr(dll, name)
    f.argtypes, f.restype = arg, result
    return f


create = api(U, "CreateDesktopW", [w.LPCWSTR, w.LPCWSTR, w.LPVOID, w.DWORD, w.DWORD, w.LPVOID], w.HANDLE)
close = api(U, "CloseDesktop", [w.HANDLE])
enum = api(U, "EnumDesktopWindows", [w.HANDLE, Callback, w.LPARAM])
caption = api(U, "GetWindowTextW", [w.HWND, w.LPWSTR, c.c_int], c.c_int)
visible = api(U, "IsWindowVisible", [w.HWND])
zoomed = api(U, "IsZoomed", [w.HWND])
minimized = api(U, "IsIconic", [w.HWND])
show = api(U, "ShowWindowAsync", [w.HWND, c.c_int])
ping = api(U, "SendMessageTimeoutW",
           [w.HWND, w.UINT, w.WPARAM, w.LPARAM, w.UINT, w.UINT, c.POINTER(c.c_size_t)], c.c_ssize_t)
send = api(U, "PostMessageW", [w.HWND, w.UINT, w.WPARAM, w.LPARAM])
prop = api(U, "GetPropW", [w.HWND, w.LPCWSTR], w.HANDLE)
get_pid = api(U, "GetWindowThreadProcessId", [w.HWND, c.POINTER(w.DWORD)], w.DWORD)
proc_handle = api(K, "OpenProcess", [w.DWORD, w.BOOL, w.DWORD], w.HANDLE)
wait_proc = api(K, "WaitForSingleObject", [w.HANDLE, w.DWORD], w.DWORD)
close_handle = api(K, "CloseHandle", [w.HANDLE])
image_name = api(K, "QueryFullProcessImageNameW",
                 [w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)])
exit_code = api(K, "GetExitCodeProcess", [w.HANDLE, c.POINTER(w.DWORD)])
bitmap_bits = api(c.WinDLL("gdi32"), "GetBitmapBits",
                  [w.HBITMAP, w.LONG, w.LPVOID], w.LONG)


def icon_pixels(icon):
    _, _, _, mask, color = win32gui.GetIconInfo(icon)
    try:
        info = win32gui.GetObject(color)
        assert info.bmBitsPixel == 32
        data = c.create_string_buffer(info.bmWidthBytes * info.bmHeight)
        assert bitmap_bits(int(color), len(data), data) == len(data)
        return info.bmWidth, info.bmHeight, data.raw
    finally:
        win32gui.DeleteObject(mask)
        win32gui.DeleteObject(color)


def inspect_window_icons(h):
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QIcon

    source = QIcon(str(ROOT / "app/desktop/resources/pmos.ico"))
    # WM_GETICON 返回的句柄归 Qt 持有。只销毁本测试加载的对照图标。
    for kind in (0, 1):
        icon = c.c_size_t()
        assert ping(h, 0x7F, kind, 0, 0x22, 4000, c.byref(icon)) and icon.value
        width, height, pixels = icon_pixels(icon.value)
        # 例如 175% 缩放时小图标是 28 像素，需与 Qt 对同一 ICO 的重采样结果比较。
        reference = source.pixmap(QSize(width, height), 1.0).toImage().toHICON()
        try:
            rw, rh, expected = icon_pixels(reference)
            assert (width, height) == (rw, rh)
            difference = sum(abs(a - b) for a, b in zip(pixels, expected)) / len(pixels)
            print(f"WM_GETICON {width}×{height}，每通道平均差值 {difference:.3f}/255")
            assert difference < 1
        finally:
            win32gui.DestroyIcon(reference)


def process_image(h):
    pid = w.DWORD()
    get_pid(h, c.byref(pid))
    process = proc_handle(0x1000, False, pid.value)
    assert process
    try:
        size = w.DWORD(32768)
        path = c.create_unicode_buffer(size.value)
        assert image_name(process, 0, path, c.byref(size))
        return Path(path.value)
    finally:
        close_handle(process)


def inspect_icon(executable):
    # 直接读取 Shell 所用的首个图标组，逐层比较 ICO 图像数据，忽略 PE 资源编号。
    source = (ROOT / "app/desktop/resources/pmos.ico").read_bytes()
    module = win32api.LoadLibraryEx(str(executable), 0, 0x22)
    try:
        group = win32api.LoadResource(module, 14, win32api.EnumResourceNames(module, 14)[0])
        assert group[:6] == source[:6]
        count = struct.unpack_from("<H", source, 4)[0]
        for i in range(count):
            entry = source[6 + 16 * i:22 + 16 * i]
            resource = group[6 + 14 * i:20 + 14 * i]
            assert resource[:12] == entry[:12]
            length, offset = struct.unpack_from("<II", entry, 8)
            icon = win32api.LoadResource(module, 3, struct.unpack_from("<H", resource, 12)[0])
            assert icon == source[offset:offset + length]
        return count
    finally:
        win32api.FreeLibrary(module)


def windows(desk):
    result = {}

    @Callback
    def collect(h, _):
        if visible(h):
            text = c.create_unicode_buffer(320)
            if caption(h, text, 320):
                result[h] = text.value
        return True

    c.set_last_error(0)
    if not enum(desk, collect, 0) and c.get_last_error():
        raise c.WinError(c.get_last_error())
    return result


def inspect_exe(folder=ROOT):
    for executable in (folder / EXE.name, folder / HOST.name):
        buf = executable.read_bytes()
        pe = struct.unpack_from("<I", buf, 60)[0]
        assert buf[pe:pe + 4] == b"PE\0\0"
        assert struct.unpack_from("<H", buf, pe + 4)[0] == 0x8664
        assert struct.unpack_from("<H", buf, pe + 24 + 68)[0] == 2
        assert b"PerMonitorV2" in buf
        print("PASS x64 Windows GUI / PerMonitorV2", executable.name, "图标层数", inspect_icon(executable))
    background = Path(__file__).with_name("space.png").read_bytes()
    assert background.startswith(b"\x89PNG\r\n\x1a\n") and background in (folder / EXE.name).read_bytes()
    host = folder / HOST.name
    desc = r"\StringFileInfo\080404B0"
    assert win32api.GetFileVersionInfo(str(host), desc + r"\OriginalFilename") == HOST.name
    assert win32api.GetFileVersionInfo(str(host), desc + r"\FileDescription") == WORK
    # 映射本次构建的 EXE 以检查导出数据，不执行其入口。
    library = c.WinDLL(str(host), winmode=1)
    assert c.c_uint32.in_dll(library, "RTSSHooksCompatibility").value == 0
    print("PASS 星空背景、桌面宿主版本信息和 RTSSHooksCompatibility = 0")


def exercise(folder, desk, desktop_name, rtss=None):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PMOS_")}
    for key, name in (("DATA", "data"), ("LOGS", "logs"), ("BACKUPS", "backups"), ("VAULT", "vault")):
        env["PMOS_" + key + "_DIR"] = str(folder / name)
    db = folder / "data" / "database" / "project_memory_os.db"
    env["PMOS_DB_PATH"] = str(db)
    config = folder / "config"
    config.mkdir()
    (config / "settings.yaml").write_text("automation:\n  enabled: false\n", encoding="utf-8")
    env["PMOS_CONFIG_DIR"] = str(config)
    si = win32process.STARTUPINFO()
    si.lpDesktop = desktop_name

    class TestProcess:
        def __init__(self, executable, argv, settings=None):
            # 标准库的 STARTUPINFO 不传递 lpDesktop，必须用原生 CreateProcess。
            self.handle, thread, self.pid, _ = win32process.CreateProcess(
                str(executable), sp.list2cmdline([str(executable), *argv]),
                None, None, False, 0x400, settings or env, str(folder), si)
            thread.Close()

        def wait(self, seconds):
            assert win32event.WaitForSingleObject(self.handle, seconds * 1000) == 0
            return win32process.GetExitCodeProcess(self.handle)

        def poll(self):
            if win32event.WaitForSingleObject(self.handle, 0) == 0:
                return win32process.GetExitCodeProcess(self.handle)
            return None

    def start(*opts, exe=EXE):
        return TestProcess(exe, ("--quiet", *opts))

    isolated = folder / EXE.name
    shutil.copyfile(EXE, isolated)
    assert start("--self-test", exe=isolated).wait(8) == 2
    shutil.copyfile(HOST, folder / HOST.name)
    assert start("--self-test", exe=isolated).wait(8) == 2
    assert TestProcess(HOST, ["--invalid"]).wait(8) == 64
    assert start("--invalid").wait(8) == 64
    assert start("--self-test").wait(38) == 0
    assert start("--classic", "--self-test").wait(38) == 0
    assert not db.exists() and not (folder / "data").exists()
    print("PASS 缺文件、未知选项、自检、异目录启动、自检不初始化数据")

    # 只在临时目录放入验证入口，实际项目的脚本、解释器和虚拟环境均保持原样。
    venv = folder / ".venv"
    (venv / "Scripts").mkdir(parents=True)
    (venv / "Lib/site-packages/PySide6").mkdir(parents=True)
    for name in ("pyvenv.cfg", "Scripts/pythonw.exe"):
        shutil.copyfile(ROOT / ".venv" / name, venv / name)
    (folder / "scripts").mkdir()
    (folder / "scripts/run_desktop.py").write_text("""
import ctypes, os, sys, subprocess
from pathlib import Path
root = Path(__file__).resolve().parents[1]
venv = root / '.venv'
assert Path.cwd() == root == Path(os.environ['PMOS_PROJECT_ROOT'])
assert sys.argv[1:] == ['--no-console', '--classic']
assert Path(sys.prefix) == venv and Path(sys.executable) == venv / 'Scripts/pythonw.exe'
assert Path(os.environ['QTWEBENGINEPROCESS_PATH']) == venv / 'Lib/site-packages/PySide6/QtWebEngineProcess.exe'
dll = ctypes.create_unicode_buffer(32768)
assert ctypes.windll.kernel32.GetModuleFileNameW(ctypes.c_void_p(sys.dllhandle), dll, len(dll))
assert Path(dll.value) == Path(sys.base_prefix) / f'python{sys.version_info.major}{sys.version_info.minor}.dll'
child = subprocess.run([sys.executable, '-I', '-B', '-c',
    "import sys; sys.stdout.buffer.write(sys.prefix.encode('utf-8'))"],
    capture_output=True, timeout=10, check=True)
assert Path(child.stdout.decode('utf-8')) == venv
(root / 'child.ok').touch()
""", encoding="utf-8")
    settings = dict(env, PYTHONHOME=str(folder / "not-python"), QTWEBENGINEPROCESS_PATH="invalid")
    assert TestProcess(folder / HOST.name, ["--desktop", "--classic"], settings).wait(16) == 0
    assert (folder / "child.ok").is_file() and not db.exists()
    print("PASS 中文路径、宿主实际 CPython DLL、虚拟环境、QtWebEngine 路径与 sys.executable 子进程")

    def end_window(h):
        pid = w.DWORD()
        get_pid(h, c.byref(pid))
        process = proc_handle(0x101000, False, pid.value)
        assert process
        try:
            assert h in windows(desk) and send(h, 0x10, 0, 0)
            assert wait_proc(process, 15000) == 0
            code = w.DWORD()
            assert exit_code(process, c.byref(code)) and code.value == 0, code.value
        finally:
            close_handle(process)
        assert h not in windows(desk)

    def responsive(h):
        # WM_NULL 只验证消息循环在响应，不点击控件或触发业务动作。
        assert h in windows(desk)
        assert ping(h, 0, 0, 0, 0x22, 4000, c.byref(c.c_size_t())), "工作台消息循环无响应"

    def wait_state(h, check):
        until = monotonic() + 4
        while monotonic() < until and not check(h):
            sleep(.05)
        assert check(h), "窗口未进入预期状态"

    def no_opening(process, seconds):
        end = monotonic()+seconds
        while process.poll() is None and monotonic() < end:
            assert SPLASH not in windows(desk).values()
            sleep(.02)
        assert process.poll() == 0

    def inspect_overlay(h):
        # 只有明确指定检查脚本时，才读取独立测试桌面上本进程的 RTSS 注册信息。
        pid = w.DWORD()
        get_pid(h, c.byref(pid))
        assert h in windows(desk) and process_image(h) == HOST
        command = ["pwsh.exe", "-NoProfile", "-NonInteractive", "-File", str(rtss.resolve()),
                   "-TargetProcessId", str(pid.value), "-Samples", "3", "-IntervalMilliseconds", "400"]
        result = sp.run(command, capture_output=True, text=True, encoding="utf-8", timeout=15,
                        creationflags=sp.CREATE_NO_WINDOW, check=True)
        samples = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        assert len(samples) == 3
        for sample in samples:
            target, = sample["Targets"]
            assert target["Pid"] == pid.value and target["IsDesktopHost"]
            assert target["ModulesReadable"] and not target["Registered"]
            print("O-01 RTSS",json.dumps(sample,ensure_ascii=False))

    for mode, args in ((WORK, ()), (CLASSIC, ("--classic", "--no-splash"))):
        launched = start(*args)
        duplicate = start(*args)
        seen_splash = False
        timeout = monotonic() + 56
        while monotonic() < timeout:
            names = windows(desk)
            seen_splash |= SPLASH in names.values()
            assert list(names.values()).count(SPLASH) <= 1
            if launched.poll() is not None and duplicate.poll() is not None:
                break
            sleep(.065)
        print("启动器退出码", launched.poll(), duplicate.poll(), "临时桌面窗口", list(names.values()))
        assert launched.poll() == duplicate.poll() == 0
        if mode == WORK:
            first, = [h for h, t in windows(desk).items() if t == WORK]
            assert prop(first, "ProjectMemoryOS.FirstFrameReady") == 1
            print("PASS A-02 首帧就绪信号为 1 后启动器退出")
        sleep(2)
        names = windows(desk)
        main = [h for h, t in names.items() if t.startswith((WORK, CLASSIC))]
        assert len(main) == 1 and names[main[0]].startswith(mode), names
        h = main[0]
        assert zoomed(h) and prop(h, "ProjectMemoryOS.SourceLauncher")
        assert seen_splash == (mode == WORK) and SPLASH not in names.values()
        assert db.is_file()
        responsive(h)
        image = process_image(h)
        print("窗口进程映像", image)
        assert image == HOST, image
        inspect_window_icons(h)
        if rtss and mode == WORK:
            inspect_overlay(h)
        print("PASS 窗口宿主内嵌图标与 pmos.ico 逐字节相符，图层数", inspect_icon(image))
        print("PASS", mode, "两个启动器进程退出后，主窗口仍在响应 Windows 消息")
        assert show(h, 6)
        wait_state(h, minimized)
        no_opening(start(*args),10)
        wait_state(h, zoomed)
        responsive(h)
        assert [i for i,t in windows(desk).items() if t.startswith((WORK, CLASSIC))] == [h]
        print("PASS", mode, "窗口最大化、启动页、并发启动与最小化后重复激活原窗口")
        end_window(h)
        conn = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
        try:
            assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert conn.execute("SELECT count(*) FROM projects").fetchone()[0] == 0
        finally:
            conn.close()
        print("PASS 正常关闭、临时库完整性及空项目表")

    assert start("--no-splash").wait(25) == 0
    reopened, = [h for h, t in windows(desk).items() if t == WORK]
    assert zoomed(reopened) and process_image(reopened) == HOST
    responsive(reopened)
    end_window(reopened)
    print("PASS 关闭后从同一临时数据库重新启动工作台，宿主正常退出")

    # 只为本次测试的子进程关闭 GPU，不变更任何应用或系统设置。
    (folder/"data/desktop_preferences.json").write_text(
        json.dumps({"skip_splash": True, "simple": True}), encoding="utf-8")
    software = dict(env, QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu", QT_QUICK_BACKEND="software")
    no_opening(TestProcess(EXE,["--quiet"],software),28)
    reduced, = [h for h, t in windows(desk).items() if t == WORK]
    assert zoomed(reduced) and prop(reduced, "ProjectMemoryOS.FirstFrameReady") == 1
    responsive(reduced)
    end_window(reduced)
    print("PASS A-05/O-02/O-03 跳过偏好、精简动效和进程内禁用 GPU 时，首帧就绪、最大化、正常退出")

    # 让官方脚本先打开 A 库，另一个 EXE 连接 B 库，确保两份同名窗口互不干扰。
    env.pop("PMOS_DB_PATH")
    initial = TestProcess(ROOT / ".venv/Scripts/pythonw.exe", ["-B", str(ROOT / "scripts/run_desktop.py")])
    timeout = monotonic() + 20
    while monotonic() < timeout and WORK not in windows(desk).values():
        sleep(.12)
    first, = [h for h, t in windows(desk).items() if t == WORK]
    assert process_image(first).name.lower() == "pythonw.exe"
    assert not prop(first, "ProjectMemoryOS.SourceLauncher")
    alt = dict(env)
    for key in ("DATA", "LOGS", "BACKUPS", "VAULT"):
        alt["PMOS_" + key + "_DIR"] = str(folder / "另一套目录" / key.lower())
    assert TestProcess(EXE, ["--quiet", "--no-splash"], alt).wait(25) == 0
    second, = [h for h, t in windows(desk).items() if t == WORK and h != first]
    assert process_image(second) == HOST
    assert not prop(first, "ProjectMemoryOS.SourceLauncher") and prop(second, "ProjectMemoryOS.SourceLauncher")
    assert (Path(alt["PMOS_DATA_DIR"]) / "database" / db.name).is_file()
    print("PASS 不同 PMOS_DATA_DIR 互不激活")
    assert start("--no-splash").wait(20) == 0
    assert {h for h,t in windows(desk).items() if t == WORK} == {first, second}
    assert prop(first, "ProjectMemoryOS.SourceLauncher")
    assert start().wait(8) == 0 and prop(second, "ProjectMemoryOS.SourceLauncher")
    print("PASS 同库直接运行 run_desktop.py 时 EXE 复用原窗口")
    assert start("--classic").wait(25) == 0
    legacy, = [h for h, t in windows(desk).items() if t.startswith(CLASSIC)]
    assert zoomed(legacy) and prop(legacy, "ProjectMemoryOS.SourceLauncher")
    for h in (first, second, legacy):
        responsive(h)
    end_window(legacy)
    print("PASS 同库新旧两种界面与另一数据目录的工作台可同时运行")
    end_window(first)
    assert initial.wait(8) == 0 and second in windows(desk)
    end_window(second)


def main(rtss=None):
    inspect_exe()
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication(["PMOS Icon Verification", "-platform", "offscreen"])
    assert app.platformName() == "offscreen"
    name = "PMOS_LauncherTest_" + uuid4().hex
    desk = create(name, None, None, 0, 0x01FF, None)
    if not desk:
        raise c.WinError(c.get_last_error())
    try:
        with TemporaryDirectory(prefix="PMOS 独立验收 ") as scratch:
            try:
                exercise(Path(scratch), desk, name, rtss)
            finally:
                for h, title in windows(desk).items():
                    if title.startswith((WORK, CLASSIC, SPLASH)):
                        send(h, 0x10, 0, 0)
                sleep(.45)
    finally:
        close(desk)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--inspect", type=Path)
    parser.add_argument("--rtss-check", type=Path)
    options = parser.parse_args()
    if options.inspect:
        inspect_exe(options.inspect.resolve())
    else:
        main(options.rtss_check)
