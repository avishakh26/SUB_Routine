"""Serialize routines into view models (grid + enriched classes) for UI and exports."""
from __future__ import annotations

from datetime import datetime, timezone

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..scheduler.builder import build_grid
from ..scheduler.problem import DAY_NAMES, DAY_SHORT, Grid
from ..scheduler.solver import STRATEGIES


def iso_utc(value: datetime | None) -> str | None:
    """Stored times are UTC; SQLite drops the zone, and without it browsers read them as local time."""
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()


def grid_info(grid: Grid) -> dict:
    return {
        "working_days": grid.working_days,
        "day_names": {d: DAY_NAMES[d] for d in grid.working_days},
        "day_short": {d: DAY_SHORT[d] for d in grid.working_days},
        "slot_minutes": grid.slot_minutes,
        "slots": [{"index": i, "start": grid.slot_start_time(i), "end": grid.slot_end_time(i)} for i in range(grid.slots_per_day)],
        "breaks": {d: sorted(grid.breaks.get(d, set())) for d in grid.working_days},
        "break_labels": {f"{d}:{s}": lbl for (d, s), lbl in grid.break_labels.items()},
    }


def enriched_classes(db: Session, version: m.RoutineVersion) -> list[dict]:
    cas = {ca.id: ca for ca in db.scalars(select(m.CourseAssignment))}
    batches = {b.id: b for b in db.scalars(select(m.Batch))}
    fac = {f.id: f for f in db.scalars(select(m.Faculty))}
    rooms = {r.id: r for r in db.scalars(select(m.Room))}
    conflict_map: dict[str, list[str]] = defaultdict(list)
    for c in version.conflicts or []:
        for k in c.get("classes", []):
            conflict_map[k].append(c["type"])
    out = []
    for c in sorted(version.classes, key=lambda c: (c.day, c.start_slot)):
        ca = cas.get(c.course_assignment_id)
        if ca is None:
            continue
        course = ca.course
        b, f, r = batches.get(c.batch_id), fac.get(c.faculty_id), rooms.get(c.room_id)
        key = f"{c.course_assignment_id}:{c.session_index}"
        secs = {x.id: x for x in b.sections} if b else {}
        chosen = [i for i in (ca.section_ids or []) if i in secs]
        attending = chosen or sorted(secs, key=lambda i: secs[i].name)  # [] = batch has no sections
        merged_all = len(secs) > 1 and len(attending) == len(secs)
        section_label = "" if not chosen or merged_all else "+".join(sorted(secs[i].name for i in chosen))
        out.append(
            {
                "id": c.id,
                "key": key,
                "course_assignment_id": c.course_assignment_id,
                "session_index": c.session_index,
                "day": c.day,
                "day_name": DAY_NAMES[c.day],
                "start_slot": c.start_slot,
                "num_slots": c.num_slots,
                "start_time": c.start_time,
                "end_time": c.end_time,
                "course_code": course.code,
                "course_name": course.name,
                "course_type": course.course_type,
                "batch_id": c.batch_id,
                "batch_code": b.code if b else "?",
                "semester": b.semester.name if b and b.semester else "",
                "department": b.department.code if b and b.department else "",
                "section_ids": attending,
                "section_label": section_label,
                "is_merged": len(attending) > 1,
                "student_count": sum(secs[i].student_count for i in attending) if attending else (b.student_count if b else 0),
                "faculty_id": c.faculty_id,
                "faculty_name": f.name if f else "?",
                "faculty_code": f.code if f else "?",
                "room_id": c.room_id,
                "room_number": r.number if r else "?",
                "room_name": r.name if r else "?",
                "room_type": r.room_type.name if r else "?",
                "is_lab_room": bool(r and r.room_type.is_lab),
                "locked": c.locked,
                "conflicts": sorted(set(conflict_map.get(key, []))),
            }
        )
    return out


def version_meta(v: m.RoutineVersion) -> dict:
    return {
        "id": v.id,
        "version_no": v.version_no,
        "note": v.note,
        "solver_status": v.solver_status,
        "is_valid": v.is_valid,
        "created_at": iso_utc(v.created_at),
        "conflict_count": len(v.conflicts or []),
    }


def routine_detail(db: Session, routine: m.GeneratedRoutine, version: m.RoutineVersion) -> dict:
    sess = db.get(m.AcademicSession, routine.academic_session_id)
    published = db.scalar(
        select(m.PublishedRoutine).where(m.PublishedRoutine.version_id == version.id, m.PublishedRoutine.is_active.is_(True))
    )
    scope = version.batch_ids if version.batch_ids is not None else routine.batch_ids or []
    batches = list(db.scalars(select(m.Batch).where(m.Batch.id.in_(scope)).order_by(m.Batch.code)))
    # batches that have course assignments but are not part of this routine
    missing = list(
        db.scalars(
            select(m.Batch)
            .where(m.Batch.id.not_in(scope), m.Batch.id.in_(select(m.CourseAssignment.batch_id)))
            .order_by(m.Batch.code)
        )
    )
    return {
        "routine": {
            "id": routine.id,
            "name": routine.name,
            "strategy": routine.strategy,
            "strategy_label": STRATEGIES.get(routine.strategy, {}).get("label", routine.strategy),
            "status": routine.status,
            "run_key": routine.run_key,
            "batch_ids": scope,
            "batch_codes": sorted(b.code for b in batches),
            "batches": [
                {
                    "id": b.id,
                    "code": b.code,
                    "student_count": b.student_count,
                    "sections": [{"id": x.id, "name": x.name, "student_count": x.student_count} for x in b.sections],
                }
                for b in batches
            ],
            "missing_batches": [{"id": b.id, "code": b.code} for b in missing],
            "created_at": iso_utc(routine.created_at),
            "academic_session": sess.name if sess else "",
        },
        "version": {**version_meta(version), "metrics": version.metrics, "conflicts": version.conflicts, "unscheduled": version.unscheduled},
        "is_published_version": published is not None,
        "versions": [version_meta(v) for v in sorted(routine.versions, key=lambda v: -v.version_no)],
        "grid": grid_info(build_grid(sess)),
        "classes": enriched_classes(db, version),
    }


def assignment_section_label(ca: m.CourseAssignment) -> str:
    """'' = whole batch, 'A' = one section, 'A+B' = merged sections (same rule as the scheduler)."""
    secs = {x.id: x.name for x in ca.batch.sections}
    chosen = [i for i in (ca.section_ids or []) if i in secs]
    if not chosen or (len(secs) > 1 and len(chosen) == len(secs)):
        return ""
    return "+".join(sorted(secs[i] for i in chosen))


def student_groups(detail: dict) -> list[dict]:
    """One timetable per student group: each section of a sectioned batch, else the whole batch.

    A merged or whole-batch class appears in the timetable of every section that attends it."""
    out = []
    classes = detail["classes"]
    for b in detail["routine"].get("batches", []):
        mine = [c for c in classes if c["batch_id"] == b["id"]]
        c0 = mine[0] if mine else {"department": "", "semester": ""}
        sub = " · ".join(x for x in (c0["department"], c0["semester"]) if x)
        if not b["sections"]:
            out.append({"batch_id": b["id"], "section_id": None, "short": b["code"], "title": f"Batch {b['code']}", "subtitle": f"{sub} · {b['student_count']} students".lstrip(" ·"), "classes": mine})
            continue
        for sec in b["sections"]:
            out.append(
                {
                    "batch_id": b["id"],
                    "section_id": sec["id"],
                    "short": f"{b['code']} {sec['name']}",
                    "title": f"Batch {b['code']} – Section {sec['name']}",
                    "subtitle": f"{sub} · {sec['student_count']} students".lstrip(" ·"),
                    "classes": [c for c in mine if sec["id"] in c["section_ids"]],
                }
            )
    return out
