"""Deletes and bad input that used to corrupt the published routine or crash the server."""
from __future__ import annotations

import pytest

from app import models as m


def test_move_section_recounts_both_batches(client, admin):
    first, second = client.get("/api/batches", headers=admin).json()[:2]
    section = client.post("/api/sections", headers=admin, json={
        "name": "Test", "batch_id": first["id"], "student_count": 12
    }).json()
    moved = client.put(f"/api/sections/{section['id']}", headers=admin,
                       json={**section, "batch_id": second["id"]})
    assert moved.status_code == 200
    for batch, expected in [(first, first["student_count"]), (second, 12)]:
        assert client.get(f"/api/batches/{batch['id']}", headers=admin).json()["student_count"] == expected


def _publish(client, admin) -> dict:
    out = client.post("/api/routines/generate", headers=admin, json={"strategies": ["balanced"]}).json()
    rid = out["options"][0]["routine_id"]
    assert client.post(f"/api/routines/{rid}/publish", headers=admin, json={}).status_code == 200
    return client.get("/api/routines/published", headers=admin).json()


def test_published_routine_keeps_its_classes(client, admin, db):
    published = _publish(client, admin)
    ca = db.get(m.CourseAssignment, published["classes"][0]["course_assignment_id"])
    for url in (f"course-assignments/{ca.id}", f"courses/{ca.course_id}", f"batches/{ca.batch_id}"):
        assert client.delete(f"/api/{url}", headers=admin).status_code == 409, url
    after = client.get("/api/routines/published", headers=admin).json()
    assert len(after["classes"]) == len(published["classes"])


@pytest.mark.parametrize(
    "ctype,params",
    [
        ("batch_no_class_after", {"batch_id": 1}),
        ("batch_no_class_after", {"batch_id": 1, "time": "banana"}),
        ("batch_day_off", {"batch_id": 1}),
        ("extra_break", {}),
        ("max_daily_hours_batch", {"batch_id": 1, "hours": "abc"}),
    ],
)
def test_bad_rule_is_rejected(client, admin, ctype, params):
    r = client.post("/api/constraints", headers=admin, json={"ctype": ctype, "params": params})
    assert r.status_code == 422, r.text


def test_bad_rule_already_stored_is_reported_and_can_be_disabled(client, admin, db):
    rule = m.SchedulingConstraint(ctype="batch_no_class_after", params={"batch_id": 1}, description="old")
    db.add(rule)
    db.commit()
    r = client.post("/api/routines/generate", headers=admin, json={"strategies": ["balanced"]})
    assert r.status_code == 400 and f"#{rule.id}" in r.json()["detail"]
    body = {"ctype": rule.ctype, "params": rule.params, "is_active": False}
    assert client.put(f"/api/constraints/{rule.id}", headers=admin, json=body).status_code == 200


def test_bad_faculty_preferences(client, admin, db):
    faculty = client.get("/api/faculty", headers=admin).json()[0]
    for pref in ({"days": "monday"}, {"days": 5}, {"start": "banana"}):
        r = client.put(f"/api/faculty/{faculty['id']}", headers=admin, json={**faculty, "preferences": pref})
        assert r.status_code == 422, pref
    # values saved before validation existed are ignored, not fatal
    db.get(m.Faculty, faculty["id"]).preferences = {"days": "monday"}
    db.commit()
    r = client.post("/api/routines/generate", headers=admin, json={"strategies": ["balanced"]})
    assert r.status_code == 200, r.text


def test_current_session_cannot_be_deleted(client, admin):
    sess = client.get("/api/academic-sessions", headers=admin).json()[0]
    assert client.delete(f"/api/academic-sessions/{sess['id']}", headers=admin).status_code == 409
    assert client.get("/api/dashboard", headers=admin).status_code == 200


def test_admin_cannot_lock_themselves_out(client, admin):
    me = client.get("/api/auth/me", headers=admin).json()
    body = {"email": me["email"], "full_name": me["full_name"], "role": "admin", "is_active": True}
    for change in ({"is_active": False}, {"role": "viewer"}):
        assert client.put(f"/api/users/{me['id']}", headers=admin, json={**body, **change}).status_code == 409
    assert client.put(f"/api/users/{me['id']}", headers=admin, json={**body, "full_name": "New"}).status_code == 200


@pytest.mark.parametrize(
    "resource,body",
    [
        ("departments", {"code": "  ", "name": "  "}),
        ("rooms", {"number": "900", "name": "n", "capacity": 10**30, "room_type_id": 1}),
        ("rooms", {"number": "900", "name": "n", "capacity": 5, "room_type_id": 1, "available_days": [9]}),
        ("faculty", {"code": "Q", "name": "q", "email": "zzz"}),
        ("faculty", {"code": "Q", "name": "q", "max_hours_per_day": 100}),
        ("courses", {"code": "X", "name": "x", "credit_hours": -3}),
        ("course-assignments", {"course_id": 1, "batch_id": 1, "faculty_id": 1, "sessions_per_week": -2}),
        ("users", {"email": "nope", "full_name": "a", "password": "12345678"}),
        ("users", {"email": "a@b.com", "full_name": "a", "password": "a" * 100}),
    ],
)
def test_invalid_input_is_rejected(client, admin, resource, body):
    assert client.post(f"/api/{resource}", headers=admin, json=body).status_code == 422


def test_session_needs_a_working_day(client, admin):
    sess = client.get("/api/academic-sessions", headers=admin).json()[0]
    r = client.put(f"/api/academic-sessions/{sess['id']}", headers=admin, json={**sess, "working_days": []})
    assert r.status_code == 422


def test_bad_requests_do_not_crash(client, admin):
    assert client.get("/api/routines/compare?ids=a,b", headers=admin).status_code == 422
    for name, data in (("a.xlsx", b"xx"), ("a.json", b"[]"), ("a.json", b'{"format":"routine-bundle/v1","classes":[]}')):
        r = client.post("/api/routines/import", headers=admin, files={"file": (name, data)})
        assert r.status_code in (400, 422), (name, r.text)
    body = {"email": "ADMIN@routine.local", "full_name": "dup", "password": "12345678"}
    assert client.post("/api/users", headers=admin, json=body).status_code == 409


def test_repeated_failed_logins_are_blocked(client):
    body = {"email": "nobody@routine.local", "password": "x"}
    codes = [client.post("/api/auth/login-json", json=body).status_code for _ in range(12)]
    assert codes[0] == 401 and codes[-1] == 429


def test_timestamps_carry_a_zone(client, admin):
    assert _publish(client, admin)["published_at"].endswith("+00:00")


def test_sections_restore_the_batch_size(client, admin):
    batch = client.get("/api/batches", headers=admin).json()[0]
    body = {"batch_id": batch["id"], "name": "A", "student_count": 7}
    sec = client.post("/api/sections", headers=admin, json=body).json()
    assert client.post("/api/sections", headers=admin, json={**body, "name": "a"}).status_code == 409
    client.delete(f"/api/sections/{sec['id']}", headers=admin)
    assert client.get(f"/api/batches/{batch['id']}", headers=admin).json()["student_count"] == batch["student_count"]


def test_assistant_wording(client, admin, db):
    def ask(message):
        return client.post("/api/assistant/chat", headers=admin, json={"message": message}).json()

    assert "Unknown batch" in ask("Generate routine for batch 999")["reply"]
    assert client.get("/api/routines", headers=admin).json() == []
    ask("Add a break for Batch 882")
    batch = db.query(m.Batch).filter_by(code="882").one()
    assert [r["params"].get("batch_id") for r in client.get("/api/constraints", headers=admin).json()] == [batch.id]
    parsed = ask("Delete rule 1 and list rules")["parsed"]
    assert [a["type"] for a in parsed] == ["remove_constraint", "list_constraints"]
    assert ask("Batch 883 should only have classes before 3 PM")["parsed"][0]["constraint_kind"] == "batch_no_class_after"
    assert "not a valid time" in ask("add a break at 25")["reply"]
