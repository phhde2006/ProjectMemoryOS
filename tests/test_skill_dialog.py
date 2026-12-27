"""离屏验证原生弹窗。只对临时合成文件做预览，禁用网络、CLI 和真实安装。"""
import json
from pathlib import Path
import shutil
import tempfile
from threading import Event, get_ident
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QStyle, QStyleOptionButton, QWidget

from app.desktop import skill_dialog as ui
from app.workbench import skill_agents, skill_sources


def _wait(check):
    end = time.monotonic() + 5
    while not check() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(.01)
    assert check()


@pytest.fixture
def sample(tmp_path, monkeypatch):
    qt = QApplication.instance() or QApplication(["skill-dialog", "-platform", "offscreen"])
    window = QWidget()
    window.runtime = SimpleNamespace(db=SimpleNamespace(query_all=Mock(return_value=[])))
    channel = SimpleNamespace(
        window=window, closed=False, has_draft=False, generation=1, changed=Mock(),
        host=SimpleNamespace(state=SimpleNamespace(valid=True)),
    )
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(skill_sources, "_download", Mock(side_effect=AssertionError("禁止联网")))
    monkeypatch.setattr(ui, "request_install", Mock(side_effect=AssertionError("禁止真实安装")))
    monkeypatch.setattr(ui, "request_intro", Mock(side_effect=AssertionError("禁止真实生成")))
    monkeypatch.setattr(ui, "night_confirm", Mock(return_value=False))
    options = [
        dict(id=key, label=label, available=not reason, reason=reason, external=key != "local")
        for key, label, reason in (("local", "本地提炼", ""), ("codex", "Codex", ""),
                                   ("claude_code", "Claude Code", ""), ("antigravity", "Antigravity", "没有安全入口"))
    ]
    monkeypatch.setattr(ui, "intro_options", lambda: options)
    # 真实执行者列表与范围核对均走正式接口，只隔离本机 CLI 探测和登记表读取。
    monkeypatch.setattr(skill_agents, "intro_options", lambda: [item.copy() for item in options])
    source = tmp_path / "demo-skills"
    for name in ("alpha-doc", "beta-list"):
        folder = source / name
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: 为合成示例生成文档目录。\n---\n# 示例 {name}\n"
            "核对本地清单，输出文档目录。\n<em>原样显示</em>", encoding="utf-8")
        (folder / "demo.txt").write_text("合成文件", encoding="utf-8")
    yield channel, source
    if dialog := getattr(channel, "_skill_dialog", None):
        channel.closed = True
        dialog.reject()
    qt.processEvents()
    _wait(lambda: not list(tmp_path.glob("pmos-skill-*")))
    window.deleteLater()
    qt.processEvents()
    skill_sources._download.assert_not_called()


def _open(channel, source):
    ui.open_skill_dialog(channel, source)
    dialog = channel._skill_dialog
    _wait(lambda: dialog.future is None)
    assert dialog.skills, dialog.status.text()
    return dialog


def _check_indicator(check):
    """只检查勾选框本身，排除右侧名称、边框及键盘焦点环。"""
    option = QStyleOptionButton()
    check.initStyleOption(option)
    rect = check.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, check)
    assert rect.width() >= 16 and rect.height() >= 16
    image = check.grab(rect.adjusted(3, 3, -3, -3)).toImage()
    colors = [image.pixelColor(x, y) for y in range(image.height()) for x in range(image.width())]
    assert sum(c.red() < 90 and c.red() < c.blue() < 145 for c in colors) > len(colors) * .5
    assert not any(c.red() >= 235 and c.green() >= 235 and c.blue() >= 235 for c in colors)
    assert any(c.red() > 120 and c.blue() > 200 for c in colors) == check.isChecked()


def _pick(combo, index, *, arrow=True):
    """真实点击组合框和弹出的列表，避免仅用 setCurrentIndex 掩盖不可点击的菜单。"""
    assert combo.isEnabled() and combo.isVisible()
    pos = QPoint(combo.width() - 14 if arrow else 15, combo.height() // 2)
    QTest.mouseClick(combo, Qt.MouseButton.LeftButton, pos=pos)
    view = combo.view()
    _wait(view.isVisible)
    item = combo.model().index(index, 0)
    rect = view.visualRect(item)
    assert rect.isValid() and view.viewport().rect().contains(rect.center())
    QTest.mouseMove(view.viewport(), pos=rect.center())
    QTest.qWait(220)
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    _wait(lambda: not view.isVisible())


def test_deployment_menus_work_before_and_after_preview(sample, monkeypatch):
    channel, source = sample
    ui.open_skill_dialog(channel)
    d = channel._skill_dialog
    _wait(d.isVisible)
    assert d.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert d.isModal() and d.isSizeGripEnabled() and d.windowTitle() and d.close_button.isVisible()
    assert not d.install.isEnabled() and not d.generate.isEnabled()
    _pick(d.agent, d.agent.findData("codex"), arrow=False)
    _pick(d.provider, d.provider.findData("claude_code"))
    assert d.agent.currentData() == "codex" and d.provider.currentData() == "claude_code"
    _pick(d.candidate, d.candidate.findData("link"))
    assert "按回车预览" in d.status.text()
    _wait(lambda: d.focusWidget() is d.source)
    assert not d.install.isEnabled() and not d.generate.isEnabled()
    monkeypatch.setattr(ui.QFileDialog, "getExistingDirectory", lambda *args: str(source))
    _pick(d.candidate, d.candidate.findData("folder"), arrow=False)
    _wait(lambda: d.future is None and d.candidate.currentText() == "alpha-doc")
    assert d.agent.currentData() == "codex" and d.provider.currentData() == "claude_code"
    _pick(d.candidate, 1)
    _wait(lambda: d.future is None and "beta-list" in d.doc.toPlainText())
    assert d.agent.currentData() == "codex" and d.provider.currentData() == "claude_code"
    assert d.install.isEnabled() and d.generate.isEnabled()
    tabs = d.tabs.tabBar()
    for index in (1, 0):
        QTest.mouseClick(tabs, Qt.MouseButton.LeftButton, pos=tabs.tabRect(index).center())
        assert d.tabs.currentIndex() == index
    _pick(d.agent, d.agent.findData("local"))
    _pick(d.provider, d.provider.findData("local"), arrow=False)
    assert d.agent.currentData() == d.provider.currentData() == "local"
    ui.night_confirm.assert_not_called()
    ui.request_intro.assert_not_called()
    ui.request_install.assert_not_called()
    d.close_button.click()
    _wait(lambda: channel._skill_dialog is None)


def test_deployment_source_retry_and_keyboard(sample, monkeypatch):
    channel, source = sample
    ui.open_skill_dialog(channel)
    d = channel._skill_dialog
    _wait(d.isVisible)
    QTest.keyClick(d.agent, Qt.Key.Key_Down)
    assert d.agent.currentData() == "codex"
    QTest.keyClick(d.provider, Qt.Key.Key_Down)
    assert d.provider.currentData() == "codex"
    d.source.setText("invalid-link")
    _pick(d.candidate, d.candidate.findData("link"))
    _wait(lambda: d.future is None)
    assert not d.skills and d.candidate.currentIndex() == -1 and d.candidate.isEnabled()
    assert d.agent.currentData() == d.provider.currentData() == "codex"
    assert not d.install.isEnabled() and not d.generate.isEnabled()
    monkeypatch.setattr(ui.QFileDialog, "getExistingDirectory", lambda *args: "")
    _pick(d.candidate, d.candidate.findData("folder"))
    assert d.candidate.currentIndex() == -1 and not d.skills
    d.preview(source)
    _wait(lambda: d.future is None)
    assert len(d.skills) == 2 and d.install.isEnabled()
    QTest.keyClick(d.candidate, Qt.Key.Key_Down)
    _wait(lambda: d.future is None and d.candidate.currentText() == "beta-list")
    assert d.agent.currentData() == d.provider.currentData() == "codex"
    QTest.keyClick(d, Qt.Key.Key_Escape)
    _wait(lambda: channel._skill_dialog is None)
    ui.request_install.assert_not_called()
    ui.request_intro.assert_not_called()


def test_deployment_checkboxes_dark_with_keyboard(sample):
    d = _open(*sample)
    assert len(d.checks) == 3
    for check in d.checks.values():
        assert check.isChecked() and check.isEnabled()
        _check_indicator(check)
        check.setFocus()
        QTest.keyClick(check, Qt.Key.Key_Space)
        assert not check.isChecked() and len(d._selected()) == 2
        _check_indicator(check)
        QTest.keyClick(check, Qt.Key.Key_Space)
        assert check.isChecked() and len(d._selected()) == 3
        _check_indicator(check)


def test_preview_targets_switch_and_install_once(sample, monkeypatch):
    channel, source = sample
    for key in ("claude_code", "antigravity"):
        path = Path.home() / ui.ROOTS[key] / "alpha-doc"
        shutil.copytree(source / "alpha-doc", path)
    (path / "demo.txt").write_text("已有不同文件", encoding="utf-8")
    main = get_ident()
    preview_threads = []
    prepare = ui.prepare_skills

    def capture(*args):
        preview_threads.append(get_ident())
        return prepare(*args)

    monkeypatch.setattr(ui, "prepare_skills", capture)
    d = _open(channel, source)
    ui.open_skill_dialog(channel, source)
    assert d is channel._skill_dialog and d.isModal()
    assert len(preview_threads) == 1 and main not in preview_threads
    assert d.candidate.count() == 2 and d.candidate.currentText() == "alpha-doc"
    assert d.doc.isReadOnly() and d.files.isReadOnly()
    assert "<em>原样显示</em>" in d.doc.toPlainText()
    assert "demo.txt" in d.files.toPlainText() and "SKILL.md" in d.files.toPlainText()
    assert "demo-skills" in d.source.placeholderText() and str(source.parent) not in d.source.placeholderText()
    assert d.provider.currentData() == "local" and d.intro.text()
    assert d.agent.currentData() == "local" and d._selected() == tuple(ui.ROOTS)
    assert "alpha-doc" in d.checks["codex"].toolTip() and not (Path.home() / ui.ROOTS["codex"]).exists()
    assert not d.install.isEnabled() and "阻止部署" in d.notice.text()
    assert "冲突" in d.states["antigravity"].text() and "同版" in d.states["claude_code"].text()
    d.install.click()
    ui.request_install.assert_not_called()
    d.checks["antigravity"].click()
    assert d.install.isEnabled() and "2 个工具" in d.install.text() and "两端适用" in d.scope_label.text()
    d.checks["codex"].click()
    assert d.install.isEnabled() and "仅关联" in d.install.text() and "Claude Code 专用" in d.scope_label.text()
    d.checks["claude_code"].click()
    assert not d.install.isEnabled() and "至少" in d.notice.text()
    d.candidate.setCurrentIndex(1)
    _wait(lambda: d.future is None)
    assert "beta-list" in d.doc.toPlainText() and "beta-list" in d.checks["claude_code"].toolTip()
    assert d._selected() == tuple(ui.ROOTS) and "3 个工具" in d.install.text() and "通用" in d.scope_label.text()
    for text in ("   ", "例" * 29, "单\n行"):
        d.intro.setText(text)
        assert not d.install.isEnabled()
    d.intro.setText("例" * 28)
    assert d.install.isEnabled()
    d.intro.setText("合成文档提纲")
    d.source.setText("新来源")
    assert not d.install.isEnabled()
    d.source.clear()
    for width, height in ((760, 540), (1000, 610)):
        d.resize(width, height)
        QTest.qWait(20)
        assert d.width() == width and d.height() == height
        for widget in (d.install, d.browse, d.candidate, d.generate, d.intro, d.agent, *d.checks.values()):
            assert widget.isVisibleTo(d) and d.rect().contains(widget.mapTo(d, widget.rect().bottomRight()))
    calls = []

    def install(rt, skill, choice, active):
        calls.append((skill.name, choice, get_ident(), active()))
        return {"asset_id": "example", "installed": True, "targets": choice.targets}

    monkeypatch.setattr(ui, "request_install", install)
    d.install.click()
    d.install.click()
    _wait(lambda: channel._skill_dialog is None)
    assert len(calls) == 1
    name, choice, thread, live = calls[0]
    assert live and main != thread and name == "beta-list"
    assert choice == ui.InstallChoice(agent="local", intro="合成文档提纲", targets=tuple(ui.ROOTS))
    ui.night_confirm.assert_not_called()
    channel.changed.emit.assert_called_once()
    assert json.loads(channel.changed.emit.call_args.args[0]) == {
        "skill_installed": "example", "skill_created": True, "skill_count": 3,
    }
    ui.request_intro.assert_not_called()


def test_manual_source_validation_and_independent_generation(sample, monkeypatch):
    channel, source = sample
    ui.open_skill_dialog(channel)
    d = channel._skill_dialog
    assert not d.install.isEnabled() and not d.generate.isEnabled()
    assert d.source.echoMode() == QLineEdit.EchoMode.Password
    d.source.setText(str(source))
    d.load.click()
    _wait(lambda: d.future is None)
    assert not d.skills and not d.source.text() and str(source) not in d.status.text()
    monkeypatch.setattr(ui.QFileDialog, "getExistingDirectory", lambda *args: str(source))
    d.browse.click()
    _wait(lambda: d.future is None)
    assert not d.provider.model().item(3).isEnabled() and "没有安全入口" in d.provider.itemText(3)
    d.provider.setCurrentIndex(2)
    assert d.agent.currentData() == "local" and d.provider.currentData() == "claude_code"
    ui.request_intro.assert_not_called()
    ui.night_confirm.assert_not_called()
    d.generate.click()
    ui.request_intro.assert_not_called()
    assert "480" in ui.night_confirm.call_args.args[2] and "额度" in ui.night_confirm.call_args.args[2]
    ui.night_confirm.return_value = True
    main = get_ident()
    calls = []

    def generate(rt, skill, provider, active):
        calls.append((provider, active(), get_ident()))
        return "测试生成简介"

    monkeypatch.setattr(ui, "request_intro", generate)
    d.generate.click()
    _wait(lambda: d.future is None)
    assert d.intro.text() == "测试生成简介"
    assert len(calls) == 1 and calls[0][:2] == ("claude_code", True) and calls[0][2] != main
    assert ui.night_confirm.call_count == 2
    ui.request_install.assert_not_called()


def test_agent_requires_confirmation_and_cannot_change_scope_or_intro_provider(sample):
    channel, source = sample
    d = _open(channel, source)
    assert not d.agent.model().item(3).isEnabled() and "可接收技能" in d.agent.itemText(3)
    d.checks["codex"].click()
    d.provider.setCurrentIndex(d.provider.findData("claude_code"))
    d.agent.setCurrentIndex(d.agent.findData("codex"))
    assert d.provider.currentData() == "claude_code" and d._selected() == ("claude_code", "antigravity")
    ui.night_confirm.assert_not_called()
    d.install.click()
    ui.request_install.assert_not_called()
    ui.request_intro.assert_not_called()
    detail = ui.night_confirm.call_args.args[2]
    assert "额度" in detail and "固定部署指令" in detail and "路径" in detail and "说明" in detail
    assert d.candidate.currentText() not in detail and d.intro.text() not in detail
    ui.night_confirm.return_value = True
    ui.request_install.side_effect = [{"asset_id": "test-two", "installed": True, "targets": d._selected()}]
    d.install.click()
    _wait(lambda: channel._skill_dialog is None)
    assert ui.night_confirm.call_count == 2
    ui.request_install.assert_called_once()
    choice = ui.request_install.call_args.args[2]
    assert choice.agent == "codex" and choice.targets == ("claude_code", "antigravity")
    assert json.loads(channel.changed.emit.call_args.args[0])["skill_count"] == 2
    ui.request_intro.assert_not_called()


@pytest.mark.parametrize("keys", [("claude_code",), ()])
def test_registered_scope_is_binding_even_when_switching_agents(sample, keys):
    channel, source = sample
    main = get_ident()
    checks = []
    if not keys:
        doc = source / "alpha-doc" / "SKILL.md"
        text = doc.read_text(encoding="utf-8").replace("name: alpha-doc", "name: alpha-doc\ncontext: fork")
        doc.write_text(text, encoding="utf-8")

    def registered(query, params):
        checks.append(get_ident())
        return [dict(id="mock", asset_type="agent_workflow", tag=tag, category="general")
                for tag in ("Skill", "Claude Code 专用" if keys else "Codex 专用")]

    channel.window.runtime.db.query_all.side_effect = registered
    d = _open(channel, source)
    assert checks and main not in checks
    assert ("Claude Code" if keys else "冲突") in d.notice.text() and "已锁定" in d.scope_label.text()
    for checkbox in d.checks.values():
        assert not checkbox.isEnabled()
        _check_indicator(checkbox)
        checkbox.click()
    d.agent.setCurrentIndex(d.agent.findData("codex"))
    assert d._selected() == keys and d.install.isEnabled() == bool(keys)
    if not keys:
        d.install.click()
        ui.night_confirm.assert_not_called()
        ui.request_install.assert_not_called()
    else:
        ui.night_confirm.return_value = True
        ui.request_install.side_effect = [{"asset_id": "test-one", "installed": True}]
        d.install.click()
        _wait(lambda: channel._skill_dialog is None)
        choice = ui.request_install.call_args.args[2]
        assert choice.agent == "codex" and choice.targets == ("claude_code",)


@pytest.mark.parametrize("locked", [False, True])
def test_cancel_pending_install_keeps_snapshot_until_worker_returns(sample, monkeypatch, locked):
    channel, source = sample
    d = _open(channel, source)
    directory = d.skills[0].directory
    started, finish, stopped = Event(), Event(), Event()
    state = []

    def install(rt, skill, choice, active):
        started.set()
        finish.wait(4)
        state.append((active(), directory.is_dir()))
        stopped.set()
        raise ui.DeployError("已取消")

    monkeypatch.setattr(ui, "request_install", install)
    d.install.click()
    _wait(started.is_set)
    if locked:
        channel.generation += 1
        channel.host.state.valid = False
    d.reject()
    try:
        QTest.qWait(100)
        assert directory.is_dir()
        if locked:
            assert channel._skill_dialog is None
        else:
            assert channel._skill_dialog is d and not d.install.isEnabled()
    finally:
        finish.set()
    _wait(stopped.is_set)
    _wait(lambda: channel._skill_dialog is None and not directory.exists())
    assert state == [(False, True)]
    channel.changed.emit.assert_not_called()


def test_redacted_link_and_lock_during_generation(sample, monkeypatch):
    channel, source = sample
    prepare = ui.prepare_skills
    monkeypatch.setattr(ui, "prepare_skills", lambda link, folder: prepare(source, folder))
    d = _open(channel, "https://github.com/demo/project?query=hidden#fragment")
    assert d.source.placeholderText() == "GitHub · demo/project" and not d.source.text()
    d.provider.setCurrentIndex(1)

    def lock(*args, **kwargs):
        channel.generation += 1
        return True

    monkeypatch.setattr(ui, "night_confirm", lock)
    d.generate.click()
    _wait(lambda: channel._skill_dialog is None)
    ui.request_intro.assert_not_called()
    ui.request_install.assert_not_called()
    channel.changed.emit.assert_not_called()


def test_same_version_link_only_and_hidden_error(sample):
    channel, source = sample
    shutil.copytree(source / "alpha-doc", Path.home() / ui.ROOTS["codex"] / "alpha-doc")
    d = _open(channel, source)
    d.checks["antigravity"].click()
    d.checks["claude_code"].click()
    assert "仅关联" in d.install.text() and d._selected() == ("codex",)
    ui.request_install.side_effect = [RuntimeError("untrusted-output"), {"asset_id": "existing", "installed": False}]
    d.install.click()
    _wait(lambda: d.future is None)
    assert "untrusted-output" not in d.status.text()
    channel.changed.emit.assert_not_called()
    d.install.click()
    _wait(lambda: channel._skill_dialog is None)
    assert ui.request_install.call_args.args[2].targets == ("codex",)
    channel.changed.emit.assert_called_once()
    assert json.loads(channel.changed.emit.call_args.args[0]) == {
        "skill_installed": "existing", "skill_created": False, "skill_count": 0,
    }


def test_close_during_preview_cannot_publish_late_result(sample, monkeypatch):
    channel, source = sample
    prepare = ui.prepare_skills
    started, finish = Event(), Event()
    paths = []

    def delayed(path, root):
        skills = prepare(path, root)
        paths.append(skills[0].directory)
        started.set()
        finish.wait(4)
        return skills

    monkeypatch.setattr(ui, "prepare_skills", delayed)
    ui.open_skill_dialog(channel, source)
    _wait(started.is_set)
    try:
        channel._skill_dialog.reject()
        QTest.qWait(80)
        assert channel._skill_dialog is None and paths[0].is_dir()
        ui.open_skill_dialog(channel)
        new = channel._skill_dialog
    finally:
        finish.set()
    _wait(lambda: not paths[0].exists())
    assert new is channel._skill_dialog and not new.skills and new.doc.toPlainText() == ""
    ui.request_intro.assert_not_called()
    ui.request_install.assert_not_called()
    channel.changed.emit.assert_not_called()
