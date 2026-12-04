"""Shared fixtures. Tests never call Groq."""

from __future__ import annotations

import pytest

from config import get_settings
from database.repository import Repository


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A fresh SQLite database in a temp folder, with no Groq key in the environment."""

    monkeypatch.setenv("UPLOADS_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    # Blank override wins over the local TOML file so tests never use a real key.
    monkeypatch.setenv("GROQ_API_KEY", "")
    get_settings.cache_clear()
    database = Repository(tmp_path / "test.db")
    yield database
    get_settings.cache_clear()
