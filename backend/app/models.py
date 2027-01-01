"""Normalized relational schema for the routine generator.

Organization & auth : users, departments, academic_sessions, semesters
Academic entities   : batches, sections, faculty, courses, course_assignments
Facilities & time   : room_types, rooms (classrooms + laboratories, strictly typed),
                      time_slots, faculty_availability, room_availability
Scheduling          : scheduling_constraints, generated_routines, routine_versions,
                      scheduled_classes, published_routines
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- org & auth
class Department(Base):
    __tablename__ = "departments"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(200))


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20), default="viewer")  # admin | committee | viewer
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id", ondelete="SET NULL"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AcademicSession(Base):
    """An academic term (e.g. Fall 2026) with its university-wide time rules."""

    __tablename__ = "academic_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    is_current: Mapped[bool] = mapped_column(Boolean, default=False)
    # 0=Mon … 6=Sun
    working_days: Mapped[list] = mapped_column(JSON, default=lambda: [0, 1, 2, 3, 4])
    day_start: Mapped[str] = mapped_column(String(5), default="08:30")
    day_end: Mapped[str] = mapped_column(String(5), default="17:00")
    slot_minutes: Mapped[int] = mapped_column(Integer, default=30)
    # [{"label": "Lunch & Prayer", "start": "13:00", "end": "14:00", "days": null}]
    breaks: Mapped[list] = mapped_column(JSON, default=list)
    max_continuous_minutes: Mapped[int] = mapped_column(Integer, default=180)
    # After max_continuous_minutes of classes a batch/section needs at least this much free time
    # (breaks count). 0 turns the rule off.
    min_rest_minutes: Mapped[int] = mapped_column(Integer, default=90, server_default="90")


class Semester(Base):
    __tablename__ = "semesters"
    id: Mapped[int] = mapped_column(primary_key=True)
    academic_session_id: Mapped[int] = mapped_column(ForeignKey("academic_sessions.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100))
    level: Mapped[int] = mapped_column(Integer, default=1)
    __table_args__ = (UniqueConstraint("academic_session_id", "name"),)


# --------------------------------------------------------------------------- academics
class Batch(Base):
    __tablename__ = "batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id", ondelete="RESTRICT"))
    semester_id: Mapped[int | None] = mapped_column(ForeignKey("semesters.id", ondelete="SET NULL"))
    student_count: Mapped[int] = mapped_column(Integer)
    # the count typed in before sections took over, restored when the last section goes
    unsectioned_count: Mapped[int | None] = mapped_column(Integer)
    # Optional time window restrictions handled through scheduling_constraints.
    notes: Mapped[str | None] = mapped_column(Text)
    department: Mapped[Department] = relationship()
    semester: Mapped[Semester | None] = relationship()
    sections: Mapped[list["Section"]] = relationship(
        back_populates="batch", cascade="all, delete-orphan", order_by="Section.name"
    )


class Section(Base):
    """A section of a batch (A, B, ...). When a batch has sections, its student count is their sum."""

    __tablename__ = "sections"
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(20))
    student_count: Mapped[int] = mapped_column(Integer)
    batch: Mapped[Batch] = relationship(back_populates="sections")
    __table_args__ = (UniqueConstraint("batch_id", "name"),)


class Faculty(Base):
    __tablename__ = "faculty"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)  # employee / initials ID
    name: Mapped[str] = mapped_column(String(200))
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id", ondelete="SET NULL"))
    email: Mapped[str | None] = mapped_column(String(200))
    max_hours_per_day: Mapped[float] = mapped_column(Float, default=6)
    max_hours_per_week: Mapped[float] = mapped_column(Float, default=18)
    # Soft preferences: {"days": [0,2], "start": "09:00", "end": "13:00"}
    preferences: Mapped[dict] = mapped_column(JSON, default=dict)
    special_restrictions: Mapped[str | None] = mapped_column(Text)
    department: Mapped[Department | None] = relationship()


class RoomType(Base):
    __tablename__ = "room_types"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)  # Classroom, Computer Lab, ...
    is_lab: Mapped[bool] = mapped_column(Boolean, default=False)


class Course(Base):
    __tablename__ = "courses"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(30), index=True)
    name: Mapped[str] = mapped_column(String(200))
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id", ondelete="SET NULL"))
    course_type: Mapped[str] = mapped_column(String(10), default="Theory")  # Theory | Lab
    credit_hours: Mapped[float] = mapped_column(Float, default=3)
    weekly_hours: Mapped[float] = mapped_column(Float, default=3)  # contact hours per week
    sessions_per_week: Mapped[int] = mapped_column(Integer, default=2)
    session_minutes: Mapped[int] = mapped_column(Integer, default=90)
    required_room_type_id: Mapped[int | None] = mapped_column(ForeignKey("room_types.id", ondelete="SET NULL"))
    allow_split: Mapped[bool] = mapped_column(Boolean, default=False)  # lab sessions may be split
    special_instructions: Mapped[str | None] = mapped_column(Text)
    required_room_type: Mapped[RoomType | None] = relationship()
    __table_args__ = (UniqueConstraint("code", "department_id"),)


class CourseAssignment(Base):
    """A course taught to a batch by a faculty member (the unit the solver schedules)."""

    __tablename__ = "course_assignments"
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id", ondelete="CASCADE"))
    faculty_id: Mapped[int] = mapped_column(ForeignKey("faculty.id", ondelete="RESTRICT"))
    # Overrides of the course defaults (None → use course values)
    sessions_per_week: Mapped[int | None] = mapped_column(Integer)
    session_minutes: Mapped[int | None] = mapped_column(Integer)
    preferred_days: Mapped[list | None] = mapped_column(JSON)
    preferred_start: Mapped[str | None] = mapped_column(String(5))
    preferred_end: Mapped[str | None] = mapped_column(String(5))
    # Which sections attend: None = the whole batch together (every section merged);
    # [id] = one section; [id, id] = those sections merged into one class.
    section_ids: Mapped[list | None] = mapped_column(JSON)
    course: Mapped[Course] = relationship()
    batch: Mapped[Batch] = relationship()
    faculty: Mapped[Faculty] = relationship()


# --------------------------------------------------------------------------- facilities & time
class Room(Base):
    """Classrooms and laboratories, strictly typed through room_types."""

    __tablename__ = "rooms"
    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(30), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    building: Mapped[str | None] = mapped_column(String(120))
    capacity: Mapped[int] = mapped_column(Integer)
    room_type_id: Mapped[int] = mapped_column(ForeignKey("room_types.id", ondelete="RESTRICT"))
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id", ondelete="SET NULL"))
    available_days: Mapped[list | None] = mapped_column(JSON)  # None → all working days
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    room_type: Mapped[RoomType] = relationship()


class TimeSlot(Base):
    """Materialised slot grid for an academic session (derived from its time rules)."""

    __tablename__ = "time_slots"
    id: Mapped[int] = mapped_column(primary_key=True)
    academic_session_id: Mapped[int] = mapped_column(ForeignKey("academic_sessions.id", ondelete="CASCADE"))
    day: Mapped[int] = mapped_column(Integer)
    slot_index: Mapped[int] = mapped_column(Integer)
    start_time: Mapped[str] = mapped_column(String(5))
    end_time: Mapped[str] = mapped_column(String(5))
    is_break: Mapped[bool] = mapped_column(Boolean, default=False)
    label: Mapped[str | None] = mapped_column(String(60))
    __table_args__ = (UniqueConstraint("academic_session_id", "day", "slot_index"),)


class FacultyAvailability(Base):
    """kind = available | unavailable | preferred.  If a faculty member has any `available`
    rows they are available only inside them; `unavailable` rows always block."""

    __tablename__ = "faculty_availability"
    id: Mapped[int] = mapped_column(primary_key=True)
    faculty_id: Mapped[int] = mapped_column(ForeignKey("faculty.id", ondelete="CASCADE"), index=True)
    day: Mapped[int] = mapped_column(Integer)
    start_time: Mapped[str] = mapped_column(String(5))
    end_time: Mapped[str] = mapped_column(String(5))
    kind: Mapped[str] = mapped_column(String(15), default="unavailable")
    reason: Mapped[str | None] = mapped_column(String(200))


class RoomAvailability(Base):
    """Room maintenance / unavailability windows (kind = maintenance | unavailable)."""

    __tablename__ = "room_availability"
    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("rooms.id", ondelete="CASCADE"), index=True)
    day: Mapped[int] = mapped_column(Integer)
    start_time: Mapped[str] = mapped_column(String(5))
    end_time: Mapped[str] = mapped_column(String(5))
    kind: Mapped[str] = mapped_column(String(15), default="maintenance")
    reason: Mapped[str | None] = mapped_column(String(200))


# --------------------------------------------------------------------------- scheduling
class SchedulingConstraint(Base):
    """Committee-defined rules, typically created by the AI assistant.

    ctype / params:
      faculty_unavailable  {faculty_id, day, start?, end?}
      batch_no_class_after {batch_id, time, days?}
      batch_no_class_before{batch_id, time, days?}
      batch_day_off        {batch_id, day}
      pin_course_day       {course_assignment_id, day, start?}
      avoid_course_day     {course_assignment_id, day}
      extra_break          {start, end, days?, label?}
      room_unavailable     {room_id, day, start?, end?}
      max_daily_hours_batch{batch_id, hours}
    """

    __tablename__ = "scheduling_constraints"
    id: Mapped[int] = mapped_column(primary_key=True)
    academic_session_id: Mapped[int | None] = mapped_column(ForeignKey("academic_sessions.id", ondelete="CASCADE"))
    ctype: Mapped[str] = mapped_column(String(40))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    is_hard: Mapped[bool] = mapped_column(Boolean, default=True)
    weight: Mapped[int] = mapped_column(Integer, default=10)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    description: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20), default="manual")  # manual | assistant
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GeneratedRoutine(Base):
    __tablename__ = "generated_routines"
    id: Mapped[int] = mapped_column(primary_key=True)
    academic_session_id: Mapped[int] = mapped_column(ForeignKey("academic_sessions.id", ondelete="CASCADE"))
    run_key: Mapped[str] = mapped_column(String(40), index=True)  # groups alternatives of one run
    name: Mapped[str] = mapped_column(String(120))
    strategy: Mapped[str] = mapped_column(String(30))
    batch_ids: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | published | archived
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    versions: Mapped[list[RoutineVersion]] = relationship(
        back_populates="routine", cascade="all, delete-orphan", order_by="RoutineVersion.version_no"
    )


class RoutineVersion(Base):
    __tablename__ = "routine_versions"
    id: Mapped[int] = mapped_column(primary_key=True)
    routine_id: Mapped[int] = mapped_column(ForeignKey("generated_routines.id", ondelete="CASCADE"), index=True)
    version_no: Mapped[int] = mapped_column(Integer)
    batch_ids: Mapped[list | None] = mapped_column(JSON)
    note: Mapped[str | None] = mapped_column(Text)
    solver_status: Mapped[str] = mapped_column(String(30), default="")
    objective: Mapped[float | None] = mapped_column(Float)
    is_valid: Mapped[bool] = mapped_column(Boolean, default=False)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    conflicts: Mapped[list] = mapped_column(JSON, default=list)
    unscheduled: Mapped[list] = mapped_column(JSON, default=list)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    routine: Mapped[GeneratedRoutine] = relationship(back_populates="versions")
    classes: Mapped[list[ScheduledClass]] = relationship(
        back_populates="version", cascade="all, delete-orphan"
    )
    __table_args__ = (UniqueConstraint("routine_id", "version_no"),)


class ScheduledClass(Base):
    __tablename__ = "scheduled_classes"
    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("routine_versions.id", ondelete="CASCADE"), index=True)
    course_assignment_id: Mapped[int] = mapped_column(ForeignKey("course_assignments.id", ondelete="CASCADE"))
    session_index: Mapped[int] = mapped_column(Integer, default=0)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id", ondelete="CASCADE"))
    faculty_id: Mapped[int] = mapped_column(ForeignKey("faculty.id", ondelete="RESTRICT"))
    room_id: Mapped[int] = mapped_column(ForeignKey("rooms.id", ondelete="RESTRICT"))
    day: Mapped[int] = mapped_column(Integer)
    start_slot: Mapped[int] = mapped_column(Integer)
    num_slots: Mapped[int] = mapped_column(Integer)
    start_time: Mapped[str] = mapped_column(String(5))
    end_time: Mapped[str] = mapped_column(String(5))
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[RoutineVersion] = relationship(back_populates="classes")


class PublishedRoutine(Base):
    __tablename__ = "published_routines"
    id: Mapped[int] = mapped_column(primary_key=True)
    academic_session_id: Mapped[int] = mapped_column(ForeignKey("academic_sessions.id", ondelete="CASCADE"))
    version_id: Mapped[int] = mapped_column(ForeignKey("routine_versions.id", ondelete="CASCADE"))
    published_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    note: Mapped[str | None] = mapped_column(Text)


class ChatMessage(Base):
    """Assistant conversation log (audit trail of natural-language commands)."""

    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    role: Mapped[str] = mapped_column(String(15))
    content: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
