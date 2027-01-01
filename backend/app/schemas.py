"""Pydantic request/response schemas for resource CRUD."""
from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


def _hhmm(cls, v):
    if v is None or v == "":
        return None
    if not re.match(HHMM, v):
        raise ValueError("time must be HH:MM (24h)")
    return v


def _ordered(start: str, end: str, what: str = "end time"):
    """Validator factory: the end time must be after the start time (HH:MM compares as text)."""

    def check(self):
        a, b = getattr(self, start), getattr(self, end)
        if a and b and b <= a:
            raise ValueError(f"{what} must be after {start.replace('_', ' ')}")
        return self

    return model_validator(mode="after")(check)


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------- departments / sessions
class DepartmentBase(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1)


class DepartmentOut(DepartmentBase, ORM):
    id: int


def _required_time(cls, v):
    if not v:
        raise ValueError("time is required")
    return v


class BreakSpec(BaseModel):
    label: str = Field(default="Break", max_length=60)
    start: str
    end: str
    days: Optional[list[int]] = None
    v_time = field_validator("start", "end")(_hhmm)
    v_required = field_validator("start", "end")(_required_time)
    v_order = _ordered("start", "end")

    @field_validator("days")
    @classmethod
    def validate_days(cls, days):
        return _days(cls, days)


class AcademicSessionBase(BaseModel):
    name: str
    is_current: bool = False
    working_days: list[int] = [0, 1, 2, 3, 4]
    day_start: str = "08:30"
    day_end: str = "17:00"
    slot_minutes: int = Field(30, ge=10, le=120)
    breaks: list[BreakSpec] = []
    max_continuous_minutes: int = Field(180, ge=30, le=720)
    min_rest_minutes: int = Field(90, ge=0, le=480)
    v_time = field_validator("day_start", "day_end")(_hhmm)
    v_order = _ordered("day_start", "day_end", "day end")


class AcademicSessionOut(AcademicSessionBase, ORM):
    id: int


class SemesterBase(BaseModel):
    academic_session_id: int
    name: str
    level: int = 1


class SemesterOut(SemesterBase, ORM):
    id: int


# ---------------------------------------------------------------- rooms
class RoomTypeBase(BaseModel):
    name: str
    is_lab: bool = False


class RoomTypeOut(RoomTypeBase, ORM):
    id: int


class RoomBase(BaseModel):
    number: str
    name: str
    building: Optional[str] = None
    capacity: int = Field(ge=1)
    room_type_id: int
    department_id: Optional[int] = None
    available_days: Optional[list[int]] = None
    is_active: bool = True


class RoomOut(RoomBase, ORM):
    id: int


class RoomAvailabilityBase(BaseModel):
    room_id: int
    day: int = Field(ge=0, le=6)
    start_time: str
    end_time: str
    kind: Literal["maintenance", "unavailable"] = "maintenance"
    reason: Optional[str] = None
    v_time = field_validator("start_time", "end_time")(_hhmm)
    v_order = _ordered("start_time", "end_time")


class RoomAvailabilityOut(RoomAvailabilityBase, ORM):
    id: int


# ---------------------------------------------------------------- batches / faculty / courses
class BatchBase(BaseModel):
    code: str
    department_id: int
    semester_id: Optional[int] = None
    student_count: int = Field(ge=1)
    notes: Optional[str] = None


class BatchOut(BatchBase, ORM):
    id: int


class SectionIn(BaseModel):
    batch_id: int
    name: str = Field(min_length=1, max_length=20)
    student_count: int = Field(ge=1)

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("name is required")
        return v


class SectionOut(SectionIn, ORM):
    id: int


def _is_day(v) -> bool:
    return type(v) is int and 0 <= v <= 6


def _is_time(v) -> bool:
    return isinstance(v, str) and re.match(HHMM, v) is not None


def preferences_error(pref: dict) -> Optional[str]:
    """Why faculty preferences cannot be used by the solver, or None if they can."""
    days = pref.get("days")
    if days is not None and not (isinstance(days, list) and all(_is_day(d) for d in days)):
        return "preferences.days must be a list of day numbers 0 (Monday) to 6 (Sunday)"
    for key in ("start", "end"):
        if pref.get(key) not in (None, "") and not _is_time(pref[key]):
            return f"preferences.{key} must be HH:MM (24h)"
    return None


def constraint_error(ctype: str, p: dict) -> Optional[str]:
    """Why a committee rule's parameters cannot be enforced, or None if they can."""
    if ctype == "extra_break" and p.get("batch_id") is not None and type(p["batch_id"]) is not int:
        return "batch_id must be a number"
    ids = {
        "faculty_unavailable": "faculty_id",
        "batch_no_class_after": "batch_id",
        "batch_no_class_before": "batch_id",
        "batch_day_off": "batch_id",
        "max_daily_hours_batch": "batch_id",
        "pin_course_day": "course_assignment_id",
        "avoid_course_day": "course_assignment_id",
        "room_unavailable": "room_id",
    }
    if ctype in ids and type(p.get(ids[ctype])) is not int:
        return f"{ids[ctype]} (a number) is required"
    if ctype in ("batch_day_off", "pin_course_day", "avoid_course_day") and p.get("day") is None:
        return "day is required"
    if p.get("day") is not None and not _is_day(p["day"]):
        return "day must be 0 (Monday) to 6 (Sunday)"
    days = p.get("days")
    if days is not None and not (isinstance(days, list) and all(_is_day(d) for d in days)):
        return "days must be a list of day numbers 0 to 6"
    required = {"batch_no_class_after": ("time",), "batch_no_class_before": ("time",), "extra_break": ("start", "end")}
    for key in required.get(ctype, ()):
        if not p.get(key):
            return f"{key} is required"
    for key in ("time", "start", "end"):
        if p.get(key) not in (None, "") and not _is_time(p[key]):
            return f"{key} must be HH:MM (24h)"
    if p.get("start") and p.get("end") and p["end"] <= p["start"]:
        return "end must be after start"
    if ctype == "max_daily_hours_batch":
        hours = p.get("hours")
        if type(hours) not in (int, float) or not 0 < hours <= 24:
            return "hours must be a number between 0 and 24"
    return None


class FacultyBase(BaseModel):
    code: str
    name: str
    department_id: Optional[int] = None
    email: Optional[str] = None
    max_hours_per_day: float = Field(6, gt=0)
    max_hours_per_week: float = Field(18, gt=0)
    preferences: dict = {}
    special_restrictions: Optional[str] = None


class FacultyIn(FacultyBase):
    code: str = Field(max_length=30)
    name: str = Field(max_length=200)
    email: Optional[str] = Field(default=None, max_length=200)

    @field_validator("code", "name")
    @classmethod
    def _text(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("must not be blank")
        return v.strip()

    @field_validator("email")
    @classmethod
    def _mail(cls, v):
        if v in (None, ""):
            return None
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", v.strip()):
            raise ValueError("enter a valid email address")
        return v.strip()

    @field_validator("max_hours_per_day")
    @classmethod
    def _day(cls, v):
        if v > 24:
            raise ValueError("cannot exceed 24")
        return v

    @field_validator("max_hours_per_week")
    @classmethod
    def _week(cls, v):
        if v > 168:
            raise ValueError("cannot exceed 168")
        return v

    @field_validator("preferences")
    @classmethod
    def _preferences(cls, v: dict) -> dict:
        error = preferences_error(v)
        if error:
            raise ValueError(error)
        return v


class FacultyOut(FacultyBase, ORM):
    id: int


class FacultyAvailabilityBase(BaseModel):
    faculty_id: int
    day: int = Field(ge=0, le=6)
    start_time: str
    end_time: str
    kind: Literal["available", "unavailable", "preferred"] = "unavailable"
    reason: Optional[str] = None
    v_time = field_validator("start_time", "end_time")(_hhmm)
    v_order = _ordered("start_time", "end_time")


class FacultyAvailabilityOut(FacultyAvailabilityBase, ORM):
    id: int


class CourseBase(BaseModel):
    code: str
    name: str
    department_id: Optional[int] = None
    course_type: Literal["Theory", "Lab"] = "Theory"
    credit_hours: float = 3
    weekly_hours: float = Field(3, gt=0)
    sessions_per_week: int = Field(2, ge=1, le=7)
    session_minutes: int = Field(90, ge=10)
    required_room_type_id: Optional[int] = None
    allow_split: bool = False
    special_instructions: Optional[str] = None


class CourseOut(CourseBase, ORM):
    id: int


class CourseAssignmentBase(BaseModel):
    course_id: int
    batch_id: int
    faculty_id: int
    sessions_per_week: Optional[int] = None
    session_minutes: Optional[int] = None
    preferred_days: Optional[list[int]] = None
    preferred_start: Optional[str] = None
    preferred_end: Optional[str] = None
    # None / empty = whole batch; one id = that section; several ids = merged sections
    section_ids: Optional[list[int]] = None
    v_time = field_validator("preferred_start", "preferred_end")(_hhmm)

    @field_validator("section_ids")
    @classmethod
    def _sections(cls, v):
        if not v:
            return None
        return sorted(set(v))
    v_order = _ordered("preferred_start", "preferred_end", "preferred end")


class CourseAssignmentOut(CourseAssignmentBase, ORM):
    id: int


class ConstraintBase(BaseModel):
    academic_session_id: Optional[int] = None
    ctype: Literal[
        "faculty_unavailable",
        "batch_no_class_after",
        "batch_no_class_before",
        "batch_day_off",
        "pin_course_day",
        "avoid_course_day",
        "extra_break",
        "room_unavailable",
        "max_daily_hours_batch",
    ]
    params: dict
    is_hard: bool = True
    weight: int = 10
    is_active: bool = True
    description: Optional[str] = None
    source: str = "manual"


class ConstraintIn(ConstraintBase):
    source: str = Field(default="manual", max_length=20)

    @model_validator(mode="after")
    def _params(self):
        # a rule that is switched off is not enforced, so a broken one can still be disabled
        error = constraint_error(self.ctype, self.params) if self.is_active else None
        if error:
            raise ValueError(error)
        return self


class ConstraintOut(ConstraintBase, ORM):
    id: int


class UserIn(BaseModel):
    email: str = Field(max_length=200)
    full_name: str = Field(max_length=200)
    role: Literal["admin", "committee", "viewer"] = "viewer"
    department_id: Optional[int] = None
    is_active: bool = True
    password: Optional[str] = Field(default=None, min_length=8)

    @field_validator("email")
    @classmethod
    def _mail(cls, v: str) -> str:
        v = v.strip().lower()
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", v):
            raise ValueError("enter a valid email address")
        return v

    @field_validator("full_name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("must not be blank")
        return v.strip()

    @field_validator("password")
    @classmethod
    def _bytes(cls, v):
        if v and len(v.encode()) > 72:
            raise ValueError("password is too long (72 bytes at most)")
        return v


class UserOut(ORM):
    id: int
    email: str
    full_name: str
    role: str
    department_id: Optional[int] = None
    is_active: bool


# ---------------------------------------------------------------- routines
class GenerateIn(BaseModel):
    batch_ids: Optional[list[int]] = None
    strategies: Optional[list[str]] = None
    time_limit: Optional[float] = Field(default=None, gt=0, le=120)


class RegenerateIn(BaseModel):
    mode: Literal["partial", "full"] = "partial"
    add_batch_ids: Optional[list[int]] = None
    affected_faculty: Optional[list[int]] = None
    affected_batches: Optional[list[int]] = None
    time_limit: Optional[float] = Field(default=None, gt=0, le=120)


class EditIn(BaseModel):
    class_id: int
    day: Optional[int] = Field(default=None, ge=0, le=6)
    start_slot: Optional[int] = Field(default=None, ge=0)
    room_id: Optional[int] = None
    faculty_id: Optional[int] = None
    force: bool = False


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    routine_id: Optional[int] = None
    conversation_id: Optional[str] = Field(default=None, min_length=1, max_length=40)


class PublishIn(BaseModel):
    note: Optional[str] = None


# ---------------------------------------------------------------- input rules
# Applied to what people send, not to stored rows, so old data can still be listed and repaired.
EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


def _text(cls, v: str) -> str:
    v = v.strip()
    if not v:
        raise ValueError("must not be blank")
    return v


def _days(cls, v):
    if v is not None and not all(_is_day(d) for d in v):
        raise ValueError("days must be 0 (Monday) to 6 (Sunday)")
    return v


def _within(low, high):
    def check(cls, v):
        if v is not None and not low <= v <= high:
            raise ValueError(f"must be between {low} and {high}")
        return v

    return check


def _email(cls, v):
    if v in (None, ""):
        return None
    v = v.strip().lower()
    if not re.match(EMAIL, v):
        raise ValueError("enter a valid email address")
    return v


class DepartmentIn(DepartmentBase):
    name: str = Field(max_length=200)

    v_text = field_validator("code", "name")(_text)


class AcademicSessionIn(AcademicSessionBase):
    name: str = Field(max_length=100)

    v_required = field_validator("day_start", "day_end")(_required_time)

    @model_validator(mode="after")
    def validate_grid(self):
        from .scheduler.problem import to_min

        if to_min(self.day_end) - to_min(self.day_start) < self.slot_minutes:
            raise ValueError("working hours must contain at least one full slot")
        if self.min_rest_minutes and self.max_continuous_minutes < self.slot_minutes:
            raise ValueError("the continuous teaching limit must allow at least one slot")
        return self

    v_text = field_validator("name")(_text)
    v_days = field_validator("working_days")(_days)

    @field_validator("working_days")
    @classmethod
    def _some_day(cls, v):
        if not v:
            raise ValueError("choose at least one working day")
        return v


class SemesterIn(SemesterBase):
    name: str = Field(max_length=100)

    v_text = field_validator("name")(_text)


class RoomTypeIn(RoomTypeBase):
    name: str = Field(max_length=60)

    v_text = field_validator("name")(_text)


class RoomIn(RoomBase):
    number: str = Field(max_length=30)
    name: str = Field(max_length=120)
    building: Optional[str] = Field(default=None, max_length=120)

    v_text = field_validator("number", "name")(_text)
    v_days = field_validator("available_days")(_days)
    v_capacity = field_validator("capacity")(_within(1, 100_000))


class RoomAvailabilityIn(RoomAvailabilityBase):
    reason: Optional[str] = Field(default=None, max_length=200)

    v_required = field_validator("start_time", "end_time")(_required_time)


class BatchIn(BatchBase):
    code: str = Field(max_length=30)

    v_text = field_validator("code")(_text)
    v_count = field_validator("student_count")(_within(1, 100_000))


class FacultyAvailabilityIn(FacultyAvailabilityBase):
    reason: Optional[str] = Field(default=None, max_length=200)

    v_required = field_validator("start_time", "end_time")(_required_time)


class CourseIn(CourseBase):
    code: str = Field(max_length=30)
    name: str = Field(max_length=200)

    v_text = field_validator("code", "name")(_text)
    v_credit = field_validator("credit_hours")(_within(0, 30))
    v_weekly = field_validator("weekly_hours")(_within(0.5, 60))
    v_minutes = field_validator("session_minutes")(_within(10, 720))


class CourseAssignmentIn(CourseAssignmentBase):
    v_sessions = field_validator("sessions_per_week")(_within(1, 7))
    v_minutes = field_validator("session_minutes")(_within(10, 720))
    v_days = field_validator("preferred_days")(_days)
