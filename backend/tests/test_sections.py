"""Batch sections: per-section student counts, per-section and merged-section classes."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app import models as m
from app.scheduler.builder import build_problem, current_session
from app.scheduler.problem import Placement
from app.scheduler.solver import solve
from app.scheduler.validator import validate
from app.services import exporting as ex
from app.services import routines as rs


def _id(client, admin, path, **match):
    for row in client.get(f"/api/{path}", headers=admin).json():
        if all(row.get(k) == v for k, v in match.items()):
            return row["id"]
    raise AssertionError(f"{path} {match} not found")


def _ca(client, admin, batch_id, course_code):
    course = _id(client, admin, "courses", code=course_code)
    return next(r for r in client.get("/api/course-assignments", headers=admin).json() if r["batch_id"] == batch_id and r["course_id"] == course)


@pytest.fixture()
def sectioned(client, admin):
    """Batch 884 split into sections A (30) and B (30): its two labs are taught per section
    (the only Physics Lab seats 50), its theory classes stay whole-batch (A+B merged, 60)."""
    bid = _id(client, admin, "batches", code="884")
    a = client.post("/api/sections", json={"batch_id": bid, "name": "A", "student_count": 30}, headers=admin)
    b = client.post("/api/sections", json={"batch_id": bid, "name": "B", "student_count": 30}, headers=admin)
    assert a.status_code == 201 and b.status_code == 201, (a.text, b.text)
    a, b = a.json()["id"], b.json()["id"]
    for code in ("PHY 202", "CSE 203"):
        ca = _ca(client, admin, bid, code)
        r = client.put(f"/api/course-assignments/{ca['id']}", json={**ca, "section_ids": [a]}, headers=admin)
        assert r.status_code == 200, r.text
        r = client.post("/api/course-assignments", json={**{k: v for k, v in ca.items() if k != "id"}, "section_ids": [b]}, headers=admin)
        assert r.status_code == 201, r.text
    return {"batch": bid, "A": a, "B": b}


def test_batch_total_follows_sections(client, admin, sectioned):
    batch = client.get(f"/api/batches/{sectioned['batch']}", headers=admin).json()
    assert batch["student_count"] == 60
    r = client.put(f"/api/sections/{sectioned['A']}", json={"batch_id": sectioned["batch"], "name": "A", "student_count": 35}, headers=admin)
    assert r.status_code == 200
    assert client.get(f"/api/batches/{sectioned['batch']}", headers=admin).json()["student_count"] == 65


def test_assignment_rules(client, admin, sectioned):
    bid = sectioned["batch"]
    ca = _ca(client, admin, bid, "PHY 202")
    body = {k: v for k, v in ca.items() if k != "id"}
    # section A already takes PHY 202
    r = client.post("/api/course-assignments", json={**body, "section_ids": [sectioned["A"]]}, headers=admin)
    assert r.status_code == 409 and "already assigned" in r.text
    # whole batch overlaps both sections
    assert client.post("/api/course-assignments", json={**body, "section_ids": None}, headers=admin).status_code == 409
    # a section of another batch is rejected
    other = client.post("/api/sections", json={"batch_id": _id(client, admin, "batches", code="883"), "name": "A", "student_count": 20}, headers=admin).json()
    assert client.put(f"/api/course-assignments/{ca['id']}", json={**ca, "section_ids": [other["id"]]}, headers=admin).status_code == 422
    # a section in use cannot be deleted; an unused one can
    assert client.delete(f"/api/sections/{sectioned['A']}", headers=admin).status_code == 409
    assert client.delete(f"/api/sections/{other['id']}", headers=admin).status_code == 204


def test_generate_with_sections_and_merged_classes(db, client, admin, sectioned):
    out = client.post("/api/routines/generate", json={"time_limit": 5, "strategies": ["balanced"]}, headers=admin).json()
    assert out["feasible"], out["diagnostics"]
    detail = client.get(f"/api/routines/{out['options'][0]['routine_id']}", headers=admin).json()
    assert detail["version"]["is_valid"], detail["version"]["conflicts"]
    mine = [c for c in detail["classes"] if c["batch_id"] == sectioned["batch"]]
    labs = [c for c in mine if c["course_type"] == "Lab"]
    theory = [c for c in mine if c["course_type"] == "Theory"]
    assert {c["section_label"] for c in labs} == {"A", "B"} and all(c["student_count"] == 30 for c in labs)
    assert all(c["is_merged"] and c["section_label"] == "" and c["student_count"] == 60 for c in theory)
    # a merged class never overlaps any class of either section; rooms seat the whole merged group
    for c in theory:
        assert next(r for r in client.get("/api/rooms", headers=admin).json() if r["id"] == c["room_id"])["capacity"] >= 60
        for o in labs:
            if o["day"] == c["day"]:
                assert o["start_slot"] + o["num_slots"] <= c["start_slot"] or c["start_slot"] + c["num_slots"] <= o["start_slot"]
    # the batch view has one timetable per section, each holding the merged classes too
    groups = [g for g in ex.student_groups(detail) if g["batch_id"] == sectioned["batch"]]
    assert [g["title"] for g in groups] == ["Batch 884 – Section A", "Batch 884 – Section B"]
    for g in groups:
        assert {c["course_type"] for c in g["classes"]} == {"Lab", "Theory"}


def test_sections_may_run_in_parallel_but_merged_may_not(db, client, admin, sectioned):
    p = build_problem(db, current_session(db))
    res = solve(p, "balanced")
    assert res.ok
    sess = {s.key: s for s in p.sessions}
    lab_a = next(s for s in p.sessions if s.course_code == "CSE 203" and s.section_label == "A")
    lab_b = next(s for s in p.sessions if s.course_code == "CSE 203" and s.section_label == "B")
    theory = next(s for s in p.sessions if s.batch_id == sectioned["batch"] and s.course_type == "Theory")
    rooms = [r.id for r in p.rooms.values() if r.type_name == "Computer Lab"]
    # keep every other batch's classes; drop batch 884's so only the classes under test meet
    base = [x for x in res.placements if sess[x.key].batch_id != sectioned["batch"]]
    day, start = 3, 0  # Thursday first period
    a = Placement(lab_a.ca_id, lab_a.index, day, start, lab_a.length, rooms[0])
    b = Placement(lab_b.ca_id, lab_b.index, day, start, lab_b.length, rooms[1])
    # A and B in different labs at the same time: not a student clash
    assert "BATCH_OVERLAP" not in {c.type for c in validate(p, base + [a, b])}
    # a merged (whole-batch) class at the same time clashes with both sections
    room_403 = next(r.id for r in p.rooms.values() if r.number == "403")
    t = Placement(theory.ca_id, theory.index, day, start, theory.length, room_403)
    hits = [c for c in validate(p, base + [a, b, t]) if c.type == "BATCH_OVERLAP" and f"{theory.ca_id}:{theory.index}" in c.classes]
    assert len(hits) == 2 and {"Section A" in c.message or "Section B" in c.message for c in hits} == {True}
    # the merged class needs seats for both sections
    room_402 = next(r.id for r in p.rooms.values() if r.number == "402")
    small = Placement(theory.ca_id, theory.index, t.day, t.start, t.length, room_402)
    assert "ROOM_CAPACITY" in {c.type for c in validate(p, base + [small])}
    assert sess[theory.key].size == 60


def test_export_import_keeps_sections(db, client, admin, sectioned):
    out = rs.generate_options(db, user_id=None, strategies=["balanced"])
    assert out["feasible"]
    r = db.get(m.GeneratedRoutine, out["options"][0]["routine_id"])
    v = rs.latest_version(r)
    bundle = ex.export_bundle(db, r, v)
    assert {row["section"] for row in bundle["classes"] if row["batch"] == "884"} == {"", "A", "B"}
    res = ex.import_bundle(db, bundle, user_id=None)
    assert res["imported"] == len(bundle["classes"]) and not res["errors"]
    assert res["routine"]["is_valid"]
    xbundle = ex.xlsx_to_bundle(ex.export_xlsx(db, r, v))
    assert {row["section"] for row in xbundle["classes"] if row["batch"] == "884"} == {"", "A", "B"}
    assert ex.export_pdf(db, r, v, "batch")[:5] == b"%PDF-"


def test_migrates_old_course_assignments_table(tmp_path):
    """A database from before sections (unique course+batch, no section_ids) is upgraded in place."""
    from sqlalchemy import create_engine, inspect, text

    from app.db import _migrate

    eng = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE courses (id INTEGER PRIMARY KEY)"))
        c.execute(text("CREATE TABLE batches (id INTEGER PRIMARY KEY)"))
        c.execute(text("CREATE TABLE faculty (id INTEGER PRIMARY KEY)"))
        c.execute(text(
            "CREATE TABLE course_assignments (id INTEGER PRIMARY KEY, course_id INTEGER REFERENCES courses(id), "
            "batch_id INTEGER REFERENCES batches(id), faculty_id INTEGER REFERENCES faculty(id), sessions_per_week INTEGER, "
            "session_minutes INTEGER, preferred_days JSON, preferred_start VARCHAR(5), preferred_end VARCHAR(5), UNIQUE (course_id, batch_id))"
        ))
        c.execute(text("CREATE TABLE scheduled_classes (id INTEGER PRIMARY KEY, course_assignment_id INTEGER REFERENCES course_assignments(id))"))
        c.execute(text("INSERT INTO courses VALUES (1)"))
        c.execute(text("INSERT INTO batches VALUES (1)"))
        c.execute(text("INSERT INTO faculty VALUES (1)"))
        c.execute(text("INSERT INTO course_assignments (id, course_id, batch_id, faculty_id) VALUES (7, 1, 1, 1)"))
        c.execute(text("INSERT INTO scheduled_classes VALUES (1, 7)"))
    _migrate(eng)
    _migrate(eng)  # idempotent
    insp = inspect(eng)
    assert "section_ids" in {c["name"] for c in insp.get_columns("course_assignments")}
    assert not insp.get_unique_constraints("course_assignments")
    assert insp.get_foreign_keys("scheduled_classes")[0]["referred_table"] == "course_assignments"
    with eng.begin() as c:
        assert c.execute(text("SELECT id FROM course_assignments")).scalar() == 7
        c.execute(text("INSERT INTO course_assignments (course_id, batch_id, faculty_id, section_ids) VALUES (1, 1, 1, '[2]')"))
