"""灯箱原生操作。页面只能提交已登记的素材 ID、版本 ID，不接受文件路径。"""

import base64
import hashlib
import json
from pathlib import Path
import re

from app.core.fts_sync import sync_asset_fts_in_tx
from app.workbench.assets import (
    STATIC_SUFFIXES, check_original_path, item, original_state, read_local, registered_original, selected,
)
from app.workbench.common import Context, Fault, now, safe, screen

_ACTION = re.compile(r"asset-(folder|locate|version|open):pmos:asset/([A-Za-z0-9_-]{1,96})/version/([A-Za-z0-9_-]{1,96})")


def _records(state, aid, vid):
    if not state.valid:
        raise Fault(401, "session_expired", "工作台已锁定")
    ctx = Context(state, "asset_source", {"asset_id": aid, "version_id": vid}, {}, {})
    return item(ctx), selected(ctx, vid)


def _snapshot_selection(rt, path, suffix):
    """只读用户在原生选择器中选中的同类型文件，拒绝链接、网络路径和内部存储目录。"""
    if suffix not in STATIC_SUFFIXES or path.suffix.lower() != suffix:
        raise Fault(422, "invalid_type", "请选用与登记原件相同的受支持文件类型。")
    check_original_path(rt, path)
    if any(path.is_relative_to(root.resolve()) for root in (
        rt.config.cas_dir, rt.config.database_dir, rt.config.logs_dir, rt.config.backups_dir
    )):
        raise Fault(403, "unsafe_source", "不能用内部存储、日志或备份目录中的文件作为原件。")
    data = read_local(path, 64 * 1024**2)
    if data.startswith((b"MZ", b"\x7fELF", b"#!")):
        raise Fault(403, "unsafe_source", "不能登记可执行内容。")
    if suffix in {".svg", ".txt", ".md", ".csv", ".json"}:
        try:
            screen(rt, data.decode("utf-8-sig"))
        except UnicodeDecodeError as exc:
            raise Fault(415, "unsupported_file", "目前只允许 UTF-8 文本。") from exc
    return data


def _read_selection(rt, path, suffix):
    data = _snapshot_selection(rt, path, suffix)
    return hashlib.sha256(data).hexdigest(), len(data)


def _commit_selection(state, aid, vid, rev, operation, path, expected_hash, active):
    """原生确认之后重新核对文件、会话、素材修订和当前版本，保持全部历史版本不可变。"""
    rt = state.rt

    def check():
        row, version = _records(state, aid, vid)
        if not active() or row["version_id"] != vid or row["rev"] != rev:
            raise Fault(412, "stale_revision", "素材已有变化，请重新打开后核对。")
        return row, version

    # 在写队列外校验文件快照和准备归档，以免原生选择或慢磁盘阻塞写事务。
    row, version = check()
    registered = registered_original(row, version)
    suffix = (registered or Path(row["name"])).suffix.lower()
    data = _snapshot_selection(rt, path, suffix)
    actual, size = hashlib.sha256(data).hexdigest(), len(data)
    if actual != expected_hash:
        raise Fault(409, "source_drift", "选择后文件又有变化，请重新核对。")
    if operation == "locate":
        if not registered or not original_state(rt, row, version)["can_locate"]:
            raise Fault(409, "source_changed", "当前原件无需重新定位，请刷新。")
        if actual != version["content_hash"] or size != version["file_size"]:
            raise Fault(409, "wrong_file", "校验和或大小不匹配，原件位置未更改。")
    elif operation == "version":
        if actual == version["content_hash"]:
            raise Fault(409, "same_version", "文件与当前版本相同，未增加版本。")
        check()
        blob = rt.cas.store_bytes(data) if version["storage_uri"].startswith("cas://") else None
    else:
        raise Fault()

    def write(conn):
        _, version = check()
        if operation == "locate":
            conn.execute("UPDATE assets SET source_location=?,updated_at=? WHERE id=?",
                         (str(path), now(), aid))
            sync_asset_fts_in_tx(conn, aid)
            rt.audit.record_in_tx(conn, actor="user", action="asset.relocate", target_type="asset",
                                  target_id=aid, details={"version_id": vid, "verified": True})
            result = "已重新定位原件。版本和文件内容保持原样。"
        else:
            # 继承现有存储方式，不能把只读引用静默改成托管副本。
            created = rt.assets._persist_new_version(
                asset_id=aid, content_hash=actual, file_size=size,
                storage_location=blob.storage_uri if blob else "",
                version_storage_uri=blob.storage_uri if blob else path.as_uri(),
                source_location=str(path), change_description="在灯箱中登记新版本",
                stored_in_cas=bool(blob), cas_deduplicated=bool(blob and blob.deduplicated),
                allow_identical=False, actor="user",
            )
            if (not created.created_new_version or created.version.content_hash != expected_hash
                    or created.version.file_size != size or created.version.version_number != version["version_number"] + 1):
                raise Fault(409, "source_drift", "文件或版本已有变化，请重新核对。")
            result = f"已增加 v{created.version.version_number}，原有版本记录和引用保持原样。"
        if not state.valid or not active():
            raise Fault(401, "session_expired", "工作台已锁定")
        return result

    return rt.db.atomic(write)


def _show_image(channel, aid, vid, active):
    # 复用独立预览进程生成的脱敏 WebP，绝不交给文件关联程序、浏览器或脚本解释器。
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QDialog, QLabel, QScrollArea, QVBoxLayout

    reply = channel.host.call("preview", path={"asset_id": aid}, q={"version_id": vid, "size": 1920})
    url = reply.get("data", {}).get("url", "")
    prefix = "data:image/webp;base64,"
    if reply["status"] != 200 or not url.startswith(prefix):
        raise Fault(415, "unsupported_file", "无法安全显示这个版本，请回到灯箱核对。")
    pixmap = QPixmap()
    if not pixmap.loadFromData(base64.b64decode(url[len(prefix):], validate=True), "WEBP"):
        raise Fault(415, "unsupported_file", "无法读取这张图片。")
    if not active():
        return
    dialog = QDialog(channel.window)
    dialog.setWindowTitle("灯箱 · 只读大图")
    scroll = QScrollArea(dialog)
    image = QLabel()
    image.setPixmap(pixmap)
    image.adjustSize()
    scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
    scroll.setWidget(image)
    QVBoxLayout(dialog).addWidget(scroll)
    timer = QTimer(dialog)
    timer.timeout.connect(lambda: None if active() else dialog.reject())
    timer.start(150)
    dialog.setWindowState(dialog.windowState() | Qt.WindowState.WindowMaximized)
    dialog.exec()
    timer.stop()
    image.clear()
    dialog.deleteLater()


def handle_asset_action(channel, action):
    """由工作台 Channel 调用，仅处理原生白名单命令。"""
    from PySide6.QtCore import Qt, QUrl
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QFileDialog
    from app.desktop.night_dialog import NightMessageBox as QMessageBox

    match = _ACTION.fullmatch(action) if isinstance(action, str) else None
    if not match:
        return
    operation, aid, vid = match.groups()
    state = channel.host.state
    generation = channel.generation
    rt = state.rt

    def active():
        return state.valid and not channel.closed and generation == channel.generation

    try:
        if not active():
            return
        row, version = _records(state, aid, vid)
        source = registered_original(row, version)
        status = original_state(rt, row, version)
        if not status.get("can_" + operation):
            raise Fault(403, "unsupported_action", "该版本不支持此操作，请刷新并核对原件状态。")
        if operation == "open":
            _show_image(channel, aid, vid, active)
            return
        if operation == "folder":
            if not source:
                raise Fault()
            check_original_path(rt, source)
            if not source.parent.is_dir() or not active():
                raise Fault(410, "source_missing", "原件所在目录已不存在。")
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(source.parent))):
                raise Fault(410, "source_missing", "无法打开原件所在目录。")
            return
        suffix = (source or Path(row["name"])).suffix.lower()
        title = "重新定位原件" if operation == "locate" else "选择新版本文件"
        selected_path, _ = QFileDialog.getOpenFileName(
            channel.window, title, "", f"同类型文件 (*{suffix})",
            options=QFileDialog.Option.DontResolveSymlinks,
        )
        if not selected_path or not active():
            return
        path = Path(selected_path)
        actual, size = _read_selection(rt, path, suffix)
        if operation == "locate" and (actual != version["content_hash"] or size != version["file_size"]):
            raise Fault(409, "wrong_file", "文件与登记版本不一致，请选择校验和相同的原件。")
        if operation == "version" and actual == version["content_hash"]:
            raise Fault(409, "same_version", "文件与当前版本相同，未增加版本。")
        message = (
            "文件已通过原版校验。只更新本机记录中的原件位置，文件和历史版本保持原样。"
            if operation == "locate" else
            "将登记为新版本。历史记录和既有引用保留，新版本需要独立验证。"
            "没有归档副本的旧版仍依赖其原文件。"
        )
        box = QMessageBox(channel.window)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle("本人确认 · 记忆工坊")
        box.setText("重新定位这份原件？" if operation == "locate" else "将所选文件登记为新版本？")
        box.setInformativeText(f"{safe(rt, row['name'])}（v{version['version_number']}）\n"
                               f"已选择 {safe(rt, path.name)} · {size:,} 字节\n{message}")
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        box.button(QMessageBox.StandardButton.Yes).setText("确认定位" if operation == "locate" else "登记新版本")
        box.button(QMessageBox.StandardButton.Cancel).setText("取消")
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if not active() or box.exec() != QMessageBox.StandardButton.Yes or not active():
            return
        result = _commit_selection(state, aid, vid, row["rev"], operation, path, actual, active)
        if active():
            channel.changed.emit(json.dumps(["asset"]))
            QMessageBox.information(channel.window, "灯箱", result)
    except Fault as exc:
        if active():
            QMessageBox.warning(channel.window, "灯箱", exc.detail["message"])
    except Exception:
        if active():
            QMessageBox.warning(channel.window, "灯箱", "未能完成操作，请核对文件和版本后重试。")
