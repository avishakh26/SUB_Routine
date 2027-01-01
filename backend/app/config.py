"""Application settings, read from environment variables (and an optional .env file)."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


BACKEND_DIR = Path(__file__).resolve().parent.parent


def _resolve_sqlite(url: str) -> str:
    """Anchor a relative SQLite path (sqlite:///./routine.db) to backend/, whatever the working directory."""
    prefix = "sqlite:///"
    if url.startswith(prefix) and not url.startswith("sqlite:////"):
        path = url[len(prefix):]
        if path and path != ":memory:" and not Path(path).is_absolute():
            return prefix + (BACKEND_DIR / path).resolve().as_posix()
    return url


def _normalize_db_url(url: str) -> str:
    """Hosts (Render, Heroku) hand out postgres:// or postgresql:// URLs; SQLAlchemy needs the psycopg driver."""
    for old in ("postgres://", "postgresql://"):
        if url.startswith(old):
            return "postgresql+psycopg://" + url[len(old):]
    return url


class Settings:
    def __init__(self) -> None:
        self.database_url: str = _resolve_sqlite(
            _normalize_db_url(
                os.getenv("DATABASE_URL", "postgresql+psycopg://routine:routine@localhost:55432/routine")
            )
        )
        self.jwt_secret: str = os.getenv("JWT_SECRET", "dev-only-secret-change-me-in-production-0123456789")
        self.jwt_expire_minutes: int = int(os.getenv("JWT_EXPIRE_MINUTES", "720"))
        self.university_name: str = os.getenv("UNIVERSITY_NAME", "Stamford University Bangladesh")
        self.cors_origins: list[str] = os.getenv(
            "CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
        ).split(",")
        self.anthropic_model: str = os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5")
        # The LLM is optional: when no key/credential is configured the deterministic
        # rule-based parser handles every assistant request.
        self.llm_enabled: bool = os.getenv("LLM_ENABLED", "auto").lower() != "false"
        # A model run by Ollama on this machine, e.g. "qwen2.5:3b". When set it is used instead of Claude.
        self.local_llm_model: str = os.getenv("LOCAL_LLM_MODEL", "").strip()
        self.local_llm_url: str = os.getenv("LOCAL_LLM_URL", "http://127.0.0.1:11434").rstrip("/")
        self.solver_time_limit: float = float(os.getenv("SOLVER_TIME_LIMIT", "8"))
        self.solver_workers: int = int(os.getenv("SOLVER_WORKERS", "8"))


@lru_cache
def get_settings() -> Settings:
    return Settings()
