"""Serialize routines into view models (grid + enriched classes) for UI and exports."""
from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..scheduler.builder import build_grid
from ..scheduler.problem import DAY_NAMES, DAY_SHORT, Grid
from ..scheduler.solver import STRATEGIES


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
        "created_at": v.created_at.isoformat() if v.created_at else None,
        "conflict_count": len(v.conflicts or []),
    }


def routine_detail(db: Session, routine: m.GeneratedRoutine, version: m.RoutineVersion) -> dict:
    sess = db.get(m.AcademicSession, routine.academic_session_id)
    published = db.scalar(
        select(m.PublishedRoutine).where(m.PublishedRoutine.version_id == version.id, m.PublishedRoutine.is_active.is_(True))
    )
    batches = list(db.scalars(select(m.Batch).where(m.Batch.id.in_(routine.batch_ids or []))))
    return {
        "routine": {
            "id": routine.id,
            "name": routine.name,
            "strategy": routine.strategy,
            "strategy_label": STRATEGIES.get(routine.strategy, {}).get("label", routine.strategy),
            "status": routine.status,
            "run_key": routine.run_key,
            "batch_ids": routine.batch_ids,
            "batch_codes": sorted(b.code for b in batches),
            "created_at": routine.created_at.isoformat() if routine.created_at else None,
            "academic_session": sess.name if sess else "",
        },
        "version": {**version_meta(version), "metrics": version.metrics, "conflicts": version.conflicts, "unscheduled": version.unscheduled},
        "is_published_version": published is not None,
        "versions": [version_meta(v) for v in sorted(routine.versions, key=lambda v: -v.version_no)],
        "grid": grid_info(build_grid(sess)),
        "classes": enriched_classes(db, version),
    }
