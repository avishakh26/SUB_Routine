"""Application settings, read from environment variables (and an optional .env file)."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


class Settings:
    def __init__(self) -> None:
        self.database_url: str = os.getenv(
            "DATABASE_URL", "postgresql+psycopg://routine:routine@localhost:55432/routine"
        )
        self.jwt_secret: str = os.getenv("JWT_SECRET", "dev-only-secret-change-me-in-production-0123456789")
        self.jwt_expire_minutes: int = int(os.getenv("JWT_EXPIRE_MINUTES", "720"))
        self.university_name: str = os.getenv("UNIVERSITY_NAME", "Northbridge University of Science & Technology")
        self.cors_origins: list[str] = os.getenv(
            "CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
        ).split(",")
        self.anthropic_model: str = os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5")
        # The LLM is optional: when no key/credential is configured the deterministic
        # rule-based parser handles every assistant request.
        self.llm_enabled: bool = os.getenv("LLM_ENABLED", "auto").lower() != "false"
        self.solver_time_limit: float = float(os.getenv("SOLVER_TIME_LIMIT", "8"))
        self.solver_workers: int = int(os.getenv("SOLVER_WORKERS", "8"))


@lru_cache
def get_settings() -> Settings:
    return Settings()
