"""在 Qt 离屏平台验证本机消息框，不打开项目库或访问真实联系人。"""

from importlib import import_module

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QSize, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QTextEdit, QToolButton, QWidget

from app.desktop.night_dialog import NightMessageBox, _dialog_size, night_confirm

YES = QMessageBox.StandardButton.Yes
CANCEL = QMessageBox.StandardButton.Cancel
NO = QMessageBox.StandardButton.No
OK = QMessageBox.StandardButton.Ok


@pytest.fixture(scope="module")
def app():
    qt = QApplication.instance() or QApplication(["night-dialog-qa", "-platform", "offscreen"])
    assert qt.platformName() == "offscreen"
    return qt


@pytest.fixture
def parent(app):
    window = QWidget()
    window.resize(900, 620)
    window.show()
    yield window
    window.close()
    window.deleteLater()
    app.processEvents()


def _modal(app, invoke, interact):
    # 防止嵌套事件循环中的断言被 Qt 吞掉或阻塞后续测试。
    errors = []

    def respond():
        box = app.activeModalWidget()
        try:
            assert isinstance(box, NightMessageBox)
            interact(box)
        except Exception as exc:
            errors.append(exc)
        finally:
            if box and box.isVisible():
                errors.append(AssertionError("预期对话框已经关闭"))
                box.reject()

    QTimer.singleShot(25, respond)
    result = invoke()
    if errors:
        raise errors[0]
    return result


def test_contact_uses_real_qt_buttons_and_plain_text(app, parent):
    box = NightMessageBox(parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setWindowTitle("本人确认 · 记忆工坊")
    box.setText("要显示「<测试>」的联系方式吗？")
    box.setInformativeText("显示最多 30 秒，离开本页、切换窗口或锁定时立即隐藏。")
    box.setStandardButtons(YES | CANCEL)
    box.button(YES).setText("显示")
    box.setDefaultButton(CANCEL)

    def inspect(dialog):
        assert dialog in parent.findChildren(QMessageBox)
        assert dialog.windowFlags() & Qt.WindowType.FramelessWindowHint
        assert dialog.isModal()
        assert dialog.width() == 580 and dialog.height() == 270
        assert dialog.defaultButton() == dialog.button(CANCEL)
        assert dialog.focusWidget() == dialog.button(CANCEL)
        assert dialog.button(YES).isVisible() and dialog.button(CANCEL).isVisible()
        assert dialog.button(CANCEL).x() < dialog.button(YES).x()
        assert dialog.text() in dialog.findChild(QTextEdit).toPlainText()
        assert dialog.informativeText() in dialog.findChild(QTextEdit).toPlainText()
        image = dialog.grab().toImage()
        assert image.pixelColor(0, 0).alpha() == 0
        assert image.pixelColor(12, image.height() // 2).name() == "#0a1220"
        QTest.mouseClick(dialog.button(YES), Qt.MouseButton.LeftButton)

    assert _modal(app, box.exec, inspect) == YES


@pytest.mark.parametrize("action", ["cancel", "escape", "enter", "return_on_yes", "window_close", "close_icon", "lock"])
def test_only_explicit_confirmation_can_proceed(app, parent, action):
    def inspect(box):
        assert box.button(YES).text() == "永久删除"
        assert box.button(YES).objectName() == "danger"
        if action == "cancel":
            box.button(CANCEL).click()
        elif action == "escape":
            QTest.keyClick(box, Qt.Key.Key_Escape)
        elif action == "enter":
            QTest.keyClick(box, Qt.Key.Key_Enter)
        elif action == "return_on_yes":
            box.button(YES).setFocus()
            QTest.keyClick(box.button(YES), Qt.Key.Key_Return)
        elif action == "window_close":
            box.close()
        elif action == "close_icon":
            box.findChild(QToolButton, "closeDialog").click()
        else:
            for dialog in parent.findChildren(QMessageBox):
                dialog.reject()

    assert not _modal(
        app, lambda: night_confirm(parent, "删除这条测试记录？", "操作无法撤销。", accept="永久删除", danger=True), inspect
    )


def test_long_detail_is_complete_scrollable_and_not_duplicated(app, parent):
    box = NightMessageBox(parent)
    prefix = "测试摘要 <b>原样核对</b>"
    detail = prefix + "\n" + "A" * 1200 + "\n" + ("中文长名" * 500) + "\n核对结束"
    box.setText("检查「" + "长名称" * 120 + "」的本地操作？")
    box.setInformativeText(prefix)
    box.setDetailedText(detail)

    def inspect(dialog):
        body = dialog.findChild(QTextEdit)
        assert body.isReadOnly() and body.toPlainText().count(prefix) == 1
        assert body.toPlainText().endswith(detail)
        assert body.verticalScrollBar().maximum() > 0 and not body.horizontalScrollBar().isVisible()
        assert dialog.width() > dialog.height()
        body.verticalScrollBar().setValue(body.verticalScrollBar().maximum())
        assert dialog.button(CANCEL).isVisible() and dialog.button(YES).isVisible()
        dialog.reject()

    assert _modal(app, box.exec, inspect) == CANCEL


@pytest.mark.parametrize("size", [(1920, 1080), (580, 320), (410, 260), (320, 200)])
def test_dialog_fits_screen_and_stays_wider_than_tall(size):
    result = _dialog_size(QSize(*size))
    assert result.width() <= size[0] - 32 and result.height() <= size[1] - 32
    assert result.width() > result.height()


@pytest.mark.parametrize("kind", ["information", "warning", "critical"])
def test_native_tools_keep_ok_and_release_the_dialog(app, parent, kind):
    title = "本机操作结果"
    message = "<strong>纯文本</strong>\n" + "验收记录\n" * 100

    def inspect(box):
        assert box.text() == title
        assert box.windowTitle() == title and box.informativeText() == message
        assert box.standardButtons() == OK
        assert box.defaultButton() == box.button(OK)
        assert box.findChild(QTextEdit).verticalScrollBar().maximum() > 0
        assert box.screen().availableGeometry().contains(box.frameGeometry())
        assert box.button(OK).mapTo(box, QPoint()).x() + box.button(OK).width() == box.width() - 28
        box.button(OK).click()

    answer = _modal(app, lambda: getattr(NightMessageBox, kind)(parent, title, message), inspect)
    assert answer == OK
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not parent.findChildren(QMessageBox)


@pytest.mark.parametrize(
    "buttons, click, fallback",
    [
        (YES | NO, YES, NO),
        (YES | NO, NO, NO),
        (YES | NO, None, NO),
        (YES | NO | CANCEL, None, CANCEL),
        (YES | NO | CANCEL, NO, CANCEL),
        (OK | CANCEL, OK, CANCEL),
        (OK | CANCEL, None, CANCEL),
    ],
)
def test_native_question_returns_the_selected_standard_button(app, parent, buttons, click, fallback):
    def inspect(box):
        assert box.standardButtons() == buttons
        assert box.defaultButton() == box.button(fallback)
        if click is None:
            QTest.keyClick(box, Qt.Key.Key_Return)
        else:
            box.button(click).click()

    result = _modal(app, lambda: NightMessageBox.question(parent, "是否继续？", "样例", buttons), inspect)
    assert result == (click or fallback)


def test_asset_dialog_accepts_changed_buttons_and_long_literal_text(app, parent, monkeypatch):
    monkeypatch.setattr("app.desktop.night_dialog._dialog_size", lambda _: QSize(320, 220))
    box = NightMessageBox(parent)
    box.setStandardButtons(YES | NO | CANCEL)
    box.setText("检查所选路径？")
    box.setInformativeText("一行摘要")
    box.setDetailedText("单独的完整详情\n" + ("超长中文路径" * 75))
    box.button(YES).setText("确认定位")

    def inspect(dialog):
        assert dialog.size() == QSize(320, 220)
        assert dialog.defaultButton() == dialog.button(CANCEL)
        body = dialog.findChild(QTextEdit)
        assert "一行摘要\n\n单独的完整详情" in body.toPlainText()
        assert body.verticalScrollBar().maximum() > 0
        for role in (YES, NO, CANCEL):
            button = dialog.button(role)
            assert button.isVisible() and button.mapTo(dialog, QPoint()).x() >= 0
            assert button.mapTo(dialog, QPoint(button.width(), button.height())).x() <= dialog.width()
        dialog.button(YES).click()

    assert _modal(app, box.exec, inspect) == YES


def test_only_selected_native_tools_import_the_night_adapter():
    for name in ("github_sources", "ai_providers", "knowledge_graph", "agent_mcp", "assets", "tasks", "settings"):
        assert import_module(f"app.desktop.views.{name}").QMessageBox is NightMessageBox
    assert import_module("app.desktop.views.search").IntelligentSearchView
    assert callable(import_module("app.desktop.asset_actions").handle_asset_action)
    assert QMessageBox is import_module("PySide6.QtWidgets").QMessageBox
    assert NightMessageBox is not QMessageBox
