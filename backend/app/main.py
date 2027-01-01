"""FastAPI application: auth, resource CRUD, routines, assistant, exports, dashboard."""
# No `from __future__ import annotations` here: the generic crud() factory annotates
# request bodies with its local `In` schema, which FastAPI can only resolve when
# annotations are real objects. As strings, `body` became a required query param
# and every create/update returned 422.
import json
import logging
import os
import time
from collections import Counter, defaultdict
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models as m
from . import schemas as sc
from .auth import create_token, get_current_user, hash_password, require, verify_password
from .config import get_settings
from .db import get_db, init_db
from .scheduler.builder import InvalidRule, current_session
from .scheduler.solver import STRATEGIES
from .services import exporting as ex
from .services import routines as rs
from .services.assistant import Assistant
from .services.timeslots import rebuild_time_slots
from .services.views import iso_utc, routine_detail

log = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="AI Routine Generator", version="1.0.0", lifespan=lifespan)
@app.middleware("http")
async def unexpected_errors(request: Request, call_next):
    """Added before CORS so a crash still reaches the browser as a readable error."""
    try:
        return await call_next(request)
    except Exception:  # noqa: BLE001
        log.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "The server hit an unexpected error. Please try again."})


app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    # any localhost port in development; set CORS_ORIGINS explicitly in production
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?" if not os.getenv("CORS_ORIGINS") else None,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


@app.exception_handler(rs.RoutineError)
def routine_error(_req, exc: rs.RoutineError):
    return JSONResponse(status_code=exc.status, content={"detail": str(exc), **exc.payload})


@app.exception_handler(InvalidRule)
def invalid_rule(_req, exc: InvalidRule):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(IntegrityError)
def integrity_error(_req, exc: IntegrityError):
    return JSONResponse(status_code=409, content={"detail": "This change conflicts with existing data: a duplicate code, a record still in use, or a missing related record."})


api = APIRouter(prefix="/api")


# ============================================================================ auth
class LoginJSON(BaseModel):
    email: str
    password: str


MAX_FAILED_LOGINS, LOCKOUT_SECONDS = 10, 300
_failed: dict[tuple[str, str], list[float]] = defaultdict(list)  # per process; enough for one instance


def _login(db: Session, email: str, password: str, request: Request) -> dict:
    key = (email.lower(), request.client.host if request.client else "")
    now = time.monotonic()
    _failed[key] = [t for t in _failed[key] if now - t < LOCKOUT_SECONDS]
    if len(_failed[key]) >= MAX_FAILED_LOGINS:
        raise HTTPException(429, "Too many failed sign-ins. Wait 5 minutes and try again.")
    user = db.scalar(select(m.User).where(func.lower(m.User.email) == email.lower()).order_by(m.User.id))
    if not user or not verify_password(password, user.password_hash) or not user.is_active:
        _failed[key].append(now)
        raise HTTPException(401, "Incorrect email or password")
    _failed.pop(key, None)
    return {"access_token": create_token(user), "token_type": "bearer", "user": sc.UserOut.model_validate(user).model_dump()}


@api.post("/auth/login")
def login(request: Request, form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    return _login(db, form.username, form.password, request)


@api.post("/auth/login-json")
def login_json(body: LoginJSON, request: Request, db: Session = Depends(get_db)):
    return _login(db, body.email, body.password, request)


@api.get("/auth/me", response_model=sc.UserOut)
def me(user: m.User = Depends(get_current_user)):
    return user


# ============================================================================ generic CRUD
def crud(path: str, model, In, Out, *, write_role: str = "committee", order=None, on_change=None, before_delete=None, on_delete=None):
    r = APIRouter(prefix=f"/{path}", tags=[path])

    @r.get("", response_model=list[Out])
    def list_(db: Session = Depends(get_db), _u=Depends(get_current_user)):
        return list(db.scalars(select(model).order_by(order if order is not None else model.id)))

    @r.get("/{item_id}", response_model=Out)
    def get_(item_id: int, db: Session = Depends(get_db), _u=Depends(get_current_user)):
        obj = db.get(model, item_id)
        if not obj:
            raise HTTPException(404, "Not found")
        return obj

    @r.post("", response_model=Out, status_code=201)
    def create_(body: In, db: Session = Depends(get_db), _u=Depends(require(write_role))):
        obj = model(**body.model_dump())
        db.add(obj)
        db.flush()
        if on_change:
            on_change(db, obj)
        db.commit()
        db.refresh(obj)
        return obj

    @r.put("/{item_id}", response_model=Out)
    def update_(item_id: int, body: In, db: Session = Depends(get_db), _u=Depends(require(write_role))):
        obj = db.get(model, item_id)
        if not obj:
            raise HTTPException(404, "Not found")
        old_batch = obj.batch_id if isinstance(obj, m.Section) else None
        for k, v in body.model_dump().items():
            setattr(obj, k, v)
        db.flush()
        if on_change:
            on_change(db, obj)
        if old_batch is not None and old_batch != obj.batch_id:
            _sync_batch_size(db, old_batch)
        db.commit()
        db.refresh(obj)
        return obj

    @r.delete("/{item_id}", status_code=204)
    def delete_(item_id: int, db: Session = Depends(get_db), _u=Depends(require(write_role))):
        obj = db.get(model, item_id)
        if not obj:
            raise HTTPException(404, "Not found")
        if before_delete:
            before_delete(db, obj)
        db.delete(obj)
        db.flush()
        if on_delete:
            on_delete(db, obj)
        db.commit()
        return Response(status_code=204)

    api.include_router(r)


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


crud("departments", m.Department, sc.DepartmentIn, sc.DepartmentOut, write_role="admin", order=m.Department.code)
crud("academic-sessions", m.AcademicSession, sc.AcademicSessionIn, sc.AcademicSessionOut, write_role="admin", on_change=_session_changed, before_delete=_session_delete_check)
crud("semesters", m.Semester, sc.SemesterIn, sc.SemesterOut)
crud("room-types", m.RoomType, sc.RoomTypeIn, sc.RoomTypeOut, order=m.RoomType.name)
crud("rooms", m.Room, sc.RoomIn, sc.RoomOut, order=m.Room.number)
crud("room-availability", m.RoomAvailability, sc.RoomAvailabilityIn, sc.RoomAvailabilityOut)
crud("batches", m.Batch, sc.BatchIn, sc.BatchOut, order=m.Batch.code, on_change=_batch_changed, before_delete=_keep_published(m.ScheduledClass.batch_id, m.CourseAssignment.batch_id))
crud("sections", m.Section, sc.SectionIn, sc.SectionOut, order=m.Section.name, on_change=_section_changed, on_delete=_section_deleted)
crud("faculty", m.Faculty, sc.FacultyIn, sc.FacultyOut, order=m.Faculty.name)
crud("faculty-availability", m.FacultyAvailability, sc.FacultyAvailabilityIn, sc.FacultyAvailabilityOut)
crud("courses", m.Course, sc.CourseIn, sc.CourseOut, order=m.Course.code, before_delete=_keep_published(m.CourseAssignment.course_id))
crud("course-assignments", m.CourseAssignment, sc.CourseAssignmentIn, sc.CourseAssignmentOut, on_change=_assignment_changed, before_delete=_keep_published(m.CourseAssignment.id))
crud("constraints", m.SchedulingConstraint, sc.ConstraintIn, sc.ConstraintOut)


# ---------------------------------------------------------------- users (admin)
@api.get("/users", response_model=list[sc.UserOut])
def list_users(db: Session = Depends(get_db), _u=Depends(require("admin"))):
    return list(db.scalars(select(m.User).order_by(m.User.email)))


def _unique_email(db: Session, email: str, uid: int | None = None) -> None:
    other = db.scalar(select(m.User.id).where(func.lower(m.User.email) == email, m.User.id != (uid or 0)))
    if other:
        raise HTTPException(409, "A user with this email already exists.")


@api.post("/users", response_model=sc.UserOut, status_code=201)
def create_user(body: sc.UserIn, db: Session = Depends(get_db), _u=Depends(require("admin"))):
    if not body.password:
        raise HTTPException(422, "Password is required (min 8 characters)")
    _unique_email(db, body.email)
    u = m.User(**body.model_dump(exclude={"password"}), password_hash=hash_password(body.password))
    db.add(u)
    db.commit()
    return u


@api.put("/users/{uid}", response_model=sc.UserOut)
def update_user(uid: int, body: sc.UserIn, db: Session = Depends(get_db), me_=Depends(require("admin"))):
    u = db.get(m.User, uid)
    if not u:
        raise HTTPException(404, "Not found")
    if u.id == me_.id and (not body.is_active or body.role != "admin"):
        raise HTTPException(409, "You cannot deactivate your own account or remove your own admin role")
    _unique_email(db, body.email, uid)
    for k, v in body.model_dump(exclude={"password"}).items():
        setattr(u, k, v)
    if body.password:
        u.password_hash = hash_password(body.password)
    db.commit()
    return u


@api.delete("/users/{uid}", status_code=204)
def deactivate_user(uid: int, db: Session = Depends(get_db), me_=Depends(require("admin"))):
    u = db.get(m.User, uid)
    if not u:
        raise HTTPException(404, "Not found")
    if u.id == me_.id:
        raise HTTPException(409, "You cannot deactivate your own account")
    u.is_active = False
    db.commit()
    return Response(status_code=204)


# ============================================================================ routines
def _ids(text: str) -> list[int]:
    try:
        return [int(i) for i in text.split(",") if i.strip()]
    except ValueError:
        raise HTTPException(422, "ids must be numbers separated by commas")


def _routine(db: Session, rid: int) -> m.GeneratedRoutine:
    r = db.get(m.GeneratedRoutine, rid)
    if not r:
        raise HTTPException(404, "Routine not found")
    return r


def _version(db: Session, r: m.GeneratedRoutine, vid: int | None) -> m.RoutineVersion:
    if vid is None:
        return rs.latest_version(r)
    v = db.get(m.RoutineVersion, vid)
    if not v or v.routine_id != r.id:
        raise HTTPException(404, "Version not found")
    return v


@api.get("/strategies")
def strategies(_u=Depends(get_current_user)):
    return [{"key": k, "label": v["label"], "description": v["description"]} for k, v in STRATEGIES.items()]


@api.get("/routines")
def list_routines(db: Session = Depends(get_db), _u=Depends(get_current_user)):
    out = []
    codes = {b.id: b.code for b in db.scalars(select(m.Batch))}
    for r in db.scalars(select(m.GeneratedRoutine).order_by(m.GeneratedRoutine.id.desc())):
        if not r.versions:
            continue
        v = rs.latest_version(r)
        out.append({**rs._summary(r, v), "status": r.status, "run_key": r.run_key, "created_at": iso_utc(r.created_at), "versions": len(r.versions), "batch_ids": r.batch_ids, "batch_codes": sorted(codes[i] for i in r.batch_ids or [] if i in codes)})
    return out


@api.post("/routines/generate")
def generate(body: sc.GenerateIn, db: Session = Depends(get_db), user=Depends(require("committee"))):
    return rs.generate_options(db, user_id=user.id, batch_ids=body.batch_ids, strategies=body.strategies, time_limit=body.time_limit)


@api.get("/routines/compare")
def compare(run_key: str | None = None, ids: str | None = None, db: Session = Depends(get_db), _u=Depends(get_current_user)):
    q = select(m.GeneratedRoutine)
    if run_key:
        q = q.where(m.GeneratedRoutine.run_key == run_key)
    elif ids:
        q = q.where(m.GeneratedRoutine.id.in_(_ids(ids)))
    else:
        raise HTTPException(422, "Provide run_key or ids")
    return [rs._summary(r, rs.latest_version(r)) for r in db.scalars(q.order_by(m.GeneratedRoutine.id)) if r.versions]


@api.get("/routines/published")
def published(db: Session = Depends(get_db), _u=Depends(get_current_user)):
    sess = current_session(db)
    pub = db.scalar(select(m.PublishedRoutine).where(m.PublishedRoutine.academic_session_id == sess.id, m.PublishedRoutine.is_active.is_(True)))
    if not pub:
        return None
    v = db.get(m.RoutineVersion, pub.version_id)
    return {"published_at": iso_utc(pub.published_at), "routine_id": v.routine_id, "version_id": v.id, **routine_detail(db, v.routine, v)}


@api.get("/routines/{rid}")
def get_routine(rid: int, version_id: int | None = None, db: Session = Depends(get_db), _u=Depends(get_current_user)):
    r = _routine(db, rid)
    return routine_detail(db, r, _version(db, r, version_id))


@api.delete("/routines/{rid}", status_code=204)
def delete_routine(rid: int, db: Session = Depends(get_db), _u=Depends(require("committee"))):
    r = _routine(db, rid)
    if r.status == "published":
        raise HTTPException(409, "Unpublish (publish another routine) before deleting the published routine.")
    db.delete(r)
    db.commit()
    return Response(status_code=204)


@api.post("/routines/{rid}/regenerate")
def regenerate(rid: int, body: sc.RegenerateIn, db: Session = Depends(get_db), user=Depends(require("committee"))):
    return rs.regenerate(db, _routine(db, rid), user_id=user.id, mode=body.mode, add_batch_ids=body.add_batch_ids, affected_faculty=body.affected_faculty, affected_batches=body.affected_batches, time_limit=body.time_limit)


@api.post("/routines/{rid}/validate")
def validate_routine(rid: int, db: Session = Depends(get_db), _u=Depends(get_current_user)):
    return rs.revalidate(db, _routine(db, rid))


@api.post("/routines/{rid}/preview-edit")
def preview_edit(rid: int, body: sc.EditIn, db: Session = Depends(get_db), _u=Depends(require("committee"))):
    r = _routine(db, rid)
    return rs.preview_edit(db, r, rs.latest_version(r), body.class_id, day=body.day, start_slot=body.start_slot, room_id=body.room_id, faculty_id=body.faculty_id)


@api.post("/routines/{rid}/edit")
def apply_edit(rid: int, body: sc.EditIn, db: Session = Depends(get_db), user=Depends(require("committee"))):
    r = _routine(db, rid)
    return rs.apply_edit(db, r, rs.latest_version(r), body.class_id, user_id=user.id, day=body.day, start_slot=body.start_slot, room_id=body.room_id, faculty_id=body.faculty_id, force=body.force)


@api.get("/routines/{rid}/suggestions/{class_id}")
def suggestions(rid: int, class_id: int, db: Session = Depends(get_db), _u=Depends(get_current_user)):
    r = _routine(db, rid)
    v = rs.latest_version(r)
    cls = next((c for c in v.classes if c.id == class_id), None)
    if not cls:
        raise HTTPException(404, "Class not found")
    problem = rs.problem_for(db, r, v)
    return rs.suggest_slots(problem, rs.placements_of(v), (cls.course_assignment_id, cls.session_index), limit=12)


@api.post("/routines/{rid}/versions/{vid}/restore")
def restore(rid: int, vid: int, db: Session = Depends(get_db), user=Depends(require("committee"))):
    r = _routine(db, rid)
    return rs.restore_version(db, r, _version(db, r, vid), user_id=user.id)


@api.post("/routines/{rid}/publish")
def publish(rid: int, body: sc.PublishIn, db: Session = Depends(get_db), user=Depends(require("admin"))):
    pub = rs.publish(db, _routine(db, rid), user_id=user.id, note=body.note)
    return {"published_id": pub.id, "version_id": pub.version_id, "published_at": iso_utc(pub.published_at)}


# ---------------------------------------------------------------- export / import
@api.get("/routines/{rid}/export/pdf")
def export_pdf(rid: int, view: str = "batch", version_id: int | None = None, ids: str | None = None, db: Session = Depends(get_db), _u=Depends(get_current_user)):
    r = _routine(db, rid)
    data = ex.export_pdf(db, r, _version(db, r, version_id), view, _ids(ids) if ids else None)
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="routine-{rid}-{view}.pdf"'})


@api.get("/routines/{rid}/export/xlsx")
def export_xlsx(rid: int, version_id: int | None = None, db: Session = Depends(get_db), _u=Depends(get_current_user)):
    r = _routine(db, rid)
    data = ex.export_xlsx(db, r, _version(db, r, version_id))
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="routine-{rid}.xlsx"'})


@api.get("/routines/{rid}/export/json")
def export_json(rid: int, version_id: int | None = None, db: Session = Depends(get_db), _u=Depends(get_current_user)):
    r = _routine(db, rid)
    data = ex.export_bundle(db, r, _version(db, r, version_id))
    return Response(json.dumps(data, indent=2), media_type="application/json", headers={"Content-Disposition": f'attachment; filename="routine-{rid}.json"'})


@api.post("/routines/import")
async def import_routine(file: UploadFile = File(...), db: Session = Depends(get_db), user=Depends(require("committee"))):
    raw = await file.read()
    if file.filename and file.filename.lower().endswith(".xlsx"):
        bundle = ex.xlsx_to_bundle(raw)
    else:
        try:
            bundle = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise HTTPException(422, "File is neither a routine JSON bundle nor an .xlsx export")
    return ex.import_bundle(db, bundle, user_id=user.id, name=f"Imported – {file.filename}")


# ============================================================================ assistant
@api.post("/assistant/chat")
def chat(body: sc.ChatIn, db: Session = Depends(get_db), user=Depends(require("committee"))):
    return Assistant(db, user, routine_id=body.routine_id).handle(body.message)


@api.get("/assistant/history")
def history(limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db), user=Depends(get_current_user)):
    rows = list(db.scalars(select(m.ChatMessage).where(m.ChatMessage.user_id == user.id).order_by(m.ChatMessage.id.desc()).limit(limit)))
    return [{"role": r.role, "content": r.content, "payload": r.payload, "created_at": iso_utc(r.created_at)} for r in reversed(rows)]


# ============================================================================ dashboard & config
@api.get("/dashboard")
def dashboard(db: Session = Depends(get_db), _u=Depends(get_current_user)):
    sess = current_session(db)
    count = lambda model: db.scalar(select(func.count()).select_from(model))  # noqa: E731
    rooms = list(db.scalars(select(m.Room)))
    rtypes = Counter(r.room_type.name for r in rooms)
    routines = list(db.scalars(select(m.GeneratedRoutine).order_by(m.GeneratedRoutine.id.desc()).limit(8)))
    pub = db.scalar(select(m.PublishedRoutine).where(m.PublishedRoutine.academic_session_id == sess.id, m.PublishedRoutine.is_active.is_(True)))
    latest = []
    for r in routines:
        if r.versions:
            v = rs.latest_version(r)
            latest.append({"id": r.id, "name": r.name, "status": r.status, "is_valid": v.is_valid, "version_no": v.version_no, "metrics": v.metrics, "created_at": iso_utc(r.created_at)})
    pub_metrics = None
    if pub:
        pv = db.get(m.RoutineVersion, pub.version_id)
        pub_metrics = {"routine_id": pv.routine_id, "routine_name": pv.routine.name, "version_no": pv.version_no, "metrics": pv.metrics, "published_at": iso_utc(pub.published_at)}
    total_students = db.scalar(select(func.coalesce(func.sum(m.Batch.student_count), 0)))
    weekly_hours = sum(ca.course.weekly_hours for ca in db.scalars(select(m.CourseAssignment)))
    return {
        "academic_session": {"id": sess.id, "name": sess.name, "working_days": sess.working_days, "day_start": sess.day_start, "day_end": sess.day_end, "breaks": sess.breaks},
        "counts": {
            "batches": count(m.Batch),
            "faculty": count(m.Faculty),
            "rooms": count(m.Room),
            "courses": count(m.Course),
            "assignments": count(m.CourseAssignment),
            "constraints": db.scalar(select(func.count()).select_from(m.SchedulingConstraint).where(m.SchedulingConstraint.is_active.is_(True))),
            "routines": count(m.GeneratedRoutine),
            "students": total_students,
        },
        "weekly_contact_hours": weekly_hours,
        "room_types": dict(rtypes),
        "latest_routines": latest,
        "published": pub_metrics,
    }


@api.get("/config")
def config(db: Session = Depends(get_db), _u=Depends(get_current_user)):
    sess = current_session(db)
    from .scheduler.builder import build_grid
    from .services.views import grid_info

    return {"university_name": get_settings().university_name, "academic_session": sc.AcademicSessionOut.model_validate(sess).model_dump(), "grid": grid_info(build_grid(sess))}


@api.get("/health")
def health():
    return {"status": "ok"}


app.include_router(api)
