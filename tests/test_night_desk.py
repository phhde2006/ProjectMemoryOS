"""夜间工作台的单条操作、项目只读查询与原生显示偏好回归。"""

from uuid import uuid4

import pytest

from app.core.models import AssetType, ProjectStatus
from app.desktop.night_preferences import read_preferences, set_preference
from app.workbench.api import Host


@pytest.fixture
def desktop(runtime):
    host=Host(runtime,debug_errors=True)
    assert host.call("open_session",body={"protocol":1,"build":"night-qa"})["status"]==200
    return host


def ok(host,op,**args):
    result=host.call(op,**args)
    assert result["status"] in (200,201,202), (op,result)
    return result["data"]


def test_preferences_do_not_store_text_or_private_state(tmp_path):
    assert read_preferences(tmp_path)=={"skip_splash":False,"simple":False}
    target=tmp_path/"desktop_preferences.json"
    target.write_text('{"simple":1,"skip_splash":"true","draft":"sensitive"}',encoding="utf8")
    assert read_preferences(tmp_path)=={"skip_splash":False,"simple":False}
    set_preference(tmp_path,"skip_splash",True)
    set_preference(tmp_path,"simple",True)
    assert read_preferences(tmp_path)=={"skip_splash":True,"simple":True}
    assert "draft" not in target.read_text(encoding="utf8")
    with pytest.raises(ValueError):
        set_preference(tmp_path,"draft",True)


def test_project_index_and_recent_do_not_confuse_their_totals(desktop,runtime):
    for i in range(22):
        runtime.projects.create_project(name=f"观察 {i}",project_type="独立竞赛")
    retired=runtime.projects.create_project(name="停用项")
    runtime.projects.update_project(retired.id,status=ProjectStatus.DEPRECATED)
    book=ok(desktop,"directory")
    assert len(book["items"])==20 and book["total"]==22 and book["counts"]["deprecated"]==1
    assert len(ok(desktop,"directory",q={"page":2})["items"])==2
    assert ok(desktop,"directory",q={"project_type":"独立竞赛","status":"paused"})["total"]==0
    assert ok(desktop,"directory",q={"status":"deprecated"})["items"][0]["id"]==retired.id
    home=ok(desktop,"orrery")
    assert len(home["recent_work"])==4 and home["project_total"]==22
    assert home["recent_work"][0]["project_type"]=="独立竞赛"


def test_project_one_receipt_and_revision_conflict(desktop,runtime):
    body={"name":"观测手册","progress_summary":"校对第一稿","plan_summary":"补图","project_type":"团队项目"}
    p=ok(desktop,"create_project",body=body)
    path={"project_id":p["id"]}
    runtime.memories.create_memory(content="气温保留一位小数",category="preferences",tags=[body["name"]])
    key=str(uuid4())
    kw=dict(rev=p["rev"],path=path,body={"plan_summary":"编排第二页"},requestId=key)
    updated=ok(desktop,"edit_project",**kw)
    assert updated["progress_summary"]==body["progress_summary"]
    assert len(updated["memories"])==1 and updated["timeline"][0]["changes"]==[
        {"before":"补图","after":"编排第二页","field":"plan_summary"}]
    assert ok(desktop,"edit_project",**kw)["rev"]==updated["rev"]
    assert ok(desktop,"receipt",path={"request_id":key})["state"]=="committed"
    assert desktop.call("edit_project",rev=p["rev"],path=path,body={"plan_summary":"抢先覆盖"})["status"]==412
    assert runtime.projects.get_project(p["id"]).plan_summary=="编排第二页"
    assert not runtime.db.query_one("SELECT 1 FROM audit_logs WHERE instr(details,'编排第二页')")
    desktop.revoke()
    assert not desktop.state.cache


def test_project_remove_requires_inactive_consent_and_keeps_assets(desktop,runtime):
    p=ok(desktop,"create_project",body={"name":"临时条目"})
    path={"project_id":p["id"]}
    assert desktop.call("delete_project",path=path,rev=p["rev"],approved=True)["status"]==409
    file=runtime.assets.import_bytes(b"temporary",name="note.txt",asset_type=AssetType.SOURCE_CODE,project_id=p["id"])
    member=runtime.people.create_person(name="山雀",related_project_ids=[p["id"]])
    older=ok(desktop,"edit_project",path=path,body={"status":"deprecated"},rev=p["rev"])
    assert desktop.call("delete_project",path=path,rev=older["rev"])["status"]==403
    assert desktop.call("delete_project",path=path,rev=p["rev"],approved=True)["status"]==412
    ok(desktop,"delete_project",path=path,rev=older["rev"],approved=True)
    assert not runtime.projects.get_project(p["id"])
    assert not runtime.people.get_person(member.id).related_project_ids
    assert runtime.db.query_one("SELECT count(*) n FROM assets WHERE project_id IS NULL AND name='note.txt'")["n"]==1
    assert not runtime.db.query_one("SELECT 1 FROM projects_fts WHERE project_id=?",(p["id"],))
    assert not runtime.db.query_all("PRAGMA foreign_key_check")


def test_local_review_is_per_revision_and_does_not_grant_grade_a(desktop,runtime):
    m=ok(desktop,"add_memory",body={"title":"色标","content":"蓝色","category":"preferences"})
    path={"memory_id":m["id"]}
    assert ok(desktop,"memory_counts")["unverified"]==1
    b={"action":"check","reason":"本人逐条核对"}
    out=ok(desktop,"review_memory",path=path,body=b,rev=m["rev"])
    assert out["grade"]=="D" and ok(desktop,"memory_counts")["unverified"]==0
    assert ok(desktop,"memory",path=path)["reviewed"]
    assert not ok(desktop,"memories",q={"needs_verification":True})["items"]
    assert desktop.call("review_memory",path=path,body=b,rev=m["rev"])["status"]==412
    edited=ok(desktop,"edit_memory",path=path,body={"content":"浅蓝","reason":"补充描述"},rev=out["rev"])
    assert ok(desktop,"memory_counts")["unverified"]==1
    confirm={"intent":"confirm_this_memory","reason":"本人核实原文"}
    assert desktop.call("confirm_memory",path=path,body=confirm,rev=edited["rev"])["status"]==403
    confirmed=ok(desktop,"confirm_memory",path=path,body=confirm,rev=edited["rev"],approved=True)
    assert confirmed["grade"]=="A"
    assert desktop.call("review_memory",path=path,body=b,rev=confirmed["rev"])["status"]==403
    again=ok(desktop,"confirm_memory",path=path,body=confirm,rev=confirmed["rev"],approved=True)
    assert again["grade"]=="A" and again["rev"]>confirmed["rev"]
    pending=ok(desktop,"edit_memory",path=path,body={"content":"深蓝","reason":"对照原稿"},rev=again["rev"])
    route={"approval_id":pending["approval_id"]}
    assert ok(desktop,"memory_counts")=={"unverified":0,"approvals":1}
    before=ok(desktop,"approval",path=route)
    assert before["reason"]=="对照原稿" and before["target_title"]=="色标"
    annotated=ok(desktop,"supplement",path=route,rev=before["rev"],body={"note":"请附页码"})
    assert annotated["status"]=="pending" and annotated["decision_note"]=="请附页码"
    assert ok(desktop,"memory",path=path)["content"]=="浅蓝"
    ok(desktop,"decide",path=route,body={"decision":"approved"},approved=True,rev=annotated["rev"])
    assert ok(desktop,"memory_counts")["approvals"]==0
    assert ok(desktop,"memory",path=path)["content"]=="深蓝"
