"""Offscreen UI acceptance. Always uses a fresh synthetic database, no automatic jobs."""

import os, sys, tempfile, json
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --disable-background-networking"
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from PySide6.QtCore import Qt, QTimer, QCoreApplication
from PySide6.QtWidgets import QApplication
from app.core.container import MemoryOSRuntime
from app.core.config import ConfigManager
from app.core.models import AssetType
from app.desktop.workbench import WorkbenchWindow

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
a = QApplication([])
d = Path(tempfile.mkdtemp(prefix="synthetic-"))
out = d
cfg = ConfigManager.load(
    project_root=d,
    env={
        **{"PMOS_" + k.upper() + "_DIR": str(d / k) for k in ["data", "backups", "logs", "vault", "config"]},
        "PMOS_MIGRATIONS_DIR": str(root / "migrations"),
    },
)
assert all(
    x.resolve().is_relative_to(d)
    for x in (cfg.db_path, cfg.vault_dir, cfg.cas_dir, cfg.logs_dir, cfg.backups_dir, cfg.config_dir)
)
rt = MemoryOSRuntime(cfg, start_jobs=False)


def seed():
    for title in ["瓷器色谱", "声音采集", "字形手册", "白昼观测笔记", "沿海植物图鉴", "春季印刷实验"]:
        project = rt.projects.create_project(
            name=title, description="整理纸样和颜色记录，比较棉纸与象牙白卡在日光下的显色差异。"
        )
    rt.projects.update_project(
        project.id,
        progress_summary="第一轮纸样已印好，棉纸上的蓝色更柔和。",
        plan_summary="明天下午对照自然光，选定封面用纸。",
        technical_notes=r"D:\Printed\sample.svg",
        retrospective="保留初版",
    )
    for i, t in enumerate(
        ["手工晒印", "植物拓印", "记录方式", "喝茶习惯", "常用画纸", "纸张选择", "夏日计划", "偏爱蓝色"]
    ):
        rt.memories.create_memory(title=t, content=t + "，留一份日光下的记录。", category="preferences")
    for i, t in enumerate(["江河", "小林", "苏禾", "陈静", "小唐", "方南", "云川", "听澜"]):
        rt.people.create_person(
            name=t,
            relationship_type=["classmate", "friend", "mentor", "colleague"][i % 4],
            closeness=i % 5 + 1,
            likes="旧唱片、茶、旧书",
        )
    for i, c in enumerate(["1a73e8", "ea4335", "34a853", "f9ab00", "164fa6", "b7d3e0"]):
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 100"><circle cx="50" cy="50" r="30" fill="#{c}"/></svg>'
        rt.assets.import_bytes(svg.encode(), name=f"纸样 {i + 1}.svg", asset_type=AssetType.SVG)
    for title in ["纸张肌理", "铜版纸", "丝网印刷", "纸样比对"]:
        rt.knowledge.create_knowledge(title=title, content="示例", source_citations=["纸张记录"])


seed()
if "--locked-start" in sys.argv:
    os.environ["PMOS_START_LOCKED"] = "1"
w = WorkbenchWindow(rt)
w.resize(1440, 900)
w.show()

from PySide6.QtWidgets import QMessageBox
from PySide6.QtCore import QEventLoop


class QTest:
    @staticmethod
    def qWait(ms):
        l = QEventLoop()
        QTimer.singleShot(ms, l.quit)
        l.exec()


app = QApplication.instance()


def js(s):
    result = []
    w.page.runJavaScript(s, lambda x: result.append(x))
    for _ in range(80):
        if result:
            return result[0]
        QTest.qWait(30)
    raise TimeoutError(s)


def find(value):
    for i in range(70):
        if js("document.body.innerText.includes(" + json.dumps(value) + ")"):
            return
        QTest.qWait(70)
    raise RuntimeError((value, js("document.body.innerText.slice(-410)")))


def click(selector):
    assert js("!!document.querySelector(" + json.dumps(selector) + ")"), selector
    js("document.querySelector(" + json.dumps(selector) + ").click()")
    QTest.qWait(370)


def go(name):
    click("nav button[aria-label='" + name + "']")


def btn(text):
    s = (
        "Array.from(document.querySelectorAll('button')).find(b=>b.innerText.trim() === "
        + json.dumps(text)
        + ")"
    )
    assert js("!!(" + s + ")"), text
    js("(" + s + ").click()")
    QTest.qWait(350)


def answer(expected="A 级"):
    box = app.activeModalWidget()
    if isinstance(box, QMessageBox):
        assert expected in box.text(), box.text()
        box.button(QMessageBox.StandardButton.Yes).click()
    else:
        QTimer.singleShot(50, lambda: answer(expected))


def grab(key):
    QTest.qWait(230)
    assert w.view.grab().save(str(out / (key + ".png")))


def fill(selector, value):
    js(
        """(() => {
        const a = document.querySelector(%s);
        Object.getOwnPropertyDescriptor(Object.getPrototypeOf(a), 'value').set.call(a, %s);
        a.dispatchEvent(new Event('input',{bubbles:true}));
        a.dispatchEvent(new Event('change',{bubbles:true}));
    })()"""
        % (json.dumps(selector), json.dumps(value))
    )


def field(key, value):
    fill('.drawer [name="' + key + '"]', value)


def eventually(condition, timeout=60):
    for _ in range(timeout):
        if js(condition):
            return
        QTest.qWait(70)
    raise AssertionError((condition, js("document.body.innerText.slice(-510)")))


def compact(width, height):
    w.resize(width, height)
    QTest.qWait(360)
    # 检查实际文字与星点的相交面积，不能靠叠放顺序掩盖遮挡。
    eventually("""(() => {
      const rects = q => Array.from(document.querySelectorAll(q), n => n.getBoundingClientRect());
      const tags = rects('.node-label'), dots = rects('.star-node .node-ring');
      const [scene] = rects('.orrery'), [summary] = rects('.summary'), [view] = rects('.orbit-aperture');
      const [planet] = rects('.orbit-field>img:nth-child(3)'), [dust] = rects('.orbit-grains');
      // 两侧可见冰尘应超出旧底图，球面仍等比，位于同一个水平和垂直投影中心。
      const aligned = view && dust && planet && view.width > planet.width && view.left > summary.right
        && view.right <= scene.right+1 && Math.abs(planet.width/700-planet.height/784)<.001
        && Math.abs(planet.left+planet.width*340/700-(dust.left+dust.width/2))<1
        && Math.abs(planet.top+planet.height*360/784-(dust.top+dust.height/2))<1;
      const overlaps = (a,b) => a.left<b.right && a.right>b.left && a.top<b.bottom && a.bottom>b.top;
      return aligned && tags.length && tags.every((t,i) => t.left >= scene.left && t.right <= scene.right
        && !tags.slice(i+1).some(o=>overlaps(t,o))
        && !dots.some(o=>overlaps(t,o))) &&
        rects('.pending button, .continue, .all-projects').every(r=>r.top>=0 && r.bottom<=innerHeight+1)
        && document.querySelector('.viewport').scrollWidth<=document.querySelector('.viewport').clientWidth+1;
    })()""")


def test_locked_start():
    """更新时若原工作台已锁定，恢复窗口不应提前读取项目或跳过确认。"""
    from unittest.mock import patch

    find("解锁工作台")
    eventually("document.documentElement.dataset.display==='true'")
    assert not w.pipe.host.state.valid and w.pipe.startLocked
    assert "PMOS_START_LOCKED" not in os.environ and not js("!!document.querySelector('nav')")
    grab("start-locked")
    assert w.frame_state == 1
    with patch("app.desktop.workbench.night_confirm", side_effect=[False, True]) as confirm:
        btn("解锁工作台")
        find("工作台仍然锁定")
        assert not w.pipe.host.state.valid and not js("!!document.querySelector('nav')")
        btn("解锁工作台")
        find("春季印刷实验")
        assert w.pipe.host.state.valid and confirm.call_count == 2


def test_typefaces():
    """离线字库应已加载并实际作用于标题和英文。放大后仍可读到完整标题。"""
    from PySide6.QtCore import QFile

    for file_name in ("SmileySans-Oblique.ttf", "SpaceGrotesk.ttf", "OFL-SmileySans.txt", "OFL-SpaceGrotesk.txt"):
        assert QFile.exists(":/workbench/" + file_name)
    eventually("""(() => {
      const {display,grotesk} = document.documentElement.dataset;
      const ready = [...document.fonts].filter(f=>f.status==='loaded').map(f=>f.family);
      return display==='true' && grotesk==='true' && ready.includes('PMOS Display') && ready.includes('PMOS Grotesk')
        && getComputedStyle(document.querySelector('h1')).fontFamily.includes('PMOS Display')
        && getComputedStyle(document.body).fontFamily.includes('PMOS Grotesk');
    })()""")
    w.view.setZoomFactor(2)
    try:
        eventually("""innerWidth <= 730 && document.querySelector('h1')?.textContent==='春季印刷实验'
          && document.querySelector('.viewport').scrollWidth<=document.querySelector('.viewport').clientWidth+1""")
    finally:
        w.view.setZoomFactor(1)
    eventually("innerWidth > 730")
    js("document.documentElement.dataset.display='false'")
    try:
        eventually("""[...document.querySelectorAll('.brand b,.work-copy h1,.work-copy .title-part')]
          .every(e=>!e.clientWidth || (e.scrollWidth<=e.clientWidth+1 && e.scrollHeight<=e.clientHeight+1))""")
    finally:
        js("document.documentElement.dataset.display='true'")


def test_home_actions():
    eventually("""[...document.querySelectorAll('.pending button,.recent-row')].length>4 &&
      [...document.querySelectorAll('.pending button,.recent-row')].every(node =>
        parseFloat(getComputedStyle(node).borderTopLeftRadius)>=5) &&
      parseFloat(getComputedStyle(document.querySelector('.recent-row.selected'),'::before').borderRadius)>0""")
    click(".terminal-trigger")
    eventually("document.querySelectorAll('.terminal-pop [data-shell]').length === 2")
    click(".terminal-pop .privilege")
    eventually("!!document.querySelector('.terminal-pop .privilege[aria-checked=true]')")
    # 只检查菜单，绝不在自动验收中启动管理员进程。
    js("document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
    eventually("!document.querySelector('.terminal-pop')")
    click(".terminal-trigger")
    eventually("!!document.querySelector('.terminal-pop .privilege[aria-checked=false]')")
    click(".terminal-trigger")


def test_skill_drop():
    """模拟资源管理器投递目录，写入位置全部限制在当前合成库内。"""
    from unittest.mock import patch
    from PySide6.QtCore import QMimeData, QPointF, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDropEvent
    from app.workbench.skill_deploy import ROOTS

    home = d / "harnesses"
    home.mkdir()
    source = d / "demo-indexer"
    source.mkdir()
    doc = source / "SKILL.md"
    doc.write_text("---\nname: demo-indexer\ndescription: 整理文件索引并检查格式\n---\n输出索引。", encoding="utf8")
    assert w.pipe.skill_drop_enabled
    assert js("getComputedStyle(document.querySelector('.lb-categories')).boxShadow==='none'")
    with patch.object(Path, "home", classmethod(lambda cls: home)):
        destinations = [Path.home() / path / source.name / "SKILL.md" for path in ROOTS.values()]
        assert len(destinations) == 3 and all(p.resolve().is_relative_to(d) for p in destinations)
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(source))])
        args = Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        target = w.view.focusProxy() or w.view
        enter = QDragEnterEvent(QPointF(400, 360), *args)
        QApplication.sendEvent(target, enter)
        assert enter.isAccepted()
        eventually("!!document.querySelector('.lb-drop')")
        grab("drag-overlay")
        drop = QDropEvent(QPointF(400, 360), *args)
        QApplication.sendEvent(target, drop)
        assert drop.isAccepted()
        for _ in range(150):
            dialog = getattr(w.pipe, "_skill_dialog", None)
            if dialog and dialog.install.isEnabled():
                break
            QTest.qWait(65)
        assert dialog and dialog.install.isEnabled(), dialog.status.text() if dialog else "未打开预览"
        assert dialog.agent.currentData() == "local" and dialog._selected() == tuple(ROOTS)
        assert not list(home.iterdir())
        assert dialog.grab().save(str(out / "deploy-preview.png"))
        dialog.install.click()
        for _ in range(230):
            if not w.pipe._skill_dialog:
                break
            QTest.qWait(70)
        assert not w.pipe._skill_dialog, dialog.status.text()
        assert all(p.read_bytes() == doc.read_bytes() for p in destinations)
        eventually("document.querySelector('.lb-info h2')?.textContent.includes('demo-indexer')")
        assert js("!document.querySelector('.lb-drop') && !document.body.innerText.includes('harnesses')")
        assert rt.db.query_one("SELECT count(*) FROM assets WHERE name='demo-indexer'")[0] == 1
        grab("deployed-skill")


def test_writing():
    find("第一轮纸样")
    btn("续写进展")
    find("上次进展")
    field("plan_summary", "先核对打样，再约时间。")
    eventually("!!document.querySelector('.ink-draft')")
    assert w.pipe.has_draft
    click(".drawer .x")
    find("有未保存的更改")
    grab("protect")
    btn("继续编辑")
    assert js('document.querySelector("[name=plan_summary]").value') == "先核对打样，再约时间。"
    click(".drawer .form button.blue")
    find("先核对打样")
    assert not w.pipe.has_draft
    btn("继续项目")
    find("编辑信息")
    btn("编辑信息")
    assert js("document.querySelector('[name=technical_notes]').disabled")
    fill(".project-dialog [name=description]", "一份新简介")
    click(".project-dialog .form button.blue")
    eventually("!document.querySelector('.project-dialog')")
    row = rt.db.query_one("SELECT * FROM projects WHERE name='春季印刷实验'")
    assert row["description"] == "一份新简介" and row["retrospective"] == "保留初版"
    assert row["technical_notes"] == r"D:\Printed\sample.svg" and row["plan_summary"].startswith("先核对")
    go("星仪")
    eventually("document.querySelector('.recent-heading h3')?.innerText==='最近打开'")
    assert js("document.querySelectorAll('.star-node').length===1")
    assert js("document.querySelector('.node-label').textContent==='春季印刷实验'")
    assert js("document.querySelector('.all-projects .num').innerText==='6'")
    go("知识")
    btn("写笔记")
    for key, value in [
        ("title", "试印记录"),
        ("content", "一份新的原稿"),
        ("source_citations", "原稿卷宗"),
    ]:
        field(key, value)
    js("(()=>{const f=document.querySelector('.drawer form');f.requestSubmit();f.requestSubmit()})()")
    eventually("!!document.querySelector('.note-reader .history') && !document.querySelector('.drawer')")
    assert rt.db.query_one("SELECT COUNT(*) FROM knowledge WHERE title='试印记录'")[0] == 1
    click(".note-reader .history")
    click(".history-row button")
    find("一份新的原稿")
    click(".drawer .x")
    btn("编辑")
    fill(".note-editor [name=content]", "试印修订")
    fill(".note-editor [name=reason]", "校正纸张")
    click(".note-editor button[type=submit]")
    find("第 2 版")
    click(".note-reader .history")
    eventually("document.querySelector('.note-diff .removed')?.textContent.includes('一份新的原稿')")
    assert js("document.querySelector('.note-diff .inserted')?.textContent.includes('试印修订')")
    grab("revision")
    click(".drawer .x")
    click(".command")
    fill(".dial input", "春季印刷")
    js("""document.querySelector('.dial input').dispatchEvent(
       new KeyboardEvent('keydown',{key:'Enter',bubbles:true,isComposing:true}))""")
    assert js("!!document.querySelector('.dial')")
    js("""document.querySelector('.dial input').dispatchEvent(
       new KeyboardEvent('keydown',{key:'Enter',bubbles:true}))""")
    eventually("document.querySelector('.project-top h1')?.innerText === '春季印刷实验'")


def test_compass():
    for i in range(48):
        rt.people.create_person(name=f"样本{i:02d}", relationship_type="friend", closeness=5)
    go("人脉")
    eventually("!!document.querySelector('.filter input')")
    fill(".filter input", "样本")
    find("共 48 人")
    grouped = """Array.from(document.querySelectorAll('.compass button'), e=>Number(e.dataset.members))
        .reduce((n,k)=>n+k,0) === 48"""
    eventually(grouped)
    # 同时核验单人节点和组合节点的名单，不能只统计徽标数字。
    seen = set(filter(None, js(
        "Array.from(document.querySelectorAll('.compass button:not(.stack)'),b=>b.title).join('|')"
    ).split("|")))
    total = int(js("document.querySelectorAll('.compass .stack').length"))
    assert 0 < total < 48
    for n in range(total):
        js(f"document.querySelectorAll('.compass .stack')[{n}].click()")
        QTest.qWait(110)
        names = js(
            "Array.from(document.querySelectorAll('.group-roster button[aria-pressed]'),e=>e.innerText).join('|')"
        )
        seen.update(names.split("|"))
    assert seen == {f"样本{i:02d}" for i in range(48)}, seen
    click(".group-roster button[aria-pressed]:last-child")
    eventually(
        "document.querySelector('.group-roster [aria-pressed=true]').innerText === document.querySelector('.rolodex h2')?.innerText"
    )
    grab("crowded")
    btn("编辑名片")
    fill(".side [name=notes]", "草稿")
    click(".compass button")
    find("有未保存的更改")
    btn("放弃更改")
    btn("按圈子")
    eventually(grouped)
    assert js("document.querySelectorAll('.compass button').length") == 1
    click(".compass button")
    assert js("document.querySelectorAll('.group-roster button[aria-pressed]').length") == 48
    w.resize(940, 650)
    QTest.qWait(450)
    btn("按亲密度")
    eventually(grouped)
    w.resize(1440, 900)


def test_picker():
    # 原生点击能揭示弹出层被遮住的问题。直接给 select 指定 value 会绕过故障。
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest as Input

    go("灯箱")
    select = "document.querySelector('select[aria-label=素材范围]')"
    eventually("!!" + select)
    target = w.view.focusProxy() or w.view

    def hit(expr):
        p = json.loads(js(
            "JSON.stringify((()=>{const r=" + expr +
            ".getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2]})())"
        ))
        Input.mouseClick(target, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(round(p[0]), round(p[1])))
        QTest.qWait(160)

    hit(select)
    eventually(select + ".matches(':open')")
    assert not app.activePopupWidget()
    assert js("[..." + select + ".options].every(o=>o.getBoundingClientRect().width>0)")
    hit(select + ".options[1]")
    eventually(select + ".value==='all'")
    hit(select)
    Input.keyClick(target, Qt.Key.Key_Escape)
    eventually("!" + select + ".matches(':open')")
    assert js(select + ".value==='all'")


def test_gpu_setting():
    # 离屏测试特意关闭硬件加速，验证真实的失效回退、用户选择和静态模式。
    go("星仪")
    eventually("document.querySelector('.orrery')?.dataset.renderer==='cpu'")
    eventually("document.querySelector('.orrery')?.classList.contains('with-grains')")
    go("设置")
    find("自动切换为 CPU")
    switch = "[data-effect-setting] button[aria-label='GPU 加速']"
    click(switch)
    find("仅 CPU")
    target = cfg.data_dir / "desktop_preferences.json"
    assert json.loads(target.read_bytes())["gpu_acceleration"] is False
    go("星仪")
    eventually("document.querySelector('.orrery')?.dataset.renderer==='cpu'")
    click(".rail-tools button[aria-label='精简动效']")
    eventually("document.querySelector('.orrery')?.dataset.renderer==='paused'")
    assert js("document.querySelector('.orrery').dataset.running==='false'")
    assert not js("document.querySelector('.orrery').classList.contains('with-grains')")
    click(".rail-tools button[aria-label='精简动效']")
    go("设置")
    click(switch)
    assert "gpu_acceleration" not in json.loads(target.read_bytes())
    go("跨 AI 共享")
    eventually("document.querySelector('main h1')?.textContent==='跨 AI 共享'")
    eventually("""[...document.querySelectorAll('.signal-name strong')].map(e=>e.textContent).join('|')
                  ==='Antigravity|ChatGPT|Claude'""")
    assert js("""[...document.querySelectorAll('select[aria-label="筛选来源"] option')].map(o=>o.value).join('|')
                 ==='|Antigravity|ChatGPT|Claude'""")


def test_access_section():
    from unittest.mock import patch

    # 用合成配置验证同一会话的变化，不触碰真实客户端。
    state = dict(Codex=False, Claude=None, Antigravity=False)
    with patch("app.workbench.mcp_status.read_configured", side_effect=lambda cfg: dict(state)):
        go("设置")
        find("API 配置")
        assert js("document.querySelectorAll('.ops-credential').length===4")
        assert not js("!!document.querySelector('.api-toggle')")
        state["Codex"] = True
        btn("重新检测")
        eventually("document.querySelectorAll('.api-toggle[aria-expanded=false]').length===1")
        assert js("document.querySelector('.api-toggle').innerText.includes('ChatGPT')")
        assert js("document.querySelectorAll('.ops-credential').length===0")
        click(".api-toggle")
        assert js("document.querySelectorAll('.ops-credential [data-provider]').length===4")
        click(".api-toggle")
        state["Codex"] = False
        btn("重新检测")
        eventually("document.querySelectorAll('.ops-credential').length===4")
        assert not js("!!document.querySelector('.api-toggle')")


def test_drive():
    go("备份")
    find("Google 云端硬盘")
    eventually("!!document.querySelector('.drive-hero')")
    assert not js("/Notion|Obsidian|镜像分歧|全部启用项运行/.test(document.querySelector('.viewport').innerText)")
    assert js("document.querySelector('.drive-backup').disabled")
    assert js("document.querySelector('.drive-auto [role=switch]').disabled")
    assert not js("document.querySelector('.rail-tools').innerText.includes('锁定')")
    assert not js("document.querySelector('.rail-tools').innerText.includes('经典版')")
    grab("drive")
    click(".sync-board > .tabs button:nth-child(2)")
    find("收件箱原稿")
    QTimer.singleShot(120, lambda: answer("收件箱原稿"))
    click(".backup-scope [role=switch]")
    eventually("document.querySelector('.backup-scope [role=switch]')?.getAttribute('aria-checked') === 'true'")
    assert rt.backups.include_inbox is True
    click(".sync-board > .tabs button:nth-child(3)")
    find("备份回执")
    click(".sync-board > .tabs button:nth-child(4)")
    find("恢复点")
    grab("restore")


try:
    print("Synthetic screens:", d, flush=True)
    if "--locked-start" in sys.argv:
        test_locked_start()
    find("春季印刷实验")
    assert w.profile.isOffTheRecord()
    test_typefaces()
    test_home_actions()
    grab("home")
    compact(1024, 680)
    grab("compact")
    compact(940, 650)
    grab("minimum")
    click(".recent-row:nth-child(2) .recent-pick")
    eventually("""document.querySelector('.home h1')?.textContent===
        document.querySelector('.recent-row:nth-child(2) .project-label')?.textContent""")
    w.resize(1440, 900)
    click(".command")
    find("页面")
    click(".dial [data-close]")
    click(".quick-create")
    find("新建项目")
    click(".dial [data-close]")
    go("记忆")
    find("偏爱蓝色")
    click(".memory-row")
    find("在原生窗口确认")
    grab("before-stamp")
    QTimer.singleShot(120, answer)
    btn("在原生窗口确认")
    find("已在原生窗口确认")
    grab("after-stamp")
    assert (
        rt.db.query_one("SELECT count(*) FROM personal_memories WHERE verification_status='user_stated'")[0]
        == 1
    )
    go("灯箱")
    find("纸样")
    for _ in range(100):
        if js("document.querySelectorAll('.plate img').length") == 6:
            break
        QTest.qWait(100)
    assert js("document.querySelectorAll('.plate img').length") == 6
    click(".tile")
    find("复制引用")
    eventually("""(() => {
        const details = document.querySelector('.lb-workspace > .lb-info:first-child');
        const preview = document.querySelector('.lb-workspace > .lb-plate');
        return details && preview && details.offsetWidth>preview.offsetWidth &&
            details.getBoundingClientRect().right<preview.getBoundingClientRect().left;
    })()""")
    grab("read-asset")
    click(".topbar .back")
    test_skill_drop()
    go("人脉")
    eventually("!!document.querySelector('.compass button')")
    click(".compass button")
    find("互动时间线")
    grab("person")
    go("知识")
    btn("手稿桌")
    find("新手稿")
    click(".more-trigger")
    btn("本机整理")
    find("开始整理")
    grab("wiki")
    go("星仪")
    test_writing()
    go("星仪")
    click(".pending button")
    eventually("document.querySelector('.queue-card.verify b')?.innerText==='7'")
    assert js("document.querySelectorAll('.memory-row').length") == 7
    click(".queue-card.review")
    find("没有待处理的修改申请")
    test_compass()
    test_picker()
    test_access_section()
    test_gpu_setting()
    test_drive()
    assert not js("document.querySelector('.topbar').innerText.includes('锁定')")
    click(".command")
    fill(".dial input", "锁定")
    eventually("[...document.querySelectorAll('.dial [role=option]')].some(e=>e.innerText.trim()==='锁定')")
    btn("锁定")
    find("工作台已锁定")
    assert js("document.querySelectorAll('nav').length") == 0
    assert not w.pipe.host.state.valid
    print("Screenshots and isolated test data:", d)
    print(
        "PASS: 940/1024/1440, rapid search, draft, delta, receipts, knowledge history, "
        "48/48 people, separate queues, single approval, embedded picker, MCP/API visibility, "
        "recent projects, GPU preference, CPU fallback, motion pause, Google Drive only, "
        "backup scope, 6/6 thumbnails, local fonts, 200% zoom, terminal menu, "
        "local Skill drop, 3 targets / 1 card, command lock",
        flush=True,
    )
finally:
    w.pipe.has_draft = False  # 合成测试失败时也要能退出。
    w.close()
    QTest.qWait(100)
    rt.close()
