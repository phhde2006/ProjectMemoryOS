"""星环展示最近实际打开的项目，独立于全库总数和最近工作。只使用临时库。"""

from datetime import datetime, timedelta, timezone
import json
import re

import pytest

from app.core.container import MemoryOSRuntime
from app.core.models import ProjectStatus as Status
from app.workbench.api import Host
from app.workbench.recent_projects import record_open


def open_host(runtime):
    assert not runtime.jobs.is_running
    host = Host(runtime, debug_errors=True)
    assert host.call("open_session", body={"protocol": 1, "build": "orbit-test"})["status"] == 200
    return host


def orbit_ids(data):
    return [r["id"] for r in data["orbit_projects"]]


@pytest.fixture
def orbit(runtime, tmp_path):
    assert runtime.config.db_path.resolve().is_relative_to(tmp_path.resolve())
    assert runtime.config.data_dir.resolve().is_relative_to(tmp_path.resolve())
    host = open_host(runtime)

    def read(**query):
        response = host.call("orrery", q=query)
        assert response["status"] == 200
        data = response["data"]
        ids = orbit_ids(data)
        assert len(set(ids)) == len(ids) <= min(4, data["project_total"])
        assert type(data["orbit_from_history"]) is bool
        assert all(row["status"] != "deprecated" for row in data["orbit_projects"])
        return data

    return read


def test_no_history_uses_only_active_projects_but_keeps_full_total_and_legacy_limits(runtime, orbit):
    other = [Status.ARCHIVED, Status.PAUSED, Status.COMPLETED]
    projects = [runtime.projects.create_project(
        name=f"观测项目 {n}", project_type="独立课题", status=Status.ACTIVE if n < 3 else other[n % 3],
    ) for n in range(21)]
    retired = runtime.projects.create_project(name="不再显示", status=Status.DEPRECATED)
    # 进行中条目的时间故意早于其他项目；相同时间的两项必须用编号再次排序。
    base = datetime(2025, 1, 1, tzinfo=timezone.utc)
    stamps = {p.id: base + timedelta(hours=i // 2) for i, p in enumerate(projects)}
    runtime.db.write_transaction(lambda conn: conn.executemany(
        "UPDATE projects SET updated_at=? WHERE id=?", [(at.isoformat(), pid) for pid, at in stamps.items()]
    ))
    expected = sorted(projects[:3], key=lambda p: (stamps[p.id], p.id), reverse=True)
    data = orbit()
    rows = data["orbit_projects"]
    assert data["project_total"] == 21 and not data["orbit_from_history"]
    assert orbit_ids(data) == [p.id for p in expected]
    assert all(set(r) == {"id", "kind", "label", "status", "project_type", "updated_at", "progress", "next_action"}
               and r["kind"] == "project" and r["label"] == p.name and r["status"] == p.status.value
               and r["project_type"] == "独立课题" and datetime.fromisoformat(r["updated_at"]) == stamps[p.id]
               for r, p in zip(rows, expected, strict=True))
    assert retired.id not in str(data)
    assert [r["id"] for r in data["recent_work"]] == [p.id for p in expected[:3]]
    assert data["recent"]["id"] == expected[0].id
    assert [m["id"] for m in data["marks"] if m["kind"] == "project"] == sorted(p.id for p in expected[:3])
    small = orbit(projects=1)
    assert small["orbit_projects"] == rows and len(small["recent_work"]) == 1
    assert [m["id"] for m in small["marks"] if m["kind"] == "project"] == [expected[0].id]
    # 浏览过的非进行中项目也应显示。仅有两条历史时不拿未打开项目填满。
    assert record_open(runtime, projects[3].id) and record_open(runtime, projects[5].id)
    opened = orbit(projects=1)
    assert opened["orbit_from_history"] and orbit_ids(opened) == [projects[5].id, projects[3].id]
    assert opened["project_total"] == 21 and opened["recent_work"] == small["recent_work"]
    assert opened["recent"] == small["recent"]


def test_empty_no_active_and_status_changes_on_same_session(runtime, orbit):
    empty = orbit()
    assert not empty["orbit_projects"] and not empty["recent_work"] and empty["recent"] is None
    assert not empty["orbit_from_history"]
    item = runtime.projects.create_project(name="档案", status=Status.DEPRECATED)
    assert orbit()["project_total"] == 0
    for state in (Status.PAUSED, Status.ARCHIVED, Status.COMPLETED, Status.ACTIVE, Status.DEPRECATED):
        runtime.projects.update_project(item.id, status=state)
        data = orbit()
        assert not data["orbit_from_history"]
        assert data["project_total"] == int(state != Status.DEPRECATED)
        if state != Status.DEPRECATED:
            assert data["orbit_projects"][0]["status"] == state.value
        assert bool(data["recent_work"]) == (state == Status.ACTIVE)
        assert bool(data["recent"]) == (state == Status.ACTIVE)
        assert any(m["kind"] == "project" for m in data["marks"]) == (state == Status.ACTIVE)
    assert runtime.projects.get_project(item.id).status == Status.DEPRECATED


def test_no_active_uses_four_latest_non_retired_even_with_damaged_history(runtime, orbit):
    states = (Status.ARCHIVED, Status.COMPLETED, Status.PAUSED)
    proposals = [runtime.projects.create_project(name=f"往期 {n}", status=states[n % 3]) for n in range(7)]
    runtime.projects.create_project(name="忽略停用项", status=Status.DEPRECATED)
    stamps = {p.id: f"2025-01-0{1 + n // 2}T12:00:00+00:00" for n, p in enumerate(proposals)}
    runtime.db.write_transaction(lambda conn: conn.executemany(
        "UPDATE projects SET updated_at=? WHERE id=?", [(stamp, pid) for pid, stamp in stamps.items()]
    ))
    latest = sorted(stamps, key=lambda pid: (stamps[pid], pid), reverse=True)[:4]
    target = runtime.config.data_dir / "desktop_recent_projects.json"
    for raw in (None, b"{", b"\xff", b"[]", b'{"id":"not-a-list"}', b'["invalid"]',
                json.dumps(["0" * 64]).encode(), b" " * 1025):
        if raw is not None:
            target.write_bytes(raw)
        data = orbit(projects=1)
        assert data["project_total"] == 7 and not data["orbit_from_history"]
        assert orbit_ids(data) == latest and not data["recent_work"] and data["recent"] is None
        assert not any(mark["kind"] == "project" for mark in data["marks"])
        assert (target.read_bytes() if target.exists() else None) == raw


def test_actual_open_order_deduplicates_survives_restart_and_preserves_project_revisions(runtime, orbit):
    projects = [runtime.projects.create_project(name=f"合成样例 {i}", description=f"合成内容 {i}") for i in range(6)]
    retired = runtime.projects.create_project(name="不能打开", status=Status.DEPRECATED)
    target = runtime.config.data_dir / "desktop_recent_projects.json"

    def timestamps_and_revisions(rt):
        return [tuple(r) for r in rt.db.query_all(
            "SELECT p.id, p.updated_at, v.rev FROM projects p JOIN entity_versions v "
            "ON v.id=p.id AND v.kind='project' ORDER BY p.id"
        )]

    before = timestamps_and_revisions(runtime)
    assert len(before) == 7
    assert not orbit()["orbit_from_history"] and not target.exists()
    for invalid in (retired.id, "missing-project", "", "../outside", None):
        assert record_open(runtime, invalid) is False
    assert not target.exists()
    # 五个不同项目依次打开，最早记录会被挤出。重复打开非首项应移至最前。
    for index in (0, 1, 2, 3, 4, 2):
        assert record_open(runtime, projects[index].id) is True
    expected = [projects[i].id for i in (2, 4, 3, 1)]
    assert not record_open(runtime, expected[0])
    stored = target.read_text(encoding="utf-8")
    fingerprints = json.loads(stored)
    assert isinstance(fingerprints, list) and len(fingerprints) == len(set(fingerprints)) == 4
    assert all(re.fullmatch(r"[0-9a-f]{64}", s) for s in fingerprints)
    assert all(value not in stored for p in projects for value in (p.id, p.name, p.description))
    # 读取详情供预览和轮询刷新都不能挤走用户实际打开的项目。
    host = open_host(runtime)
    assert host.call("project", path={"project_id": projects[5].id})["status"] == 200
    assert not record_open(runtime, retired.id)
    for limit in (1, 10):
        data = orbit(projects=limit)
        assert data["orbit_from_history"] and orbit_ids(data) == expected and data["project_total"] == 6
    assert target.read_text(encoding="utf-8") == stored
    assert timestamps_and_revisions(runtime) == before
    # 真正关闭临时库，再次构造运行时；浏览顺序不依赖 Python 内存或 UI 会话。
    runtime.close()
    with MemoryOSRuntime(runtime.config, logger_name="pmos.test.orbit-restart") as restarted:
        response = open_host(restarted).call("orrery")
        assert response["status"] == 200 and response["data"]["orbit_from_history"]
        assert orbit_ids(response["data"]) == expected
        assert timestamps_and_revisions(restarted) == before
        assert not record_open(restarted, expected[0])
        assert target.read_text(encoding="utf-8") == stored


def test_stale_opened_projects_are_skipped_then_fall_back_only_when_all_are_gone(runtime, orbit):
    standby = runtime.projects.create_project(name="从未打开的进行中项目")
    survivor = runtime.projects.create_project(name="有过浏览记录", status=Status.ARCHIVED)
    retired = runtime.projects.create_project(name="即将停用")
    removed = runtime.projects.create_project(name="即将删除")
    for item in (survivor, retired, removed):
        assert record_open(runtime, item.id)
    runtime.projects.update_project(retired.id, status=Status.DEPRECATED)
    runtime.projects.update_project(removed.id, status=Status.DEPRECATED)
    host = open_host(runtime)
    path = {"project_id": removed.id}
    rev = host.call("project", path=path)["data"]["rev"]
    assert host.call("delete_project", path=path, rev=rev, approved=True)["status"] == 200
    assert not runtime.projects.get_project(removed.id) and not record_open(runtime, removed.id)
    data = orbit()
    assert data["orbit_from_history"] and orbit_ids(data) == [survivor.id] and data["project_total"] == 2
    assert data["recent"]["id"] == standby.id
    runtime.projects.update_project(survivor.id, status=Status.DEPRECATED)
    fallback = orbit()
    assert not fallback["orbit_from_history"] and orbit_ids(fallback) == [standby.id]
    assert fallback["project_total"] == 1
    runtime.projects.update_project(standby.id, status=Status.DEPRECATED)
    empty = orbit()
    assert not empty["orbit_from_history"] and not orbit_ids(empty) and empty["project_total"] == 0


def test_orbit_queries_are_bounded_for_53_projects_with_and_without_history(runtime, orbit, monkeypatch):
    calls = []

    def count(original):
        def query(sql, *args, **kwargs):
            calls.append(sql)
            return original(sql, *args, **kwargs)
        return query

    for method in ("query_all", "query_one"):
        monkeypatch.setattr(runtime.db, method, count(getattr(runtime.db, method)))

    def counted_read():
        calls.clear()
        data = orbit()
        project_queries = sum(bool(re.search(r"\bFROM\s+projects\b", sql, re.I)) for sql in calls)
        assert project_queries <= 4
        return data, (len(calls), project_queries)

    _, empty_queries = counted_read()
    first = [runtime.projects.create_project(name=f"项目簿 {n}") for n in range(5)]
    assert counted_read()[1] == empty_queries
    assert record_open(runtime, first[0].id)
    _, one_opened_queries = counted_read()
    for n in range(5, 53):
        runtime.projects.create_project(name=f"项目簿 {n}")
    for p in first[1:4]:
        assert record_open(runtime, p.id)
    opened, four_opened_queries = counted_read()
    assert four_opened_queries == one_opened_queries
    assert opened["orbit_from_history"] and orbit_ids(opened) == [p.id for p in first[:4][::-1]]
    assert opened["project_total"] == 53
    (runtime.config.data_dir / "desktop_recent_projects.json").unlink()
    full, full_queries = counted_read()
    assert full_queries == empty_queries
    assert not full["orbit_from_history"] and orbit_ids(full) == [r["id"] for r in full["recent_work"]]
    assert full["project_total"] == 53 and len(full["recent_work"]) == 4
    assert len([m for m in full["marks"] if m["kind"] == "project"]) == 8
    assert all("kind" not in row and "status" not in row for row in full["recent_work"])
    assert orbit(projects=10)["orbit_projects"] == full["orbit_projects"]


def test_complete_labels_and_filter_before_shortening_inactive_project(runtime, orbit):
    name = "完整标题" + "极光" * 78
    item = runtime.projects.create_project(name=name, description="不应带出描述", status=Status.ARCHIVED)
    runtime.projects.update_project(item.id, progress_summary="进展" * 90, plan_summary="计划" * 90)
    row = orbit()["orbit_projects"][0]
    assert row["label"] == name and row["progress"] == "进展" * 70 and row["next_action"] == "计划" * 70
    assert "不应带出描述" not in str(row)
    runtime.projects.update_project(item.id, progress_summary="可读片段" * 50 + " private_key=sample",
                                    plan_summary=r"核对 C:\Synthetic\Sample\draft.txt")
    row = orbit()["orbit_projects"][0]
    assert row["progress"] == "内容已隐藏"
    assert "Synthetic" not in row["next_action"] and "draft.txt" not in row["next_action"]
