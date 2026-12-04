"""Shared Streamlit helpers."""

from __future__ import annotations

import logging

import streamlit as st

from agents.cascade_guard import CascadeGuardAgent
from agents.scope_guard import ScopeGuardAgent
from config import get_settings
from database.repository import Repository
from services.errors import AppError

logger = logging.getLogger(__name__)


def repository() -> Repository:
    """Open the shared database using the path from settings."""

    return Repository(get_settings().database_path)


def scope_agent() -> ScopeGuardAgent:
    """Build ScopeGuard with the sidebar's demo and fallback switches."""

    return ScopeGuardAgent(
        repository(),
        demo=bool(st.session_state.get("demo_mode")),
        use_fallback=bool(st.session_state.get("use_fallback")),
    )


def cascade_agent() -> CascadeGuardAgent:
    """Build CascadeGuard with the sidebar's demo and fallback switches."""

    return CascadeGuardAgent(
        repository(),
        demo=bool(st.session_state.get("demo_mode")),
        use_fallback=bool(st.session_state.get("use_fallback")),
    )


def show_error(exc: Exception) -> None:
    """Show a known application message. Unexpected errors go to the log, not the screen."""

    if isinstance(exc, AppError):
        st.error(str(exc))
        return
    logger.exception("Unhandled application error")
    st.error("The action could not be completed. The technical detail was written to the application log.")


def selected_project() -> dict | None:
    """Show the project picker and remember the choice so other pages open on the same project."""

    projects = repository().list_projects()
    if not projects:
        st.info("Create a project on the Project Setup page to begin.")
        return None
    labels = {f"{item['project_name']} — {item['client_name']} ({item['project_id']})": item for item in projects}
    current = st.session_state.get("project_id")
    options = list(labels)
    index = 0
    if current:
        for position, item in enumerate(labels.values()):
            if item["project_id"] == current:
                index = position
                break
    choice = st.selectbox("Project", options, index=index)
    project = labels[choice]
    st.session_state["project_id"] = project["project_id"]
    return project


def show_source(source: str | None, usage=None) -> None:
    """Label whether the last result came from Demo Mode or a live Groq call, plus token counts when present."""

    if source == "demo":
        st.caption("Source: simulated demo response. This is not a live LLM analysis.")
    elif source == "groq":
        model = usage.model if usage is not None else get_settings().groq_model
        st.caption(f"Source: live Groq response from {model}.")
    if usage is not None:
        st.caption(
            f"Token usage: {usage.prompt_tokens} prompt, {usage.completion_tokens} completion, "
            f"{usage.total_tokens} total."
        )


def lines(text: str) -> list[str]:
    """Split a textarea into non-empty lines. Blank lines are skipped so they are not stored as items."""

    return [line.strip() for line in text.splitlines() if line.strip()]
