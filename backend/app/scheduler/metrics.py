"""Quality metrics for comparing alternative routines side by side."""
from __future__ import annotations

from collections import defaultdict
from statistics import pstdev

from .problem import DAY_SHORT, Placement, Problem


def _idle(problem: Problem, items: list[Placement]) -> int:
    """Idle slots between first and last class of a day, excluding break runs."""
    if len(items) < 2:
        return 0
    g = problem.grid
    d = items[0].day
    first = min(p.start for p in items)
    last = max(p.start + p.length for p in items)
    busy = set()
    for p in items:
        busy.update(p.slots)
    return sum(1 for t in range(first, last) if t not in busy and not g.is_break(d, t))


def compute_metrics(problem: Problem, placements: list[Placement], conflicts: list) -> dict:
    g = problem.grid
    h = lambda slots: round(slots * g.slot_minutes / 60, 2)  # noqa: E731
    by_batch_day: dict[tuple[int, int], list[Placement]] = defaultdict(list)
    by_fac_day: dict[tuple[int, int], list[Placement]] = defaultdict(list)
    fac_week: dict[int, int] = defaultdict(int)
    room_used: dict[int, int] = defaultdict(int)
    daily = {DAY_SHORT[d]: 0 for d in g.working_days}
    pref_total = pref_ok = 0
    for p in placements:
        if p.key not in problem._by_key:
            continue
        s = problem.session(p.key)
        for gk in s.groups:  # idle time is per student group (section)
            by_batch_day[(gk, p.day)].append(p)
        by_fac_day[(s.faculty_id, p.day)].append(p)
        fac_week[s.faculty_id] += p.length
        room_used[p.room_id] += p.length
        if p.day in g.working_days:
            daily[DAY_SHORT[p.day]] += 1
        f = problem.faculty[s.faculty_id]
        for days, slots in ((s.pref_days, s.pref_slots), (f.pref_days, f.pref_slots)):
            if days or slots:
                pref_total += 1
                if (not days or p.day in days) and (not slots or all(t in slots for t in p.slots)):
                    pref_ok += 1

    all_groups = [gk for b in problem.batches.values() for gk in b.groups(None)]
    batch_idle = {gk: 0 for gk in all_groups}
    for (bid, _d), items in by_batch_day.items():
        batch_idle[bid] += _idle(problem, items)
    fac_idle = 0
    for (_fid, _d), items in by_fac_day.items():
        fac_idle += _idle(problem, items)

    open_slots = sum(1 for d in g.working_days for t in range(g.slots_per_day) if not g.is_break(d, t))
    used_rooms = [rid for rid in problem.rooms if room_used.get(rid)]
    total_used = sum(room_used.values())
    util_all = total_used / (len(problem.rooms) * open_slots) if problem.rooms and open_slots else 0
    util_used = total_used / (len(used_rooms) * open_slots) if used_rooms and open_slots else 0

    fac_loads = [h(v) for v in fac_week.values()]
    batch_daily_load = defaultdict(list)
    for gk in all_groups:
        for d in g.working_days:
            batch_daily_load[gk].append(sum(p.length for p in by_batch_day.get((gk, d), [])))
    balance = [pstdev([h(x) for x in v]) for v in batch_daily_load.values() if v]

    unscheduled_keys = {c.classes[0] for c in conflicts if getattr(c, "type", None) == "UNSCHEDULED"}
    unscheduled = sorted({f"{problem.assignments[int(k.split(':')[0])].course_code} ({problem.who_ca(int(k.split(':')[0]))})" for k in unscheduled_keys})
    hard = [c for c in conflicts if getattr(c, "severity", "hard") == "hard"]
    nb = max(1, len(all_groups))
    return {
        "total_conflicts": len(hard),
        "conflict_types": _count(c.type for c in hard),
        "classes_scheduled": len(placements),
        "sessions_required": len(problem.sessions),
        "unscheduled": unscheduled,
        "room_utilization": round(util_all * 100, 1),
        "room_utilization_used_rooms": round(util_used * 100, 1),
        "rooms_used": len(used_rooms),
        "rooms_total": len(problem.rooms),
        "room_hours": {problem.rooms[r].number: h(v) for r, v in sorted(room_used.items()) if r in problem.rooms},
        "avg_student_idle_hours_per_week": round(sum(h(v) for v in batch_idle.values()) / nb, 2),
        "student_idle_by_batch": {_group_code(problem, gk): h(v) for gk, v in batch_idle.items()},
        "faculty_idle_hours_total": h(fac_idle),
        "faculty_workload": {problem.faculty[f].name: h(v) for f, v in sorted(fac_week.items(), key=lambda kv: problem.faculty[kv[0]].name)},
        "faculty_workload_stdev": round(pstdev(fac_loads), 2) if len(fac_loads) > 1 else 0.0,
        "faculty_max_daily_hours": max((h(sum(p.length for p in v)) for v in by_fac_day.values()), default=0),
        "daily_distribution": daily,
        "daily_balance_stdev": round(sum(balance) / len(balance), 2) if balance else 0.0,
        "preference_satisfaction": round(100 * pref_ok / pref_total, 1) if pref_total else 100.0,
    }


def _count(items) -> dict:
    out: dict = defaultdict(int)
    for i in items:
        out[i] += 1
    return dict(out)


def _group_code(problem: Problem, gk: tuple[int, int]) -> str:
    b = problem.batches[gk[0]]
    return f"{b.code} {b.sections[gk[1]].name}" if gk[1] else b.code
