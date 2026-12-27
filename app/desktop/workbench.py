"""本机工作台。每个窗口使用独立的桥接通道和会话。"""

from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import time
import sys

from PySide6.QtCore import Property, QEvent, QObject, QResource, QTimer, QUrl, Qt, Signal, Slot
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import QApplication, QDialog, QMainWindow, QMessageBox, QPlainTextEdit, QVBoxLayout
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineSettings,
    QWebEngineUrlRequestInterceptor,
)
from PySide6.QtWebEngineWidgets import QWebEngineView

from app.desktop.icons import RESOURCES_DIR
from app.desktop.drive_link import DriveLink
from app.desktop.skill_drop import DRAG_EVENTS, handle_drag, show_selector
from app.desktop.terminal_window import TERMINAL_ACTIONS, launch_terminal
from app.desktop.workbench_tools import TITLES, ToolPanel
from app.desktop.window_frame import WindowControls, apply_workbench_frame
from app.workbench.api import Host, ROUTES, consent, events_after
from app.desktop.night_preferences import RAIL_MAX, RAIL_MIN, read_preferences, set_preference
from app.workbench.common import safe
from app.desktop.night_dialog import NightMessageBox, night_confirm, register_workbench_fonts
from app.desktop.night_actions import action_detail, channel_confirmation, drive_confirmation

ENTRY = "qrc:///workbench/index.html"
BUNDLE = RESOURCES_DIR / "workbench.rcc"
CAPTIONS = {
    "delete_project": "永久删除这条已停用的项目记录",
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
    "repin_asset": "更新这一处笔记引用到当前素材版本",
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
            in {
                "/workbench/index.html", "/workbench/porcelain.js", "/qtwebchannel/qwebchannel.js",
                "/workbench/sky.webp", "/workbench/far.webp", "/workbench/planet.webp",
                "/workbench/near.webp", "/workbench/pmos_256.png",
                "/workbench/SmileySans-Oblique.ttf", "/workbench/SpaceGrotesk.ttf",
            }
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
        self.skill_drop_enabled = False
        self.pending = 0
        self.generation = 0
        # 更新已锁定的窗口时，允许启动器仅为本次启动保留锁定状态。
        self.opened = os.environ.pop("PMOS_START_LOCKED", "") == "1"
        self.drive_link = DriveLink(self)
        self.finished.connect(self._done)

    @Property(bool, constant=True)
    def startLocked(self):
        return self.opened and not self.host.state.valid

    @Property(int, constant=True)
    def windowControlsWidth(self):
        controls = self.window.frame_controls
        return controls.width() if controls is not None else 0

    @Slot(int, int)
    def setDragSpan(self, start, end):
        # 只允许在本窗口顶栏的空白部分进行系统拖动。
        controls = self.window.frame_controls
        if controls is not None and not self.closed:
            controls.drag_span = (max(0, start), min(end, 32767))

    @Slot(int, int)
    def setToolOrigin(self, left, top):
        # 缩放为 125% / 175% 时 Qt 与网页宽度可能相差半像素，以实际内容边界为准。
        if not self.closed and RAIL_MIN <= left <= RAIL_MAX and top == 56:
            self.window.tool_origin = (left, top)
            if self.window.tool_panel is not None:
                self.window.tool_panel.reposition()

    finished = Signal(int, str, str)

    def _done(self, generation, result, contact_id=""):
        if generation != self.generation or self.closed:
            return
        self.pending = max(0, self.pending - 1)
        if contact_id:
            # 原生确认框刚关闭时，Qt 可能尚未恢复主窗口的活动状态。
            # 等窗口事件完成，再核验焦点，避免将号码发给已经转到后台的页面。
            QTimer.singleShot(60, lambda: self._deliver_contact(generation, result, contact_id))
        else:
            self.reply.emit(result)

    def _deliver_contact(self, generation, result, request_id):
        if generation != self.generation or self.closed or not self.host.state.valid:
            return
        if self.window.isMinimized() or not self.window.isActiveWindow():
            result = json.dumps(dict(
                requestId=request_id, status=403,
                data={"message": "窗口已离开前台，联系方式已隐藏", "code": "cancelled"},
            ))
        self.reply.emit(result)

    def authorize(self, d):
        op = d["op"]
        b = d.get("body", {})
        ids = d.get("path", {})
        if not consent(op, b):
            return False
        rt = self.window.runtime
        title = CAPTIONS.get(op, "继续本次操作")
        verb = "显示" if op == "contact" else "确认"
        detail = ""
        if op == "delete_project":
            project = rt.projects.get_project(ids.get("project_id", ""))
            if not project or project.status != "deprecated":
                return False
            detail = f"「{safe(rt, project.name)}」将从本机项目册永久移除。保留记忆、素材及原始文件。此操作不可撤销。"
        elif op == "confirm_memory":
            rec = rt.memories.get_memory(ids.get("memory_id", ""))
            if not rec or rec.current_revision != d.get("rev"):
                return False
            content = safe(rt, rec.content)
            if content == "内容已隐藏":
                return False
            detail = f"原文 · 第 {rec.current_revision} 版\n{content}\n\n来源 · {safe(rt, rec.source_id) or '没有附材料'}"
        elif op in ("rollback_article", "rollback_memory"):
            number = b.get("target_revision", "")
            detail = f"将恢复到第 {number} 版。当前内容仍保留在历史中，回退会新增一条修订。"
        elif op == "resolve":
            detail = {
                "source": "用右侧来源正文更新左侧笔记。保留左侧的历史版本、原有引文和推断附录，不修改来源。",
                "merge": "将手工合并的正文写入左侧笔记的新版本，右侧来源不变。",
                "keep": "保留两侧原文，将这条分歧标为已处理。",
            }.get(b.get("choice"), "只记录这条分歧的处理结果，两侧原文均保留。")
        elif op == "check_candidate":
            note = rt.knowledge.get_knowledge(ids.get("knowledge_id", ""))
            if not note or note.current_revision != d.get("rev"):
                return False
            title = "确认这条候选知识" if b.get("decision") == "verified" else "从候选列表中忽略这条知识"
            detail = f"「{safe(rt, note.title)}」 · 第 {note.current_revision} 版。核对决定会写入笔记历史。"
        elif op == "repin_asset":
            detail = "将为这篇笔记增加一个修订，只更新这条明确的版本引用。原修订和其他引用保留。"
        elif op in ("drive_schedule", "drive_backup"):
            title, detail, verb = drive_confirmation(rt, op, b)
        elif op in ("set_channel", "run_channel", "schedule"):
            title, detail, verb = channel_confirmation(rt, op, b, ids)
        elif op == "set_backup_scope":
            detail = (
                "此后手动和定时加密备份都将包含 00-Inbox 及其子目录中的普通原稿，"
                "只影响后续备份，历史文件不受影响。原有自动计划需要重新确认。"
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
            if b.get("include_backup"):
                once = "include_inbox_once" in b
                inbox = b["include_inbox_once"] if once else rt.backups.include_inbox
                scope = "包含收件箱原稿" if inbox else "不包含收件箱原稿"
                detail += "\n备份范围 · " + ("仅本次" if once else "当前设置") + " · " + scope
                detail += "。不更改以后的默认范围与已有恢复点。"
        elif op == "export":
            if b.get("kind") == "settings":
                title = "将设置摘要导出到本机"
                detail = "只导出备份计划、收件箱原稿选项和本次运行预算。不含路径、正文、授权信息或凭据。"
            else:
                detail = "只导出脱敏的配置状态、版本和诊断计数，不导出正文、原始日志或凭据。"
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
            title = f"要显示「{safe(rt, person.nickname or person.name)}」的联系方式吗"
            detail = "显示最多 30 秒，离开本页、切换窗口或锁定时立即隐藏。"
        else:
            detail = action_detail(op, b, ids)
        box = NightMessageBox(self.window, danger=op == "delete_project")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle("本人确认 · 记忆工坊")
        box.setText(title + "？")
        body = safe(rt, detail)
        box.setInformativeText(body[:480])
        if len(body) > 480:
            box.setDetailedText(body)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        box.button(QMessageBox.StandardButton.Yes).setText(verb)
        box.button(QMessageBox.StandardButton.Cancel).setText("取消")
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        accepted = box.exec() == QMessageBox.StandardButton.Yes
        if op == "contact" and self.window.isMinimized():
            return False
        return accepted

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
                self.native("expired")
                return
            if op == "open_session" and self.opened and not self.host.state.valid:
                if not night_confirm(self.window, "解锁记忆工坊？", "在本机重新打开私人档案。", accept="解锁"):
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
                    json.dumps(dict(requestId=rid, status=403, data={"message": "已取消确认，未做更改", "code":"cancelled"}))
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
                    response["data"]["display"] = read_preferences(self.window.runtime.config.data_dir)
                    self.opened = True
                    self.host.state.highwater = response["data"]["event_watermark"]
            except Exception:
                response = {"status": 500, "data": {"message": "本机调用失败，请刷新核对"}}
            self.finished.emit(
                generation, json.dumps(dict(requestId=rid, **response), ensure_ascii=False),
                rid if op == "contact" else "",
            )

        self.pending += 1
        (self.images if op in {"thumbnail", "preview"} else self.pool).submit(dispatch)

    def copy_with_confirmation(self, action):
        """剪贴板的内容只从本机再读取，不能让网页发送任意文字。"""
        from app.workbench.assets import item, selected, original_state
        from app.workbench.common import Context, Fault
        from app.workbench.system import copy_log_text

        rt = self.window.runtime
        original = self.generation
        match = re.fullmatch(r"copy(?:-(missing|changed))?:pmos:asset/([\w-]+)/version/([\w-]+)", action)
        if match:
            flag, aid, vid = match.groups()
            ctx = Context(self.host.state, "reference", {"asset_id": aid}, {"version_id": vid}, {})
            try:
                asset, version = item(ctx), selected(ctx, vid)
            except (Fault, ValueError):
                self.changed.emit("copy-failed")
                return
            text = f"{safe(rt, asset['name'])}（v{version['version_number']}）· 记忆工坊素材"
            if asset.get("project_name"):
                text += " · 用于" + safe(rt, asset["project_name"])
            state = original_state(rt, asset, version)["state"]
            text += {"missing": " · 原件不可读", "unavailable": " · 原件不可读",
                     "changed": " · 引用可能已过期", "archive": " · 仅有归档副本"}.get(state, "")
            caption = "复制引用到剪贴板？"
        elif report := re.fullmatch(r"copy-report:([a-zA-Z0-9_-]{1,96})",action):
            row = rt.db.query_one("SELECT summary_markdown FROM review_reports WHERE id=?", (report[1],))
            text = safe(rt,row["summary_markdown"]) if row else ""
            caption = "复制这份报告的摘要到剪贴板？"
        elif action.startswith("copy-log:"):
            text = copy_log_text(rt, action.removeprefix("copy-log:"))
            caption = "复制这些脱敏日志到剪贴板？"
        else:
            return
        if not text:
            self.changed.emit("copy-failed")
            return
        box = NightMessageBox(self.window)
        box.setWindowTitle("本人确认 · 记忆工坊")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(caption)
        box.setInformativeText(text[:360])
        if len(text) > 360:
            box.setDetailedText(text)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        box.button(QMessageBox.StandardButton.Yes).setText("复制")
        box.button(QMessageBox.StandardButton.Cancel).setText("取消")
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        if self.host.state.valid and self.generation == original and not self.closed:
            QApplication.clipboard().setText(text)
            self.changed.emit("copied" if match else "report-copied" if report else "log-copied")

    @Slot(str)
    def native(self, action):
        if self.closed:
            return
        if action in ("dirty", "clean"):
            self.has_draft = self.host.state.valid and action == "dirty"
            return
        if action == "first-frame-failed":
            self.window.frame_status(2)
            return
        if action == "close-window" and not self.has_draft:
            QTimer.singleShot(0, self.window.close)
            return
        if action in ("lock", "expired"):
            self.has_draft = False
            self.skill_drop_enabled = False
            self.generation += 1
            self.pending = 0
            self.drive_link.cancel()
            self.host.revoke()
            self.window.close_tool(notify=False)
            self.changed.emit(action)
            for dialog in self.window.findChildren(QDialog):
                if dialog.isVisible():
                    dialog.reject()
            if self.window.classic:
                self.window.classic.hide()
        elif action == "tool-close":
            self.window.close_tool()
        elif action in TERMINAL_ACTIONS:
            launch_terminal(self, action)
        elif action in TITLES:
            if self.host.state.valid and not self.has_draft:
                self.window.show_tool(action)
        elif action in {"private-identity:view", "private-identity:edit", "private-identity:restore"}:
            if self.host.state.valid and not self.has_draft:
                from app.desktop.private_identity import handle_private_identity

                handle_private_identity(self, action)
        elif action in {"credential:openai", "credential:gemini", "credential:github", "credential:local_api"}:
            if self.host.state.valid and not self.has_draft:
                from app.desktop.api_credentials import configure_credential

                configure_credential(self, action.partition(":")[2])
        elif action in ("credential:notion", "notion-initialize"):
            if self.host.state.valid and not self.has_draft:
                from app.desktop.notion_setup import handle_notion_setup

                handle_notion_setup(self, action)
        elif action in ("drive-install", "drive-connect", "drive-disconnect", "drive-cancel"):
            self.drive_link.handle(action)
        elif action == "first-frame" and (self.host.state.valid or self.startLocked):
            self.window.frame_status(1)
        elif self.host.state.valid:
            if action.startswith("project-opened:"):
                from app.workbench.recent_projects import record_open

                try:
                    if record_open(self.window.runtime, action.partition(":")[2]):
                        self.changed.emit("recent-projects")
                except OSError:
                    self.changed.emit("recent-projects-failed")
            elif action.startswith(("asset-folder:", "asset-locate:", "asset-version:", "asset-open:")):
                from app.desktop.asset_actions import handle_asset_action

                handle_asset_action(self, action)
            elif action == "import-asset":
                from app.desktop.asset_import import import_assets

                import_assets(self)
            elif action in ("skill-drop-on", "skill-drop-off"):
                self.skill_drop_enabled = action == "skill-drop-on"
            elif action == "skill-import":
                show_selector(self)
            elif action == "recovery-guide":
                from pathlib import Path

                path = Path(__file__).resolve().parents[2] / "docs" / "RECOVERY_GUIDE.md"
                try:
                    text = path.read_text(encoding="utf-8")
                except OSError:
                    NightMessageBox.warning(self.window, "恢复指南", "未找到随应用提供的恢复指南。")
                    return
                dialog = QDialog(self.window)
                dialog.setWindowTitle("恢复指南 · 只读")
                from app.desktop.workbench_tools import style_tool_dialog

                style_tool_dialog(dialog)
                editor = QPlainTextEdit(dialog)
                editor.setReadOnly(True)
                editor.setPlainText(text)
                QVBoxLayout(dialog).addWidget(editor)
                dialog.resize(min(self.window.width() - 40, 960), min(self.window.height() - 44, 580))
                dialog.exec()
                dialog.deleteLater()
            elif action in ("vault-folder", "backup-folder"):
                rt = self.window.runtime
                rid = "rule-vault-sync" if action == "vault-folder" else "rule-encrypted-backup"
                if not any(r.rule_id == rid and r.config.get("desktop_added") is True
                           for r in rt.automation.list_rules()):
                    return
                folder = rt.vault.vault_dir if action == "vault-folder" else rt.backups.get_default_backup_dir()
                if not folder.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                    NightMessageBox.warning(self.window, "目录暂时不可用", "请先完成一次同步或备份，并检查本机目录。")
            elif action == "logs-folder":
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.window.runtime.config.logs_dir)))
            elif action.startswith("copy"):
                self.copy_with_confirmation(action)
            elif option := (re.fullmatch(r"preference:(simple|skip_splash|gpu_acceleration):([01])", action)
                            or re.fullmatch(r"preference:(rail_width):(auto|[1-9][0-9]{1,2})", action)):
                root = self.window.runtime.config.data_dir
                if option[1] == "rail_width":
                    value = None if option[2] == "auto" else int(option[2])
                else:
                    value = option[2] == "1"
                try:
                    result = set_preference(root, option[1], value)
                    failed = False
                except (OSError, ValueError):
                    result, failed = read_preferences(root), True
                self.changed.emit(json.dumps({"display": result, "failed": failed}))

    def tick(self):
        if self.closed:
            return
        st = self.host.state
        if st.born and not st.valid:
            self.native("expired")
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
        self.skill_drop_enabled = False
        if (dialog := getattr(self, "_skill_dialog", None)) is not None:
            dialog.reject()
        self.drive_link.cancel()
        self.host.revoke()
        for pool in (self.pool_events, self.pool, self.images):
            pool.shutdown(wait=True, cancel_futures=True)


class WorkbenchWindow(QMainWindow):
    def __init__(self, runtime):
        super().__init__()
        if not QResource.registerResource(str(BUNDLE)):
            raise RuntimeError("离线工作台资源未能载入")
        register_workbench_fonts()
        self.runtime = runtime
        self.classic = None
        self.tool_panel = None
        self.tool_origin = None
        self.setWindowTitle("记忆工坊 · Project Memory OS")
        self.resize(1440, 900)
        self.setMinimumSize(760, 540)
        self.frame_state = 0
        self.retry_message = 0
        self.view = QWebEngineView(self)
        self.view.setAcceptDrops(True)
        self.setCentralWidget(self.view)
        self.profile = QWebEngineProfile(self)
        self.profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.NoCache)
        self.profile.downloadRequested.connect(lambda item: item.cancel())
        self.gate = ClosedNetwork(self)
        self.profile.setUrlRequestInterceptor(self.gate)
        self.page = LocalPage(self.profile, self.view)
        self.page.setBackgroundColor(QColor("#03060E"))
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
        self.frame_controls = None
        if sys.platform == "win32" and QApplication.platformName() == "windows":
            self.frame_controls = WindowControls(self)
        self.pipe = Channel(self)
        self.web_channel = QWebChannel(self.page)
        self.web_channel.registerObject("workbench", self.pipe)
        self.page.setWebChannel(self.web_channel)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.pipe.tick)
        self.timer.start(650)
        self.page.loadFinished.connect(self._loaded)
        self.wts = False
        if sys.platform == "win32":
            import ctypes

            self.retry_message = ctypes.windll.user32.RegisterWindowMessageW("ProjectMemoryOS.RetryFirstFrame")
            self.wts = bool(
                ctypes.windll.wtsapi32.WTSRegisterSessionNotification(
                    ctypes.c_void_p(int(self.winId())), 0
                )
            )
        self.page.renderProcessTerminated.connect(lambda *_: self._loaded(False))
        self.view.setUrl(QUrl(ENTRY))
        QApplication.instance().installEventFilter(self)
        QApplication.instance().aboutToQuit.connect(self.pipe.shutdown)

    def _sync_window_frame(self):
        if (sys.platform == "win32" and QApplication.platformName() == "windows"
                and self.testAttribute(Qt.WidgetAttribute.WA_WState_Created)):
            apply_workbench_frame(int(self.winId()))

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_window_frame()
        if self.frame_controls is not None:
            self.frame_controls.reposition()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self, "frame_controls", None) is not None:
            self.frame_controls.reposition()

        if getattr(self, "tool_panel", None) is not None:
            self.tool_panel.reposition()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and getattr(self, "frame_controls", None) is not None:
            self.frame_controls.reposition()

    def frame_status(self, state):
        """首屏数据可用并完成绘制后，允许启动器交接窗口。"""
        if self.frame_state == 1:
            return
        self.frame_state = state
        if sys.platform == "win32":
            import ctypes

            handle = ctypes.c_void_p(int(self.winId()))
            key = "ProjectMemoryOS.FirstFrameReady"
            if state:
                ctypes.windll.user32.SetPropW(handle, key, ctypes.c_void_p(state))
            else:
                ctypes.windll.user32.RemovePropW(handle, key)

    def nativeEvent(self, eventType, message):
        if getattr(self, "retry_message", 0):
            import ctypes.wintypes

            msg = ctypes.wintypes.MSG.from_address(int(message))
            if self.frame_controls is not None:
                result = self.frame_controls.native_result(msg)
                if result is not None:
                    return True, result
            if msg.message == self.retry_message and self.frame_state == 2 and not self.pipe.closed:
                self.frame_status(0)
                QTimer.singleShot(0, self.view.reload)
                return True, 0
            # 等 Qt 处理完系统设置、主题或桌面合成变化，再同步标题栏。
            if msg.message in (0x001A, 0x031A, 0x031E):
                QTimer.singleShot(0, self._sync_window_frame)
            if msg.message == 0x02B1 and msg.wParam in (2, 4, 7):
                self.pipe.native("lock")
        return super().nativeEvent(eventType, message)

    def _loaded(self, ok):
        if not ok and not self.pipe.closed:
            self.frame_status(2)
            self.pipe.native("lock")
            self.open_classic("search")
            self.classic.show_visible_error("工作台未能载入，已切换到经典界面。")

    def eventFilter(self, obj, event):
        if event.type() in DRAG_EVENTS and handle_drag(self, obj, event):
            return True
        if obj is self and event.type() in (QEvent.Type.WindowDeactivate, QEvent.Type.WindowStateChange):
            if event.type() == QEvent.Type.WindowDeactivate or self.isMinimized():
                self.pipe.changed.emit("hide-contact")
        if event.type() in (
            QEvent.Type.KeyPress,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.Wheel,
            QEvent.Type.TouchBegin,
        ):
            if self.pipe.host.state.valid:
                self.pipe.host.state.last = time.monotonic()
        return False

    def show_tool(self, area):
        if area not in TITLES or self.pipe.closed or not self.pipe.host.state.valid:
            return
        self.close_tool(notify=False)
        try:
            panel = self.tool_panel = ToolPanel(self, area)
            panel.leave.connect(self.close_tool)
            panel.search_requested.connect(self._tool_search)
            panel.attach(area)
            self.pipe.changed.emit(json.dumps({"native_panel": area}))
        except Exception as exc:
            self.close_tool()
            self.runtime.logger.warning("工作台工具未能载入 · %s · %s", area, type(exc).__name__)
            self.pipe.changed.emit(json.dumps({"tool_error": True}))

    def _tool_search(self):
        self.close_tool()
        self.pipe.changed.emit("request-search")

    def close_tool(self, *, notify=True):
        if self.tool_panel is None:
            return
        panel, self.tool_panel = self.tool_panel, None
        panel.discard()
        if notify and self.pipe.host.state.valid:
            self.pipe.changed.emit(json.dumps({"native_panel": ""}))
            self.view.setFocus()

    def return_to_workbench(self):
        if self.classic:
            self.classic.hide()
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()
        self.view.setFocus()

    def open_classic(self, area):
        if self.classic is None:
            from app.desktop.main_window import ProjectMemoryMainWindow
            from app.desktop.service_bridge import DesktopServiceBridge

            self.classic = ProjectMemoryMainWindow(
                DesktopServiceBridge(self.runtime), enable_auto_refresh=False
            )
            self.classic.menuBar().addAction("返回新版工作台", self.return_to_workbench)
        self.classic.navigate_to(area)
        self.classic.showMaximized()
        self.classic.raise_()

    def closeEvent(self, event):
        if self.pipe.has_draft and self.pipe.host.state.valid:
            event.ignore()
            self.pipe.changed.emit("request-close")
            return
        if self.wts:
            import ctypes

            ctypes.windll.wtsapi32.WTSUnRegisterSessionNotification(ctypes.c_void_p(int(self.winId())))
            self.wts = False
        self.timer.stop()
        self.close_tool(notify=False)
        QApplication.instance().removeEventFilter(self)
        if self.classic is not None:
            self.classic.close()
        self.pipe.shutdown()
        self.page.setWebChannel(None)
        self.page.deleteLater()
        super().closeEvent(event)
