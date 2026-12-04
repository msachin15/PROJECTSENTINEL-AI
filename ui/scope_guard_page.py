"""Scope comparison and Change Request drafting."""

from __future__ import annotations

import streamlit as st

from services.report_generator import change_request_workbook
from ui.common import (
    page_header,
    panel_end,
    panel_start,
    quote_block,
    repository,
    scope_agent,
    selected_project,
    show_error,
    show_source,
    status_pill,
    workflow_steps,
)


def render() -> None:
    """Compare one client request with the approved baseline and, when needed, draft a Change Request."""

    page_header(
        "ScopeGuard",
        "Compare a new client request with the approved baseline. This screen never accepts the work for you.",
        "Scope analysis",
    )
    workflow_steps(["Select project", "Paste request", "Analyse", "Draft CR", "Save"])
    project = selected_project()
    if project is None:
        return
    baseline = repository().get_approved_baseline(project["project_id"])
    if baseline is None:
        st.warning("Approve a scope baseline on Project Setup before analysing a request.")
        return
    scope = baseline["verified_scope"]
    with st.expander("Approved baseline", expanded=False):
        st.write(scope.get("project_name") or project["project_name"])
        left, right = st.columns(2)
        with left:
            st.markdown("**Deliverables**")
            for item in scope.get("included_deliverables", []):
                st.markdown(f"**{item['deliverable_id']} — {item['title']}**")
                quote_block(item["supporting_quote"], f"Page {item['source_page']}")
        with right:
            st.markdown("**Exclusions**")
            for item in scope.get("explicitly_excluded_items", []):
                st.markdown(f"**{item['exclusion_id']}**")
                quote_block(item["supporting_quote"], f"Page {item['source_page']}")

    panel_start("Client request", "Paste the requirement exactly as the client wrote it.")
    request_text = st.text_area(
        "New client requirement",
        height=150,
        placeholder=(
            "We also need a custom Power BI dashboard for employee attendance, integrated with our HR data. "
            "Please include this in the current SharePoint migration project and complete it before deployment."
        ),
        label_visibility="collapsed",
    )
    if st.button("Analyse request", type="primary", use_container_width=True):
        with st.spinner("Comparing the request with the approved baseline…"):
            try:
                result = scope_agent().classify_request(project["project_id"], request_text)
                st.session_state["scope_result"] = result
                st.session_state["scope_project"] = project["project_id"]
                st.session_state.pop("cr_draft", None)
            except Exception as exc:
                show_error(exc)
    panel_end()

    result = st.session_state.get("scope_result")
    if not result or st.session_state.get("scope_project") != project["project_id"]:
        return
    classification = result["classification"]
    show_source(result["source"], result["usage"])
    for warning in result["warnings"]:
        st.warning(warning)

    panel_start("Classification result", "Evidence has already been checked against the cited pages.")
    status_pill(classification.classification)
    st.write(classification.reason)
    columns = st.columns(2)
    with columns[0]:
        st.markdown("**Matched deliverables**")
        st.write(", ".join(classification.matched_deliverables) or "None")
        _evidence("Supporting evidence", classification.supporting_evidence)
        _evidence("Contradictory evidence", classification.contradictory_evidence)
    with columns[1]:
        st.markdown("**Missing information**")
        st.write("\n".join(f"- {item}" for item in classification.missing_information) or "None")
        st.markdown("**Clarification questions**")
        st.write("\n".join(f"- {item}" for item in classification.clarification_questions) or "None")
        st.markdown("**Recommended action**")
        st.write(classification.recommended_action)
    panel_end()

    if classification.classification == "IN_SCOPE":
        st.success("No Change Request is required for an in-scope request.")
        return

    panel_start("Change Request", "Draft, edit, and save. Nothing is emailed.")
    if st.button("Generate Change Request", use_container_width=True):
        with st.spinner("Drafting the Change Request for review…"):
            try:
                draft = scope_agent().generate_change_request(
                    project["project_id"], result["request_text"], classification, result["source"]
                )
                st.session_state["cr_draft"] = draft
            except Exception as exc:
                show_error(exc)
    draft = st.session_state.get("cr_draft")
    if not draft or draft["project_id"] != project["project_id"]:
        panel_end()
        return
    st.caption(f"AI source for this draft: `{draft['source']}`. Effort stays empty until you enter it.")
    title = st.text_input("Request title", value=draft["request_title"])
    effort = st.text_area(
        "Estimated effort (entered by you, not by the model)",
        value=draft.get("estimated_effort", ""),
        placeholder="Example: 5 working days development and 2 working days testing. Confirm before use.",
    )
    st.write(draft["analysis"]["analysis_explanation"])
    st.markdown("**Proposed task names**")
    st.write("\n".join(f"- {name}" for name in draft["analysis"]["proposed_task_names"]) or "None")
    communication = st.text_area(
        "Client communication draft",
        value=draft["analysis"]["communication_draft"],
        height=220,
    )
    if st.button("Save Change Request", type="primary", use_container_width=True):
        draft["request_title"] = title.strip() or draft["request_title"]
        draft["analysis"]["communication_draft"] = communication
        try:
            saved = scope_agent().save_change_request(draft, effort)
            st.session_state["saved_cr_id"] = saved["cr_id"]
            if saved["duplicate"]:
                st.warning(f"This request was already saved as {saved['cr_id']}. The existing record was kept.")
            else:
                st.success(f"Saved {saved['cr_id']} with status {saved['record']['approval_status']}.")
        except Exception as exc:
            show_error(exc)
    saved_id = st.session_state.get("saved_cr_id")
    if saved_id:
        record = repository().get_change_request(saved_id)
        if record and record["project_id"] == project["project_id"]:
            status_pill(record["approval_status"])
            workbook = change_request_workbook(project, record)
            d1, d2 = st.columns(2)
            d1.download_button(
                "Download Change Request workbook",
                data=workbook,
                file_name=f"{record['cr_id']}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )
            d2.download_button(
                "Download client communication draft",
                data=record["analysis"].get("communication_draft", ""),
                file_name=f"{record['cr_id']}-communication.txt",
                mime="text/plain",
                use_container_width=True,
            )
            st.caption("CascadeGuard can now select this Change Request. Nothing is emailed.")
    panel_end()


def _evidence(title: str, items) -> None:
    """List quotations with the page they were taken from. An empty list is shown as None."""

    st.markdown(f"**{title}**")
    if not items:
        st.write("None")
        return
    for item in items:
        quote_block(item.quote, f"Page {item.source_page} · {item.relevance}")
