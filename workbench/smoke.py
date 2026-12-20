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
        rt.projects.create_project(
            name=title, description="整理纸样和颜色记录，比较棉纸与象牙白卡在日光下的显色差异。"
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


def answer():
    box = app.activeModalWidget()
    if isinstance(box, QMessageBox):
        assert "A 级" in box.text()
        box.button(QMessageBox.StandardButton.Yes).click()
    else:
        QTimer.singleShot(50, answer)


def grab(key):
    QTest.qWait(230)
    assert w.view.grab().save(str(out / (key + ".png")))


try:
    find("春季印刷实验")
    assert w.profile.isOffTheRecord()
    grab("home")
    w.resize(1024, 680)
    grab("compact")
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
        rt.db.query_one("SELECT count(*) FROM personal_memories WHERE verification_status='user_stated'")[
            0
        ]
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
    click("button[aria-label=锁定]")
    find("连接本机")
    assert js("document.querySelectorAll('nav').length") == 0
    assert not w.pipe.host.state.valid
    print("Screenshots and isolated test data:", d)
    print(
        "PASS: 1024/1440, dial, single native approval, 6/6 thumbnails, asset, flip, inbox, session lock",
        flush=True,
    )
finally:
    w.close()
    QTest.qWait(100)
    rt.close()
