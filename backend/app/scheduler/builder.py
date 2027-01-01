"""Build a pure :class:`Problem` from the database."""
from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..schemas import constraint_error, preferences_error
from .problem import (
    DAY_NAMES,
    AssignmentInfo,
    BatchInfo,
    SectionInfo,
    FacultyInfo,
    Grid,
    Group,
    Problem,
    RoomInfo,
    SessionReq,
    to_min,
)


class InvalidRule(ValueError):
    """A stored rule has parameters that cannot be enforced."""


def build_grid(sess: m.AcademicSession, extra_breaks: list[dict] | None = None) -> Grid:
    grid = Grid(
        working_days=list(dict.fromkeys(sess.working_days or [0, 1, 2, 3, 4])),
        day_start=to_min(sess.day_start),
        day_end=to_min(sess.day_end),
        slot_minutes=sess.slot_minutes,
        max_continuous_slots=max(1, (sess.max_continuous_minutes or 180) // sess.slot_minutes),
        min_rest_slots=-(-(sess.min_rest_minutes or 0) // sess.slot_minutes),
    )
    for b in list(sess.breaks or []) + list(extra_breaks or []):
        days = b.get("days") or grid.working_days
        for d in days:
            for s in grid.range_slots(b["start"], b["end"]):
                grid.breaks.setdefault(d, set()).add(s)
                grid.break_labels[(d, s)] = b.get("label") or "Break"
    return grid


def current_session(db: Session) -> m.AcademicSession:
    sess = db.scalar(select(m.AcademicSession).where(m.AcademicSession.is_current.is_(True)))
    if sess is None:
        sess = db.scalar(select(m.AcademicSession).order_by(m.AcademicSession.id))
    if sess is None:
        raise ValueError("No academic session configured")
    return sess


def _windows_to_cells(grid: Grid, rows) -> dict[int, set[int]]:
    out: dict[int, set[int]] = defaultdict(set)
    for r in rows:
        out[r.day] |= grid.range_slots(r.start_time, r.end_time)
    return out


def _available_cells(grid: Grid, rows) -> dict[int, set[int]]:
    """Only allow complete slots, including those covered by adjacent windows."""
    windows: dict[int, list[list[int]]] = defaultdict(list)
    for row in sorted(rows, key=lambda r: r.start_time):
        day = windows[row.day]
        start, end = to_min(row.start_time), to_min(row.end_time)
        if day and start <= day[-1][1]:
            day[-1][1] = max(day[-1][1], end)
        else:
            day.append([start, end])
    return {
        day: {
            slot for slot in range(grid.slots_per_day)
            if any(lo <= grid.day_start + slot * grid.slot_minutes
                   and grid.day_start + (slot + 1) * grid.slot_minutes <= hi for lo, hi in spans)
        }
        for day, spans in windows.items()
    }


def build_problem(
    db: Session,
    sess: m.AcademicSession,
    batch_ids: list[int] | None = None,
    *,
    constraint_overrides: list[m.SchedulingConstraint] | None = None,
    faculty_overrides: dict[tuple[int, int], int] | None = None,
) -> Problem:
    constraints = (
        constraint_overrides
        if constraint_overrides is not None
        else list(
            db.scalars(
                select(m.SchedulingConstraint).where(
                    m.SchedulingConstraint.is_active.is_(True),
                    (m.SchedulingConstraint.academic_session_id == sess.id)
                    | (m.SchedulingConstraint.academic_session_id.is_(None)),
                )
            )
        )
    )
    # Hard extra breaks are folded into the grid (they bind every batch) but also become a
    # diagnosable group so an "impossible" break can be pinpointed.
    grid = build_grid(sess)

    rooms: dict[int, RoomInfo] = {}
    for r in db.scalars(select(m.Room).where(m.Room.is_active.is_(True)).order_by(m.Room.id)):
        rooms[r.id] = RoomInfo(
            id=r.id,
            number=r.number,
            name=r.name,
            capacity=r.capacity,
            type_id=r.room_type_id,
            type_name=r.room_type.name,
            is_lab=r.room_type.is_lab,
            available_days=r.available_days,
        )

    q = select(m.Batch).order_by(m.Batch.code)
    if batch_ids:
        q = q.where(m.Batch.id.in_(batch_ids))
    batches = {
        b.id: BatchInfo(
            id=b.id,
            code=b.code,
            size=b.student_count,
            department=b.department.code if b.department else "",
            semester=b.semester.name if b.semester else "",
            sections={x.id: SectionInfo(id=x.id, name=x.name, size=x.student_count) for x in b.sections},
        )
        for b in db.scalars(q)
    }

    cas = list(
        db.scalars(
            select(m.CourseAssignment)
            .where(m.CourseAssignment.batch_id.in_(list(batches)))
            .order_by(m.CourseAssignment.id)
        )
    )
    fac_ids = {ca.faculty_id for ca in cas} | set((faculty_overrides or {}).values())
    faculty: dict[int, FacultyInfo] = {}
    avail_rows = defaultdict(list)
    for row in db.scalars(select(m.FacultyAvailability).where(m.FacultyAvailability.faculty_id.in_(fac_ids))):
        avail_rows[row.faculty_id].append(row)
    for f in db.scalars(select(m.Faculty).where(m.Faculty.id.in_(fac_ids))):
        rows = avail_rows[f.id]
        allowed_rows = [r for r in rows if r.kind == "available"]
        pref = f.preferences or {}
        if preferences_error(pref):  # soft preferences: ignore unusable ones saved before validation
            pref = {}
        faculty[f.id] = FacultyInfo(
            id=f.id,
            code=f.code,
            name=f.name,
            max_day_slots=int(f.max_hours_per_day * 60 / grid.slot_minutes),
            max_week_slots=int(f.max_hours_per_week * 60 / grid.slot_minutes),
            allowed=_available_cells(grid, allowed_rows) if allowed_rows else None,
            unavailable=_windows_to_cells(grid, [r for r in rows if r.kind == "unavailable"]),
            pref_days=pref.get("days"),
            pref_slots=grid.range_slots(pref.get("start"), pref.get("end"))
            if pref.get("start") or pref.get("end")
            else None,
        )

    assignments: dict[int, AssignmentInfo] = {}
    sessions: list[SessionReq] = []
    for ca in cas:
        c = ca.course
        n = ca.sessions_per_week or c.sessions_per_week
        minutes = ca.session_minutes or c.session_minutes
        length = max(1, -(-minutes // grid.slot_minutes))
        weekly_slots = int(round(c.weekly_hours * 60 / grid.slot_minutes))
        assignments[ca.id] = AssignmentInfo(
            ca_id=ca.id,
            course_code=c.code,
            course_name=c.name,
            course_type=c.course_type,
            batch_id=ca.batch_id,
            faculty_id=ca.faculty_id,
            weekly_slots=weekly_slots,
            sessions=n,
            session_length=length,
            allow_split=c.allow_split,
        )
        pref_slots = (
            grid.range_slots(ca.preferred_start, ca.preferred_end)
            if ca.preferred_start or ca.preferred_end
            else None
        )
        for i in range(n):
            sessions.append(
                SessionReq(
                    ca_id=ca.id,
                    index=i,
                    course_id=c.id,
                    course_code=c.code,
                    course_name=c.name,
                    course_type=c.course_type,
                    batch_id=ca.batch_id,
                    faculty_id=ca.faculty_id,
                    length=length,
                    required_room_type_id=c.required_room_type_id,
                    required_room_type=c.required_room_type.name if c.required_room_type else None,
                    allow_split=c.allow_split,
                    pref_days=ca.preferred_days,
                    pref_slots=pref_slots,
                    section_ids=ca.section_ids or None,
                )
            )

    for sr in sessions:
        if faculty_overrides and sr.key in faculty_overrides:
            sr.faculty_id = faculty_overrides[sr.key]
    problem = Problem(grid=grid, rooms=rooms, faculty=faculty, batches=batches, assignments=assignments, sessions=sessions)
    problem.groups = build_groups(problem, constraints, room_avail=list(db.scalars(select(m.RoomAvailability))))
    return problem


def _cells(day_slots: dict[int, set[int]]) -> set[tuple[int, int]]:
    return {(d, s) for d, ss in day_slots.items() for s in ss}


def build_groups(problem: Problem, constraints: list, room_avail: list | None = None) -> list[Group]:
    """Translate availability tables and committee constraints into relaxable groups."""
    grid = problem.grid
    groups: list[Group] = []
    by_fac = problem.faculty_sessions()
    by_batch = problem.batch_sessions()
    all_days = grid.working_days

    # ---- faculty availability (table) + daily caps
    for f in problem.faculty.values():
        blocked: set[tuple[int, int]] = set()
        for d in all_days:
            for s in range(grid.slots_per_day):
                if problem.faculty_blocked(f, d, s):
                    blocked.add((d, s))
        if blocked:
            groups.append(
                Group(
                    key=f"fac_avail:{f.id}",
                    kind="FACULTY_UNAVAILABLE",
                    label=f"Availability of {f.name}",
                    fix=f"Widen {f.name}'s available hours or reassign some of their courses to another faculty member.",
                    forbidden={s.key: blocked for s in by_fac.get(f.id, [])},
                )
            )
        groups.append(
            Group(
                key=f"fac_daycap:{f.id}",
                kind="FACULTY_DAILY_LIMIT",
                label=f"Daily teaching cap of {f.name} ({f.max_day_slots * grid.slot_minutes / 60:g}h/day)",
                fix=f"Raise {f.name}'s maximum teaching hours per day.",
                daily_cap=(f.id, f.max_day_slots),
            )
        )

    # ---- two meetings of the same course on different days
    for ca in problem.assignments.values():
        if ca.sessions > 1:
            groups.append(
                Group(
                    key=f"distinct_days:{ca.ca_id}",
                    kind="SAME_DAY_REPEAT",
                    label=f"{ca.course_code} meetings on different days ({problem.batches[ca.batch_id].code})",
                    fix=f"Allow two meetings of {ca.course_code} on the same day or reduce its weekly frequency.",
                    distinct_days_ca=ca.ca_id,
                )
            )

    # ---- room availability: available_days + maintenance windows
    for r in problem.rooms.values():
        if r.available_days is not None:
            off = [d for d in all_days if d not in r.available_days]
            if off:
                g = Group(
                    key=f"room_days:{r.id}",
                    kind="ROOM_UNAVAILABLE",
                    label=f"Room {r.number} closed on {', '.join(DAY_NAMES[d] for d in off)}",
                    fix=f"Open room {r.number} on more days.",
                    room_blocks=[(r.id, d, set(range(grid.slots_per_day))) for d in off],
                )
                groups.append(g)
    for row in room_avail or []:
        if row.room_id not in problem.rooms or row.day not in all_days:
            continue
        r = problem.rooms[row.room_id]
        groups.append(
            Group(
                key=f"room_maint:{row.id}",
                kind="ROOM_UNAVAILABLE",
                label=f"Room {r.number} {row.kind} {DAY_NAMES[row.day]} {row.start_time}-{row.end_time}",
                fix=f"Move the {row.kind} window of room {r.number} or use another room.",
                room_blocks=[(r.id, row.day, grid.range_slots(row.start_time, row.end_time))],
            )
        )

    # ---- committee constraints
    for c in constraints:
        if not getattr(c, "is_hard", True):
            continue
        p = c.params or {}
        ct = c.ctype
        desc = c.description or ct
        error = constraint_error(ct, p)
        if error:
            raise InvalidRule(f'Rule #{c.id} "{desc}" is invalid: {error}. Fix or delete it under Rules & Constraints.')
        key = f"constraint:{c.id}"
        fix = f"Relax or remove the rule \"{desc}\"."
        if ct == "faculty_unavailable":
            f = problem.faculty.get(p.get("faculty_id"))
            if not f:
                continue
            days = [p["day"]] if p.get("day") is not None else all_days
            cells = {(d, s) for d in days for s in grid.range_slots(p.get("start"), p.get("end"))}
            groups.append(Group(key, "FACULTY_UNAVAILABLE", desc, fix, forbidden={s.key: cells for s in by_fac.get(f.id, [])}))
        elif ct in ("batch_no_class_after", "batch_no_class_before"):
            bid = p.get("batch_id")
            if bid not in problem.batches:
                continue
            days = p.get("days") or all_days
            if ct == "batch_no_class_after":
                rng = set(range(grid.slot_of(p["time"]), grid.slots_per_day))
            else:
                rng = set(range(0, grid.slot_of(p["time"], ceil=True)))
            cells = {(d, s) for d in days for s in rng}
            groups.append(Group(key, "BATCH_TIME_RESTRICTION", desc, fix, forbidden={s.key: cells for s in by_batch.get(bid, [])}))
        elif ct == "batch_day_off":
            bid = p.get("batch_id")
            if bid not in problem.batches:
                continue
            cells = {(p["day"], s) for s in range(grid.slots_per_day)}
            groups.append(Group(key, "BATCH_TIME_RESTRICTION", desc, fix, forbidden={s.key: cells for s in by_batch.get(bid, [])}))
        elif ct == "pin_course_day":
            ca = problem.assignments.get(p.get("course_assignment_id"))
            if not ca:
                continue
            idx = p.get("session_index")
            keys = [s.key for s in problem.sessions if s.ca_id == ca.ca_id and (idx is None or s.index == idx)]
            if idx is None and ca.sessions > 1:
                keys = keys[:1]  # pin the first meeting; others stay free
            g = Group(key, "PINNED_DAY_VIOLATION", desc, fix, allowed_days={k: {p["day"]} for k in keys})
            if p.get("start"):
                st = grid.slot_of(p["start"], ceil=True)
                g.forbidden = {
                    k: {(d, s) for d in all_days for s in range(grid.slots_per_day) if s < st}
                    for k in keys
                }
            groups.append(g)
        elif ct == "avoid_course_day":
            ca = problem.assignments.get(p.get("course_assignment_id"))
            if not ca:
                continue
            cells = {(p["day"], s) for s in range(grid.slots_per_day)}
            groups.append(Group(key, "PINNED_DAY_VIOLATION", desc, fix, forbidden={s.key: cells for s in problem.sessions if s.ca_id == ca.ca_id}))
        elif ct == "extra_break":
            days = p.get("days") or all_days
            cells = {(d, s) for d in days for s in grid.range_slots(p["start"], p["end"])}
            bid = p.get("batch_id")  # a break for one batch; without it, for everyone
            hit = problem.sessions if bid is None else by_batch.get(bid, [])
            groups.append(Group(key, "BREAK_VIOLATION", desc, fix, forbidden={s.key: cells for s in hit}))
        elif ct == "room_unavailable":
            rid = p.get("room_id")
            if rid not in problem.rooms:
                continue
            days = [p["day"]] if p.get("day") is not None else all_days
            groups.append(
                Group(key, "ROOM_UNAVAILABLE", desc, fix, room_blocks=[(rid, d, grid.range_slots(p.get("start"), p.get("end"))) for d in days])
            )
        elif ct == "max_daily_hours_batch":
            bid = p.get("batch_id")
            if bid not in problem.batches:
                continue
            groups.append(
                Group(key, "BATCH_DAILY_LIMIT", desc, fix, batch_daily_cap=(bid, int(float(p["hours"]) * 60 / grid.slot_minutes)))
            )
    # ---- continuous classes: at most N hours in a row, then a rest
    if grid.min_rest_slots > 0:
        mx = grid.max_continuous_slots * grid.slot_minutes
        rest = grid.min_rest_slots * grid.slot_minutes
        groups.append(
            Group(
                key="continuous_limit",
                kind="CONTINUOUS_CLASSES",
                label=f"At most {mx / 60:g}h of classes in a row, then a {rest / 60:g}h break",
                fix="Raise 'Max continuous' or lower 'Min rest' in Settings → Academic sessions, extend the day, or add a working day.",
                continuous_limit=True,
            )
        )
    return groups
