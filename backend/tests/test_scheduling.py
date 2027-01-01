"""Automated verification of the deterministic scheduling engine, API and assistant.

Cases 1-15 map one-to-one to the specification; extra cases cover the assistant, publishing
and RBAC.
"""
from __future__ import annotations

import io
import json

import pytest
from sqlalchemy import select

from app import models as m
from app.scheduler.builder import build_problem, current_session
from app.scheduler.problem import Placement
from app.scheduler.solver import STRATEGIES, solve
from app.scheduler.validator import validate
from app.services import exporting as ex
from app.services import routines as rs
from app.services.assistant import Assistant, Catalog, rule_parse

from .conftest import token

SUN, MON, TUE, WED, THU = 6, 0, 1, 2, 3


# ----------------------------------------------------------------------------- helpers
def problem(db, batch_codes=None):
    ids = None
    if batch_codes:
        ids = [b.id for b in db.scalars(select(m.Batch).where(m.Batch.code.in_(batch_codes)))]
    return build_problem(db, current_session(db), ids)


def ca(db, batch_code, course_code) -> m.CourseAssignment:
    return db.scalar(
        select(m.CourseAssignment)
        .join(m.Batch, m.Batch.id == m.CourseAssignment.batch_id)
        .join(m.Course, m.Course.id == m.CourseAssignment.course_id)
        .where(m.Batch.code == batch_code, m.Course.code == course_code)
    )


def room(db, number) -> m.Room:
    return db.scalar(select(m.Room).where(m.Room.number == number))


def faculty(db, code) -> m.Faculty:
    return db.scalar(select(m.Faculty).where(m.Faculty.code == code))


def types(conflicts) -> set[str]:
    return {c.type for c in conflicts}


@pytest.fixture()
def solved(db):
    p = problem(db)
    # These validator tests need a feasible baseline even on a busy CI host.
    res = solve(p, "balanced", time_limit=8)
    assert res.ok, res.status
    return p, res.placements


def generate_one(db, strategy="balanced"):
    out = rs.generate_options(db, user_id=None, strategies=[strategy])
    assert out["feasible"], out["diagnostics"]
    r = db.get(m.GeneratedRoutine, out["options"][0]["routine_id"])
    return r, rs.latest_version(r)


def p_of(placements, key):
    return next(p for p in placements if p.key == key)


# ============================================================================ 1
def test_01_same_faculty_two_batches_simultaneously(db, solved):
    p, pls = solved
    a = ca(db, "881", "CSE 411")  # Faculty X
    b = ca(db, "882", "CSE 401")  # Faculty X
    assert a.faculty_id == b.faculty_id
    pa = p_of(pls, (a.id, 0))
    clash = [x for x in pls if x.key != (b.id, 0)] + [Placement(b.id, 0, pa.day, pa.start, 3, room(db, "403").id)]
    conflicts = validate(p, clash)
    hit = [c for c in conflicts if c.type == "FACULTY_DOUBLE_BOOKING"]
    assert hit, types(conflicts)
    assert faculty(db, "FX").id in hit[0].faculty_ids
    assert {a.batch_id, b.batch_id} <= set(hit[0].batch_ids)
    # and the solver's own output never double-books anyone
    assert "FACULTY_DOUBLE_BOOKING" not in types(validate(p, pls))


# ============================================================================ 2
def test_02_same_room_two_batches_simultaneously(db, solved):
    p, pls = solved
    a = ca(db, "881", "CSE 412")
    b = ca(db, "883", "CSE 302")
    pa = p_of(pls, (a.id, 0))
    others = [x for x in pls if x.key != (b.id, 0)]
    clash = others + [Placement(b.id, 0, pa.day, pa.start, 3, pa.room_id)]
    hit = [c for c in validate(p, clash) if c.type == "ROOM_DOUBLE_BOOKING"]
    assert hit and pa.room_id in hit[0].room_ids
    assert "ROOM_DOUBLE_BOOKING" not in types(validate(p, pls))


# ============================================================================ 3
def test_03_batch_two_classes_simultaneously(db, solved):
    p, pls = solved
    a = ca(db, "882", "CSE 402")
    b = ca(db, "882", "CSE 403")
    pa = p_of(pls, (a.id, 0))
    clash = [x for x in pls if x.key != (b.id, 0)] + [Placement(b.id, 0, pa.day, pa.start, 3, room(db, "501").id)]
    hit = [c for c in validate(p, clash) if c.type == "BATCH_OVERLAP"]
    assert hit and hit[0].batch_ids == [a.batch_id]
    assert "BATCH_OVERLAP" not in types(validate(p, pls))


# ============================================================================ 4
def test_04_lab_course_in_ordinary_classroom(db, solved):
    p, pls = solved
    lab = ca(db, "882", "CSE 405")
    pl = p_of(pls, (lab.id, 0))
    bad = [x for x in pls if x.key != pl.key] + [Placement(lab.id, 0, pl.day, pl.start, pl.length, room(db, "403").id)]
    hit = [c for c in validate(p, bad) if c.type == "ROOM_TYPE_MISMATCH"]
    assert hit and "Computer Lab" in hit[0].message
    # solver: every lab sits in a room of its required lab type, theory never in a lab
    for x in pls:
        s = p.session(x.key)
        r = p.rooms[x.room_id]
        if s.is_lab:
            assert r.is_lab and r.type_id == s.required_room_type_id
        else:
            assert not r.is_lab


# ============================================================================ 5
def test_05_batch_exceeds_room_capacity(db, solved):
    p, pls = solved
    big = ca(db, "884", "CSE 201")  # 50 students
    pl = p_of(pls, (big.id, 0))
    small = room(db, "404")  # 40 seats
    bad = [x for x in pls if x.key != pl.key] + [Placement(big.id, 0, pl.day, pl.start, pl.length, small.id)]
    hit = [c for c in validate(p, bad) if c.type == "ROOM_CAPACITY"]
    assert hit and "50 students" in hit[0].message and "404" in hit[0].message
    for x in pls:
        assert p.rooms[x.room_id].capacity >= p.batches[p.session(x.key).batch_id].size


# ============================================================================ 6
def test_06_faculty_outside_availability(db, solved):
    p, pls = solved
    se = ca(db, "882", "CSE 404")  # Faculty ZZ: Sun–Tue only
    pl = p_of(pls, (se.id, 0))
    assert pl.day in (SUN, MON, TUE)
    bad = [x for x in pls if x.key != pl.key] + [Placement(se.id, 0, WED, 2, 3, pl.room_id)]
    hit = [c for c in validate(p, bad) if c.type == "FACULTY_UNAVAILABLE"]
    assert hit and "Faculty ZZ" in hit[0].message


# ============================================================================ 7
def test_07_course_missing_weekly_hours(db, solved):
    p, pls = solved
    db_ = ca(db, "882", "CSE 402")
    short = [x for x in pls if x.key != (db_.id, 1)]
    conflicts = validate(p, short)
    wh = [c for c in conflicts if c.type == "WEEKLY_HOURS_MISMATCH"]
    assert wh and "1.5h" in wh[0].message and "requires 3h" in wh[0].message
    assert "UNSCHEDULED" in types(conflicts)
    # every course in the solver output meets its exact weekly hours
    assert not {"WEEKLY_HOURS_MISMATCH", "UNSCHEDULED"} & types(validate(p, pls))
    # Keeping the weekly total cannot compensate for two incorrect meeting lengths.
    p_of(pls, (db_.id, 0)).length -= 1
    p_of(pls, (db_.id, 1)).length += 1
    assert types(validate(p, pls)) >= {"SESSION_DURATION"}


# ============================================================================ 8
def test_08_lab_split_across_non_consecutive_slots(db, solved):
    p, pls = solved
    lab = ca(db, "882", "CSE 405")
    pl = p_of(pls, (lab.id, 0))
    assert pl.length == 6  # 3h lab in one consecutive block of six 30-min slots
    rest = [x for x in pls if x.key != pl.key]
    split = rest + [Placement(lab.id, 0, MON, 0, 3, pl.room_id), Placement(lab.id, 0, WED, 0, 3, pl.room_id)]
    hit = [c for c in validate(p, split) if c.type == "LAB_SPLIT"]
    assert hit and "consecutive" in hit[0].message
    # Contiguous fragments in the same room are equivalent to one block → no LAB_SPLIT
    joined = rest + [Placement(lab.id, 0, pl.day, pl.start, 3, pl.room_id), Placement(lab.id, 0, pl.day, pl.start + 3, 3, pl.room_id)]
    assert "LAB_SPLIT" not in types(validate(p, joined))


# ============================================================================ 9
def test_09_multiple_batches_sharing_faculty(db, solved):
    p, pls = solved
    shared = {}
    for s in p.sessions:
        shared.setdefault(s.faculty_id, set()).add(s.batch_id)
    multi = {f for f, bs in shared.items() if len(bs) > 1}
    assert len(multi) >= 4  # X, Y? , Z, Nusrat, Kabir, Laila … teach several batches
    assert validate(p, pls) == []
    for fid in multi:
        cells = [(x.day, t) for x in pls if p.session(x.key).faculty_id == fid for t in x.slots]
        assert len(cells) == len(set(cells)), p.faculty[fid].name
        hrs = sum(x.length for x in pls if p.session(x.key).faculty_id == fid) * 0.5
        assert hrs <= p.faculty[fid].max_week_slots * 0.5


# ============================================================================ 10
def test_10_generate_and_compare_alternatives(client, admin):
    r = client.post("/api/routines/generate", json={"time_limit": 3}, headers=admin)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["feasible"] and len(out["options"]) == 4
    labels = {o["strategy_label"] for o in out["options"]}
    assert labels == {v["label"] for v in STRATEGIES.values()}
    assert all(o["is_valid"] and o["metrics"]["total_conflicts"] == 0 for o in out["options"])
    cmp_ = client.get(f"/api/routines/compare?run_key={out['run_key']}", headers=admin).json()
    assert len(cmp_) == 4
    for o in cmp_:
        mt = o["metrics"]
        for k in ("total_conflicts", "faculty_workload", "room_utilization", "avg_student_idle_hours_per_week", "daily_distribution", "unscheduled"):
            assert k in mt
    # the alternatives are genuinely different routines
    grids = []
    for o in cmp_:
        d = client.get(f"/api/routines/{o['routine_id']}", headers=admin).json()
        grids.append(frozenset((c["key"], c["day"], c["start_slot"]) for c in d["classes"]))
    assert len(set(grids)) == 4
    # Max-room-utilization never uses more rooms than the balanced option
    by = {o["strategy"]: o["metrics"] for o in cmp_}
    assert by["max_room_util"]["rooms_used"] <= by["balanced"]["rooms_used"]


# ============================================================================ 11
def test_11_impossible_request_actionable_diagnostics(db, client, admin):
    # (a) capacity bottleneck found by static analysis
    lab_b = room(db, "602")
    lab_b.capacity = 45  # now no Computer Lab seats batch 884 (50 students)
    db.commit()
    out = client.post("/api/routines/generate", json={"time_limit": 3}, headers=admin).json()
    assert not out["feasible"] and out["options"] == []
    issue = out["diagnostics"]["issues"][0]
    assert issue["code"] == "ROOM_CAPACITY_SHORTAGE"
    assert "884" in issue["bottleneck"] and any("50" in f for f in issue["fixes"])
    lab_b.capacity = 50
    db.commit()

    # (b) combination of rules → minimal conflicting set from the CP-SAT core
    y = faculty(db, "FY")
    lab = ca(db, "882", "CSE 405")
    sess = current_session(db)
    db.add_all(
        [
            m.SchedulingConstraint(academic_session_id=sess.id, ctype="faculty_unavailable", params={"faculty_id": y.id, "day": MON}, description="Faculty Y unavailable Monday"),
            m.SchedulingConstraint(academic_session_id=sess.id, ctype="pin_course_day", params={"course_assignment_id": lab.id, "day": MON}, description="Database Lab (882) on Monday"),
        ]
    )
    db.commit()
    out = client.post("/api/routines/generate", json={"time_limit": 3, "strategies": ["balanced"]}, headers=admin).json()
    assert not out["feasible"]
    diag = out["diagnostics"]
    assert set(diag["core"]) == {"Faculty Y unavailable Monday", "Database Lab (882) on Monday"}
    assert all(i["fixes"] for i in diag["issues"])
    # best-effort draft, if produced, is never labelled conflict-free
    for o in out["options"]:
        assert not o["is_valid"] and "INVALID" in o["name"]


# ============================================================================ 12
def test_12_manual_edit_conflict_detection_and_suggestions(db, client, admin):
    r, v = generate_one(db)
    detail = client.get(f"/api/routines/{r.id}", headers=admin).json()
    cls = detail["classes"]
    a = next(c for c in cls if c["batch_code"] == "882" and c["course_code"] == "CSE 402")
    b = next(c for c in cls if c["batch_code"] == "882" and c["course_code"] == "CSE 403" and c["day"] != a["day"])
    # drag CSE 402 onto the slot already used by CSE 403 of the same batch
    body = {"class_id": a["id"], "day": b["day"], "start_slot": b["start_slot"]}
    prev = client.post(f"/api/routines/{r.id}/preview-edit", json=body, headers=admin).json()
    assert not prev["valid"]
    kinds = {c["type"] for c in prev["conflicts"]}
    assert "BATCH_OVERLAP" in kinds
    msg = next(c for c in prev["conflicts"] if c["type"] == "BATCH_OVERLAP")
    assert "882" in msg["message"] and "CSE 402" in msg["message"] and "CSE 403" in msg["message"]
    assert prev["suggestions"], "valid alternative slots must be suggested"
    # applying without force is refused with conflicts + suggestions
    bad = client.post(f"/api/routines/{r.id}/edit", json=body, headers=admin)
    assert bad.status_code == 409 and bad.json()["suggestions"]
    # every suggestion is genuinely valid
    sug = prev["suggestions"][0]
    ok = client.post(
        f"/api/routines/{r.id}/edit",
        json={"class_id": a["id"], "day": sug["day"], "start_slot": sug["start_slot"], "room_id": sug["room_id"]},
        headers=admin,
    ).json()
    assert ok["is_valid"] and ok["version_no"] == v.version_no + 1
    # room reassignment to an occupied/incompatible room is flagged too
    lab_room = room(db, "601")
    cls2 = client.get(f"/api/routines/{r.id}", headers=admin).json()["classes"]
    a2 = next(c for c in cls2 if c["key"] == a["key"])
    prev2 = client.post(f"/api/routines/{r.id}/preview-edit", json={"class_id": a2["id"], "room_id": lab_room.id}, headers=admin).json()
    assert "ROOM_TYPE_MISMATCH" in {c["type"] for c in prev2["conflicts"]}


# ============================================================================ 13
def test_13_partial_and_full_regeneration_after_unavailability(db):
    r, v = generate_one(db)
    x = faculty(db, "FX")
    p = rs.problem_for(db, r, v)
    before = {pl.key: pl for pl in rs.placements_of(v)}
    x_days = sorted({pl.day for pl in before.values() if p.session(pl.key).faculty_id == x.id})
    day = x_days[0]
    db.add(m.SchedulingConstraint(academic_session_id=r.academic_session_id, ctype="faculty_unavailable", params={"faculty_id": x.id, "day": day}, description="X off"))
    db.commit()
    # the old version is now invalid against the new rule
    assert not rs.revalidate(db, r)["is_valid"]
    out = rs.regenerate(db, r, user_id=None, mode="partial", affected_faculty=[x.id])
    assert out["ok"] and out["version"]["is_valid"], out
    nv = rs.latest_version(r)
    after = {pl.key: pl for pl in rs.placements_of(nv)}
    p2 = rs.problem_for(db, r, nv)
    assert all(not (p2.session(k).faculty_id == x.id and pl.day == day) for k, pl in after.items())
    # partial: classes not taught by X were kept exactly in place
    untouched = [k for k in before if p2.session(k).faculty_id != x.id]
    kept = sum(1 for k in untouched if (before[k].day, before[k].start, before[k].room_id) == (after[k].day, after[k].start, after[k].room_id))
    assert kept == len(untouched)
    # full regeneration also yields a valid routine
    out_full = rs.regenerate(db, r, user_id=None, mode="full")
    assert out_full["ok"] and out_full["version"]["is_valid"]


# ============================================================================ 14
def test_14_add_new_batch_to_existing_schedule(db):
    r, v = generate_one(db)
    before = {pl.key: (pl.day, pl.start, pl.room_id) for pl in rs.placements_of(v)}
    cse = db.scalar(select(m.Department).where(m.Department.code == "CSE"))
    b = m.Batch(code="885", department_id=cse.id, student_count=42)
    db.add(b)
    db.flush()
    for code, fcode in [("CSE 401", "FX"), ("CSE 402", "FY"), ("CSE 405", "FY"), ("CSE 403", "FZ")]:
        course = db.scalar(select(m.Course).where(m.Course.code == code))
        db.add(m.CourseAssignment(course_id=course.id, batch_id=b.id, faculty_id=faculty(db, fcode).id))
    db.commit()
    out = rs.regenerate(db, r, user_id=None, mode="partial", add_batch_ids=[b.id])
    assert out["ok"] and out["version"]["is_valid"], out
    nv = rs.latest_version(r)
    after = {pl.key: (pl.day, pl.start, pl.room_id) for pl in rs.placements_of(nv)}
    new_keys = [k for k in after if k not in before]
    assert len(new_keys) == 7  # 3 theory × 2 + 1 lab
    assert out["added"] == 7
    assert b.id in r.batch_ids
    # existing batches untouched
    assert all(after[k] == before[k] for k in before)


# ============================================================================ 15
def test_15_export_import_roundtrip(db, client, admin):
    r, v = generate_one(db)
    orig = {(c.course_assignment_id, c.session_index, c.day, c.start_slot, c.room_id, c.faculty_id) for c in v.classes}
    # JSON bundle
    res = client.get(f"/api/routines/{r.id}/export/json", headers=admin)
    assert res.status_code == 200
    bundle = res.json()
    assert bundle["format"] == "routine-bundle/v1" and len(bundle["classes"]) == len(v.classes)
    for change in ({"session": 999}, {"batch": []}, {"faculty": "missing"}, {"end": "00:00"}, {"start": "08:01"}):
        bad = {**bundle, "classes": [{**bundle["classes"][0], **change}]}
        rejected = client.post("/api/routines/import", headers=admin,
                               files={"file": ("bad.json", json.dumps(bad))})
        assert rejected.status_code in (400, 422), rejected.text
    up = client.post("/api/routines/import", files={"file": ("routine.json", json.dumps(bundle), "application/json")}, headers=admin)
    assert up.status_code == 200, up.text
    data = up.json()
    assert data["errors"] == [] and data["imported"] == len(v.classes) and data["routine"]["is_valid"]
    imp = rs.latest_version(db.get(m.GeneratedRoutine, data["routine"]["routine_id"]))
    db.refresh(imp)
    assert {(c.course_assignment_id, c.session_index, c.day, c.start_slot, c.room_id, c.faculty_id) for c in imp.classes} == orig
    # Excel workbook
    x = client.get(f"/api/routines/{r.id}/export/xlsx", headers=admin)
    assert x.status_code == 200 and x.content[:2] == b"PK"
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(x.content))
    assert "Master" in wb.sheetnames and any(s.startswith("B-882") for s in wb.sheetnames)
    assert any(s.startswith("F-") for s in wb.sheetnames) and any(s.startswith("R-") for s in wb.sheetnames)
    up2 = client.post("/api/routines/import", files={"file": ("routine.xlsx", x.content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}, headers=admin)
    assert up2.status_code == 200, up2.text
    assert up2.json()["routine"]["is_valid"] and up2.json()["imported"] == len(v.classes)
    # PDFs for every view, branded header
    for view in ("batch", "master", "faculty", "room"):
        pdf = client.get(f"/api/routines/{r.id}/export/pdf?view={view}", headers=admin)
        assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF", view
    # malformed import is rejected cleanly
    bad = client.post("/api/routines/import", files={"file": ("x.json", "{\"format\": \"nope\"}", "application/json")}, headers=admin)
    assert bad.status_code == 400


# ============================================================================ extras
def test_16_assistant_parses_example_commands(db):
    cat = Catalog(db)
    a = rule_parse("Generate routines for batches 881, 882, 883, and 884.", cat)[0]
    assert a["type"] == "generate" and a["batches"] == ["881", "882", "883", "884"]
    a = rule_parse("Faculty X is unavailable on Monday.", cat)[0]
    assert (a["type"], a["constraint_kind"], a["faculty"], a["day"]) == ("add_constraint", "faculty_unavailable", "Faculty X", "Monday")
    a = rule_parse("Move the Database Lab of batch 882 to Wednesday.", cat)[0]
    assert (a["type"], a["course"], a["day"], a["batches"]) == ("move_class", "CSE 405", "Wednesday", ["882"])
    a = rule_parse("Batch 883 should not have classes after 3 PM.", cat)[0]
    assert (a["constraint_kind"], a["batches"], a["time"]) == ("batch_no_class_after", ["883"], "15:00")
    a = rule_parse("Add another 30-minute break.", cat)[0]
    assert (a["type"], a["duration_minutes"]) == ("add_break", 30)
    a = rule_parse("Generate three alternative routines.", cat)[0]
    assert (a["type"], a["count"]) == ("generate", 3)


def test_17_assistant_end_to_end(db):
    user = db.scalar(select(m.User).where(m.User.role == "committee"))
    res = Assistant(db, user).handle("Generate three alternative routines.")
    assert len(res["options"]) == 3 and all(o["is_valid"] for o in res["options"])
    rid = res["routine_id"]
    res = Assistant(db, user, routine_id=rid).handle("Batch 883 should not have classes after 3 PM.")
    assert "Conflict-free" in res["reply"], res["reply"]
    v = rs.latest_version(db.get(m.GeneratedRoutine, rid))
    b883 = db.scalar(select(m.Batch).where(m.Batch.code == "883"))
    assert all(c.end_time <= "15:00" for c in v.classes if c.batch_id == b883.id)
    res = Assistant(db, user, routine_id=rid).handle("Move the Database Lab of batch 882 to Wednesday.")
    v = rs.latest_version(db.get(m.GeneratedRoutine, rid))
    lab = ca(db, "882", "CSE 405")
    assert next(c for c in v.classes if c.course_assignment_id == lab.id).day == WED, res["reply"]
    assert v.is_valid
    res = Assistant(db, user, routine_id=rid).handle("Add another 30-minute break.")
    v = rs.latest_version(db.get(m.GeneratedRoutine, rid))
    assert v.is_valid and "break" in res["reply"].lower()
    # impossible: Faculty ZZ teaches only Sun–Tue → making them unavailable all three days fails
    res = Assistant(db, user, routine_id=rid).handle("Faculty ZZ is unavailable on Sunday. Faculty ZZ is unavailable on Monday. Faculty ZZ is unavailable on Tuesday.")
    assert "impossible" in res["reply"].lower() and res["diagnostics"]
    assert not db.scalars(select(m.SchedulingConstraint).where(m.SchedulingConstraint.description.like("Faculty ZZ%"), m.SchedulingConstraint.is_active.is_(True))).all()


def test_18_publish_requires_full_validation(db, client, admin):
    r, v = generate_one(db)
    detail = client.get(f"/api/routines/{r.id}", headers=admin).json()
    a = detail["classes"][0]
    b = next(c for c in detail["classes"] if c["batch_id"] == a["batch_id"] and c["day"] != a["day"])
    forced = client.post(f"/api/routines/{r.id}/edit", json={"class_id": a["id"], "day": b["day"], "start_slot": b["start_slot"], "force": True}, headers=admin)
    assert forced.status_code == 200 and not forced.json()["is_valid"]
    blocked = client.post(f"/api/routines/{r.id}/publish", json={}, headers=admin)
    assert blocked.status_code == 409 and blocked.json()["conflicts"]
    client.post(f"/api/routines/{r.id}/versions/{v.id}/restore", headers=admin)
    ok = client.post(f"/api/routines/{r.id}/publish", json={"note": "Fall 2026 final"}, headers=admin)
    assert ok.status_code == 200, ok.text
    pub = client.get("/api/routines/published", headers=admin).json()
    assert pub["routine_id"] == r.id and pub["version"]["is_valid"]


def test_generation_timeout_is_inconclusive(db, monkeypatch):
    from app.scheduler.solver import SolveResult

    monkeypatch.setattr(rs, "solve", lambda *args, **kwargs: SolveResult(status="UNKNOWN"))
    result = rs.generate_options(db, user_id=None, strategies=["balanced"])
    assert not result["options"]
    assert result["diagnostics"]["issues"][0]["code"] == "TIMEOUT"


def test_removed_session_blocks_publish_and_edit(db, client, admin):
    routine, version = generate_one(db)
    cls = next(c for c in version.classes if c.session_index > 0)
    db.get(m.CourseAssignment, cls.course_assignment_id).sessions_per_week = 1
    db.commit()
    url = f"/api/routines/{routine.id}"
    result = client.post(f"{url}/publish", headers=admin, json={})
    assert result.status_code == 409
    assert any(c["type"] == "UNKNOWN_SESSION" for c in result.json()["conflicts"])
    edit = client.post(f"{url}/edit", headers=admin, json={"class_id": cls.id, "day": 1})
    assert edit.status_code == 409, edit.text


def test_19_rbac(client):
    viewer = token(client, "viewer@routine.local", "Viewer@123")
    assert client.get("/api/batches", headers=viewer).status_code == 200
    assert client.post("/api/routines/generate", json={}, headers=viewer).status_code == 403
    assert client.post("/api/rooms", json={"number": "999", "name": "x", "capacity": 10, "room_type_id": 1}, headers=viewer).status_code == 403
    assert client.get("/api/batches").status_code == 401
    assert client.post("/api/auth/login-json", json={"email": "admin@routine.local", "password": "wrong"}).status_code == 401
    committee = token(client, "committee@routine.local", "Committee@123")
    assert client.post("/api/departments", json={"code": "ME", "name": "Mech"}, headers=committee).status_code == 403


def test_20_room_maintenance_and_breaks_respected(db, solved):
    p, pls = solved
    r403 = room(db, "403")
    for x in pls:
        if x.room_id == r403.id and x.day == WED:
            assert x.start >= 5  # maintenance 08:30-11:00 = slots 0-4
        assert not any(p.grid.is_break(x.day, t) for t in x.slots)
