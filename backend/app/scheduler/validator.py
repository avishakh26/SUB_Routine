"""Deterministic, solver-independent validation of a schedule.

Every routine (solver output, manual edit, imported file) passes through ``validate`` before
it can be called conflict-free or published.  It re-checks every mandatory constraint from
scratch on plain placements, so a solver bug can never produce a falsely "valid" routine.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field

from .problem import DAY_NAMES, Placement, Problem, room_type_ok

HARD_TYPES = {
    "FACULTY_DOUBLE_BOOKING": "Faculty double-booked",
    "ROOM_DOUBLE_BOOKING": "Room double-booked",
    "BATCH_OVERLAP": "Batch has simultaneous classes",
    "ROOM_TYPE_MISMATCH": "Wrong room type",
    "ROOM_CAPACITY": "Room too small",
    "FACULTY_UNAVAILABLE": "Faculty unavailable",
    "ROOM_UNAVAILABLE": "Room unavailable / maintenance",
    "WEEKLY_HOURS_MISMATCH": "Weekly hours not met",
    "LAB_SPLIT": "Lab session split",
    "OUTSIDE_HOURS": "Outside university hours",
    "BREAK_VIOLATION": "Class during a break",
    "FACULTY_DAILY_LIMIT": "Faculty daily hour cap exceeded",
    "FACULTY_WEEKLY_LIMIT": "Faculty weekly hour cap exceeded",
    "BATCH_TIME_RESTRICTION": "Batch time restriction violated",
    "PINNED_DAY_VIOLATION": "Course day rule violated",
    "SAME_DAY_REPEAT": "Course repeated on the same day",
    "BATCH_DAILY_LIMIT": "Batch daily hour cap exceeded",
    "CONTINUOUS_CLASSES": "Too many hours of classes in a row",
    "UNSCHEDULED": "Class not scheduled",
    "UNKNOWN_ROOM": "Unknown room",
    "STALE_CLASS": "Class no longer matches its batch or calendar",
    "UNKNOWN_SESSION": "Class no longer matches an assignment",
    "SESSION_DURATION": "Incorrect meeting duration",
}


@dataclass
class Conflict:
    type: str
    message: str
    day: int | None = None
    start: str | None = None
    end: str | None = None
    classes: list[str] = field(default_factory=list)  # "ca_id:index"
    batch_ids: list[int] = field(default_factory=list)
    faculty_ids: list[int] = field(default_factory=list)
    room_ids: list[int] = field(default_factory=list)
    severity: str = "hard"

    @property
    def title(self) -> str:
        return HARD_TYPES.get(self.type, self.type)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["title"] = self.title
        return d


def ckey(key: tuple[int, int]) -> str:
    return f"{key[0]}:{key[1]}"


def _label(problem: Problem, p: Placement) -> str:
    s = problem.session(p.key)
    return f"{s.course_code} ({problem.who(s)})"


def _when(problem: Problem, day: int, start: int, end: int) -> str:
    g = problem.grid
    return f"{DAY_NAMES[day]} {g.slot_start_time(start)}-{g.slot_end_time(end - 1)}"


def validate(problem: Problem, placements: list[Placement]) -> list[Conflict]:
    g = problem.grid
    S = g.slots_per_day
    out: list[Conflict] = []
    seen: set[tuple] = set()

    def add(c: Conflict, dedupe: tuple) -> None:
        if dedupe in seen:
            return
        seen.add(dedupe)
        out.append(c)

    known = []
    for p in placements:
        if p.key not in problem._by_key:
            add(Conflict("UNKNOWN_SESSION", "This class no longer matches an active assignment. Regenerate the routine.",
                         classes=[ckey(p.key)]), ("UNKNOWN_SESSION", p.key))
        else:
            known.append(p)
    group_by_key = defaultdict(list)
    for p in known:
        group_by_key[p.key].append(p)

    # ------------------------------------------------------------ per placement checks
    for p in known:
        s = problem.session(p.key)
        b = problem.batches[s.batch_id]
        f = problem.faculty[s.faculty_id]
        lbl = _label(problem, p)
        base = dict(classes=[ckey(p.key)], batch_ids=[b.id], faculty_ids=[f.id], room_ids=[p.room_id], day=p.day)
        if p.day not in g.working_days or p.start < 0 or p.start + p.length > S:
            add(Conflict("OUTSIDE_HOURS", f"{lbl} is outside university working days/hours.", **base), ("OH", p.key, p.day, p.start))
            continue
        base.update(start=g.slot_start_time(p.start), end=g.slot_end_time(p.start + p.length - 1))
        brk = [k for k in p.slots if g.is_break(p.day, k)]
        if brk:
            lab = g.break_labels.get((p.day, brk[0]), "break")
            add(Conflict("BREAK_VIOLATION", f"{lbl} overlaps the {lab} on {DAY_NAMES[p.day]} at {g.slot_start_time(brk[0])}.", **base), ("BR", p.key, p.day, p.start))
        room = problem.rooms.get(p.room_id)
        if room is None:
            add(Conflict("UNKNOWN_ROOM", f"{lbl} is assigned to an unknown or inactive room.", **base), ("UR", p.key))
            continue
        if not room_type_ok(s, room):
            need = s.required_room_type or ("a laboratory" if s.is_lab else "an ordinary classroom")
            add(
                Conflict(
                    "ROOM_TYPE_MISMATCH",
                    f"{lbl} is a {s.course_type} course and needs {need}, but room {room.number} is a {room.type_name}.",
                    **base,
                ),
                ("RT", p.key, p.room_id),
            )
        if room.capacity < s.size:
            add(
                Conflict("ROOM_CAPACITY", f"{'Batch ' + problem.who(s)} has {s.size} students but room {room.number} seats {room.capacity}.", **base),
                ("RC", p.key, p.room_id),
            )
        # relaxable groups
        for grp in problem.groups:
            cells = grp.forbidden.get(p.key)
            if cells:
                hit = [k for k in p.slots if (p.day, k) in cells]
                if hit:
                    add(Conflict(grp.kind, f"{lbl} at {_when(problem, p.day, p.start, p.start + p.length)} violates: {grp.label}.", **base), (grp.key, p.key, p.day, p.start))
            days = grp.allowed_days.get(p.key)
            if days is not None and p.day not in days:
                add(
                    Conflict(grp.kind, f"{lbl} must be on {', '.join(DAY_NAMES[d] for d in sorted(days))} ({grp.label}).", **base),
                    (grp.key, p.key, "day"),
                )
            for rid, d, slots in grp.room_blocks:
                if rid == p.room_id and d == p.day and any(k in slots for k in p.slots):
                    add(Conflict(grp.kind, f"{lbl} uses room {room.number} while it is unavailable: {grp.label}.", **base), (grp.key, p.key, p.day, p.start))

    # ------------------------------------------------------------ pairwise overlaps
    occ_fac: dict[tuple, list[Placement]] = defaultdict(list)
    occ_room: dict[tuple, list[Placement]] = defaultdict(list)
    occ_batch: dict[tuple, list[Placement]] = defaultdict(list)
    for p in known:
        s = problem.session(p.key)
        for k in p.slots:
            occ_fac[(s.faculty_id, p.day, k)].append(p)
            occ_room[(p.room_id, p.day, k)].append(p)
            for gk in s.groups:  # sections attending this class
                occ_batch[(gk, p.day, k)].append(p)

    def overlaps(occ, ctype, who):
        for (eid, day, k), ps in sorted(occ.items(), key=lambda kv: kv[0]):
            if len(ps) < 2:
                continue
            for i in range(len(ps)):
                for j in range(i + 1, len(ps)):
                    a, b2 = ps[i], ps[j]
                    if a is b2:
                        continue
                    pair = tuple(sorted([(a.key, a.day, a.start), (b2.key, b2.day, b2.start)]))
                    sa, sb = problem.session(a.key), problem.session(b2.key)
                    st = max(a.start, b2.start)
                    en = min(a.start + a.length, b2.start + b2.length)
                    add(
                        Conflict(
                            ctype,
                            f"{who(eid)} has {_label(problem, a)} and {_label(problem, b2)} at the same time "
                            f"({_when(problem, day, st, en)}).",
                            day=day,
                            start=g.slot_start_time(st),
                            end=g.slot_end_time(en - 1),
                            classes=[ckey(a.key), ckey(b2.key)],
                            batch_ids=sorted({sa.batch_id, sb.batch_id}),
                            faculty_ids=sorted({sa.faculty_id, sb.faculty_id}),
                            room_ids=sorted({a.room_id, b2.room_id}),
                        ),
                        (ctype, eid, pair),
                    )

    overlaps(occ_fac, "FACULTY_DOUBLE_BOOKING", lambda i: problem.faculty[i].name)
    overlaps(occ_room, "ROOM_DOUBLE_BOOKING", lambda i: f"Room {problem.rooms[i].number}" if i in problem.rooms else f"Room #{i}")
    overlaps(occ_batch, "BATCH_OVERLAP", problem.group_label)

    # ------------------------------------------------------------ session integrity
    for s in problem.sessions:
        frags = sorted(group_by_key.get(s.key, []), key=lambda p: (p.day, p.start))
        lbl = f"{s.course_code} ({problem.who(s)})"
        base = dict(classes=[ckey(s.key)], batch_ids=[s.batch_id], faculty_ids=[s.faculty_id])
        if not frags:
            add(Conflict("UNSCHEDULED", f"Meeting {s.index + 1} of {lbl} is not scheduled.", **base), ("UN", s.key))
            continue
        if sum(p.length for p in frags) != s.length:
            add(Conflict("SESSION_DURATION", f"Meeting {s.index + 1} of {lbl} requires {s.length * g.slot_minutes} minutes.",
                         **base), ("DURATION", s.key))
        if len(frags) > 1:
            contiguous = all(
                frags[i].day == frags[i + 1].day
                and frags[i].start + frags[i].length == frags[i + 1].start
                and frags[i].room_id == frags[i + 1].room_id
                for i in range(len(frags) - 1)
            )
            if not contiguous and not s.allow_split:
                where = "; ".join(_when(problem, p.day, p.start, p.start + p.length) for p in frags)
                kind = "Lab" if s.is_lab else "Class"
                add(
                    Conflict("LAB_SPLIT", f"{kind} session {lbl} must run in consecutive slots but is split: {where}.", room_ids=sorted({p.room_id for p in frags}), **base),
                    ("LS", s.key),
                )

    # ------------------------------------------------------------ weekly hours per course
    placed_slots: dict[int, int] = defaultdict(int)
    for p in known:
        placed_slots[p.ca_id] += p.length
    for ca in problem.assignments.values():
        got = placed_slots.get(ca.ca_id, 0)
        need = ca.sessions * ca.session_length
        if got != need:
            hrs = lambda x: x * g.slot_minutes / 60  # noqa: E731
            add(
                Conflict(
                    "WEEKLY_HOURS_MISMATCH",
                    f"{ca.course_code} ({problem.who_ca(ca.ca_id)}) has {hrs(got):g}h scheduled per week; requires {hrs(need):g}h.",
                    classes=[ckey((ca.ca_id, i)) for i in range(ca.sessions)],
                    batch_ids=[ca.batch_id],
                    faculty_ids=[ca.faculty_id],
                ),
                ("WH", ca.ca_id),
            )

    # ------------------------------------------------------------ daily/weekly caps & distinct days
    fac_day: dict[tuple[int, int], int] = defaultdict(int)
    fac_week: dict[int, int] = defaultdict(int)
    batch_day: dict[tuple, int] = defaultdict(int)  # ((batch, section), day) -> slots
    ca_day: dict[tuple[int, int], set] = defaultdict(set)
    for p in known:
        s = problem.session(p.key)
        fac_day[(s.faculty_id, p.day)] += p.length
        fac_week[s.faculty_id] += p.length
        for gk in s.groups:
            batch_day[(gk, p.day)] += p.length
        ca_day[(p.ca_id, p.day)].add(p.index)
    hrs = lambda x: x * g.slot_minutes / 60  # noqa: E731
    for grp in problem.groups:
        if grp.daily_cap:
            fid, cap = grp.daily_cap
            for d in g.working_days:
                if fac_day.get((fid, d), 0) > cap:
                    add(
                        Conflict(grp.kind, f"{problem.faculty[fid].name} teaches {hrs(fac_day[(fid, d)]):g}h on {DAY_NAMES[d]} (cap {hrs(cap):g}h).", day=d, faculty_ids=[fid],
                                 classes=[ckey(p.key) for p in known if p.day == d and problem.session(p.key).faculty_id == fid]),
                        (grp.key, d),
                    )
        if grp.batch_daily_cap:
            bid, cap = grp.batch_daily_cap
            for gk in sorted({k[0] for k in batch_day if k[0][0] == bid}):
                for d in g.working_days:
                    if batch_day.get((gk, d), 0) > cap:
                        add(
                            Conflict(grp.kind, f"{problem.group_label(gk)} has {hrs(batch_day[(gk, d)]):g}h on {DAY_NAMES[d]} (cap {hrs(cap):g}h).", day=d, batch_ids=[bid],
                                     classes=[ckey(p.key) for p in known if p.day == d and gk in problem.session(p.key).groups]),
                            (grp.key, gk, d),
                        )
        if grp.distinct_days_ca is not None:
            ca = problem.assignments[grp.distinct_days_ca]
            for d in g.working_days:
                idx = ca_day.get((ca.ca_id, d), set())
                if len(idx) > 1:
                    add(
                        Conflict(
                            grp.kind,
                            f"{ca.course_code} ({problem.who_ca(ca.ca_id)}) meets {len(idx)} times on {DAY_NAMES[d]}.",
                            day=d,
                            classes=[ckey((ca.ca_id, i)) for i in sorted(idx)],
                            batch_ids=[ca.batch_id],
                            faculty_ids=[ca.faculty_id],
                        ),
                        (grp.key, d),
                    )
    for fid, total in fac_week.items():
        f = problem.faculty[fid]
        if total > f.max_week_slots:
            add(Conflict("FACULTY_WEEKLY_LIMIT", f"{f.name} teaches {hrs(total):g}h per week (cap {hrs(f.max_week_slots):g}h).", faculty_ids=[fid],
                         classes=[ckey(p.key) for p in known if problem.session(p.key).faculty_id == fid]), ("FW", fid))
    # ------------------------------------------------------------ continuous classes + rest
    if any(grp.continuous_limit for grp in problem.groups):
        L, R = g.max_continuous_slots, g.min_rest_slots
        W = min(S, L + R)
        by_gday: dict[tuple, list[Placement]] = defaultdict(list)
        for p in known:
            for gk in problem.session(p.key).groups:
                by_gday[(gk, p.day)].append(p)
        for (gk, day), ps in sorted(by_gday.items(), key=lambda kv: (kv[0][0], kv[0][1])):
            occ: dict[int, Placement] = {}
            for p in ps:
                for k in p.slots:
                    occ[k] = p
            for w in range(0, max(1, S - W + 1)):
                inside = [k for k in range(w, w + W) if k in occ]
                if len(inside) > L:
                    first, last = min(inside), max(inside)
                    involved = sorted({ckey(occ[k].key) for k in inside})
                    add(
                        Conflict(
                            "CONTINUOUS_CLASSES",
                            f"{problem.group_label(gk)} has {len(inside) * g.slot_minutes / 60:g}h of classes on {DAY_NAMES[day]} "
                            f"{g.slot_start_time(first)}-{g.slot_end_time(last)} without a {R * g.slot_minutes / 60:g}h break "
                            f"(max {L * g.slot_minutes / 60:g}h in a row).",
                            day=day,
                            start=g.slot_start_time(first),
                            end=g.slot_end_time(last),
                            classes=involved,
                            batch_ids=[gk[0]],
                        ),
                        ("CONT", gk, day),
                    )
                    break
    return out
