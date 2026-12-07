"""Shared Streamlit helpers and visual primitives."""

from __future__ import annotations

import logging
from html import escape

import streamlit as st

from agents.cascade_guard import CascadeGuardAgent
from agents.scope_guard import ScopeGuardAgent
from config import get_settings
from database.repository import Repository
from services.errors import AppError

logger = logging.getLogger(__name__)

# Text colour, background tint, and border tint for each status pill on the dark theme.
_CLASSIFICATION_TONES = {
    "IN_SCOPE": ("In scope", "#5EE0B4", "rgba(94,224,180,0.14)"),
    "OUT_OF_SCOPE": ("Out of scope", "#FF8A80", "rgba(255,138,128,0.14)"),
    "AMBIGUOUS": ("Ambiguous", "#FFC46B", "rgba(255,196,107,0.14)"),
    "APPROVED": ("Approved", "#5EE0B4", "rgba(94,224,180,0.14)"),
    "DRAFT": ("Draft", "#C3CCD8", "rgba(195,204,216,0.12)"),
    "UNDER_REVIEW": ("Under review", "#7CB8FF", "rgba(124,184,255,0.14)"),
    "IMPACT_ANALYSED": ("Impact analysed", "#C4A7FF", "rgba(196,167,255,0.14)"),
    "REJECTED": ("Rejected", "#FF8A80", "rgba(255,138,128,0.14)"),
}


def inject_theme() -> None:
    """Apply the shared dark visual theme once per run."""

    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Fraunces:opsz,wght@9..144,600;9..144,700&display=swap');

        :root {
            --ps-ink: #E6EAF0;
            --ps-muted: #9AA5B1;
            --ps-line: #2A313C;
            --ps-panel: #181C22;
            --ps-field: #1F242C;
            --ps-accent: #2BB58A;
            --ps-accent-2: #2F7FD1;
            --ps-warm: #FF6B6B;
            --ps-bg-a: #101216;
            --ps-bg-b: #15181F;
        }

        .stApp {
            background:
                radial-gradient(1200px 500px at 10% -10%, rgba(43,181,138,0.10) 0%, transparent 55%),
                radial-gradient(900px 420px at 100% 0%, rgba(47,127,209,0.10) 0%, transparent 50%),
                linear-gradient(180deg, var(--ps-bg-a) 0%, var(--ps-bg-b) 100%);
            color: var(--ps-ink);
            font-family: "DM Sans", "Segoe UI", sans-serif;
        }

        .block-container {
            padding-top: 1.2rem;
            padding-bottom: 2.4rem;
            max-width: 1180px;
        }

        h1, h2, h3, .ps-title {
            font-family: "Fraunces", Georgia, serif !important;
            letter-spacing: -0.02em;
            color: var(--ps-ink) !important;
        }

        [data-testid="stSidebar"] {
            background: linear-gradient(180deg, #13303A 0%, #0B0D11 100%);
            border-right: 1px solid #22272F;
        }
        [data-testid="stSidebar"] * { color: #E6EAF0 !important; }
        [data-testid="stSidebar"] .stRadio label {
            padding: 0.45rem 0.65rem;
            border-radius: 10px;
            margin-bottom: 0.2rem;
        }
        [data-testid="stSidebar"] .stRadio label:hover {
            background: rgba(255,255,255,0.06);
        }

        div[data-testid="stMetric"] {
            background: var(--ps-panel);
            border: 1px solid var(--ps-line);
            border-radius: 16px;
            padding: 0.85rem 1rem;
            box-shadow: 0 10px 30px rgba(0, 0, 0, 0.35);
        }
        div[data-testid="stMetric"] label { color: var(--ps-muted) !important; }

        .stButton > button, .stDownloadButton > button {
            border-radius: 12px;
            border: 1px solid #353D4A;
            background: #20262F;
            color: var(--ps-ink);
            font-weight: 600;
            transition: transform 120ms ease, box-shadow 120ms ease;
        }
        .stButton > button:hover, .stDownloadButton > button:hover {
            transform: translateY(-1px);
            border-color: #4A5566;
            box-shadow: 0 8px 18px rgba(0, 0, 0, 0.4);
        }
        .stButton > button[kind="primary"] {
            background: linear-gradient(135deg, var(--ps-accent) 0%, var(--ps-accent-2) 100%);
            border: none;
            color: #FFFFFF;
        }

        .stTextInput input, .stTextArea textarea, .stSelectbox div[data-baseweb="select"] > div,
        .stDateInput input, .stNumberInput input {
            border-radius: 12px !important;
            border-color: var(--ps-line) !important;
            background: var(--ps-field) !important;
            color: var(--ps-ink) !important;
        }

        div[data-testid="stExpander"] {
            background: var(--ps-panel);
            border: 1px solid var(--ps-line);
            border-radius: 16px;
            overflow: hidden;
        }

        div[data-testid="stDataFrame"], div[data-testid="stDataEditor"] {
            border-radius: 14px;
            overflow: hidden;
        }

        .ps-hero {
            background:
                linear-gradient(135deg, rgba(19,48,58,0.95) 0%, rgba(20,74,56,0.90) 55%, rgba(16,20,28,0.95) 100%);
            color: #F0F4F8;
            border-radius: 22px;
            padding: 1.35rem 1.5rem;
            margin-bottom: 1.1rem;
            box-shadow: 0 18px 40px rgba(0, 0, 0, 0.45);
            position: relative;
            overflow: hidden;
            border: 1px solid #22313A;
        }
        .ps-hero::after {
            content: "";
            position: absolute;
            right: -40px;
            top: -40px;
            width: 180px;
            height: 180px;
            border-radius: 50%;
            background: rgba(255,255,255,0.05);
        }
        .ps-hero h1 {
            color: #FFFFFF !important;
            font-size: 2rem;
            margin: 0 0 0.35rem 0;
        }
        .ps-hero p {
            margin: 0;
            color: rgba(230,234,240,0.85);
            max-width: 52rem;
            font-size: 1.02rem;
        }
        .ps-kicker {
            display: inline-block;
            font-size: 0.75rem;
            letter-spacing: 0.08em;
            text-transform: uppercase;
            font-weight: 700;
            opacity: 0.85;
            margin-bottom: 0.45rem;
        }

        .ps-panel {
            background: var(--ps-panel);
            border: 1px solid var(--ps-line);
            border-radius: 18px;
            padding: 1rem 1.1rem;
            margin-bottom: 0.9rem;
            box-shadow: 0 10px 28px rgba(0, 0, 0, 0.30);
        }
        .ps-panel h3 {
            margin: 0 0 0.35rem 0;
            font-size: 1.15rem;
        }
        .ps-panel p.ps-help {
            margin: 0 0 0.75rem 0;
            color: var(--ps-muted);
            font-size: 0.95rem;
        }

        .ps-pill {
            display: inline-flex;
            align-items: center;
            gap: 0.35rem;
            padding: 0.28rem 0.7rem;
            border-radius: 999px;
            font-size: 0.8rem;
            font-weight: 700;
            letter-spacing: 0.02em;
            margin: 0.15rem 0.25rem 0.15rem 0;
        }

        .ps-step-row {
            display: flex;
            flex-wrap: wrap;
            gap: 0.5rem;
            margin: 0.4rem 0 1rem 0;
        }
        .ps-step {
            background: var(--ps-panel);
            border: 1px solid var(--ps-line);
            color: var(--ps-muted);
            border-radius: 999px;
            padding: 0.35rem 0.75rem;
            font-size: 0.82rem;
            font-weight: 600;
        }
        .ps-step strong { color: var(--ps-ink); }

        .ps-quote {
            border-left: 3px solid var(--ps-accent);
            padding: 0.55rem 0.8rem;
            margin: 0.35rem 0 0.7rem 0;
            background: #15231F;
            border-radius: 0 12px 12px 0;
            color: var(--ps-ink);
        }

        [data-testid="stFileUploader"] {
            background: var(--ps-field);
            border: 1px dashed #3C4656;
            border-radius: 16px;
            padding: 0.6rem;
        }

        [data-testid="stAlert"] {
            border-radius: 14px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def page_header(title: str, subtitle: str, kicker: str = "ProjectSentinel AI") -> None:
    """Render a compact page hero."""

    st.markdown(
        f"""
        <div class="ps-hero">
            <div class="ps-kicker">{escape(kicker)}</div>
            <h1>{escape(title)}</h1>
            <p>{escape(subtitle)}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def workflow_steps(steps: list[str]) -> None:
    """Show a simple interactive-looking step strip for the current page."""

    chips = "".join(
        f'<span class="ps-step"><strong>{index}</strong> {escape(label)}</span>'
        for index, label in enumerate(steps, start=1)
    )
    st.markdown(f'<div class="ps-step-row">{chips}</div>', unsafe_allow_html=True)


def panel_start(title: str, help_text: str = "") -> None:
    """Open a visual panel. Call ``panel_end`` after the content."""

    help_html = f'<p class="ps-help">{escape(help_text)}</p>' if help_text else ""
    st.markdown(
        f'<div class="ps-panel"><h3>{escape(title)}</h3>{help_html}',
        unsafe_allow_html=True,
    )


def panel_end() -> None:
    st.markdown("</div>", unsafe_allow_html=True)


def status_pill(label: str, tone: str | None = None) -> None:
    """Render a coloured status chip."""

    pretty, fg, bg = _CLASSIFICATION_TONES.get(
        tone or label,
        (label.replace("_", " ").title(), "#C3CCD8", "rgba(195,204,216,0.12)"),
    )
    st.markdown(
        f'<span class="ps-pill" style="color:{fg};background:{bg};border:1px solid {fg}55;">{escape(pretty)}</span>',
        unsafe_allow_html=True,
    )


def quote_block(text: str, caption: str = "") -> None:
    """Show an evidence quotation with light emphasis."""

    caption_html = f"<br><small>{escape(caption)}</small>" if caption else ""
    st.markdown(
        f'<div class="ps-quote">{escape(text)}{caption_html}</div>',
        unsafe_allow_html=True,
    )


def repository() -> Repository:
    """Open the shared database using the path from settings."""

    return Repository(get_settings().database_path)


def scope_agent() -> ScopeGuardAgent:
    """Build ScopeGuard for live Groq analysis."""

    return ScopeGuardAgent(
        repository(),
        demo=False,
        use_fallback=bool(st.session_state.get("use_fallback")),
    )


def cascade_agent() -> CascadeGuardAgent:
    """Build CascadeGuard for live Groq analysis."""

    return CascadeGuardAgent(
        repository(),
        demo=False,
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
    labels = {
        f"{item['project_name']} — {item['client_name']} ({item['project_id']})": item
        for item in projects
    }
    current = st.session_state.get("project_id")
    options = list(labels)
    index = 0
    if current:
        for position, item in enumerate(labels.values()):
            if item["project_id"] == current:
                index = position
                break
    choice = st.selectbox("Active project", options, index=index)
    project = labels[choice]
    st.session_state["project_id"] = project["project_id"]
    return project


def show_source(source: str | None, usage=None) -> None:
    """Show model source and token counts for the latest analysis."""

    if source == "groq":
        model = usage.model if usage is not None else get_settings().groq_model
        st.caption(f"Source: live Groq response from `{model}`.")
    elif source == "demo":
        # Older saved rows may still carry this label from previous runs.
        st.caption("Source: previously saved simulated response.")
    if usage is not None:
        st.caption(
            f"Token usage: {usage.prompt_tokens} prompt · {usage.completion_tokens} completion · "
            f"{usage.total_tokens} total"
        )


def lines(text: str) -> list[str]:
    """Split a textarea into non-empty lines. Blank lines are skipped so they are not stored as items."""

    return [line.strip() for line in text.splitlines() if line.strip()]
