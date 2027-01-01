from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


def make_engine(url: str):
    kwargs: dict = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs = {"connect_args": {"check_same_thread": False}}
        if url in ("sqlite://", "sqlite:///:memory:"):
            # An in-memory database exists only on its one connection, so share it.
            # A file database must not: concurrent requests on one shared connection
            # interfere and intermittently fail (e.g. spurious 401s).
            from sqlalchemy.pool import StaticPool

            kwargs["poolclass"] = StaticPool
    eng = create_engine(url, **kwargs)
    if url.startswith("sqlite"):
        from sqlalchemy import event

        @event.listens_for(eng, "connect")
        def _fk_on(dbapi_conn, _rec):  # enforce foreign keys like PostgreSQL does
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

    return eng


engine = make_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db(bind=None) -> None:
    from . import models  # noqa: F401  (register tables)

    eng = bind or engine
    Base.metadata.create_all(bind=eng)
    _migrate(eng)


def _migrate(eng) -> None:
    """Bring databases created before sections existed up to date (idempotent)."""
    from sqlalchemy import inspect, text

    insp = inspect(eng)
    tables = insp.get_table_names()
    if "academic_sessions" in tables and "min_rest_minutes" not in {c["name"] for c in insp.get_columns("academic_sessions")}:
        with eng.begin() as conn:
            conn.execute(text("ALTER TABLE academic_sessions ADD COLUMN min_rest_minutes INTEGER NOT NULL DEFAULT 90"))
    if "batches" in tables and "unsectioned_count" not in {c["name"] for c in insp.get_columns("batches")}:
        with eng.begin() as conn:
            conn.execute(text("ALTER TABLE batches ADD COLUMN unsectioned_count INTEGER"))
    if "routine_versions" in tables and "batch_ids" not in {c["name"] for c in insp.get_columns("routine_versions")}:
        with eng.begin() as conn:
            conn.execute(text("ALTER TABLE routine_versions ADD COLUMN batch_ids JSON"))
    if "course_assignments" not in tables:
        return
    cols = {c["name"] for c in insp.get_columns("course_assignments")}
    old_unique = [
        u for u in insp.get_unique_constraints("course_assignments") if set(u["column_names"]) == {"course_id", "batch_id"}
    ]
    if "section_ids" in cols and not old_unique:
        return
    with eng.begin() as conn:
        if "section_ids" not in cols:
            conn.execute(text("ALTER TABLE course_assignments ADD COLUMN section_ids JSON"))
        if old_unique and eng.dialect.name != "sqlite":
            for u in old_unique:
                conn.execute(text(f'ALTER TABLE course_assignments DROP CONSTRAINT "{u["name"]}"'))
    if old_unique and eng.dialect.name == "sqlite":
        _sqlite_rebuild_course_assignments(eng)


def _sqlite_rebuild_course_assignments(eng) -> None:
    """SQLite cannot drop a constraint, so rebuild the table (sqlite.org/lang_altertable.html, steps 1-12).

    The new table is created under a temporary name and renamed last, so foreign keys in
    other tables (scheduled_classes) keep pointing at "course_assignments"."""
    from sqlalchemy.schema import CreateTable

    from . import models as m

    table = m.CourseAssignment.__table__
    ddl = str(CreateTable(table).compile(dialect=eng.dialect)).replace(
        "CREATE TABLE course_assignments", "CREATE TABLE _ca_new", 1
    )
    names = ", ".join(c.name for c in table.columns)
    raw = eng.raw_connection()
    try:
        cur = raw.cursor()
        cur.execute("PRAGMA foreign_keys=OFF")  # must be outside a transaction
        cur.execute("BEGIN")
        cur.execute(ddl)
        cur.execute(f"INSERT INTO _ca_new ({names}) SELECT {names} FROM course_assignments")
        cur.execute("DROP TABLE course_assignments")
        cur.execute("ALTER TABLE _ca_new RENAME TO course_assignments")
        cur.execute("COMMIT")
        cur.execute("PRAGMA foreign_keys=ON")
        bad = cur.execute("PRAGMA foreign_key_check").fetchall()
        if bad:
            raise RuntimeError(f"Foreign key check failed after migrating course_assignments: {bad[:5]}")
    finally:
        raw.close()
