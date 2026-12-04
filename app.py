"""ProjectSentinel AI — ScopeGuard and CascadeGuard."""

from __future__ import annotations

import logging

import streamlit as st

from config import get_settings
from database.db import init_db
from ui import cascade_guard_page, dashboard, project_setup, reports_page, schedule_page, scope_guard_page

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("groq").setLevel(logging.WARNING)


def main() -> None:
    """Start the app: reload settings, open the database, and show the page the sidebar selects.

    Settings are re-read on every run so a key added to the TOML ``.env`` file is picked up without a process restart.
    Demo mode and the fallback-model switch live in session state so they survive page changes.
    """

    get_settings.cache_clear()
    settings = get_settings()
    init_db(settings.database_path)
    st.set_page_config(page_title="ProjectSentinel AI", page_icon="▣", layout="wide")
    _css()
    # Seed the toggles once. Later runs keep whatever the user switched in the sidebar.
    if "demo_mode" not in st.session_state:
        st.session_state["demo_mode"] = settings.demo_mode
    if "use_fallback" not in st.session_state:
        st.session_state["use_fallback"] = False
    st.sidebar.title("ProjectSentinel AI")
    st.sidebar.caption("Scope management and impact analysis")
    page = st.sidebar.radio(
        "Navigate",
        [
            "Overview",
            "Project Setup",
            "ScopeGuard",
            "Project Schedule",
            "CascadeGuard",
            "Change Register",
        ],
    )
    st.sidebar.toggle("Demo mode", key="demo_mode")
    st.sidebar.caption("Demo mode uses deterministic rules and is labelled. It does not call Groq.")
    st.sidebar.toggle("Use fallback model", key="use_fallback")
    active_model = settings.groq_fallback_model if st.session_state["use_fallback"] else settings.groq_model
    st.sidebar.caption(f"Configured model: {active_model}")
    if settings.has_api_key:
        st.sidebar.caption("API key: loaded from the environment")
    else:
        st.sidebar.caption("API key: not set")
    if st.session_state["demo_mode"]:
        st.warning("DEMO MODE — AI responses are simulated. This is not a live LLM analysis.")
    elif not settings.has_api_key:
        st.info("No Groq API key is configured. Add groq.api_key in the TOML .env file, or enable Demo Mode.")
    # Each page is a render function. The radio label is the only routing key.
    pages = {
        "Overview": dashboard.render,
        "Project Setup": project_setup.render,
        "ScopeGuard": scope_guard_page.render,
        "Project Schedule": schedule_page.render,
        "CascadeGuard": cascade_guard_page.render,
        "Change Register": reports_page.render,
    }
    pages[page]()


def _css() -> None:
    """Tighten the default Streamlit spacing and give metric cards a light border."""

    st.markdown(
        """
        <style>
        .block-container {padding-top: 1.4rem; padding-bottom: 2rem;}
        h1, h2, h3 {letter-spacing: -0.02em;}
        div[data-testid="stMetric"] {
            background: #ffffff;
            border: 1px solid #E4E7EC;
            border-radius: 10px;
            padding: 0.6rem 0.8rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


if __name__ == "__main__":
    main()
