"""安装和连接分别经本人确认，工作台只接收不含凭据的状态。"""

import json
import os
from pathlib import Path
import subprocess
import threading

from PySide6.QtCore import QObject, Signal, Slot

from app.backup import drive_workflow, google_drive
from app.desktop import drive_install
from app.desktop.night_dialog import night_confirm


def _open_login(url: str) -> None:
    # 只放行授权子进程已经给出的本机回调入口。浏览器中的登录和同意由本人完成。
    if not google_drive._LOCAL_URL.fullmatch(url):
        raise google_drive.DriveError("未能取得本机授权链接")
    for base in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        root = os.environ.get(base)
        if not root:
            continue
        edge = Path(root) / "Microsoft" / "Edge Beta" / "Application" / "msedge.exe"
        if edge.is_file():
            subprocess.Popen(
                [str(edge), "--start-maximized", "--new-window", url],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            return
    os.startfile(url)


class DriveLink(QObject):
    finished = Signal(object, int, str, bool)

    def __init__(self, channel):
        super().__init__(channel)
        self.pipe = channel
        self.pending = None
        self.installing = False
        self.confirming = False
        self.finished.connect(self._finished)

    def cancel(self):
        if self.pending is not None:
            self.pending.set()
            self.pending = None
            self.installing = False

    def _valid(self, generation):
        return not self.pipe.closed and generation == self.pipe.generation and self.pipe.host.state.valid

    def _notice(self, message, *, failed=False):
        self.pipe.changed.emit(json.dumps(dict(
            drive_notice=message, authorizing=self.pending is not None and not self.installing,
            installing=self.installing, failed=failed,
        ), ensure_ascii=False))

    @Slot(object, int, str, bool)
    def _finished(self, token, generation, message, failed):
        if token is not self.pending:
            return
        self.pending = None
        self.installing = False
        if self._valid(generation):
            self._notice(message, failed=failed)

    def handle(self, action):
        generation = self.pipe.generation
        if not self._valid(generation):
            return
        if action == "drive-cancel":
            if self.pending is not None:
                installing = self.installing
                self.cancel()
                self._notice("已取消安装网盘组件" if installing else "已取消连接，可以关闭浏览器中的授权页")
            return
        if self.pending is not None:
            self._notice("正在安装网盘组件，请稍候" if self.installing else "请在浏览器中完成授权，或取消本次连接")
            return
        if self.confirming or self.pipe.has_draft:
            return
        # 原生模态框会进入嵌套事件循环，避免相邻的两次点击开启两份安装或授权。
        self.confirming = True
        try:
            self._begin(action, generation)
        finally:
            self.confirming = False

    def _install(self, generation):
        if not night_confirm(
            self.pipe.window, "安装网盘组件？",
            f"将从 downloads.rclone.org 下载 rclone {google_drive._VERSION}（约 30 MB），"
            "校验安装包和程序后，在本机安装或修复组件。\u2028本次不会打开授权页或上传文件。连接账号需另外确认。",
            accept="安装网盘组件",
        ) or not self._valid(generation) or self.pipe.has_draft:
            return
        token = threading.Event()
        self.pending = token
        self.installing = True
        self._notice("正在下载并校验网盘组件")

        def install():
            try:
                drive_install.install_component(token)
                message, failed = "网盘组件已安装并通过校验，可单独连接 Google 云端硬盘", False
            except google_drive.DriveError as exc:
                message, failed = str(exc), True
            except Exception:
                message, failed = "未能安装网盘组件，请稍后再试", True
            if not token.is_set():
                self.finished.emit(token, generation, message, failed)

        try:
            self.pipe.pool.submit(install)
        except RuntimeError:
            self._finished(token, generation, "未能启动安装任务，请稍后再试", True)

    def _begin(self, action, generation):
        window = self.pipe.window
        rt = window.runtime
        if action == "drive-install":
            self._install(generation)
            return
        if action == "drive-disconnect":
            if not night_confirm(
                window, "断开 Google 云端硬盘？",
                "关闭自动备份，移除此工作台保存的本机授权。已经保存在本机和网盘上的文件都会保留。"
                "如需撤销 Google 端的授权，请在 Google 账号中移除 rclone 的访问权限。",
                accept="断开连接", danger=True,
            ) or not self._valid(generation):
                return
            try:
                rule = drive_workflow.rule_of(rt)
                if rule and rule.enabled:
                    drive_workflow.configure(
                        rt, enabled=False, interval_minutes=rule.interval_minutes,
                        backup_scope_rev=drive_workflow.scope_of(rt)["backup_scope_rev"],
                    )
                google_drive.disconnect(rt)
            except Exception:
                self._notice("断开连接未完成，请刷新状态后重试", failed=True)
            else:
                self._notice("已断开 Google 云端硬盘，原有备份已保留")
            return
        if action != "drive-connect":
            return
        state = google_drive.status(rt)
        if not state["available"]:
            # 刷新前的旧页面也可能发来连接请求。此时只提供安装，绝不自动接续授权。
            self._install(generation)
            return
        if state["connected"]:
            self._notice("此工作台已连接 Google 云端硬盘")
            return
        if not night_confirm(
            window, "连接 Google 云端硬盘？",
            "浏览器将打开 Google 授权页，应用名称为 rclone。授权范围限于通过该应用创建或打开的文件。"
            "授权信息由 Windows 加密保存在本机。\u2028连接本身不会上传文件，也不会开启自动备份。",
            accept="打开浏览器",
        ) or not self._valid(generation):
            return
        token = threading.Event()
        self.pending = token
        self._notice("请在浏览器中完成 Google 授权，5 分钟内有效")

        def start():
            def show(url):
                if not token.is_set():
                    _open_login(url)

            try:
                google_drive.authorize(rt, show, token)
                message, failed = "已连接 Google 云端硬盘，可以手动备份或设置计划", False
            except google_drive.DriveError as exc:
                message, failed = str(exc), True
            except Exception:
                message, failed = "未能完成本机授权，请稍后再试", True
            self.finished.emit(token, generation, message, failed)

        self.pipe.pool.submit(start)
