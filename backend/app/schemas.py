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
class DepartmentIn(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1)


class DepartmentOut(DepartmentIn, ORM):
    id: int


class BreakSpec(BaseModel):
    label: str = "Break"
    start: str
    end: str
    days: Optional[list[int]] = None
    v_time = field_validator("start", "end")(_hhmm)
    v_order = _ordered("start", "end")


class AcademicSessionIn(BaseModel):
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


class AcademicSessionOut(AcademicSessionIn, ORM):
    id: int


class SemesterIn(BaseModel):
    academic_session_id: int
    name: str
    level: int = 1


class SemesterOut(SemesterIn, ORM):
    id: int


# ---------------------------------------------------------------- rooms
class RoomTypeIn(BaseModel):
    name: str
    is_lab: bool = False


class RoomTypeOut(RoomTypeIn, ORM):
    id: int


class RoomIn(BaseModel):
    number: str
    name: str
    building: Optional[str] = None
    capacity: int = Field(ge=1)
    room_type_id: int
    department_id: Optional[int] = None
    available_days: Optional[list[int]] = None
    is_active: bool = True


class RoomOut(RoomIn, ORM):
    id: int


class RoomAvailabilityIn(BaseModel):
    room_id: int
    day: int = Field(ge=0, le=6)
    start_time: str
    end_time: str
    kind: Literal["maintenance", "unavailable"] = "maintenance"
    reason: Optional[str] = None
    v_time = field_validator("start_time", "end_time")(_hhmm)
    v_order = _ordered("start_time", "end_time")


class RoomAvailabilityOut(RoomAvailabilityIn, ORM):
    id: int


# ---------------------------------------------------------------- batches / faculty / courses
class BatchIn(BaseModel):
    code: str
    department_id: int
    semester_id: Optional[int] = None
    student_count: int = Field(ge=1)
    notes: Optional[str] = None


class BatchOut(BatchIn, ORM):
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
    @field_validator("preferences")
    @classmethod
    def _preferences(cls, v: dict) -> dict:
        error = preferences_error(v)
        if error:
            raise ValueError(error)
        return v


class FacultyOut(FacultyBase, ORM):
    id: int


class FacultyAvailabilityIn(BaseModel):
    faculty_id: int
    day: int = Field(ge=0, le=6)
    start_time: str
    end_time: str
    kind: Literal["available", "unavailable", "preferred"] = "unavailable"
    reason: Optional[str] = None
    v_time = field_validator("start_time", "end_time")(_hhmm)
    v_order = _ordered("start_time", "end_time")


class FacultyAvailabilityOut(FacultyAvailabilityIn, ORM):
    id: int


class CourseIn(BaseModel):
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


class CourseOut(CourseIn, ORM):
    id: int


class CourseAssignmentIn(BaseModel):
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


class CourseAssignmentOut(CourseAssignmentIn, ORM):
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
    email: str
    full_name: str
    role: Literal["admin", "committee", "viewer"] = "viewer"
    department_id: Optional[int] = None
    is_active: bool = True
    password: Optional[str] = Field(default=None, min_length=8)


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
    day: Optional[int] = None
    start_slot: Optional[int] = None
    room_id: Optional[int] = None
    faculty_id: Optional[int] = None
    force: bool = False


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    routine_id: Optional[int] = None


class PublishIn(BaseModel):
    note: Optional[str] = None
