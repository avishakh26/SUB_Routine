"""Resource definitions and write hooks shared by REST and chat."""
from dataclasses import dataclass
from typing import Callable

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import models as m, schemas as sc
from .timeslots import rebuild_time_slots


@dataclass(frozen=True)
class Resource:
    path: str
    model: type
    schema: type
    output: type
    write_role: str = "committee"
    order: object = None
    on_change: Callable | None = None
    before_delete: Callable | None = None
    on_delete: Callable | None = None

    def save(self, db, body, obj=None):
        old_batch = obj.batch_id if isinstance(obj, m.Section) else None
        if obj is None:
            obj = self.model()
            db.add(obj)
        for key, value in body.model_dump().items():
            setattr(obj, key, value)
        db.flush()
        if self.on_change:
            self.on_change(db, obj)
        if old_batch is not None and old_batch != obj.batch_id:
            _sync_batch_size(db, old_batch)
        db.flush()
        return obj

    def delete(self, db, obj):
        if self.before_delete:
            self.before_delete(db, obj)
        db.delete(obj)
        db.flush()
        if self.on_delete:
            self.on_delete(db, obj)
        db.flush()


def _session_changed(db: Session, sess: m.AcademicSession) -> None:
    if sess.is_current:
        db.query(m.AcademicSession).filter(m.AcademicSession.id != sess.id).update({"is_current": False})
    sess.breaks = [b if isinstance(b, dict) else b.model_dump() for b in sess.breaks or []]
    rebuild_time_slots(db, sess)


def _keep_published(*columns):
    """Deleting a course, batch or assignment cascades to its classes, so refuse while the published routine uses it."""

    def check(db: Session, obj) -> None:
        used = db.scalar(
            select(m.ScheduledClass.id)
            .join(m.CourseAssignment, m.ScheduledClass.course_assignment_id == m.CourseAssignment.id)
            .join(m.PublishedRoutine, m.PublishedRoutine.version_id == m.ScheduledClass.version_id)
            .where(m.PublishedRoutine.is_active.is_(True), or_(*(column == obj.id for column in columns)))
            .limit(1)
        )
        if used:
            raise HTTPException(409, "This is used in the published routine. Publish a routine without it first.")

    return check


def _session_delete_check(db: Session, sess: m.AcademicSession) -> None:
    if sess.is_current or db.scalar(select(func.count()).select_from(m.AcademicSession)) <= 1:
        raise HTTPException(409, "The current academic session cannot be deleted. Make another session current first.")
    if db.scalar(select(m.PublishedRoutine.id).where(
        m.PublishedRoutine.academic_session_id == sess.id, m.PublishedRoutine.is_active.is_(True)
    )):
        raise HTTPException(409, "This academic session contains a published routine.")


def _sync_batch_size(db: Session, batch_id: int) -> None:
    """A batch with sections has exactly as many students as its sections together."""
    batch = db.get(m.Batch, batch_id)
    if not batch:
        return
    total = db.scalar(select(func.coalesce(func.sum(m.Section.student_count), 0)).where(m.Section.batch_id == batch_id))
    if total:
        if batch.unsectioned_count is None:
            batch.unsectioned_count = batch.student_count
        batch.student_count = int(total)
    elif batch.unsectioned_count is not None:
        batch.student_count, batch.unsectioned_count = batch.unsectioned_count, None


def _batch_changed(db: Session, batch: m.Batch) -> None:
    _sync_batch_size(db, batch.id)


def _section_changed(db: Session, sec: m.Section) -> None:
    twin = db.scalar(
        select(m.Section.id).where(
            m.Section.batch_id == sec.batch_id, func.lower(m.Section.name) == sec.name.lower(), m.Section.id != sec.id
        )
    )
    if twin:
        raise HTTPException(409, f"Section {sec.name} already exists in this batch.")
    _sync_batch_size(db, sec.batch_id)
    # a section moved to another batch must leave the old batch's assignments
    for ca in db.scalars(select(m.CourseAssignment).where(m.CourseAssignment.batch_id != sec.batch_id)):
        if ca.section_ids and sec.id in ca.section_ids:
            raise HTTPException(409, "This section is used by course assignments of its old batch; change those first.")


def _section_deleted(db: Session, sec: m.Section) -> None:
    used = [
        ca for ca in db.scalars(select(m.CourseAssignment).where(m.CourseAssignment.batch_id == sec.batch_id))
        if ca.section_ids and sec.id in ca.section_ids
    ]
    if used:
        codes = ", ".join(sorted({ca.course.code for ca in used}))
        raise HTTPException(409, f"Section {sec.name} is used by course assignments ({codes}). Remove it from them first.")
    _sync_batch_size(db, sec.batch_id)


def _assignment_changed(db: Session, ca: m.CourseAssignment) -> None:
    secs = {s.id: s for s in db.scalars(select(m.Section).where(m.Section.batch_id == ca.batch_id))}
    chosen = set(ca.section_ids or [])
    unknown = chosen - set(secs)
    if unknown:
        raise HTTPException(422, "Sections must belong to the selected batch.")
    if chosen and chosen == set(secs) and len(secs) > 1:
        ca.section_ids = None  # every section merged = the whole batch
        chosen = set()
    # each section may take a course only once
    mine = chosen or set(secs) or {0}
    for other in db.scalars(
        select(m.CourseAssignment).where(
            m.CourseAssignment.batch_id == ca.batch_id,
            m.CourseAssignment.course_id == ca.course_id,
            m.CourseAssignment.id != ca.id,
        )
    ):
        theirs = set(other.section_ids or []) or set(secs) or {0}
        both = mine & theirs
        if both:
            names = ", ".join(sorted(secs[i].name for i in both if i in secs)) or "the whole batch"
            raise HTTPException(409, f"{ca.course.code} is already assigned to batch {ca.batch.code} for {names}.")


RESOURCES = {spec.path: spec for spec in (
    Resource("departments", m.Department, sc.DepartmentIn, sc.DepartmentOut, write_role="admin", order=m.Department.code),
    Resource("academic-sessions", m.AcademicSession, sc.AcademicSessionIn, sc.AcademicSessionOut, write_role="admin", on_change=_session_changed, before_delete=_session_delete_check),
    Resource("semesters", m.Semester, sc.SemesterIn, sc.SemesterOut),
    Resource("room-types", m.RoomType, sc.RoomTypeIn, sc.RoomTypeOut, order=m.RoomType.name),
    Resource("rooms", m.Room, sc.RoomIn, sc.RoomOut, order=m.Room.number),
    Resource("room-availability", m.RoomAvailability, sc.RoomAvailabilityIn, sc.RoomAvailabilityOut),
    Resource("batches", m.Batch, sc.BatchIn, sc.BatchOut, order=m.Batch.code, on_change=_batch_changed, before_delete=_keep_published(m.ScheduledClass.batch_id, m.CourseAssignment.batch_id)),
    Resource("sections", m.Section, sc.SectionIn, sc.SectionOut, order=m.Section.name, on_change=_section_changed, on_delete=_section_deleted),
    Resource("faculty", m.Faculty, sc.FacultyIn, sc.FacultyOut, order=m.Faculty.name),
    Resource("faculty-availability", m.FacultyAvailability, sc.FacultyAvailabilityIn, sc.FacultyAvailabilityOut),
    Resource("courses", m.Course, sc.CourseIn, sc.CourseOut, order=m.Course.code, before_delete=_keep_published(m.CourseAssignment.course_id)),
    Resource("course-assignments", m.CourseAssignment, sc.CourseAssignmentIn, sc.CourseAssignmentOut, on_change=_assignment_changed, before_delete=_keep_published(m.CourseAssignment.id)),
    Resource("constraints", m.SchedulingConstraint, sc.ConstraintIn, sc.ConstraintOut),
)}
