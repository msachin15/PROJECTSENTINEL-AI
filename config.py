"""TOML configuration for ProjectSentinel AI.

Settings are merged from, in rising priority:

1. Local ``.env`` (TOML) for development
2. Streamlit secrets (``st.secrets`` / Community Cloud Secrets)
3. Process environment variables (used by tests and some hosts)

Nothing in this module prints or returns the API key to the interface.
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

# Flat Streamlit-secret keys map onto the nested [groq] / [app] layout.
_FLAT_GROQ_KEYS = {
    "api_key",
    "GROQ_API_KEY",
    "model",
    "GROQ_MODEL",
    "fallback_model",
    "GROQ_FALLBACK_MODEL",
    "reasoning_effort",
    "GROQ_REASONING_EFFORT",
    "timeout_seconds",
    "GROQ_TIMEOUT_SECONDS",
    "max_retries",
    "GROQ_MAX_RETRIES",
    "max_completion_tokens",
    "GROQ_MAX_COMPLETION_TOKENS",
}
_FLAT_APP_KEYS = {
    "request_char_budget",
    "REQUEST_CHAR_BUDGET",
    "max_upload_mb",
    "MAX_UPLOAD_MB",
    "database_path",
    "DATABASE_PATH",
    "uploads_dir",
    "UPLOADS_DIR",
}
_FLAT_TO_NESTED = {
    "GROQ_API_KEY": "api_key",
    "GROQ_MODEL": "model",
    "GROQ_FALLBACK_MODEL": "fallback_model",
    "GROQ_REASONING_EFFORT": "reasoning_effort",
    "GROQ_TIMEOUT_SECONDS": "timeout_seconds",
    "GROQ_MAX_RETRIES": "max_retries",
    "GROQ_MAX_COMPLETION_TOKENS": "max_completion_tokens",
    "REQUEST_CHAR_BUDGET": "request_char_budget",
    "MAX_UPLOAD_MB": "max_upload_mb",
    "DATABASE_PATH": "database_path",
    "UPLOADS_DIR": "uploads_dir",
}


@dataclass(frozen=True)
class Settings:
    """Runtime settings. Model names stay here so the rest of the app does not hardcode them."""

    root: Path
    groq_api_key: str
    groq_model: str
    groq_fallback_model: str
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


def _plain_mapping(value: Any) -> dict[str, Any]:
    """Convert AttrDict / Secrets / Mapping into a plain dict of primitives and nested dicts."""

    if value is None:
        return {}
    if isinstance(value, dict):
        source = value
    elif hasattr(value, "to_dict"):
        try:
            source = value.to_dict()
        except Exception:
            return {}
    else:
        try:
            source = dict(value)
        except Exception:
            return {}
    result: dict[str, Any] = {}
    for key, item in source.items():
        if hasattr(item, "to_dict") or (hasattr(item, "items") and not isinstance(item, (str, bytes))):
            nested = _plain_mapping(item)
            result[str(key)] = nested if nested else item
        else:
            result[str(key)] = item
    return result


def _load_streamlit_secrets() -> dict[str, Any]:
    """Read Streamlit Community Cloud / local ``.streamlit/secrets.toml`` when available."""

    try:
        import streamlit as st
    except ImportError:
        return {}
    try:
        return _plain_mapping(st.secrets)
    except Exception:
        return {}


def _normalize_config(data: dict[str, Any]) -> dict[str, Any]:
    """Accept nested ``[groq]`` / ``[app]`` tables or a flat secrets layout."""

    groq = dict(_section(data, "groq"))
    app = dict(_section(data, "app"))

    for key, value in data.items():
        if key in {"groq", "app"}:
            continue
        if key in _FLAT_GROQ_KEYS:
            groq[_FLAT_TO_NESTED.get(key, key)] = value
        elif key in _FLAT_APP_KEYS:
            app[_FLAT_TO_NESTED.get(key, key)] = value

    return {"groq": groq, "app": app}


def _section(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name) or {}
    return value if isinstance(value, dict) else {}


def _merge_sections(*sources: dict[str, Any]) -> dict[str, Any]:
    """Merge normalized configs. Later sources overwrite earlier ones."""

    groq: dict[str, Any] = {}
    app: dict[str, Any] = {}
    for source in sources:
        normalized = _normalize_config(source)
        groq.update(normalized["groq"])
        app.update(normalized["app"])
    return {"groq": groq, "app": app}


def _pick(env_name: str, file_value: Any, default: Any) -> Any:
    """Prefer an explicit process env var (including blank), then the merged config value, then the default."""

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
    """Load settings from ``.env``, Streamlit secrets, and process env. Call ``cache_clear()`` after edits or in tests."""

    merged = _merge_sections(_load_toml_file(), _load_streamlit_secrets())
    groq = merged["groq"]
    app = merged["app"]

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
