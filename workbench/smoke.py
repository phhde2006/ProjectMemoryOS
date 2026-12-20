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
    project_root=root,
    env={"PMOS_" + k.upper() + "_DIR": str(d / k) for k in ["data", "backups", "logs", "vault"]},
)
assert all(
    x.resolve().is_relative_to(d)
    for x in (cfg.db_path, cfg.vault_dir, cfg.cas_dir, cfg.logs_dir, cfg.backups_dir)
)
rt = MemoryOSRuntime(cfg)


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
    # Count actual ink collisions with other labels or beads, irrespective of stacking order.
    eventually("""(() => {
      const rects = q => Array.from(document.querySelectorAll(q), n => n.getBoundingClientRect());
      const tags = rects('.tag'), dots = rects('.bead');
      const overlaps = (a,b) => a.left<b.right && a.right>b.left && a.top<b.bottom && a.bottom>b.top;
      return tags.length && tags.every((t,i) => !tags.slice(i+1).some(o=>overlaps(t,o))
        && !dots.some(o=>overlaps(t,o))) &&
        rects('.rail .key, .pending button').every(r=>r.top>=0 && r.bottom < document.querySelector('footer').getBoundingClientRect().top+2)
        && document.querySelector('.slip-body').scrollHeight <= document.querySelector('.slip-body').clientHeight+2;
    })()""")


def test_writing():
    find("第一轮纸样")
    btn("续写进展")
    find("上次进展")
    field("plan_summary", "先核对打样，再约时间。")
    eventually("!!document.querySelector('.ink-draft')")
    assert w.pipe.has_draft
    click(".drawer .x")
    find("这份草稿还没保存")
    grab("protect")
    btn("继续编辑")
    assert js('document.querySelector("[name=plan_summary]").value') == "先核对打样，再约时间。"
    click(".drawer .form button.blue")
    find("先核对打样")
    assert not w.pipe.has_draft
    btn("打开项目")
    find("编辑")
    btn("编辑")
    assert js("document.querySelector('[name=technical_notes]').disabled")
    field("description", "一份新简介")
    click(".drawer .form button.blue")
    row = rt.db.query_one("SELECT * FROM projects WHERE name='春季印刷实验'")
    assert row["description"] == "一份新简介" and row["retrospective"] == "保留初版"
    assert row["technical_notes"] == r"D:\Printed\sample.svg" and row["plan_summary"].startswith("先核对")
    click(".drawer .x")
    btn("知识")
    btn("写笔记")
    for key, value in [
        ("title", "试印记录"),
        ("content", "一份新的原稿"),
        ("source_citations", "原稿卷宗"),
    ]:
        field(key, value)
    js("(()=>{const f=document.querySelector('.drawer form');f.requestSubmit();f.requestSubmit()})()")
    eventually(
        "document.querySelectorAll('.drawer').length === 1 && !!document.querySelector('.ruler button')"
    )
    assert not js("!!document.querySelector('.drawer form')")
    assert rt.db.query_one("SELECT COUNT(*) FROM knowledge WHERE title='试印记录'")[0] == 1
    click(".ruler button")
    find("初始创建")
    btn("编辑")
    field("content", "试印修订")
    field("reason", "校正纸张")
    click(".drawer .form button.blue")
    find("V2")
    btn("V1")
    find("一份新的原稿")
    grab("revision")
    click(".drawer .x")
    click(".command")
    fill(".dial input", "春季印刷")
    js("""document.querySelector('.dial input').dispatchEvent(
       new KeyboardEvent('keydown',{key:'Enter',bubbles:true,isComposing:true}))""")
    assert js("!!document.querySelector('.dial')")
    js("""document.querySelector('.dial input').dispatchEvent(
       new KeyboardEvent('keydown',{key:'Enter',bubbles:true}))""")
    eventually("document.querySelector('.drawer h2')?.innerText === '春季印刷实验'")
    click(".drawer .x")


def test_compass():
    for i in range(48):
        rt.people.create_person(name=f"样本{i:02d}", relationship_type="friend", closeness=5)
    btn("人脉")
    eventually("!!document.querySelector('.filter input')")
    fill(".filter input", "样本")
    find("共 48 人")
    grouped = """Array.from(document.querySelectorAll('.compass button'), e=>Number(e.dataset.members))
        .reduce((n,k)=>n+k,0) === 48"""
    eventually(grouped)
    # Enumerate all visible rosters, not just the sum of badge numbers.
    seen = set()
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
    find("这份草稿还没保存")
    btn("放弃改动")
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


def test_scope_and_versions():
    obj = rt.knowledge.create_knowledge(
        title="纸样灯下比色", content="初次比色", source_citations=["打样记录"]
    )
    file = d / "vault" / rt.vault.write_knowledge_note(obj)
    page = file.read_text(encoding="utf8")
    rt.knowledge.update_knowledge(obj.id, content="本机稿，蓝色油墨需要浅一档。")
    file.write_text(page.replace("初次比色", "手稿，保留第一轮的颜色，换成棉纸。"), encoding="utf8")
    assert rt.vault.sync_from_vault().conflicts_detected >= 1
    btn("同步")
    btn("恢复点")
    find("备份收件箱原稿")
    QTimer.singleShot(120, lambda: answer("备份范围"))
    click(".backup-scope [role=switch]")
    eventually(
        "document.querySelector('.backup-scope [role=switch]')?.getAttribute('aria-checked') === 'true'"
    )
    assert rt.backups.include_inbox is True
    btn("镜像分歧")
    eventually("!!document.querySelector('.vault-conflict summary')")
    click(".vault-conflict summary")
    find("本机稿")
    find("手稿，保留")
    QTest.qWait(2600)
    eventually(
        "document.querySelector('.compare').getBoundingClientRect().bottom <= document.querySelector('footer').getBoundingClientRect().top"
    )
    grab("versions")
    QTimer.singleShot(120, lambda: answer("单条裁决"))
    btn("采用 Obsidian 正文")
    for _ in range(50):
        queued = rt.db.query_one(
            "SELECT id FROM jobs WHERE job_type='vault_sync' AND status='pending' ORDER BY created_at DESC"
        )
        if queued:
            break
        QTest.qWait(80)
    assert queued
    assert rt.jobs.run_job_now(queued[0]).status.value == "completed"
    assert rt.knowledge.get_knowledge(obj.id).content.startswith("手稿，保留")
    click(".vault-history summary")
    eventually("!!document.querySelector('.vault-history .line')")
    click(".vault-history .line")
    eventually("document.querySelector('.vault-history .compare')?.innerText.includes('本机稿')")
    assert js("document.querySelector('.vault-history .compare')?.innerText.includes('手稿，保留')")


try:
    print("Synthetic screens:", d, flush=True)
    find("春季印刷实验")
    assert w.profile.isOffTheRecord()
    grab("home")
    compact(1024, 680)
    grab("compact")
    compact(940, 650)
    grab("minimum")
    click(".nudge button")
    w.resize(1440, 900)
    click(".command")
    find("新建项目")
    click(".dial button")
    btn("记忆")
    find("偏爱蓝色")
    click(".folio")
    find("我确认这句话")
    grab("before-stamp")
    QTimer.singleShot(120, answer)
    click(".drawer .key.blue")
    find("我确认过")
    grab("after-stamp")
    assert (
        rt.db.query_one("SELECT count(*) FROM personal_memories WHERE verification_status='user_stated'")[0]
        == 1
    )
    click(".drawer .x")
    btn("灯箱")
    find("纸样")
    for _ in range(100):
        if js("document.querySelectorAll('.plate img').length") == 6:
            break
        QTest.qWait(100)
    assert js("document.querySelectorAll('.plate img').length") == 6
    click(".tile")
    find("复制当前版引用")
    grab("read-asset")
    click(".drawer .x")
    btn("人脉")
    find("翻到背面")
    btn("翻到背面")
    find("互动手账")
    grab("flip")
    btn("知识")
    btn("手稿桌")
    find("在本机整理")
    grab("wiki")
    btn("星仪")
    test_writing()
    btn("星仪")
    click(".pending button")
    find("待核实 · 7")
    assert js("document.querySelectorAll('.folio').length") == 7
    btn("修改审批 · 0")
    find("暂时没有待审批")
    test_compass()
    test_scope_and_versions()
    click("button[aria-label=锁定]")
    find("连接本机")
    assert js("document.querySelectorAll('nav').length") == 0
    assert not w.pipe.host.state.valid
    print("Screenshots and isolated test data:", d)
    print(
        "PASS: 940/1024/1440, rapid search, draft, delta, receipts, knowledge history, "
        "48/48 people, separate queues, single approval, mirror resolution, backup scope, 6/6 thumbnails, lock",
        flush=True,
    )
finally:
    w.pipe.has_draft = False  # No modal on a failed synthetic test.
    w.close()
    QTest.qWait(100)
    rt.close()
