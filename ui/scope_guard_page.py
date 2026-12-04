"""Scope comparison and Change Request drafting."""

from __future__ import annotations

import streamlit as st

from services.report_generator import change_request_workbook
from ui.common import repository, scope_agent, selected_project, show_error, show_source

_COLOURS = {"IN_SCOPE": "green", "OUT_OF_SCOPE": "red", "AMBIGUOUS": "orange"}


def render() -> None:
    """Compare one client request with the approved baseline and, when needed, draft a Change Request."""

    st.header("ScopeGuard")
    st.caption("Compares a new client request with the approved baseline. It does not accept the work.")
    project = selected_project()
    if project is None:
        return
    baseline = repository().get_approved_baseline(project["project_id"])
    if baseline is None:
        st.warning("Approve a scope baseline on Project Setup before analysing a request.")
        return
    scope = baseline["verified_scope"]
    with st.expander("Approved baseline"):
        st.write(scope.get("project_name") or project["project_name"])
        st.write("Deliverables")
        for item in scope.get("included_deliverables", []):
            st.markdown(f"**{item['deliverable_id']} — {item['title']}** (page {item['source_page']})")
            st.caption(item["supporting_quote"])
        st.write("Exclusions")
        for item in scope.get("explicitly_excluded_items", []):
            st.markdown(f"**{item['exclusion_id']}** (page {item['source_page']})")
            st.caption(item["supporting_quote"])
    request_text = st.text_area(
        "New client requirement",
        height=140,
        placeholder="We also need a custom Power BI dashboard for employee attendance, integrated with our HR data. Please include this in the current SharePoint migration project and complete it before deployment.",
    )
    if st.button("Analyse request", type="primary"):
        with st.spinner("Comparing the request with the approved baseline"):
            try:
                result = scope_agent().classify_request(project["project_id"], request_text)
                st.session_state["scope_result"] = result
                st.session_state["scope_project"] = project["project_id"]
                st.session_state.pop("cr_draft", None)
            except Exception as exc:
                show_error(exc)
    result = st.session_state.get("scope_result")
    if not result or st.session_state.get("scope_project") != project["project_id"]:
        return
    classification = result["classification"]
    show_source(result["source"], result["usage"])
    for warning in result["warnings"]:
        st.warning(warning)
    st.markdown(f"### :{_COLOURS[classification.classification]}[{classification.classification}]")
    st.write(classification.reason)
    columns = st.columns(2)
    with columns[0]:
        st.write("Matched deliverables")
        st.write(", ".join(classification.matched_deliverables) or "None")
        _evidence("Supporting evidence", classification.supporting_evidence)
        _evidence("Contradictory evidence", classification.contradictory_evidence)
    with columns[1]:
        st.write("Missing information")
        st.write("\n".join(f"- {item}" for item in classification.missing_information) or "None")
        st.write("Clarification questions")
        st.write("\n".join(f"- {item}" for item in classification.clarification_questions) or "None")
        st.write("Recommended action")
        st.write(classification.recommended_action)
    if classification.classification == "IN_SCOPE":
        st.success("No Change Request is required for an in-scope request.")
        return
    if st.button("Generate Change Request"):
        with st.spinner("Drafting the Change Request for review"):
            try:
                draft = scope_agent().generate_change_request(
                    project["project_id"], result["request_text"], classification, result["source"]
                )
                st.session_state["cr_draft"] = draft
            except Exception as exc:
                show_error(exc)
    draft = st.session_state.get("cr_draft")
    if not draft or draft["project_id"] != project["project_id"]:
        return
    st.subheader("Review the draft")
    st.caption(f"AI source for this draft: {draft['source']}. Effort is empty until you enter it.")
    title = st.text_input("Request title", value=draft["request_title"])
    effort = st.text_area(
        "Estimated effort (entered by you, not by the model)",
        value=draft.get("estimated_effort", ""),
        placeholder="Example: 5 working days development and 2 working days testing. Confirm before use.",
    )
    st.write(draft["analysis"]["analysis_explanation"])
    st.write("Proposed task names")
    st.write("\n".join(f"- {name}" for name in draft["analysis"]["proposed_task_names"]) or "None")
    communication = st.text_area("Client communication draft", value=draft["analysis"]["communication_draft"], height=220)
    if st.button("Save Change Request", type="primary"):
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
            workbook = change_request_workbook(project, record)
            st.download_button(
                "Download Change Request workbook",
                data=workbook,
                file_name=f"{record['cr_id']}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            st.download_button(
                "Download client communication draft",
                data=record["analysis"].get("communication_draft", ""),
                file_name=f"{record['cr_id']}-communication.txt",
                mime="text/plain",
            )
            st.caption("CascadeGuard can now select this Change Request. Nothing is emailed.")


def _evidence(title: str, items) -> None:
    """List quotations with the page they were taken from. An empty list is shown as None."""

    st.write(title)
    if not items:
        st.write("None")
        return
    for item in items:
        st.markdown(f"Page {item.source_page}: “{item.quote}”")
        st.caption(item.relevance)
