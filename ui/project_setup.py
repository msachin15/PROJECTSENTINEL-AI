"""Create a project, extract a Statement of Work, and approve the baseline."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from schemas.scope_models import Exclusion, ProjectScope, ScopeDeliverable
from services.change_task_suggestions import ensure_project_change_tasks
from services.project_schedules import ensure_project_schedule
from services.sample_assets import ensure_sample_pdf, sample_sow_path
from ui.common import (
    lines,
    page_header,
    panel_end,
    panel_start,
    repository,
    scope_agent,
    selected_project,
    show_error,
    show_source,
    status_pill,
    workflow_steps,
)


def render() -> None:
    """Create a project, extract a Statement of Work, and let the project manager approve the baseline."""

    page_header(
        "Project setup",
        "Extraction proposes a baseline. Comparison stays locked until you approve it.",
        "Scope foundation",
    )
    workflow_steps(["Create project", "Upload SOW", "Extract", "Review", "Approve"])
    _create_form()
    project = selected_project()
    if project is None:
        return

    panel_start("Statement of Work", "Upload a PDF or TXT agreement, or load the Contoso sample.")
    uploaded = st.file_uploader("Upload a PDF or TXT agreement", type=["pdf", "txt"])
    c1, c2 = st.columns([1, 1])
    with c1:
        if st.button("Use bundled Contoso sample", use_container_width=True):
            st.session_state["sow_bytes"] = sample_sow_path().read_bytes()
            st.session_state["sow_filename"] = sample_sow_path().name
    with c2:
        if st.button("Prepare sample PDF for upload practice", use_container_width=True):
            path = ensure_sample_pdf()
            st.success(f"Sample PDF written to {path.name}. You can upload it above.")
    if uploaded is not None:
        st.session_state["sow_bytes"] = uploaded.getvalue()
        st.session_state["sow_filename"] = uploaded.name
    if st.session_state.get("sow_filename"):
        st.caption(f"Ready to extract · `{st.session_state['sow_filename']}`")
    force = st.checkbox("Re-extract even if this file was already processed")
    if st.button("Extract scope", type="primary", use_container_width=True):
        payload = st.session_state.get("sow_bytes")
        filename = st.session_state.get("sow_filename", "")
        if not payload:
            st.warning("Upload a file or use the bundled sample.")
        else:
            with st.spinner("Extracting scope from the agreement…"):
                try:
                    result = scope_agent().extract_scope_baseline(
                        project["project_id"], filename, payload, force=force
                    )
                    st.session_state["setup_warnings"] = result["warnings"] + result["document_warnings"]
                    st.session_state["setup_source"] = result["source"]
                    st.session_state["setup_usage"] = result["usage"]
                    st.session_state["setup_cached"] = result["cached"]
                except Exception as exc:
                    show_error(exc)
    if "setup_source" in st.session_state:
        if st.session_state.get("setup_cached"):
            st.info("Loaded the saved extraction. No new model call was made.")
        show_source(st.session_state.get("setup_source"), st.session_state.get("setup_usage"))
        for warning in st.session_state.get("setup_warnings", []):
            st.warning(warning)
    panel_end()

    baseline = repository().get_latest_baseline(project["project_id"])
    if baseline is None:
        st.info("No scope has been extracted for this project yet.")
        return
    _baseline_status(project, baseline)
    _review(baseline)
    _baseline_status(project, baseline)


def _baseline_status(project: dict, baseline: dict) -> None:
    """Show whether the latest baseline is approved, a draft, or superseded by a newer draft."""

    approved = repository().get_approved_baseline(project["project_id"])
    if approved and approved["baseline_id"] != baseline["baseline_id"]:
        st.info("A newer draft exists. The previously approved baseline remains in force until you approve this draft.")
    elif baseline["verification_status"] == "APPROVED":
        status_pill("APPROVED")
        st.success("This baseline is approved. ScopeGuard can compare client requests against it.")
    else:
        status_pill("DRAFT")
        st.warning("This baseline is a draft. Approve it before scope comparison.")


def _create_form() -> None:
    """Collect a name and client, then store a new project and select it."""

    panel_start("New project", "Create the engagement record before extracting scope.")
    with st.form("create_project"):
        name = st.text_input("Project name", placeholder="SharePoint Online Migration")
        client = st.text_input("Client", placeholder="Contoso Healthcare")
        description = st.text_area(
            "Description",
            placeholder="Fictional migration of document libraries to SharePoint Online.",
        )
        submitted = st.form_submit_button("Create project", use_container_width=True)
    if submitted:
        if not name.strip() or not client.strip():
            st.warning("Enter a project name and a client name.")
            return
        description_text = description or "No description entered."
        project_id = repository().create_project(name, client, description_text)
        ensure_project_change_tasks(project_id)
        ensure_project_schedule(project_id, name, description_text)
        st.session_state["project_id"] = project_id
        st.success(f"Created {project_id}.")
        st.rerun()
    panel_end()


def _review(baseline: dict) -> None:
    """Show the original extraction beside editable fields. Approval stores the edited copy separately."""

    extracted = baseline["extracted_scope"]
    current = baseline["verified_scope"] or extracted
    with st.expander("Original extraction, unchanged", expanded=False):
        st.write(f"File: {baseline['source_filename']}")
        tabs = st.tabs(["Deliverables", "Exclusions"])
        with tabs[0]:
            st.dataframe(pd.DataFrame(extracted.get("included_deliverables", [])), use_container_width=True, hide_index=True)
        with tabs[1]:
            st.dataframe(pd.DataFrame(extracted.get("explicitly_excluded_items", [])), use_container_width=True, hide_index=True)
    panel_start("Review and approve", "Edit the draft, then approve to unlock ScopeGuard.")
    project_name = _baseline_project_name(current.get("project_name", ""))
    objectives = st.text_area("Objectives, one per line", value="\n".join(current.get("project_objectives", [])))
    deliverables = st.data_editor(
        _frame(current.get("included_deliverables", []), ["deliverable_id", "title", "description", "source_page", "supporting_quote"]),
        num_rows="dynamic",
        use_container_width=True,
        key=f"deliverables-{baseline['baseline_id']}",
    )
    exclusions = st.data_editor(
        _frame(current.get("explicitly_excluded_items", []), ["exclusion_id", "description", "source_page", "supporting_quote"]),
        num_rows="dynamic",
        use_container_width=True,
        key=f"exclusions-{baseline['baseline_id']}",
    )
    assumptions = st.text_area("Assumptions, one per line", value="\n".join(current.get("assumptions", [])))
    acceptance = st.text_area("Acceptance criteria, one per line", value="\n".join(current.get("acceptance_criteria", [])))
    constraints = st.text_area("Constraints, one per line", value="\n".join(current.get("project_constraints", [])))
    change_control = st.text_area("Change-control terms, one per line", value="\n".join(current.get("change_control_terms", [])))
    if st.button("Approve baseline", type="primary", use_container_width=True):
        try:
            scope = _scope_from_editors(
                project_name, objectives, deliverables, exclusions, assumptions, acceptance, constraints, change_control
            )
            repository().save_verified_scope(baseline["baseline_id"], scope.model_dump(), approve=True)
            st.success("Baseline approved. The original extraction was kept.")
            st.rerun()
        except Exception as exc:
            show_error(exc)
    panel_end()


def _baseline_project_name(current_name: str) -> str:
    """Offer saved project names as a dropdown, matching the Active project picker style."""

    names = sorted({item["project_name"] for item in repository().list_projects() if item.get("project_name")})
    current = (current_name or "").strip()
    if current and current not in names:
        names = [current, *names]
    if not names:
        names = [current or "Untitled project"]
    index = names.index(current) if current in names else 0
    return st.selectbox("Project name in the baseline", names, index=index)


def _frame(rows: list[dict], columns: list[str]) -> pd.DataFrame:
    """Build an editor table that always has the expected columns, even when the extraction is empty."""

    frame = pd.DataFrame(rows)
    for column in columns:
        if column not in frame.columns:
            frame[column] = ""
    return frame[columns]


def _scope_from_editors(project_name, objectives, deliverables, exclusions, assumptions, acceptance, constraints, change_control) -> ProjectScope:
    """Turn the review form back into a ProjectScope. Blank deliverable rows are ignored."""

    deliverable_models = []
    for index, row in deliverables.fillna("").iterrows():
        title = str(row.get("title", "")).strip()
        if not title:
            continue
        deliverable_models.append(
            ScopeDeliverable(
                deliverable_id=str(row.get("deliverable_id") or f"D{index + 1}").strip() or f"D{index + 1}",
                title=title,
                description=str(row.get("description") or title).strip(),
                source_page=_page(row.get("source_page")),
                supporting_quote=str(row.get("supporting_quote") or "").strip(),
            )
        )
    exclusion_models = []
    for index, row in exclusions.fillna("").iterrows():
        description = str(row.get("description", "")).strip()
        if not description:
            continue
        exclusion_models.append(
            Exclusion(
                exclusion_id=str(row.get("exclusion_id") or f"E{index + 1}").strip() or f"E{index + 1}",
                description=description,
                source_page=_page(row.get("source_page")),
                supporting_quote=str(row.get("supporting_quote") or description).strip(),
            )
        )
    if not deliverable_models:
        from services.errors import AppError

        raise AppError("Add at least one deliverable before approval.")
    return ProjectScope(
        project_name=project_name.strip(),
        project_objectives=lines(objectives),
        included_deliverables=deliverable_models,
        explicitly_excluded_items=exclusion_models,
        assumptions=lines(assumptions),
        acceptance_criteria=lines(acceptance),
        project_constraints=lines(constraints),
        change_control_terms=lines(change_control),
    )


def _page(value) -> int:
    """Read a page number from the editor. A blank or non-numeric cell becomes 0."""

    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0
