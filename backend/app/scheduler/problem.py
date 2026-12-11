"""Pure-data description of a university-wide scheduling problem.

The solver, the validator and the diagnostics all work on these dataclasses, never on ORM
objects, so the engine is deterministic and can be tested without a database.

Time model: each working day is split into equal slots (default 30 min). A global slot
index is ``day * slots_per_day + slot`` so that intervals on different days never overlap.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
DAY_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def to_min(hhmm: str) -> int:
    h, m = hhmm.strip().split(":")
    return int(h) * 60 + int(m)


def to_hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


@dataclass
class Grid:
    working_days: list[int]
    day_start: int  # minutes from midnight
    day_end: int
    slot_minutes: int
    # day -> set of slot indexes that are breaks (base university breaks)
    breaks: dict[int, set[int]] = field(default_factory=dict)
    break_labels: dict[tuple[int, int], str] = field(default_factory=dict)
    max_continuous_slots: int = 6

    @property
    def slots_per_day(self) -> int:
        return (self.day_end - self.day_start) // self.slot_minutes

    def slot_start_time(self, slot: int) -> str:
        return to_hhmm(self.day_start + slot * self.slot_minutes)

    def slot_end_time(self, slot: int) -> str:
        return to_hhmm(self.day_start + (slot + 1) * self.slot_minutes)

    def slot_of(self, hhmm: str, *, ceil: bool = False) -> int:
        """Slot index containing time ``hhmm`` (ceil=True rounds an end-time up)."""
        offset = to_min(hhmm) - self.day_start
        if ceil:
            return max(0, min(self.slots_per_day, -(-offset // self.slot_minutes)))
        return max(0, min(self.slots_per_day, offset // self.slot_minutes))

    def range_slots(self, start: str | None, end: str | None) -> set[int]:
        s = 0 if not start else self.slot_of(start)
        e = self.slots_per_day if not end else self.slot_of(end, ceil=True)
        return set(range(s, e))

    def is_break(self, day: int, slot: int) -> bool:
        return slot in self.breaks.get(day, set())

    def g(self, day: int, slot: int) -> int:
        return day * self.slots_per_day + slot

    def split(self, t: int) -> tuple[int, int]:
        return divmod(t, self.slots_per_day)

    def break_runs(self, day: int) -> list[tuple[int, int]]:
        """Contiguous break runs on a day as (start_slot, end_slot_exclusive)."""
        slots = sorted(self.breaks.get(day, set()))
        runs: list[tuple[int, int]] = []
        for s in slots:
            if runs and runs[-1][1] == s:
                runs[-1] = (runs[-1][0], s + 1)
            else:
                runs.append((s, s + 1))
        return runs


@dataclass
class RoomInfo:
    id: int
    number: str
    name: str
    capacity: int
    type_id: int
    type_name: str
    is_lab: bool
    available_days: list[int] | None = None
    # (day -> blocked slots, group key, label) — maintenance windows
    blocks: list[tuple[int, set[int], str, str]] = field(default_factory=list)


@dataclass
class FacultyInfo:
    id: int
    code: str
    name: str
    max_day_slots: int
    max_week_slots: int
    # None = available whole day. Otherwise day -> allowed slots
    allowed: dict[int, set[int]] | None = None
    unavailable: dict[int, set[int]] = field(default_factory=dict)
    pref_days: list[int] | None = None
    pref_slots: set[int] | None = None


@dataclass
class BatchInfo:
    id: int
    code: str
    size: int
    department: str = ""
    semester: str = ""


@dataclass
class SessionReq:
    """One weekly meeting of a course assignment (the atomic unit the solver places)."""

    ca_id: int
    index: int
    course_id: int
    course_code: str
    course_name: str
    course_type: str  # Theory | Lab
    batch_id: int
    faculty_id: int
    length: int  # in slots
    required_room_type_id: int | None
    required_room_type: str | None
    allow_split: bool = False
    pref_days: list[int] | None = None
    pref_slots: set[int] | None = None

    @property
    def key(self) -> tuple[int, int]:
        return (self.ca_id, self.index)

    @property
    def is_lab(self) -> bool:
        return self.course_type.lower() == "lab"


@dataclass
class AssignmentInfo:
    ca_id: int
    course_code: str
    course_name: str
    course_type: str
    batch_id: int
    faculty_id: int
    weekly_slots: int
    sessions: int
    session_length: int
    allow_split: bool


@dataclass
class Group:
    """A relaxable group of hard constraints, used for infeasibility diagnostics.

    forbidden: session key -> forbidden *occupied* (day, slot) cells (a placement may not
    cover them). allowed_days: session key -> allowed days (pins)."""

    key: str
    kind: str
    label: str
    fix: str
    forbidden: dict[tuple[int, int], set[tuple[int, int]]] = field(default_factory=dict)
    allowed_days: dict[tuple[int, int], set[int]] = field(default_factory=dict)
    # faculty daily cap: (faculty_id, max slots)
    daily_cap: tuple[int, int] | None = None
    # course distinct days: ca_id
    distinct_days_ca: int | None = None
    # room blocks: (room_id, day, slots)
    room_blocks: list[tuple[int, int, set[int]]] = field(default_factory=list)
    # batch daily max load (batch_id, slots)
    batch_daily_cap: tuple[int, int] | None = None


@dataclass
class Placement:
    ca_id: int
    index: int
    day: int
    start: int  # slot
    length: int
    room_id: int
    locked: bool = False

    @property
    def key(self) -> tuple[int, int]:
        return (self.ca_id, self.index)

    @property
    def slots(self) -> range:
        return range(self.start, self.start + self.length)


@dataclass
class Problem:
    grid: Grid
    rooms: dict[int, RoomInfo]
    faculty: dict[int, FacultyInfo]
    batches: dict[int, BatchInfo]
    assignments: dict[int, AssignmentInfo]
    sessions: list[SessionReq]
    groups: list[Group] = field(default_factory=list)

    # ---------------------------------------------------------------- helpers
    def session(self, key: tuple[int, int]) -> SessionReq:
        return self._by_key[key]

    def __post_init__(self) -> None:
        self.reindex()

    def reindex(self) -> None:
        self._by_key = {s.key: s for s in self.sessions}

    def compatible_rooms(self, s: SessionReq) -> list[RoomInfo]:
        size = self.batches[s.batch_id].size
        out = []
        for r in self.rooms.values():
            if r.capacity < size:
                continue
            if not room_type_ok(s, r):
                continue
            out.append(r)
        return out

    def structural_starts(self, s: SessionReq) -> list[tuple[int, int]]:
        """(day, slot) starts that fit within opening hours and do not cross base breaks."""
        g = self.grid
        out = []
        for d in g.working_days:
            for st in range(0, g.slots_per_day - s.length + 1):
                if any(g.is_break(d, k) for k in range(st, st + s.length)):
                    continue
                out.append((d, st))
        return out

    def faculty_blocked(self, f: FacultyInfo, day: int, slot: int) -> bool:
        if f.allowed is not None and slot not in f.allowed.get(day, set()):
            return True
        return slot in f.unavailable.get(day, set())

    def batch_sessions(self) -> dict[int, list[SessionReq]]:
        out: dict[int, list[SessionReq]] = defaultdict(list)
        for s in self.sessions:
            out[s.batch_id].append(s)
        return out

    def faculty_sessions(self) -> dict[int, list[SessionReq]]:
        out: dict[int, list[SessionReq]] = defaultdict(list)
        for s in self.sessions:
            out[s.faculty_id].append(s)
        return out


def room_type_ok(s: SessionReq, r: RoomInfo) -> bool:
    if s.required_room_type_id is not None:
        return r.type_id == s.required_room_type_id
    if s.is_lab:
        return r.is_lab
    return not r.is_lab
