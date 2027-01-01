"""Regression coverage for scheduler boundaries and versioned routine operations."""
from sqlalchemy import select

from app import models as m
from app.scheduler.builder import build_problem, current_session
from app.scheduler.problem import Group, Placement
from app.scheduler.solver import ModelBuilder, solve
from app.scheduler.validator import ckey, validate
from app.services import routines as rs
from app.services.views import routine_detail


def test_invalid_calendar_and_request_scope(client, admin):
    for data in [
        {"day_start": ""}, {"day_end": ""}, {"day_start": "16:55"},
        {"breaks": [{"start": "", "end": "12:00"}]},
        {"breaks": [{"start": "10:00", "end": "12:00", "days": [8]}]},
    ]:
        res = client.post("/api/academic-sessions", json={"name": "Invalid", **data}, headers=admin)
        assert res.status_code == 422, res.text
    for data in [{"batch_ids": []}, {"batch_ids": [1, 999999]}, {"strategies": []}]:
        res = client.post("/api/routines/generate", json=data, headers=admin)
        assert res.status_code == 422, res.text
    res = client.post("/api/assistant/chat", headers=admin, json={"message": "List rules", "routine_id": 999999})
    assert res.status_code == 404


def test_complete_slots_only(db):
    sess = current_session(db)
    sess.day_start = "08:00"
    sess.slot_minutes = 30
    ca = db.scalar(select(m.CourseAssignment))
    f = db.get(m.Faculty, ca.faculty_id)
    f.max_hours_per_day = 1.4
    f.max_hours_per_week = 3.4
    db.query(m.FacultyAvailability).filter_by(faculty_id=f.id).delete()
    for start, end in [("08:10", "08:40"), ("08:40", "09:20")]:
        db.add(m.FacultyAvailability(faculty_id=f.id, day=0, kind="available", start_time=start, end_time=end))
    db.add(m.SchedulingConstraint(ctype="batch_no_class_before", params={"batch_id": ca.batch_id, "time": "08:40"}))
    db.flush()
    p = build_problem(db, sess)
    info = p.faculty[f.id]
    assert info.allowed == {0: {1}}
    assert (info.max_day_slots, info.max_week_slots) == (2, 6)
    assert any((0, 1) in group.forbidden.get((ca.id, 0), set()) for group in p.groups if group.kind == "BATCH_TIME_RESTRICTION")


def test_intersecting_room_closures_and_invalid_fixed_slot(db):
    batch = db.scalar(select(m.Batch))
    p = build_problem(db, current_session(db), [batch.id])
    rid = next(iter(p.rooms))
    day = p.grid.working_days[0]
    for i in range(2):
        p.groups.append(Group(f"closed{i}", "ROOM_UNAVAILABLE", "Closed", "Open", room_blocks=[(rid, day, {i, i+1})]))
    for assumptions in [set(), {"closed0", "closed1"}]:
        builder = ModelBuilder(p, optimize=False, assumption_groups=assumptions)
        builder.build()
        result = builder.solve()
        assert result.ok
        assert not validate(p, result.placements)
    s = p.sessions[0]
    invalid = Placement(s.ca_id, s.index, day, p.grid.slots_per_day, s.length, rid)
    assert not solve(p, fixed={s.key: invalid}).ok


def test_version_scope_and_force_edit_guards(db, client, admin):
    b1, b2 = list(db.scalars(select(m.Batch).order_by(m.Batch.id)))[:2]
    result = rs.generate_options(db, user_id=None, batch_ids=[b1.id], strategies=["balanced", "balanced"])
    assert len(result["options"]) == 1
    routine = db.get(m.GeneratedRoutine, result["options"][0]["routine_id"])
    old = rs.latest_version(routine)
    rs.publish(db, routine, user_id=None)
    cls = old.classes[0]
    for bad in [{"day": 7}, {"start_slot": -1}, {"start_slot": 1000}, {"room_id": 999999}]:
        res = client.post(f"/api/routines/{routine.id}/edit", headers=admin,
                          json={"class_id": cls.id, "force": True, **bad})
        assert res.status_code == 422, res.text
    assert rs.regenerate(db, routine, user_id=None, add_batch_ids=[b2.id])["ok"]
    assert set(routine.batch_ids) == {b1.id, b2.id}
    assert not any(c.locked for c in rs.latest_version(routine).classes)
    assert routine_detail(db, routine, old)["routine"]["batch_ids"] == [b1.id]
    published = client.get("/api/routines/published", headers=admin).json()
    assert published["routine"]["batch_ids"] == [b1.id]
    assert rs.restore_version(db, routine, old, user_id=None)["is_valid"]
    assert routine.batch_ids == [b1.id]


def test_workload_conflicts_identify_the_classes(db):
    p = build_problem(db, current_session(db))
    s = p.sessions[0]
    p.faculty[s.faculty_id].max_week_slots = 0
    p.groups.append(Group("test", "BATCH_DAILY_LIMIT", "Cap", "Raise", batch_daily_cap=(s.batch_id, 0)))
    pl = Placement(s.ca_id, s.index, p.grid.working_days[0], 0, s.length, next(iter(p.rooms)))
    conflicts = {c.type: c for c in validate(p, [pl])}
    for kind in ["BATCH_DAILY_LIMIT", "FACULTY_WEEKLY_LIMIT"]:
        assert ckey(s.key) in conflicts[kind].classes


def test_draft_exports_and_stale_calendar(db):
    import io

    import pytest
    from openpyxl import load_workbook

    from app.services import exporting

    batch = db.scalar(select(m.Batch))
    result = rs.generate_options(db, user_id=None, batch_ids=[batch.id], strategies=["balanced"])
    routine = db.get(m.GeneratedRoutine, result["options"][0]["routine_id"])
    old = rs.latest_version(routine)
    a, b = old.classes[:2]
    course = db.get(m.CourseAssignment, a.course_assignment_id).course
    course.name = "=Research & <b>design"
    db.flush()
    rs.apply_edit(db, routine, old, b.id, day=a.day, start_slot=a.start_slot + 1,
                  user_id=None, force=True)
    draft = rs.latest_version(routine)
    assert not draft.is_valid
    assert exporting.export_pdf(db, routine, draft).startswith(b"%PDF")
    xlsx = exporting.export_xlsx(db, routine, draft)
    with io.BytesIO(xlsx) as stream:
        book = load_workbook(stream)
        names = [row[6] for row in book["Master"].iter_rows() if row[6].value == course.name]
        assert names and all(cell.data_type == "s" for cell in names)
    assert len(exporting.xlsx_to_bundle(xlsx)["classes"]) == len(draft.classes)
    rs.restore_version(db, routine, old, user_id=None)
    current_session(db).day_start = "08:00"
    db.commit()
    assert "STALE_CLASS" in {c["type"] for c in rs.revalidate(db, routine)["conflicts"]}
    with pytest.raises(rs.RoutineError) as exc:
        rs.publish(db, routine, user_id=None)
    assert exc.value.status == 409


def test_migrate_version_scope_twice():
    from sqlalchemy import inspect, text

    from app.db import _migrate, make_engine

    engine = make_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE routine_versions (id INTEGER PRIMARY KEY)"))
        conn.execute(text("INSERT INTO routine_versions (id) VALUES (42)"))
    _migrate(engine)
    _migrate(engine)
    assert "batch_ids" in {column["name"] for column in inspect(engine).get_columns("routine_versions")}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT id, batch_ids FROM routine_versions")).one() == (42, None)
    engine.dispose()


def test_assistant_invalid_actions_do_not_create_rules(db):
    import pytest

    from app.services.assistant import Assistant, parse_time

    assert parse_time("05:30") == "05:30"
    assert parse_time("18 PM") is None
    assistant = Assistant(db, None)
    before = db.query(m.SchedulingConstraint).count()
    for action in [
        {"type": "add_break", "start": "23:45", "duration_minutes": 60},
        {"type": "move_class", "batches": ["9999"], "course": "CSE 403", "day": "Monday"},
        {"type": "add_constraint", "constraint_kind": "room_unavailable", "room": "403", "start": "30:00"},
    ]:
        with pytest.raises(rs.RoutineError):
            assistant._dispatch(action)
    db.flush()
    assert db.query(m.SchedulingConstraint).count() == before


def test_accounts_and_history(client, admin):
    body = {"email": "new@routine.local", "full_name": "New Viewer", "password": "DemoOnly123"}
    user = client.post("/api/users", json=body, headers=admin)
    assert user.status_code == 201
    assert "password" not in user.json() and "password_hash" not in user.json()
    url = f"/api/users/{user.json()['id']}"
    assert client.post("/api/users", json=body, headers=admin).status_code == 409
    login = client.post("/api/auth/login", data={"username": body["email"], "password": body["password"]})
    headers = {"Authorization": "Bearer " + login.json()["access_token"]}
    assert client.get("/api/auth/me", headers=headers).json()["role"] == "viewer"
    assert client.post("/api/assistant/chat", headers=headers, json={"message": "List rules"}).status_code == 403
    updated = client.put(url, json={**user.json(), "role": "committee"}, headers=admin)
    assert updated.status_code == 200
    for message in ["List rules", "Explain conflicts"]:
        assert client.post("/api/assistant/chat", headers=headers, json={"message": message}).status_code == 200
    history = client.get("/api/assistant/history?limit=2", headers=headers).json()
    assert [row["role"] for row in history] == ["user", "assistant"]
    assert history[0]["content"] == "Explain conflicts"
    assert client.get("/api/assistant/history?limit=-1", headers=headers).status_code == 422
    assert client.get("/api/assistant/history", headers=admin).json() == []
    assert client.delete(url, headers=admin).status_code == 204
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_dashboard_comparison_and_publication(client, admin):
    assert client.get("/api/health").json()["status"] == "ok"
    config = client.get("/api/config", headers=admin).json()
    dashboard = client.get("/api/dashboard", headers=admin).json()
    assert config["academic_session"]["id"] == dashboard["academic_session"]["id"]
    assert dashboard["published"] is None
    assert client.get("/api/routines/published", headers=admin).json() is None
    batch = client.get("/api/batches", headers=admin).json()[0]
    result = client.post("/api/routines/generate", headers=admin, json={
        "batch_ids": [batch["id"]], "strategies": ["max_room_util", "balanced"],
    }).json()
    assert [o["strategy"] for o in result["options"]] == ["max_room_util", "balanced"]
    a, b = [o["routine_id"] for o in result["options"]]
    for query in [f"ids={a},{b}", "run_key=" + result["run_key"]]:
        response = client.get("/api/routines/compare?" + query, headers=admin)
        assert [o["routine_id"] for o in response.json()] == [a, b]
    for rid in (a, b):
        assert client.post(f"/api/routines/{rid}/publish", json={}, headers=admin).status_code == 200
        assert client.get("/api/dashboard", headers=admin).json()["published"]["routine_id"] == rid
        assert client.delete(f"/api/routines/{rid}", headers=admin).status_code == 409
    assert client.delete(f"/api/routines/{a}", headers=admin).status_code == 204
    assert client.get("/api/routines/published", headers=admin).json()["routine_id"] == b
