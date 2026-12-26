"""在独立桌面模拟首帧迟到与进程退出。所有替代入口都只写入临时目录。"""
from __future__ import annotations

import argparse
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time
from uuid import uuid4

import win32api
import win32event
import win32gui
import win32process
import win32ui
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_launcher as win

SOURCE = win.ROOT
START = "正在打开工作台"
WAKE = "正在唤醒本机数据库…"
SLOW = "启动比平时慢，正在等待工作台响应 · 按 C 打开经典版"
FAIL = "工作台没有响应"
PRINT = win.api(win.U, "PrintWindow", [w.HWND, w.HDC, w.UINT])
DPI = win.api(win.U, "GetDpiForWindow", [w.HWND], w.UINT)

# 使用真实原生宿主和 CPython，测试入口只创建一个空白窗口，主线程持续处理消息。
# 同步文件和启动计数都在测试目录，无需给正式启动器留测试专用开关。
STAND_IN = r'''
import ctypes as c
from ctypes import wintypes as w
import os, sys, time
from pathlib import Path

root = Path.cwd()
assert os.environ.get('PMOS_LAUNCH_MANAGED') == '1'
classic = '--classic' in sys.argv
role = 'classic' if classic else 'work'
with (root / (role + '.pids')).open('a',encoding='ascii') as out:
    print(os.getpid(),file=out)
if not classic and (root / 'crash').exists():
    raise SystemExit(17)
deadline = time.monotonic()+70
while not classic and (root / 'delay-window').exists() and not (root / 'create').exists():
    if time.monotonic() > deadline or (root/'stop').exists():
        raise SystemExit()
    time.sleep(0.02)
u = c.WinDLL('user32')
u.CreateWindowExW.restype = w.HWND
u.CreateWindowExW.argtypes = [w.DWORD,w.LPCWSTR,w.LPCWSTR,w.DWORD,c.c_int,c.c_int,c.c_int,c.c_int,
                              w.HWND,w.HMENU,w.HINSTANCE,w.LPVOID]
u.SetPropW.argtypes = [w.HWND,w.LPCWSTR,w.HANDLE]
u.ShowWindow.argtypes = [w.HWND,c.c_int]
u.IsWindow.argtypes = u.DestroyWindow.argtypes = [w.HWND]
title = 'Project Memory OS v测试 — 个人记忆与认知操作系统' if classic else '记忆工坊 · Project Memory OS'
h = u.CreateWindowExW(0,'STATIC',title,0x00CF0000,0,0,500,320,None,None,None,None)
assert h
u.ShowWindow(h,3)
reload_message = u.RegisterWindowMessageW('ProjectMemoryOS.RetryFirstFrame')
msg = w.MSG()
ready = False
while u.IsWindow(h) and time.monotonic()<deadline and not (root/'stop').exists():
    if not ready and (root/'failed').exists():
        u.SetPropW(h,'ProjectMemoryOS.FirstFrameReady',2)
    if not ready and (root/'ready').exists():
        ready = True
        u.SetPropW(h,'ProjectMemoryOS.FirstFrameReady',1)
    while u.PeekMessageW(c.byref(msg),None,0,0,1):
        if msg.message == 0x10:
            u.DestroyWindow(h)
            break
        if msg.message == reload_message:
            (root/'reload-received').touch()
            ready = True
            u.SetPropW(h,'ProjectMemoryOS.FirstFrameReady',1)
        u.TranslateMessage(c.byref(msg))
        u.DispatchMessageW(c.byref(msg))
    time.sleep(.01)
'''


def until(condition, seconds=6):
    end = monotonic() + seconds
    while monotonic() < end:
        value = condition()
        if value:
            return value
        sleep(.02)
    raise AssertionError("独立桌面的预期状态未出现")


def controls(parent):
    items = {}

    def collect(h, _):
        if win.visible(h):
            text = c.create_unicode_buffer(512)
            size = c.c_size_t()
            if win.ping(h, 0xD, len(text), c.addressof(text), 0x22, 500, c.byref(size)) and text.value:
                items[text.value] = h
        return True

    win32gui.EnumChildWindows(parent, collect, None)
    return items


def capture(h, path):
    # 只向测试桌面上已核验的启动器窗口请求绘制，绝不抓取当前用户的桌面。
    assert win.process_image(h).name == win.EXE.name
    left, top, right, bottom = win32gui.GetWindowRect(h)
    width, height = right-left, bottom-top
    source = win32gui.GetWindowDC(h)
    dc = win32ui.CreateDCFromHandle(source)
    dest = dc.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(dc, width, height)
    old = dest.SelectObject(bmp)
    try:
        for mode in (2,2,None,2):
            sleep(.1)
            if mode is None:
                win.ping(h,0x317,dest.GetSafeHdc(),0x1E,0x22,1500,c.byref(c.c_size_t()))
            else:
                PRINT(h, dest.GetSafeHdc(), mode)
            image = Image.frombuffer("RGB", (width, height), bmp.GetBitmapBits(True), "raw", "BGRX", 0, 1)
            # 先查实际文字区域，避免保存控件尚未绘制完成的黑帧。
            scale = min(width/640, height/360)
            center = height//2 if path.name.startswith("A-04") else height-round(32*scale)
            band = image.crop((width//3,max(0,center-round(16*scale)),2*width//3,min(height,center+round(16*scale))))
            if band.getextrema()[0][1] >= 180:
                image.save(path)
                break
        else:
            raise AssertionError(f"未取得完整的启动器画面 {path.name}")
    finally:
        dest.SelectObject(old)
        win32gui.DeleteObject(bmp.GetHandle())
        dest.DeleteDC()
        win32gui.ReleaseDC(h, source)


def inspect_failure(h, out):
    panel = win32gui.GetParent(controls(h)["重试"])
    left, top, right, bottom = win32gui.GetWindowRect(panel)
    x, y, ex, ey = win32gui.GetWindowRect(h)
    scale = DPI(h)/96
    assert abs(left+right-x-ex) <= 1 and abs(top+bottom-y-ey) <= 1
    assert abs(right-left-320*scale) <= 1 and abs(bottom-top-200*scale) <= 1
    with Image.open(out/"A-01-opening.png") as start, Image.open(out/"A-04-timeout.png") as error:
        assert error.getpixel((left-x,top-y)) == (26,44,72)
        assert error.getpixel((left-x+1,top-y+1)) == (10,18,32)
        # 对比面板以外同一点的原画与失败画面，验证 60% 黑色遮罩。
        w, height = start.size
        point = (round(w*.41),round(height*.18))
        for src,dst in zip(start.getpixel(point),error.getpixel(point)):
            assert abs(.4*src-dst) < 2
        print(f"PASS A-04 面板居中 {right-left}×{bottom-top}，缩放 {scale:.0%}，边框 #1A2C48、实底 #0A1220、背景压暗 60%")


class Scene:
    def __init__(self, folder, binaries, name, desk):
        self.folder, self.desk = folder, desk
        self.name = name
        self.children = []
        for sub in ("app/core", "app/desktop/resources", ".venv/Scripts", "scripts",
                    ".venv/Lib/site-packages/PySide6", "data"):
            (folder/sub).mkdir(parents=True,exist_ok=True)
        for executable in (win.EXE.name, win.HOST.name):
            shutil.copyfile(binaries/executable,folder/executable)
        for leaf in (".venv/Scripts/pythonw.exe",".venv/pyvenv.cfg","app/desktop/night_preferences.py"):
            shutil.copyfile(SOURCE/leaf,folder/leaf)
        for leaf in ("app/__init__.py","app/core/__init__.py","app/cli.py","app/desktop/resources/workbench.rcc"):
            (folder/leaf).touch()
        (folder/"app/core/config.py").write_text(
            "from pathlib import Path\nclass ConfigManager:\n"
            "    @classmethod\n    def load(cls,project_root): return cls()\n"
            "    data_dir=Path.cwd()/'data'\n    db_path=data_dir/'mock.db'\n", encoding="utf-8")
        (folder/"scripts/run_desktop.py").write_text(STAND_IN,encoding="utf-8")

    def touch(self, flag):
        (self.folder/flag).touch()

    def pids(self, mode="work"):
        source = self.folder / (mode+".pids")
        return [int(value) for value in source.read_text(encoding="ascii").splitlines()] if source.is_file() else []

    def start(self, *args, executable=None):
        si = win32process.STARTUPINFO()
        si.lpDesktop = self.name
        env = {k:v for k,v in os.environ.items() if not k.upper().startswith("PMOS_")}
        for key in ("DATA","CONFIG","LOGS","BACKUPS","VAULT"):
            env["PMOS_"+key+"_DIR"] = str(self.folder / key.lower())
        env["PMOS_DB_PATH"] = str(self.folder/"data/mock.db")
        entry = str(executable or self.folder / win.EXE.name)
        process, thread, _, _ = win32process.CreateProcess(entry, subprocess.list2cmdline([entry,*args]),
            None,None,False,0x400,env,str(self.folder),si)
        thread.Close()
        self.children.append(process)
        return process

    def find(self, title=win.SPLASH):
        return next((h for h,t in win.windows(self.desk).items() if t.startswith(title)), None)

    def status(self, caption, seconds=6):
        def match():
            h = self.find()
            if h and caption in controls(h):
                return h
        try:
            return until(match,seconds)
        except AssertionError:
            h = self.find()
            print("预期",caption,"实际",list(controls(h)) if h else win.windows(self.desk),self.pids())
            raise

    def click(self, label):
        h = self.status(label)
        assert win.send(controls(h)[label],0xF5,0,0)

    def key(self, code):
        h = self.find()
        assert h and win.send(h,0x100,code,1) and win.send(h,0x101,code,0xC0000001)

    def finish(self, p, seconds=6):
        assert win32event.WaitForSingleObject(p, seconds*1000) == 0
        assert win32process.GetExitCodeProcess(p) == 0

    def cleanup(self):
        for h,title in win.windows(self.desk).items():
            if title.startswith(win.SPLASH):
                win.send(h,0x10,0,0)
        for child in self.children:
            if win32event.WaitForSingleObject(child,1500) != 0:
                # 这里仅持有本场景刚创建的临时启动器句柄，不按进程名枚举或终止程序。
                win32process.TerminateProcess(child, 125)
                win32event.WaitForSingleObject(child,4000)
            child.Close()
        self.touch("stop")
        until(lambda: not self.find() and not self.find(win.WORK) and not self.find(win.CLASSIC))
        sleep(.25)


def slow(scene, out):
    launcher = scene.start()
    h = scene.status(START)
    first_pid, = until(scene.pids)
    process = win32api.OpenProcess(0x1000,False,first_pid)
    try:
        # 从真实宿主创建时刻计时，不把测试线程第一次读到标签的时刻当成应用启动时刻。
        born = win32process.GetProcessTimes(process)["CreationTime"].timestamp()
        begin = monotonic() - (time()-born)
    finally:
        process.Close()
    assert win.process_image(h) == scene.folder / win.EXE.name
    assert win32gui.GetWindowRect(h) == win32api.GetMonitorInfo(win32api.MonitorFromWindow(h))["Monitor"]
    capture(h,out/"A-01-opening.png")
    scene.status(WAKE,4)
    first = monotonic()-begin
    capture(h,out/"A-03-database.png")
    scene.status(SLOW,7)
    second = monotonic()-begin
    capture(h,out/"A-03-slow.png")
    assert scene.find(win.WORK) and len(scene.pids()) == 1
    assert scene.find() == h
    scene.finish(scene.start())
    assert scene.pids() == [first_pid] and scene.find() == h
    scene.status(FAIL,17)
    third = monotonic()-begin
    print("A-01/A-03/A-04 真实阶段切换秒数（自宿主创建起）", *(round(v,3) for v in (first,second,third)))
    assert 1.45 < first < 2.3 and 5.95 < second < 6.8 and 19.95 < third < 21.3
    assert {"重试","打开经典版","查看诊断"} <= controls(h).keys()
    capture(h,out/"A-04-timeout.png")
    inspect_failure(h, out)
    scene.click("查看诊断")
    scene.status("启动诊断")
    until(lambda: any("启动自检未通过" in text for text in controls(h)))
    capture(h,out/"A-04-diagnostics.png")
    scene.click("返回")
    scene.status(FAIL)
    scene.key(0x1B)
    scene.status(START)
    assert scene.pids() == [first_pid]
    scene.touch("failed")
    scene.status(FAIL)
    scene.click("重试")
    scene.finish(launcher)
    assert (scene.folder / "reload-received").exists() and scene.pids() == [first_pid]
    assert not scene.find() and scene.find(win.WORK)
    print("PASS A-04 超时停留、查看诊断、返回、Esc 原进程续等与显式报错后原窗口重试，PID", first_pid)


def classic(scene, out):
    scene.touch("delay-window")
    launcher = scene.start()
    scene.status(SLOW,10)
    scene.key(ord("C"))
    scene.finish(launcher)
    until(lambda: scene.find(win.CLASSIC))
    assert len(scene.pids()) == len(scene.pids("classic")) == 1
    original = scene.pids()
    rejoin = scene.start("--no-splash")
    sleep(.8)
    assert scene.pids() == original
    scene.touch("ready")
    scene.touch("create")
    scene.finish(rejoin)
    assert scene.pids() == original and scene.find(win.WORK) and scene.find(win.CLASSIC)
    print("PASS A-03 按 C 打开经典版，无主窗口时再双击仍接回原工作台 PID")


def skip(scene, out):
    (scene.folder/"data/desktop_preferences.json").write_text(json.dumps({"skip_splash":True}),encoding="utf-8")
    launch = scene.start()
    end = monotonic()+2.3
    while monotonic() < end:
        assert not scene.find()
        sleep(.02)
    assert scene.find(win.WORK) and win32event.WaitForSingleObject(launch,0) != 0
    scene.touch("ready")
    scene.finish(launch)
    assert not scene.find() and win.zoomed(scene.find(win.WORK))
    print("PASS A-05/O-03 持久化跳过启动页，不提前把空白外壳认作首帧，最终最大化")


def crash(scene, out):
    scene.touch("crash")
    launcher = scene.start()
    h = scene.status(FAIL)
    assert any("退出码 17" in text for text in controls(h))
    scene.click("打开经典版")
    scene.finish(launcher)
    until(lambda: scene.find(win.CLASSIC))
    assert len(scene.pids()) == len(scene.pids("classic")) == 1
    print("PASS A-04 启动进程提前退出，原生面板提示退出码，点击打开经典版")


def late(scene, out):
    scene.touch("failed")
    launcher = scene.start("--no-splash")
    h = scene.status(FAIL)
    original, = scene.pids()
    scene.touch("ready")
    until(lambda: win.prop(scene.find(win.WORK),"ProjectMemoryOS.FirstFrameReady") == 1)
    sleep(.4)
    assert scene.status(FAIL) == h
    scene.click("重试")
    scene.finish(launcher)
    assert scene.pids() == [original] and not scene.find()
    print("PASS A-04 隐藏开场时仍能处理失败，迟到的就绪信号不自行关闭面板，重试使用原 PID",original)


def replace(scene, out):
    scene.touch("crash")
    launcher = scene.start()
    scene.status(FAIL)
    previous, = scene.pids()
    (scene.folder/"crash").unlink()
    scene.touch("ready")
    scene.click("重试")
    scene.finish(launcher)
    first, second = scene.pids()
    assert first == previous and first != second and scene.find(win.WORK)
    print("PASS A-04 原进程已退出后才允许显式重试新建一份工作台")


def shortcut(scene, out):
    import pythoncom
    from win32com.shell import shell

    # 测试快捷方式只指向临时目录的副本。若 Shell 未继承独立桌面，禁用界面并立即报错。
    config = scene.folder/"app/core/config.py"
    config.write_text("""
import ctypes as c
user = c.WinDLL('user32')
user.GetThreadDesktop.restype = c.c_void_p
desktop = user.GetThreadDesktop(c.windll.kernel32.GetCurrentThreadId())
name = c.create_unicode_buffer(200)
assert user.GetUserObjectInformationW(c.c_void_p(desktop), 2, name, c.sizeof(name), None)
assert name.value == """ + repr(scene.name) + "\n" + config.read_text(encoding="utf-8"),encoding="utf-8")
    link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink,None,pythoncom.CLSCTX_INPROC_SERVER,shell.IID_IShellLink)
    target = str(scene.folder/win.EXE.name)
    link.SetPath(target)
    link.SetArguments("--quiet")
    link.SetWorkingDirectory(str(scene.folder))
    link.SetIconLocation(target,0)
    link.QueryInterface(pythoncom.IID_IPersistFile).Save(str(scene.folder/"记忆工坊.lnk"),True)
    helper = scene.folder/"shell_launch.py"
    helper.write_text("""
from pathlib import Path
from win32com.shell import shell
import win32event, win32process
result = shell.ShellExecuteEx(fMask=0x540,lpVerb='open',lpFile=str(Path.cwd()/'记忆工坊.lnk'),nShow=1)
handle = result['hProcess']
assert win32event.WaitForSingleObject(handle,10000) == 0
assert win32process.GetExitCodeProcess(handle) == 0
""", encoding="utf-8")
    starter = scene.start("-I","-B",str(helper),executable=SOURCE/".venv/Scripts/pythonw.exe")
    h = scene.status(START)
    assert win.process_image(h) == scene.folder / win.EXE.name
    scene.touch("ready")
    scene.finish(starter)
    app = scene.find(win.WORK)
    assert app and win.process_image(app) == scene.folder/win.HOST.name
    assert win.inspect_icon(win.process_image(app)) == 7
    print("PASS O-01 独立桌面通过 Windows Shell 打开临时 .lnk，启动器和持窗宿主均为预期映像")


def script_failure(scene, out):
    # 在临时项目中让真实入口遇到可控的导入异常，校验两种启动方式的提示都只有一份。
    entry = scene.folder / "scripts/run_desktop.py"
    shutil.copyfile(SOURCE/"scripts/run_desktop.py",entry)
    (scene.folder/"app/cli.py").write_text("raise RuntimeError('PMOS isolated import test')\n",encoding="utf-8")
    message = "Project Memory OS 启动失败"
    direct = scene.start("-I","-B",str(entry),executable=Path(sys.base_prefix)/"pythonw.exe")
    alert = until(lambda: scene.find(message))
    sleep(.1)
    assert win.send(alert,0x10,0,0)
    assert win32event.WaitForSingleObject(direct,5000) == 0, "直接运行的错误框未关闭"
    assert win32process.GetExitCodeProcess(direct) == 1, win32process.GetExitCodeProcess(direct)
    scene.start()
    try:
        until(lambda: scene.find(message) or (scene.find() and FAIL in controls(scene.find())))
        assert not scene.find(message), "托管启动仍出现系统错误框"
        assert scene.status(FAIL) and any("退出码 1" in text for text in controls(scene.find()))
        trace = (scene.folder/"logs/desktop_launch_error.log").read_text(encoding="utf-8")
        assert trace.count("RuntimeError: PMOS isolated import test") == 2
        print("PASS A-04 真实脚本导入异常时只出现启动器面板，直接 pythonw 启动仍弹出原错误框，两次均记日志")
    finally:
        alert = scene.find(message)
        if alert:
            sleep(.1)
            win.send(alert,0x10,0,0)
            sleep(.25)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binaries",type=Path,default=SOURCE)
    parser.add_argument("--out",type=Path,required=True)
    scenarios = (slow,classic,skip,crash,late,replace,shortcut,script_failure)
    parser.add_argument("--case",choices=[t.__name__ for t in scenarios]+["all"],default="all")
    args = parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    win.U.SetProcessDpiAwarenessContext(c.c_void_p(-4))
    name = "PMOS_Story_"+uuid4().hex
    desk = win.create(name,None,None,0,0x01FF,None)
    if not desk:
        raise c.WinError(c.get_last_error())
    try:
        for test in scenarios:
            if args.case not in (test.__name__,"all"):
                continue
            with TemporaryDirectory(prefix="PMOS 启动验收 ") as scratch:
                scene = Scene(Path(scratch),args.binaries.resolve(),name,desk)
                try:
                    test(scene,args.out)
                finally:
                    scene.cleanup()
    finally:
        win.close(desk)


if __name__ == "__main__":
    main()
