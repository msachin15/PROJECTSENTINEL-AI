"""TOML configuration for ProjectSentinel AI.

Settings are read from ``.env`` (TOML). Process environment variables still
override file values so tests can isolate paths and keys. Nothing in this
module prints or returns the API key to the interface.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
ENV_FILE = ROOT / ".env"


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


def _as_bool(value: Any, default: bool = False) -> bool:
    """Treat true/false, 1/0, and common yes/on strings as booleans."""

    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _as_int(value: Any, default: int) -> int:
    """Parse an integer. A blank or invalid value keeps the default."""

    if value is None or value == "":
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float) -> float:
    """Parse a float. A blank or invalid value keeps the default."""

    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _load_toml_file() -> dict[str, Any]:
    """Parse ``.env`` as TOML. An empty or missing file yields an empty table."""

    if not ENV_FILE.exists():
        return {}
    raw = ENV_FILE.read_text(encoding="utf-8").strip()
    if not raw:
        return {}
    try:
        data = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as exc:
        raise RuntimeError(
            f"The settings file {ENV_FILE.name} must be valid TOML. {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"The settings file {ENV_FILE.name} must contain a TOML table.")
    return data


def _section(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name) or {}
    return value if isinstance(value, dict) else {}


def _pick(env_name: str, file_value: Any, default: Any) -> Any:
    """Prefer an explicit process env var (including blank), then the TOML value, then the default."""

    if env_name in os.environ:
        return os.environ[env_name]
    if file_value is not None:
        return file_value
    return default


def _resolve_path(value: Any, default: str) -> Path:
    text = str(value if value not in (None, "") else default).strip() or default
    path = Path(text)
    if not path.is_absolute():
        path = ROOT / path
    return path


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load settings from ``.env`` (TOML). Call ``cache_clear()`` after edits or in tests."""

    data = _load_toml_file()
    groq = _section(data, "groq")
    app = _section(data, "app")

    api_key = str(_pick("GROQ_API_KEY", groq.get("api_key"), "") or "").strip()
    if api_key:
        os.environ["GROQ_API_KEY"] = api_key

    # Relative paths are anchored to the project root so the app works from any working directory.
    database_path = _resolve_path(
        _pick("DATABASE_PATH", app.get("database_path"), "data/projectsentinel.db"),
        "data/projectsentinel.db",
    )
    uploads = _resolve_path(
        _pick("UPLOADS_DIR", app.get("uploads_dir"), "data/uploads"),
        "data/uploads",
    )

    reasoning = str(
        _pick("GROQ_REASONING_EFFORT", groq.get("reasoning_effort"), "low") or "low"
    ).strip().lower() or "low"

    return Settings(
        root=ROOT,
        groq_api_key=api_key,
        groq_model=str(
            _pick("GROQ_MODEL", groq.get("model"), "openai/gpt-oss-120b") or "openai/gpt-oss-120b"
        ).strip(),
        groq_fallback_model=str(
            _pick(
                "GROQ_FALLBACK_MODEL",
                groq.get("fallback_model"),
                "openai/gpt-oss-20b",
            )
            or "openai/gpt-oss-20b"
        ).strip(),
        demo_mode=_as_bool(_pick("DEMO_MODE", app.get("demo_mode"), False), False),
        reasoning_effort=reasoning,
        timeout_seconds=_as_float(
            _pick("GROQ_TIMEOUT_SECONDS", groq.get("timeout_seconds"), 90.0),
            90.0,
        ),
        max_retries=max(
            0,
            _as_int(_pick("GROQ_MAX_RETRIES", groq.get("max_retries"), 2), 2),
        ),
        max_completion_tokens=_as_int(
            _pick("GROQ_MAX_COMPLETION_TOKENS", groq.get("max_completion_tokens"), 4000),
            4000,
        ),
        request_char_budget=_as_int(
            _pick("REQUEST_CHAR_BUDGET", app.get("request_char_budget"), 6000),
            6000,
        ),
        max_upload_mb=_as_int(_pick("MAX_UPLOAD_MB", app.get("max_upload_mb"), 10), 10),
        database_path=database_path,
        uploads_dir=uploads,
    )
