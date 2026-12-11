"""Explain *why* no valid routine exists and suggest concrete fixes.

Two layers:
1. Static capacity analysis (exact, instant): impossible rooms, overloaded faculty, batches
   whose required hours exceed their available time, room-type demand above supply.
2. Minimal conflicting rule set: every relaxable constraint group is attached to an
   assumption literal, CP-SAT returns an infeasible core, and a deletion pass shrinks it to a
   minimal set — the exact combination of rules that cannot hold together.
"""
from __future__ import annotations

from collections import defaultdict

from .problem import DAY_NAMES, Problem, room_type_ok
from .solver import ModelBuilder


def _h(problem: Problem, slots: int) -> str:
    return f"{slots * problem.grid.slot_minutes / 60:g}h"


def static_checks(problem: Problem) -> list[dict]:
    g = problem.grid
    issues: list[dict] = []
    hard_groups = problem.groups

    # 1. every session needs at least one compatible room
    for ca in problem.assignments.values():
        s = next(x for x in problem.sessions if x.ca_id == ca.ca_id)
        b = problem.batches[s.batch_id]
        if problem.compatible_rooms(s):
            continue
        typed = [r for r in problem.rooms.values() if room_type_ok(s, r)]
        need = s.required_room_type or ("laboratory" if s.is_lab else "classroom")
        if not typed:
            issues.append(
                dict(
                    code="ROOM_TYPE_SHORTAGE",
                    bottleneck=f"No room of type '{need}' exists for {s.course_code} ({problem.who(s)}).",
                    fixes=[f"Add a '{need}' room with at least {s.size} seats.", f"Change the required room type of {s.course_code}."],
                )
            )
        else:
            biggest = max(r.capacity for r in typed)
            issues.append(
                dict(
                    code="ROOM_CAPACITY_SHORTAGE",
                    bottleneck=f"Batch {problem.who(s)} has {s.size} students but the largest '{need}' room seats only {biggest} ({s.course_code}).",
                    fixes=[
                        f"Add or reassign a '{need}' room with ≥ {s.size} seats.",
                        f"Teach {s.course_code} to batch {b.code} by section (sections of ≤ {biggest} students) instead of merged."
                        if b.sections
                        else f"Split batch {b.code} into sections of ≤ {biggest} students and assign {s.course_code} per section.",
                    ],
                )
            )

    # 2. session longer than any continuous window of the day
    for ca in problem.assignments.values():
        s = next(x for x in problem.sessions if x.ca_id == ca.ca_id)
        if not problem.structural_starts(s):
            issues.append(
                dict(
                    code="SESSION_TOO_LONG",
                    bottleneck=f"{s.course_code} needs {_h(problem, s.length)} in one block but no break-free window is that long.",
                    fixes=[f"Allow {s.course_code} to be split, shorten its session duration, or move a break."],
                )
            )

    # helper: free cells for a session after hard per-session groups
    def free_cells(s) -> set[tuple[int, int]]:
        cells = {(d, t) for d in g.working_days for t in range(g.slots_per_day) if not g.is_break(d, t)}
        for grp in hard_groups:
            if s.key in grp.forbidden:
                cells -= grp.forbidden[s.key]
            if s.key in grp.allowed_days:
                cells = {c for c in cells if c[0] in grp.allowed_days[s.key]}
        return cells

    # 3. faculty weekly load vs cap and vs available time
    for fid, sess in problem.faculty_sessions().items():
        f = problem.faculty[fid]
        need = sum(s.length for s in sess)
        if need > f.max_week_slots:
            courses = sorted({s.course_code + "/" + problem.who(s) for s in sess})
            issues.append(
                dict(
                    code="FACULTY_OVERLOAD",
                    bottleneck=f"{f.name} is assigned {_h(problem, need)}/week but the weekly cap is {_h(problem, f.max_week_slots)}.",
                    fixes=[f"Raise {f.name}'s weekly cap to ≥ {_h(problem, need)}.", f"Reassign one of: {', '.join(courses)}."],
                )
            )
        avail = set()
        for s in sess:
            avail |= free_cells(s)
        if need > len(avail):
            issues.append(
                dict(
                    code="FACULTY_AVAILABILITY_SHORTAGE",
                    bottleneck=f"{f.name} must teach {_h(problem, need)}/week but is available only {_h(problem, len(avail))}.",
                    fixes=[f"Extend {f.name}'s availability.", f"Move some of {f.name}'s courses to another faculty member."],
                )
            )
        days_avail = len({d for d, _ in avail})
        if need > f.max_day_slots * days_avail:
            issues.append(
                dict(
                    code="FACULTY_DAILY_CAP_SHORTAGE",
                    bottleneck=f"{f.name} needs {_h(problem, need)}/week but daily cap {_h(problem, f.max_day_slots)} × {days_avail} available days is smaller.",
                    fixes=[f"Raise {f.name}'s daily cap or add available days."],
                )
            )

    # 4. batch load vs available time
    for gk, sess in problem.group_sessions().items():
        b = problem.batches[gk[0]]
        need = sum(s.length for s in sess)
        avail = set()
        for s in sess:
            avail |= free_cells(s)
        if need > len(avail):
            issues.append(
                dict(
                    code="BATCH_TIME_SHORTAGE",
                    bottleneck=f"{problem.group_label(gk)} needs {_h(problem, need)}/week of classes but only {_h(problem, len(avail))} of allowed time remains.",
                    fixes=[f"Relax time restrictions on batch {b.code}.", "Extend university hours or add a working day."],
                )
            )

    # 5. room-type supply vs demand
    demand: dict[str, int] = defaultdict(int)
    for s in problem.sessions:
        key = s.required_room_type or ("Lab" if s.is_lab else "Classroom (any)")
        demand[key] += s.length
    open_cells = sum(1 for d in g.working_days for t in range(g.slots_per_day) if not g.is_break(d, t))
    for key, need in demand.items():
        rooms = [
            r
            for r in problem.rooms.values()
            if any(room_type_ok(s, r) for s in problem.sessions if (s.required_room_type or ("Lab" if s.is_lab else "Classroom (any)")) == key)
        ]
        supply = len(rooms) * open_cells
        if rooms and need > supply:
            issues.append(
                dict(
                    code="ROOM_TIME_SHORTAGE",
                    bottleneck=f"'{key}' rooms are needed for {_h(problem, need)}/week but only {_h(problem, supply)} of room time exists.",
                    fixes=[f"Add another '{key}' room.", "Extend opening hours."],
                )
            )
    return issues


def explain_infeasibility(problem: Problem, time_limit: float = 10.0) -> dict:
    """Return {summary, issues:[{code,bottleneck,fixes}], core:[group labels]}."""
    issues = static_checks(problem)
    if issues:
        return dict(
            summary="No valid routine exists: " + issues[0]["bottleneck"],
            issues=issues,
            core=[],
        )
    keys = {grp.key for grp in problem.groups}
    mb = ModelBuilder(problem, assumption_groups=keys, optimize=False)
    mb.build()
    res = mb.solve(time_limit=time_limit, workers=1)
    if res.ok:
        return dict(summary="The full problem is actually feasible.", issues=[], core=[])
    core = list(res.core)
    if res.status != "INFEASIBLE":
        return dict(
            summary="The solver could not find a valid routine within the time limit; the problem may be very tight.",
            issues=[dict(code="TIMEOUT", bottleneck="Search time limit reached.", fixes=["Increase SOLVER_TIME_LIMIT or relax constraints."])],
            core=[],
        )
    if not core:
        # Infeasible even with every relaxable rule dropped → structural (hours/breaks/clashes).
        return dict(
            summary="No valid routine exists even without optional rules: the weekly demand of shared faculty, batches and rooms cannot fit the university hours.",
            issues=[
                dict(
                    code="STRUCTURAL",
                    bottleneck="Shared faculty/rooms are over-subscribed during the available hours.",
                    fixes=["Add rooms of the scarce type", "Extend working hours or days", "Reassign courses of the busiest faculty members"],
                )
            ],
            core=[],
        )
    # deletion-based minimisation of the core
    minimal = list(core)
    for key in list(core):
        trial = [k for k in minimal if k != key]
        mb2 = ModelBuilder(problem, assumption_groups=set(trial), relaxed_groups=keys - set(trial), optimize=False)
        mb2.build()
        r2 = mb2.solve(time_limit=max(2.0, time_limit / 4), workers=1)
        if r2.status == "INFEASIBLE":
            minimal = trial
    by_key = {grp.key: grp for grp in problem.groups}
    groups = [by_key[k] for k in minimal if k in by_key]
    labels = [grp.label for grp in groups]
    issues = [
        dict(code=grp.kind, bottleneck=f"Conflicting rule: {grp.label}.", fixes=[grp.fix]) for grp in groups
    ]
    summary = (
        "No valid routine exists. These rules cannot all hold at the same time: " + "; ".join(labels) + "."
        if len(labels) > 1
        else f"No valid routine exists because of: {labels[0] if labels else 'unknown rule'}."
    )
    return dict(summary=summary, issues=issues, core=labels)


__all__ = ["explain_infeasibility", "static_checks", "DAY_NAMES"]
