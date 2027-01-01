"""Test fixtures: a fresh, seeded PostgreSQL database per test (falls back to SQLite)."""
from __future__ import annotations

import os

TEST_URL = os.getenv("TEST_DATABASE_URL", "postgresql+psycopg://routine:routine@localhost:55432/routine_test")


def _reachable(url: str) -> bool:
    if url.startswith("sqlite"):
        return True
    try:
        from sqlalchemy import create_engine, text

        with create_engine(url).connect() as c:
            c.execute(text("select 1"))
        return True
    except Exception:  # noqa: BLE001
        return False


if "TEST_DATABASE_URL" in os.environ:
    # Explicit integration runs must fail visibly if PostgreSQL is unavailable.
    os.environ["DATABASE_URL"] = TEST_URL
else:
    os.environ["DATABASE_URL"] = TEST_URL if _reachable(TEST_URL) else "sqlite://"
os.environ.setdefault("SOLVER_TIME_LIMIT", "3")
os.environ["LLM_ENABLED"] = "false"  # tests exercise the deterministic parser
os.environ["LOCAL_LLM_MODEL"] = ""  # whatever backend/.env says

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed  # noqa: E402


@pytest.fixture()
def db():
    from app import models  # noqa: F401

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    s = SessionLocal()
    seed(s)
    yield s
    s.close()


@pytest.fixture()
def client(db):
    with TestClient(app) as c:
        yield c


def token(client, email="admin@routine.local", pw="Admin@123") -> dict:
    r = client.post("/api/auth/login-json", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture()
def admin(client):
    return token(client)
