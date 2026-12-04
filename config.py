"""Environment configuration for ProjectSentinel AI.

API credentials are read only from the environment. Nothing in this module
prints or returns the key to the interface.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

ROOT = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Settings:
    """Runtime settings. Model names stay here so the rest of the app does not hardcode them."""

    root: Path
    groq_api_key: str
    groq_model: str
    groq_fallback_model: str
    demo_mode: bool
    reasoning_effort: str
    timeout_seconds: float
    max_retries: int
    max_completion_tokens: int
    request_char_budget: int
    max_upload_mb: int
    database_path: Path
    uploads_dir: Path

    @property
    def has_api_key(self) -> bool:
        """True when a non-blank Groq key was loaded. The key itself is never shown in the UI."""

        return bool(self.groq_api_key.strip())


def _as_bool(value: str | None, default: bool = False) -> bool:
    """Treat 1, true, yes, and on as true. A missing value keeps the default."""

    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _as_int(value: str | None, default: int) -> int:
    """Parse an integer environment value. A blank or non-numeric value keeps the default."""

    try:
        return int(value) if value else default
    except ValueError:
        return default


def _as_float(value: str | None, default: float) -> float:
    """Parse a float environment value. A blank or non-numeric value keeps the default."""

    try:
        return float(value) if value else default
    except ValueError:
        return default


def _api_key_from_env_file() -> str:
    """Read the key from ``.env`` when the process still has the old empty value.

    ``load_dotenv`` will not replace a variable that is already set. The app
    starts with ``GROQ_API_KEY=``, so a key added later would stay invisible
    until this explicit refresh.
    """

    file_values = dotenv_values(ROOT / ".env")
    return str(file_values.get("GROQ_API_KEY") or "").strip()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load settings. Call ``get_settings.cache_clear()`` after ``.env`` changes or in tests."""

    load_dotenv(ROOT / ".env")
    api_key = os.getenv("GROQ_API_KEY", "").strip() or _api_key_from_env_file()
    if api_key:
        os.environ["GROQ_API_KEY"] = api_key
    # Relative paths are anchored to the project root so the app works from any working directory.
    database = os.getenv("DATABASE_PATH", "data/projectsentinel.db")
    database_path = Path(database)
    if not database_path.is_absolute():
        database_path = ROOT / database_path
    uploads_value = os.getenv("UPLOADS_DIR", "data/uploads")
    uploads = Path(uploads_value)
    if not uploads.is_absolute():
        uploads = ROOT / uploads
    return Settings(
        root=ROOT,
        groq_api_key=api_key,
        groq_model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
        groq_fallback_model=os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b"),
        demo_mode=_as_bool(os.getenv("DEMO_MODE"), False),
        reasoning_effort=os.getenv("GROQ_REASONING_EFFORT", "low").strip().lower() or "low",
        timeout_seconds=_as_float(os.getenv("GROQ_TIMEOUT_SECONDS"), 90.0),
        max_retries=max(0, _as_int(os.getenv("GROQ_MAX_RETRIES"), 2)),
        max_completion_tokens=_as_int(os.getenv("GROQ_MAX_COMPLETION_TOKENS"), 4000),
        request_char_budget=_as_int(os.getenv("REQUEST_CHAR_BUDGET"), 6000),
        max_upload_mb=_as_int(os.getenv("MAX_UPLOAD_MB"), 10),
        database_path=database_path,
        uploads_dir=uploads,
    )
