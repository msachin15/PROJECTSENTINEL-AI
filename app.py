"""ProjectSentinel AI — ScopeGuard and CascadeGuard."""

from __future__ import annotations

import logging

import streamlit as st

from config import get_settings
from database.db import init_db
from ui import cascade_guard_page, dashboard, project_setup, reports_page, schedule_page, scope_guard_page
from ui.common import inject_theme

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("groq").setLevel(logging.WARNING)

_NAV = [
    ("Overview", "Command centre for scope and schedule health"),
    ("Project Setup", "Extract and approve the Statement of Work"),
    ("ScopeGuard", "Classify new client requests"),
    ("Project Schedule", "Save the immutable baseline plan"),
    ("CascadeGuard", "Simulate schedule impact"),
    ("Change Register", "Review the audit trail"),
]


def main() -> None:
    """Start the app: reload settings, open the database, and show the selected page."""

    get_settings.cache_clear()
    settings = get_settings()
    init_db(settings.database_path)
    st.set_page_config(
        page_title="ProjectSentinel AI",
        page_icon="▣",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    inject_theme()

    if "use_fallback" not in st.session_state:
        st.session_state["use_fallback"] = False

    with st.sidebar:
        st.markdown("### ProjectSentinel AI")
        st.caption("Scope control · schedule impact · change register")
        page = st.radio(
            "Navigate",
            [label for label, _hint in _NAV],
            label_visibility="collapsed",
        )
        hint = dict(_NAV).get(page, "")
        st.caption(hint)
        st.divider()
        st.toggle("Use fallback model", key="use_fallback", help="Switch to the configured Groq fallback model for the next analysis.")
        active_model = settings.groq_fallback_model if st.session_state["use_fallback"] else settings.groq_model
        st.caption(f"Model · `{active_model}`")
        if settings.has_api_key:
            st.caption("API key · loaded")
        else:
            st.caption("API key · missing")

    if not settings.has_api_key:
        st.warning(
            "No Groq API key is configured. Locally, set `groq.api_key` in the TOML `.env` file. "
            "On Streamlit Community Cloud, add the same values under **App settings → Secrets** "
            "(nested `[groq]` / `[app]` tables, or a flat `api_key = \"...\"` entry)."
        )

    pages = {
        "Overview": dashboard.render,
        "Project Setup": project_setup.render,
        "ScopeGuard": scope_guard_page.render,
        "Project Schedule": schedule_page.render,
        "CascadeGuard": cascade_guard_page.render,
        "Change Register": reports_page.render,
    }
    pages[page]()


if __name__ == "__main__":
    main()
