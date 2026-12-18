"""人际关系表（Personal CRM）端到端测试。

覆盖：
1. PeopleManager CRUD、中文圈子解析、亲密度校验、敏感密钥拦截、软归档/恢复。
2. 中文无空格子串与多词组合检索（喜好/雷区/特点/工作偏好/单位）。
3. 互动记录时间线与 last_contact_date 自动刷新。
4. Obsidian Vault `04-People/` 导出（含 aliases 防幽灵节点、项目/记忆双链、互动时间线）及 `星团-人际关系网.md`。
5. MCP 5 工具（people_search / people_read / people_create / people_update / people_add_interaction）与权限拦截。
6. PySide6 `PeopleView` 离屏渲染、检索与详情切换。
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from app.core.container import MemoryOSRuntime
from app.core.exceptions import PermissionDeniedError, SecurityPolicyError, ValidationError
from app.desktop.main_window import ProjectMemoryMainWindow
from app.desktop.service_bridge import DesktopServiceBridge
from app.desktop.views.people import PeopleView
from app.mcp.permissions import MCPPermissionLevel
from app.mcp.tools import PMOSMCPTools
from app.memory.people_manager import PersonStatus, RelationshipType


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_people_manager_crud_search_and_security(runtime: MemoryOSRuntime) -> None:
    proj = runtime.projects.create_project(name="数模国赛项目", project_type="academic")

    # 1. 空姓名校验
    with pytest.raises(ValidationError):
        runtime.people.create_person(name="   ")

    # 2. 明文密钥拦截
    with pytest.raises(SecurityPolicyError):
        runtime.people.create_person(name="测试", contact_info="sk-proj-" "1234567890abcdefghijklmnop")

    # 3. 正常创建（支持中文圈子名）
    p1 = runtime.people.create_person(
        name="林晨",
        nickname="晨哥",
        organization="计算机学院",
        role="算法队友",
        relationship="数模竞赛搭档",
        relationship_type="同学",
        closeness=5,
        how_met="2026 数模宣讲会",
        first_met_date="2026-04-12",
        birthday="08-19",
        likes="喝无糖乌龙、打羽毛球、硬科幻电影",
        dislikes="不吃香菜、讨厌临时改需求",
        traits="慢热但极其靠谱、逻辑清晰",
        work_preferences="喜欢先说结论再展开，习惯提前一天对齐截止时间",
        communication_style="直来直去，文字比语音更高效",
        tags=["数模", "靠谱"],
        related_project_ids=[proj.id],
    )
    assert p1.relationship_type == RelationshipType.CLASSMATE
    assert p1.display_name == "林晨（晨哥）"
    assert p1.closeness == 5

    # 4. 中文无空格子串与多词组合检索
    assert len(runtime.people.search_people("无糖乌龙")) == 1
    assert len(runtime.people.search_people("先说结论")) == 1
    assert len(runtime.people.search_people("香菜")) == 1
    assert len(runtime.people.search_people("晨哥")) == 1
    assert len(runtime.people.search_people("数模 靠谱")) == 1
    assert len(runtime.people.search_people("不存在的关键词")) == 0

    # 5. 更新与软归档/恢复
    updated = runtime.people.update_person(p1.id, likes="无糖乌龙、冰美式、羽毛球")
    assert "冰美式" in updated.likes
    assert len(runtime.people.search_people("冰美式")) == 1

    archived = runtime.people.archive_person(p1.id, archived=True)
    assert archived.status == PersonStatus.ARCHIVED
    assert runtime.people.list_people(include_archived=False) == []
    assert len(runtime.people.list_people(include_archived=True)) == 1

    restored = runtime.people.archive_person(p1.id, archived=False)
    assert restored.status == PersonStatus.ACTIVE

    # 6. 互动记录与 last_contact_date 自动刷新
    it1 = runtime.people.add_interaction(
        person_id=p1.id,
        interaction_date="2026-12-10",
        channel="一起吃饭 / 咖啡",
        summary="复盘了国赛论文排版，他提到最近在看《三体》广播剧。",
        follow_up="把 LaTeX 模板发他一份",
    )
    it2 = runtime.people.add_interaction(
        person_id=p1.id,
        interaction_date="2026-12-18",
        channel="微信 / 聊天",
        summary="约好周末一起打球。",
    )
    assert len(runtime.people.list_interactions(p1.id)) == 2
    reloaded = runtime.people.get_person(p1.id)
    assert reloaded is not None and reloaded.last_contact_date == "2026-12-18"

    stats = runtime.people.get_stats()
    assert stats["total_active"] == 1
    assert stats["core_circle"] == 1
    assert stats["total_interactions"] == 2

    # 7. 删除单条误录互动
    assert runtime.people.delete_interaction(it1.id) is True
    assert len(runtime.people.list_interactions(p1.id)) == 1
    assert runtime.people.list_interactions(p1.id)[0].id == it2.id


def test_people_vault_sync_and_mcp_tools(runtime: MemoryOSRuntime) -> None:
    proj = runtime.projects.create_project(name="AI视觉工作流", project_type="software")

    # 只读权限 MCP 应拦截写入
    ro_tools = PMOSMCPTools(runtime, permission_level=MCPPermissionLevel.READ)
    with pytest.raises(PermissionDeniedError):
        ro_tools.people_create(name="越权测试")

    rw_tools = PMOSMCPTools(runtime, permission_level=MCPPermissionLevel.METADATA_UPDATE)
    created = rw_tools.people_create(
        name="周然",
        nickname="然姐",
        relationship_type="industry",
        closeness=4,
        organization="某独立设计工作室",
        role="视觉总监",
        likes="手冲耶加雪菲、极简瑞士排版",
        work_preferences="看方案先看缩略图再聊细节",
        related_project_ids=[proj.id],
    )
    pid = created["id"]
    assert created["vault_note_path"].startswith("04-People/")

    rw_tools.people_add_interaction(
        person_id=pid,
        interaction_date="2026-12-18",
        channel="开会 / 协作",
        summary="聊了 D1 图标的配色层次。",
        follow_up="下周发 SVG 源文件",
    )

    rw_tools.people_update(person_id=pid, traits="审美敏锐、反馈直接")
    search_res = ro_tools.people_search(query="瑞士排版")
    assert search_res["total_count"] == 1

    read_res = ro_tools.people_read(person_id=pid, include_interactions=True)
    assert read_res["traits"] == "审美敏锐、反馈直接"
    assert len(read_res["interactions"]) == 1

    # 全量 Vault 导出与星团生成
    report = runtime.vault.sync_all_to_vault()
    assert report.exported_people == 1
    note_file = runtime.vault.vault_dir / created["vault_note_path"]
    assert note_file.is_file()
    content = note_file.read_text(encoding="utf-8")
    assert "aliases:" in content
    assert "然姐" in content
    assert "[[AI视觉工作流]]" in content
    assert "手冲耶加雪菲" in content
    assert "下周发 SVG 源文件" in content

    cluster_file = runtime.vault.vault_dir / "07-Relations" / "星团-人际关系网.md"
    assert cluster_file.is_file()
    assert "[[周然]]" in cluster_file.read_text(encoding="utf-8")


def test_people_desktop_view_offscreen(qapp: QApplication, runtime: MemoryOSRuntime) -> None:
    bridge = DesktopServiceBridge(runtime)
    p = bridge.create_person(
        name="陈思",
        relationship_type="mentor",
        closeness=4,
        organization="信息学院",
        role="课程教授",
        likes="干净精简的实验报告",
        work_preferences="发邮件请写清学号与主题",
    )
    bridge.add_person_interaction(
        person_id=p.id,
        interaction_date="2026-12-17",
        channel="课程 / 实验",
        summary="请教了 Wireshark 抓包过滤表达式。",
    )

    window = ProjectMemoryMainWindow(bridge, enable_auto_refresh=False)
    window.show()
    try:
        window.navigate_to("people")
        qapp.processEvents()
        assert not window.error_banner.isVisible()
        view = window.views["people"]
        assert isinstance(view, PeopleView)
        assert view.table.rowCount() == 1
        assert "陈思" in view.lbl_detail_name.text()
        assert "实验报告" in view.browser_profile.toPlainText()
        assert view.inter_table.rowCount() == 1

        # 关键词检索过滤
        view.inp_query.setText("不存在")
        view.refresh_data()
        assert view.table.rowCount() == 0
        view.inp_query.setText("学号")
        view.refresh_data()
        assert view.table.rowCount() == 1
    finally:
        window.close()
