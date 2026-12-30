"""Deletes and bad input that used to corrupt the published routine or crash the server."""
from __future__ import annotations

import pytest

from app import models as m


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
