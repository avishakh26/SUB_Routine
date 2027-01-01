"""Routine lifecycle: generate options, version, edit, suggest, regenerate, publish."""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .. import models as m
from ..scheduler.builder import build_problem, current_session
from ..scheduler.diagnostics import explain_infeasibility, static_checks
from ..scheduler.metrics import compute_metrics
from ..scheduler.problem import DAY_NAMES, Placement, Problem, room_type_ok
from ..scheduler.solver import STRATEGIES, solve
from ..scheduler.validator import Conflict, ckey, validate


class RoutineError(Exception):
    def __init__(self, message: str, status: int = 400, payload: dict | None = None):
        super().__init__(message)
        self.status = status
        self.payload = payload or {}


# ============================================================================ conversions
def placements_of(version: m.RoutineVersion) -> list[Placement]:
    return [
        Placement(ca_id=c.course_assignment_id, index=c.session_index, day=c.day, start=c.start_slot, length=c.num_slots, room_id=c.room_id, locked=c.locked)
        for c in version.classes
    ]


def faculty_overrides_of(db: Session, version: m.RoutineVersion) -> dict[tuple[int, int], int]:
    ca_fac = {ca.id: ca.faculty_id for ca in db.scalars(select(m.CourseAssignment))}
    return {
        (c.course_assignment_id, c.session_index): c.faculty_id
        for c in version.classes
        if ca_fac.get(c.course_assignment_id) not in (None, c.faculty_id)
    }


def problem_for(db: Session, routine: m.GeneratedRoutine, version: m.RoutineVersion | None = None, extra_batches: list[int] | None = None) -> Problem:
    sess = db.get(m.AcademicSession, routine.academic_session_id)
    scope = version.batch_ids if version is not None and version.batch_ids is not None else routine.batch_ids
    batch_ids = sorted(set(scope or []) | set(extra_batches or []))
    overrides = faculty_overrides_of(db, version) if version is not None else None
    return build_problem(db, sess, batch_ids or None, faculty_overrides=overrides)


def latest_version(routine: m.GeneratedRoutine) -> m.RoutineVersion:
    if not routine.versions:
        raise RoutineError("Routine has no versions", 404)
    return max(routine.versions, key=lambda v: v.version_no)


def _check_sessions(problem: Problem, placements: list[Placement]) -> None:
    if any(p.key not in problem._by_key for p in placements):
        raise RoutineError("Course assignments have changed. Regenerate the routine first.", 409)


def save_version(
    db: Session,
    routine: m.GeneratedRoutine,
    problem: Problem,
    placements: list[Placement],
    *,
    note: str,
    user_id: int | None,
    solver_status: str = "MANUAL",
    objective: float | None = None,
    faculty_overrides: dict[tuple[int, int], int] | None = None,
) -> m.RoutineVersion:
    _check_sessions(problem, placements)
    conflicts = validate(problem, placements)
    metrics = compute_metrics(problem, placements, conflicts)
    next_no = 1 + max((v.version_no for v in routine.versions), default=0)
    v = m.RoutineVersion(
        routine=routine,
        version_no=next_no,
        batch_ids=list(problem.batches),
        note=note,
        solver_status=solver_status,
        objective=objective,
        is_valid=not conflicts,
        metrics=metrics,
        conflicts=[c.to_dict() for c in conflicts],
        unscheduled=metrics["unscheduled"],
        created_by=user_id,
    )
    db.add(v)
    g = problem.grid
    for p in placements:
        s = problem.session(p.key)
        fid = (faculty_overrides or {}).get(p.key, s.faculty_id)
        v.classes.append(
            m.ScheduledClass(
                course_assignment_id=p.ca_id,
                session_index=p.index,
                batch_id=s.batch_id,
                faculty_id=fid,
                room_id=p.room_id,
                day=p.day,
                start_slot=p.start,
                num_slots=p.length,
                start_time=g.slot_start_time(p.start),
                end_time=g.slot_end_time(p.start + p.length - 1),
                locked=p.locked,
            )
        )
    db.flush()
    return v


# ============================================================================ generation
def _check_batches(db: Session, ids: list[int]) -> list[int]:
    if not ids:
        raise RoutineError("Select at least one batch.", 422)
    existing = set(db.scalars(select(m.Batch.id).where(m.Batch.id.in_(ids))))
    if set(ids) - existing:
        raise RoutineError("One or more selected batches no longer exist.", 422)
    return list(dict.fromkeys(ids))


def generate_options(
    db: Session,
    *,
    user_id: int | None,
    batch_ids: list[int] | None = None,
    strategies: list[str] | None = None,
    time_limit: float | None = None,
    name_prefix: str = "Routine",
) -> dict:
    sess = current_session(db)
    if batch_ids is None:
        batch_ids = [b.id for b in db.scalars(select(m.Batch).order_by(m.Batch.code))]
    batch_ids = _check_batches(db, batch_ids)
    if strategies == []:
        raise RoutineError("Select at least one strategy.", 422)
    strategies = list(dict.fromkeys(strategies or STRATEGIES))
    unknown = [s for s in strategies if s not in STRATEGIES]
    if unknown:
        raise RoutineError(f"Unknown strategy: {', '.join(unknown)}")
    problem = build_problem(db, sess, batch_ids)
    if not problem.sessions:
        raise RoutineError("The selected batches have no course assignments to schedule.")
    issues = static_checks(problem)
    if issues:
        diag = explain_infeasibility(problem)
        return {"run_key": None, "options": [], "feasible": False, "diagnostics": diag}

    run_key = uuid.uuid4().hex[:12]
    solved = []  # solve everything before writing, so no database lock is held while the solver runs
    previous: list[list[Placement]] = []
    diag = None
    # Establish the comparison baseline even if the request lists it last.
    balanced_rooms = None
    for strat in sorted(strategies, key=lambda s: s != "balanced"):
        limit = balanced_rooms if strat == "max_room_util" else None
        res = solve(problem, strat, avoid=previous, time_limit=time_limit, room_limit=limit)
        if not res.ok and previous:
            res = solve(problem, strat, time_limit=time_limit, room_limit=limit)  # diversity too strict → drop it
        if res.status == "UNKNOWN":
            diag = _timeout_diagnostics()
            break
        if not res.ok:
            diag = explain_infeasibility(problem)
            best = solve(problem, strat, allow_partial=True, time_limit=time_limit)
            if best.ok and best.placements:
                solved.append((strat, best, " (best effort – INVALID)", "Best-effort partial routine: not all classes could be placed", None))
            break
        if strat == "balanced":
            balanced_rooms = len({p.room_id for p in res.placements})
        previous.append(res.placements)
        solved.append((strat, res, "", f"Generated ({STRATEGIES[strat]['label']})", res.objective))
    options = []
    for strat, res, suffix, note, objective in sorted(solved, key=lambda item: strategies.index(item[0])):
        routine = _new_routine(db, sess, run_key, strat, batch_ids, user_id, name_prefix, suffix=suffix)
        v = save_version(db, routine, problem, res.placements, note=note, user_id=user_id, solver_status=res.status, objective=objective)
        options.append(_summary(routine, v))
    db.commit()
    return {"run_key": run_key, "options": options, "feasible": diag is None, "diagnostics": diag}


def _timeout_diagnostics() -> dict:
    return {
        "summary": "The solver ran out of time before completing the requested search.",
        "issues": [{"code": "TIMEOUT", "bottleneck": "Search time limit reached.",
                    "fixes": ["Increase the time limit and try again."]}],
        "core": [],
    }


def _new_routine(db, sess, run_key, strat, batch_ids, user_id, prefix, suffix="") -> m.GeneratedRoutine:
    r = m.GeneratedRoutine(
        academic_session_id=sess.id,
        run_key=run_key,
        name=f"{prefix} – {STRATEGIES[strat]['label']}{suffix}",
        strategy=strat,
        batch_ids=list(batch_ids),
        created_by=user_id,
    )
    db.add(r)
    db.flush()
    return r


def _summary(routine: m.GeneratedRoutine, v: m.RoutineVersion) -> dict:
    return {
        "routine_id": routine.id,
        "name": routine.name,
        "strategy": routine.strategy,
        "strategy_label": STRATEGIES.get(routine.strategy, {}).get("label", routine.strategy),
        "strategy_description": STRATEGIES.get(routine.strategy, {}).get("description", ""),
        "version_id": v.id,
        "version_no": v.version_no,
        "is_valid": v.is_valid,
        "conflict_free": v.is_valid,
        "metrics": v.metrics,
        "conflicts": v.conflicts,
    }


# ============================================================================ regeneration
def regenerate(
    db: Session,
    routine: m.GeneratedRoutine,
    *,
    user_id: int | None,
    mode: str = "partial",
    add_batch_ids: list[int] | None = None,
    affected_faculty: list[int] | None = None,
    affected_batches: list[int] | None = None,
    note: str | None = None,
    time_limit: float | None = None,
) -> dict:
    """Re-solve after constraint/data changes.

    partial: keep every existing class that is still valid and not touched by the change
             fixed; re-place only conflicting/affected classes (and any new batch).
             Falls back to full regeneration (warm-started) when that is impossible.
    full   : re-solve everything, warm-started from the current version.
    """
    base = latest_version(routine)
    if add_batch_ids:
        _check_batches(db, add_batch_ids)
    problem = problem_for(db, routine, base, extra_batches=add_batch_ids)
    if not problem.sessions:
        raise RoutineError("There are no remaining course assignments to schedule.", 409)
    base_pl = [p for p in placements_of(base) if p.key in problem._by_key]
    hints = {p.key: p for p in base_pl}
    conflicts = validate(problem, base_pl)
    touched = {k for c in conflicts for k in (tuple(map(int, x.split(":"))) for x in c.classes)}
    for p in base_pl:
        s = problem.session(p.key)
        if (affected_faculty and s.faculty_id in affected_faculty) or (affected_batches and s.batch_id in affected_batches):
            touched.add(p.key)
    # whole meeting groups of a touched course are released together (distinct-day rule)
    touched_ca = {k[0] for k in touched}
    issues = static_checks(problem)
    if issues:
        return {"ok": False, "diagnostics": explain_infeasibility(problem), "version": None}

    used_mode = mode
    res = None
    if mode == "partial":
        fixed = {p.key: p for p in base_pl if p.ca_id not in touched_ca}
        res = solve(problem, routine.strategy, fixed=fixed, hints=hints, time_limit=time_limit)
        if not res.ok:
            used_mode = "full (partial timed out)" if res.status == "UNKNOWN" else "full (partial was impossible)"
            res = None
    if res is None:
        res = solve(problem, routine.strategy, hints=hints, time_limit=time_limit)
    if not res.ok:
        diag = _timeout_diagnostics() if res.status == "UNKNOWN" else explain_infeasibility(problem)
        return {"ok": False, "diagnostics": diag, "version": None}
    moved = sum(1 for p in res.placements if p.key in hints and (hints[p.key].day, hints[p.key].start, hints[p.key].room_id) != (p.day, p.start, p.room_id))
    added = sum(1 for p in res.placements if p.key not in hints)
    if add_batch_ids:
        _snapshot_scope(routine)
        routine.batch_ids = sorted(problem.batches)
    v = save_version(
        db,
        routine,
        problem,
        res.placements,
        note=note or f"Regenerated ({used_mode}): {moved} class(es) moved, {added} added",
        user_id=user_id,
        solver_status=res.status,
        objective=res.objective,
    )
    db.commit()
    return {"ok": True, "mode": used_mode, "moved": moved, "added": added, "version": _summary(routine, v)}


# ============================================================================ manual editing
@dataclass
class EditResult:
    placements: list[Placement]
    overrides: dict
    target: tuple[int, int]
    problem: Problem
    changed: Placement


def _apply_edit(db: Session, routine, version, class_id: int, day: int | None, start_slot: int | None, room_id: int | None, faculty_id: int | None) -> EditResult:
    cls = next((c for c in version.classes if c.id == class_id), None)
    if cls is None:
        raise RoutineError("Class not found in this version", 404)
    overrides = faculty_overrides_of(db, version)
    key = (cls.course_assignment_id, cls.session_index)
    if faculty_id is not None:
        if db.get(m.Faculty, faculty_id) is None:
            raise RoutineError("Faculty not found", 404)
        overrides[key] = faculty_id
    problem = build_problem(db, db.get(m.AcademicSession, routine.academic_session_id), routine.batch_ids or None, faculty_overrides=overrides)
    if day is not None and day not in problem.grid.working_days:
        raise RoutineError("Select a working day.", 422)
    if start_slot is not None and not 0 <= start_slot <= problem.grid.slots_per_day - cls.num_slots:
        raise RoutineError("The class must fit inside the timetable.", 422)
    if room_id is not None and room_id not in problem.rooms:
        raise RoutineError("Room not found or inactive.", 422)
    placements = placements_of(version)
    _check_sessions(problem, placements)
    # Imported split meetings share a session key. Move only the selected row.
    changed = placements[version.classes.index(cls)]
    if day is not None:
        changed.day = day
    if start_slot is not None:
        changed.start = start_slot
    if room_id is not None:
        changed.room_id = room_id
    return EditResult(placements, overrides, key, problem, changed)


def preview_edit(db: Session, routine, version, class_id: int, *, day=None, start_slot=None, room_id=None, faculty_id=None) -> dict:
    er = _apply_edit(db, routine, version, class_id, day, start_slot, room_id, faculty_id)
    conflicts = validate(er.problem, er.placements)
    mine = [c for c in conflicts if ckey(er.target) in c.classes]
    return {
        "valid": not conflicts,
        "conflicts": [c.to_dict() for c in mine],
        "all_conflicts": len(conflicts),
        "suggestions": suggest_slots(er.problem, er.placements, er.target) if mine else [],
    }


def apply_edit(db: Session, routine, version, class_id: int, *, user_id: int | None, day=None, start_slot=None, room_id=None, faculty_id=None, force: bool = False) -> dict:
    er = _apply_edit(db, routine, version, class_id, day, start_slot, room_id, faculty_id)
    conflicts = validate(er.problem, er.placements)
    if conflicts and not force:
        mine = [c.to_dict() for c in conflicts if ckey(er.target) in c.classes]
        raise RoutineError(
            "This change creates conflicts",
            409,
            {"conflicts": mine or [c.to_dict() for c in conflicts], "suggestions": suggest_slots(er.problem, er.placements, er.target)},
        )
    s = er.problem.session(er.target)
    p = er.changed
    g = er.problem.grid
    room = er.problem.rooms.get(p.room_id)
    note = f"Manual edit: {s.course_code} ({er.problem.who(s)}) → {DAY_NAMES[p.day]} {g.slot_start_time(p.start)}, room {room.number if room else p.room_id}"
    if faculty_id is not None:
        note += f", faculty {er.problem.faculty[faculty_id].name}"
    p.locked = True
    v = save_version(db, routine, er.problem, er.placements, note=note, user_id=user_id, faculty_overrides=er.overrides)
    db.commit()
    return _summary(routine, v)


def suggest_slots(problem: Problem, placements: list[Placement], key: tuple[int, int], limit: int = 8) -> list[dict]:
    """Valid alternative (day, start, room) placements for one class, best first."""
    _check_sessions(problem, placements)
    s = problem.session(key)
    g = problem.grid
    # A whole-session suggestion would incorrectly replace just one fragment.
    if sum(p.key == key for p in placements) != 1:
        return []
    others = [p for p in placements if p.key != key]
    fac_busy, batch_busy, room_busy = set(), set(), set()
    ca_days = set()
    for p in others:
        o = problem.session(p.key)
        for t in p.slots:
            if o.faculty_id == s.faculty_id:
                fac_busy.add((p.day, t))
            if set(o.groups) & set(s.groups):  # shares a section with the class being moved
                batch_busy.add((p.day, t))
            room_busy.add((p.room_id, p.day, t))
        if p.ca_id == s.ca_id:
            ca_days.add(p.day)
    current = next((p for p in placements if p.key == key), None)
    rooms = sorted(problem.compatible_rooms(s), key=lambda r: (current is None or r.id != current.room_id, r.capacity))
    out = []
    for d, st in problem.structural_starts(s):
        cells = [(d, t) for t in range(st, st + s.length)]
        if any(c in fac_busy or c in batch_busy for c in cells):
            continue
        if d in ca_days:
            continue
        for r in rooms:
            if any((r.id, d, t) in room_busy for t in range(st, st + s.length)):
                continue
            trial = others + [Placement(s.ca_id, s.index, d, st, s.length, r.id)]
            if any(ckey(key) in c.classes for c in validate(problem, trial)):
                continue
            score = 0
            if current:
                score += 0 if d == current.day else 3
                score += abs(st - current.start)
                score += 0 if r.id == current.room_id else 1
            if s.pref_days and d not in s.pref_days:
                score += 4
            out.append(
                {
                    "day": d,
                    "day_name": DAY_NAMES[d],
                    "start_slot": st,
                    "start_time": g.slot_start_time(st),
                    "end_time": g.slot_end_time(st + s.length - 1),
                    "room_id": r.id,
                    "room_number": r.number,
                    "score": score,
                }
            )
            break  # best-fitting free room for this slot
    out.sort(key=lambda x: (x["score"], x["day"], x["start_slot"]))
    return out[:limit]


def revalidate(db: Session, routine: m.GeneratedRoutine) -> dict:
    """Re-check the latest version against the *current* data and constraints."""
    v = latest_version(routine)
    problem = problem_for(db, routine, v)
    if not problem.sessions:
        raise RoutineError("There are no remaining course assignments to validate.", 409)
    conflicts = validate(problem, placements_of(v))
    for cls in v.classes:
        key = (cls.course_assignment_id, cls.session_index)
        if key not in problem._by_key:
            continue
        if (problem.session(key).batch_id != cls.batch_id
                or problem.grid.slot_start_time(cls.start_slot) != cls.start_time
                or problem.grid.slot_end_time(cls.start_slot + cls.num_slots - 1) != cls.end_time):
            conflicts.append(Conflict(
                "STALE_CLASS", "The batch or academic calendar changed. Regenerate before publishing.",
                classes=[ckey(key)], batch_ids=[cls.batch_id],
            ))
    v.conflicts = [c.to_dict() for c in conflicts]
    v.is_valid = not conflicts
    v.metrics = compute_metrics(problem, placements_of(v), conflicts)
    v.unscheduled = v.metrics["unscheduled"]
    db.commit()
    return _summary(routine, v)


# ============================================================================ publishing
def publish(db: Session, routine: m.GeneratedRoutine, *, user_id: int | None, note: str | None = None) -> m.PublishedRoutine:
    summary = revalidate(db, routine)
    if not summary["is_valid"]:
        raise RoutineError(
            f"Cannot publish: the routine has {len(summary['conflicts'])} unresolved mandatory-constraint violation(s).",
            409,
            {"conflicts": summary["conflicts"]},
        )
    v = latest_version(routine)
    db.execute(update(m.PublishedRoutine).where(m.PublishedRoutine.academic_session_id == routine.academic_session_id).values(is_active=False))
    db.execute(
        update(m.GeneratedRoutine)
        .where(m.GeneratedRoutine.academic_session_id == routine.academic_session_id, m.GeneratedRoutine.status == "published")
        .values(status="archived")
    )
    routine.status = "published"
    pub = m.PublishedRoutine(academic_session_id=routine.academic_session_id, version_id=v.id, published_by=user_id, note=note)
    db.add(pub)
    db.commit()
    return pub


def _snapshot_scope(routine: m.GeneratedRoutine) -> None:
    """Preserve legacy versions before changing the routine's selected batches."""
    for old in routine.versions:
        if old.batch_ids is None:
            old.batch_ids = list(routine.batch_ids or [])


def restore_version(db: Session, routine: m.GeneratedRoutine, version: m.RoutineVersion, *, user_id: int | None) -> dict:
    problem = problem_for(db, routine, version)
    if not problem.sessions:
        raise RoutineError("There are no remaining course assignments to restore.", 409)
    _snapshot_scope(routine)
    routine.batch_ids = sorted(problem.batches)
    v = save_version(db, routine, problem, placements_of(version), note=f"Restored from v{version.version_no}", user_id=user_id, faculty_overrides=faculty_overrides_of(db, version))
    db.commit()
    return _summary(routine, v)


def compatible_room_ids(problem: Problem, key) -> list[int]:
    s = problem.session(key)
    return [r.id for r in problem.rooms.values() if room_type_ok(s, r)]
