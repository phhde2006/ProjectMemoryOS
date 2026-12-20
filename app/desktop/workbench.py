"""Local-only porcelain workbench, one bridge and one session per window."""

from concurrent.futures import ThreadPoolExecutor
import json
import re
import time

from PySide6.QtCore import QEvent, QObject, QResource, QTimer, QUrl, Qt, Signal, Slot
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineSettings,
    QWebEngineUrlRequestInterceptor,
)
from PySide6.QtWebEngineWidgets import QWebEngineView

from app.desktop.icons import RESOURCES_DIR
from app.workbench.api import Host, ROUTES, consent, events_after
from app.workbench.common import safe
from app.workbench.steps import drain

ENTRY = "qrc:///workbench/index.html"
BUNDLE = RESOURCES_DIR / "workbench.rcc"
CAPTIONS = {
    "confirm_memory": "把这一条记忆确认为本人亲述（A 级）",
    "decide": "裁决这一份修改申请",
    "retire_memory": "归档这一条记忆",
    "rollback_memory": "恢复所选记忆版本",
    "merge": "将副本合入这条记忆",
    "contact": "显示这个人的联系方式 30 秒",
    "archive_person": "改变名片归档状态",
    "archive_interaction": "改变互动归档状态",
    "run_suite": "运行勾选的同步与备份任务",
    "set_backup_scope": "更改收件箱原稿的备份范围",
    "schedule": "调整自动运行范围或周期",
    "run_wiki": "允许本次将材料发送给外部 AI 整理，可能产生费用",
    "pull": "从 Notion 读取镜像变更",
    "toggle": "调整后台规则",
    "resolve": "记录知识分歧裁决",
    "rollback_article": "恢复所选笔记版本",
    "export": "将无正文诊断摘要写入本机日志目录",
    "resolve_vault": "确认本次 Obsidian 单条裁决，原有两份正文会保留在本机历史中",
    "resolve_mirror": "只裁决这一条 Notion 镜像，所选的一侧将覆盖另一侧对应字段",
    "retry": "重新提交此任务，可能再次使用外部服务",
    "validate_asset": "为选中的版本记录验证依据",
    "scan": "只读扫描这个来源",
    "budget": "调整本次运行的 AI 预算",
    "switch": "切换本次运行的模型",
}


class ClosedNetwork(QWebEngineUrlRequestInterceptor):
    def interceptRequest(self, info):
        u = info.requestUrl()
        allowed = (
            u.scheme() == "qrc"
            and not u.host()
            and u.path()
            in {"/workbench/index.html", "/workbench/porcelain.js", "/qtwebchannel/qwebchannel.js"}
        )
        image = u.scheme() == "data" and u.toString().startswith(("data:image/webp", "data:image/svg+xml"))
        if not (allowed or image):
            info.block(True)


class LocalPage(QWebEnginePage):
    def acceptNavigationRequest(self, url, kind, main):
        return main and url == QUrl(ENTRY)

    def createWindow(self, kind):
        return None


class Channel(QObject):
    reply = Signal(str)
    changed = Signal(str)

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.host = Host(window.runtime)
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="pmos-workbench")
        self.images = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pmos-preview")
        self.pool_events = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pmos-events")
        self.heartbeat = None
        self.next_auto = time.monotonic() + 8
        self.closed = False
        self.has_draft = False
        self.pending = 0
        self.generation = 0
        self.opened = False
        self.finished.connect(self._done)

    finished = Signal(int, str)

    def _done(self, generation, result):
        self.pending = max(0, self.pending - 1)
        if generation == self.generation and not self.closed:
            self.reply.emit(result)

    def authorize(self, d):
        op = d["op"]
        b = d.get("body", {})
        ids = d.get("path", {})
        if not consent(op, b):
            return False
        rt = self.window.runtime
        title = CAPTIONS.get(op, "继续本次操作")
        detail = ""
        if op == "confirm_memory":
            rec = rt.memories.get_memory(ids.get("memory_id", ""))
            if not rec or rec.current_revision != d.get("rev"):
                return False
            content = safe(rt, rec.content)
            if content == "内容已隐藏":
                return False
            detail = f"原文 · 第 {rec.current_revision} 版\n{content}\n\n来源 · {safe(rt, rec.source_id) or '没有附材料'}"
        elif op == "set_backup_scope":
            detail = (
                "此后手动和定时加密备份都将包含 00-Inbox 及其子目录中的普通原稿，"
                "也会复制到已配置的第二份和异地加密副本。"
                if b.get("include_inbox")
                else "后续备份不再默认收录原稿，已生成的恢复点保持不变。"
            )
        elif op == "run_suite":
            detail = "、".join(
                label
                for name, label in [
                    ("include_obsidian", "Obsidian 双向镜像"),
                    ("include_notion", "Notion 云端镜像"),
                    ("include_backup", "本机加密备份"),
                ]
                if b.get(name)
            )
        elif op == "run_wiki":
            detail = "此次会使用外部服务。归档后的推测仍需本人核对。\n" + str(
                b.get("title") or b.get("inbox_id") or ""
            )
        elif op == "resolve_vault":
            from app.workbench.system import vault_comparison
            from app.workbench.common import Context

            ctx = Context(self.host.state, op, ids, {}, b)
            preview = vault_comparison(ctx)
            if (
                not preview.get("can_" + b.get("resolution", ""))
                or d.get("rev") != preview["rev"]
                or b.get("comparison") != preview["comparison"]
            ):
                return False
            action = (
                "保留本机并更新这一份 Obsidian 笔记"
                if b["resolution"] == "keep_local"
                else "将 Obsidian 正文送交单条记忆审批"
                if preview["needs_approval"]
                else "采用 Obsidian 正文并保留本机修订历史"
            )
            detail = f"{preview['label']} · 本机第 {preview['local_revision']} 版\n{action}"
        elif op == "decide":
            detail = (
                ("同意修改" if b.get("decision") == "approved" else "拒绝修改")
                + " · "
                + ids.get("approval_id", "")
            )
        elif op == "contact":
            person = rt.people.get_person(ids.get("person_id", ""))
            if not person:
                return False
            detail = person.name
        else:
            detail = json.dumps({**ids, **b}, ensure_ascii=False, indent=2)
        box = QMessageBox(self.window)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle("本人确认 · 记忆工坊")
        box.setText(title + "？")
        body = safe(rt, detail)
        box.setInformativeText(body[:480])
        if len(body) > 480:
            box.setDetailedText(body)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        box.button(QMessageBox.StandardButton.Yes).setText("我已核对，继续")
        box.button(QMessageBox.StandardButton.Cancel).setText("取消")
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        return box.exec() == QMessageBox.StandardButton.Yes

    @Slot(str)
    def post(self, raw):
        if self.closed or len(raw) > 200000:
            return
        rid = ""
        try:
            packet = json.loads(raw)
            rid = packet["requestId"]
            op = packet["op"]
            if (
                op not in ROUTES
                or op == "stream"
                or set(packet) - {"requestId", "op", "path", "q", "body", "rev"}
            ):
                raise ValueError()
            if not isinstance(rid, str) or not re.fullmatch("[a-f0-9-]{36}", rid):
                raise ValueError()
            if self.pending >= 120:
                raise ValueError()
            if op != "open_session" and not self.host.state.valid:
                self.native("lock")
                return
            if op == "open_session" and self.opened and not self.host.state.valid:
                if (
                    QMessageBox.question(
                        self.window,
                        "解锁记忆工坊",
                        "在本机重新打开私人档案？",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                        QMessageBox.StandardButton.Cancel,
                    )
                    != QMessageBox.StandardButton.Yes
                ):
                    self.reply.emit(
                        json.dumps(dict(requestId=rid, status=403, data={"message": "工作台仍然锁定"}))
                    )
                    return
            generation = self.generation
            approved = self.authorize(packet)
            if generation != self.generation:
                return
            if consent(op, packet.get("body", {})) and not approved:
                self.reply.emit(
                    json.dumps(dict(requestId=rid, status=403, data={"message": "未执行，原有记录已保留"}))
                )
                return
        except Exception:
            self.reply.emit(
                json.dumps(dict(requestId=rid, status=422, data={"message": "请检查输入或稍后再试"}))
            )
            return

        def dispatch():
            try:
                if generation != self.generation:
                    return
                response = self.host.call(**packet, approved=approved)
                if op == "open_session" and response["status"] == 200:
                    self.opened = True
                    self.host.state.highwater = response["data"]["event_watermark"]
            except Exception:
                response = {"status": 500, "data": {"message": "本机调用失败，请刷新核对"}}
            self.finished.emit(generation, json.dumps(dict(requestId=rid, **response), ensure_ascii=False))

        self.pending += 1
        (self.images if op in {"thumbnail", "preview"} else self.pool).submit(dispatch)

    @Slot(str)
    def native(self, action):
        if self.closed:
            return
        if action in ("dirty", "clean"):
            self.has_draft = self.host.state.valid and action == "dirty"
            return
        if action == "lock":
            self.has_draft = False
            self.generation += 1
            self.pending = 0
            self.host.revoke()
            self.changed.emit("lock")
            if self.window.classic:
                self.window.classic.hide()
        elif action in {"github", "settings", "backups", "notion", "ai", "assets", "search"}:
            if self.host.state.valid:
                self.window.open_classic(action)
        elif self.host.state.valid and re.fullmatch(r"copy:pmos:asset/[\w-]+/version/[\w-]+", action):
            QApplication.clipboard().setText(action[5:])
            self.changed.emit("copied")

    def tick(self):
        if self.closed:
            return
        st = self.host.state
        if st.born and not st.valid:
            self.native("lock")
        if self.heartbeat is not None and not self.heartbeat.done():
            return

        def poll():
            try:
                if st.valid:
                    batch = events_after(st.rt, st.highwater)
                    if batch:
                        st.highwater = batch[-1]["seq"]
                        self.changed.emit(json.dumps(sorted({e["topic"] for e in batch})))
                if st.rt.jobs.is_running:
                    drain(st.rt)
                    if time.monotonic() >= self.next_auto:
                        self.next_auto = time.monotonic() + 60
                        st.rt.automation.poll_due_sync_and_backup()
            except Exception as exc:
                st.rt.logger.warning("后台巡检失败 · %s", type(exc).__name__)

        self.heartbeat = self.pool_events.submit(poll)

    def shutdown(self):
        if self.closed:
            return
        self.closed = True
        self.host.revoke()
        for pool in (self.pool_events, self.pool, self.images):
            pool.shutdown(wait=True, cancel_futures=True)


class WorkbenchWindow(QMainWindow):
    def __init__(self, runtime):
        super().__init__()
        if not QResource.registerResource(str(BUNDLE)):
            raise RuntimeError("离线工作台资源未能载入")
        self.runtime = runtime
        self.classic = None
        self.setWindowTitle("记忆工坊 · Project Memory OS")
        self.resize(1440, 900)
        self.setMinimumSize(940, 650)
        self.view = QWebEngineView(self)
        self.setCentralWidget(self.view)
        self.profile = QWebEngineProfile(self)
        self.profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.NoCache)
        self.profile.downloadRequested.connect(lambda item: item.cancel())
        self.gate = ClosedNetwork(self)
        self.profile.setUrlRequestInterceptor(self.gate)
        self.page = LocalPage(self.profile, self.view)
        self.view.setPage(self.page)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        a = QWebEngineSettings.WebAttribute
        for flag in [
            a.LocalContentCanAccessFileUrls,
            a.LocalContentCanAccessRemoteUrls,
            a.JavascriptCanOpenWindows,
            a.LocalStorageEnabled,
            a.JavascriptCanAccessClipboard,
            a.PluginsEnabled,
            a.AllowRunningInsecureContent,
            a.FullScreenSupportEnabled,
            a.HyperlinkAuditingEnabled,
            a.DnsPrefetchEnabled,
        ]:
            self.page.settings().setAttribute(flag, False)
        self.page.settings().setAttribute(a.WebRTCPublicInterfacesOnly, True)
        self.pipe = Channel(self)
        self.web_channel = QWebChannel(self.page)
        self.web_channel.registerObject("workbench", self.pipe)
        self.page.setWebChannel(self.web_channel)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.pipe.tick)
        self.timer.start(650)
        self.page.loadFinished.connect(self._loaded)
        import sys

        self.wts = False
        if sys.platform == "win32":
            import ctypes

            self.wts = bool(
                ctypes.windll.wtsapi32.WTSRegisterSessionNotification(
                    ctypes.c_void_p(int(self.winId())), 0
                )
            )
        self.page.renderProcessTerminated.connect(lambda *_: self._loaded(False))
        self.view.setUrl(QUrl(ENTRY))
        QApplication.instance().installEventFilter(self)
        QApplication.instance().aboutToQuit.connect(self.pipe.shutdown)

    def nativeEvent(self, eventType, message):
        if getattr(self, "wts", False):
            import ctypes.wintypes

            msg = ctypes.wintypes.MSG.from_address(int(message))
            if msg.message == 0x02B1 and msg.wParam in (2, 4, 7):
                self.pipe.native("lock")
        return super().nativeEvent(eventType, message)

    def _loaded(self, ok):
        if not ok and not self.pipe.closed:
            self.pipe.native("lock")
            self.open_classic("search")
            self.classic.show_visible_error("工作台未能载入，已切换到经典界面。")

    def eventFilter(self, obj, event):
        if event.type() in (
            QEvent.Type.KeyPress,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.Wheel,
            QEvent.Type.TouchBegin,
        ):
            if self.pipe.host.state.valid:
                self.pipe.host.state.last = time.monotonic()
        return False

    def open_classic(self, area):
        if self.classic is None:
            from app.desktop.main_window import ProjectMemoryMainWindow
            from app.desktop.service_bridge import DesktopServiceBridge

            self.classic = ProjectMemoryMainWindow(
                DesktopServiceBridge(self.runtime), enable_auto_refresh=False
            )
        self.classic.navigate_to(area)
        self.classic.showMaximized()
        self.classic.raise_()

    def closeEvent(self, event):
        if self.pipe.has_draft and self.pipe.host.state.valid:
            decision = QMessageBox.question(
                self,
                "草稿未保存",
                "退出会丢弃尚未保存的改动。确定退出吗？",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if decision != QMessageBox.StandardButton.Discard:
                event.ignore()
                return
        if self.wts:
            import ctypes

            ctypes.windll.wtsapi32.WTSUnRegisterSessionNotification(ctypes.c_void_p(int(self.winId())))
            self.wts = False
        self.timer.stop()
        QApplication.instance().removeEventFilter(self)
        if self.classic is not None:
            self.classic.close()
        self.pipe.shutdown()
        self.page.setWebChannel(None)
        self.page.deleteLater()
        super().closeEvent(event)
