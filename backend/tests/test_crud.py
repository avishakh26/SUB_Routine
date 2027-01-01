"""Generic resource CRUD: every resource can be added and edited through the API."""
from __future__ import annotations

import pytest


def _first(client, admin, path):
    return client.get(f"/api/{path}", headers=admin).json()[0]["id"]


@pytest.fixture()
def payloads(client, admin):
    dep = _first(client, admin, "departments")
    rt = _first(client, admin, "room-types")
    room = _first(client, admin, "rooms")
    fac = _first(client, admin, "faculty")
    crs = _first(client, admin, "courses")
    bat = _first(client, admin, "batches")
    ses = _first(client, admin, "academic-sessions")
    return {
        "departments": {"code": "MATH", "name": "Mathematics"},
        "academic-sessions": {"name": "Spring 2027", "working_days": [6, 0, 1, 2, 3], "day_start": "08:30", "day_end": "17:00", "slot_minutes": 30, "breaks": []},
        "semesters": {"academic_session_id": ses, "name": "Level 1 - Term 1", "level": 1},
        "room-types": {"name": "Physics Lab X", "is_lab": True},
        "rooms": {"number": "999", "name": "Test room", "room_type_id": rt, "capacity": 40, "available_days": None},
        "room-availability": {"room_id": room, "day": 2, "start_time": "09:00", "end_time": "10:00", "kind": "maintenance"},
        "batches": {"code": "999", "department_id": dep, "student_count": 40},
        "faculty": {"code": "ZZ", "name": "Z Z", "max_hours_per_day": 6, "max_hours_per_week": 18, "preferences": {}},
        "faculty-availability": {"faculty_id": fac, "day": 1, "start_time": "09:00", "end_time": "10:00", "kind": "unavailable"},
        "courses": {"code": "CSE 999", "name": "Test", "course_type": "Theory", "weekly_hours": 3, "sessions_per_week": 2, "session_minutes": 90},
        "course-assignments": {"batch_id": bat, "course_id": crs, "faculty_id": fac, "preferred_days": None},
        "constraints": {"ctype": "batch_day_off", "description": "Day off", "params": {"batch_id": bat, "day": 3}},
    }


RESOURCES = [
    "departments", "academic-sessions", "semesters", "room-types", "rooms", "room-availability",
    "batches", "faculty", "faculty-availability", "courses", "course-assignments", "constraints",
]


@pytest.mark.parametrize("resource", RESOURCES)
def test_resource_lifecycle(client, admin, payloads, resource):
    body = payloads[resource]
    r = client.post(f"/api/{resource}", json=body, headers=admin)
    assert r.status_code == 201, r.text
    created = r.json()
    r = client.put(f"/api/{resource}/{created['id']}", json={**created, **body}, headers=admin)
    assert r.status_code == 200, r.text
    url = f"/api/{resource}/{created['id']}"
    assert client.get(url, headers=admin).json() == r.json()
    assert client.delete(url, headers=admin).status_code == 204
    assert client.get(url, headers=admin).status_code == 404
    assert client.delete(url, headers=admin).status_code == 404


@pytest.mark.parametrize(
    "resource,body",
    [
        ("room-availability", {"day": 2, "start_time": "10:00", "end_time": "09:00"}),
        ("faculty-availability", {"day": 1, "start_time": "11:00", "end_time": "11:00"}),
    ],
)
def test_reversed_time_range_rejected(client, admin, payloads, resource, body):
    r = client.post(f"/api/{resource}", json={**payloads[resource], **body}, headers=admin)
    assert r.status_code == 422
    assert "must be after" in r.text


def test_storage_length_limits(client, admin, payloads):
    # SQLite accepts overlong VARCHAR values that PostgreSQL rejects on flush.
    limits = {
        "departments": ("name", 200), "academic-sessions": ("name", 100),
        "semesters": ("name", 100), "room-types": ("name", 60),
        "rooms": ("number", 30), "batches": ("code", 30),
        "faculty": ("name", 200), "courses": ("code", 30),
        "faculty-availability": ("reason", 200), "room-availability": ("reason", 200),
        "constraints": ("source", 20),
    }
    for resource, (key, length) in limits.items():
        body = {**payloads[resource], key: "x" * length}
        assert client.post(f"/api/{resource}", headers=admin, json=body).status_code == 201, resource
        body[key] += "y"
        res = client.post(f"/api/{resource}", headers=admin, json=body)
        assert res.status_code == 422, (resource, res.text)
    user = {"full_name": "x" * 201, "email": "new@routine.local", "password": "DemoOnly123"}
    assert client.post("/api/users", headers=admin, json=user).status_code == 422
    session = {**payloads["academic-sessions"], "breaks": [{"label": "x"*61, "start": "10:00", "end": "10:30"}]}
    assert client.post("/api/academic-sessions", headers=admin, json=session).status_code == 422
