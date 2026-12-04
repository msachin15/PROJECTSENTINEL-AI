"""Change register, filters and workbook downloads."""

from __future__ import annotations

from io import BytesIO

import pandas as pd
import streamlit as st
from openpyxl import Workbook

from services.report_generator import change_request_workbook, impact_workbook
from ui.common import page_header, panel_end, panel_start, repository, show_error, status_pill, workflow_steps


def render() -> None:
    """List saved Change Requests, filter them, and download a request or its latest impact."""

    page_header(
        "Change register",
        "Every saved request stays here, with the impact runs that reference it.",
        "Audit trail",
    )
    workflow_steps(["Filter", "Inspect", "Update status", "Download"])
    repo = repository()
    projects = repo.list_projects()
    project_options = {"All projects": None}
    project_options.update({item["project_name"]: item["project_id"] for item in projects})

    panel_start("Filters", "Narrow the register before reviewing individual records.")
    f1, f2, f3 = st.columns(3)
    with f1:
        chosen_project = project_options[st.selectbox("Project filter", list(project_options))]
    with f2:
        classification = st.selectbox("Classification", ["", "IN_SCOPE", "OUT_OF_SCOPE", "AMBIGUOUS"])
    with f3:
        status = st.selectbox("Status", ["", "DRAFT", "UNDER_REVIEW", "IMPACT_ANALYSED", "APPROVED", "REJECTED"])
    d1, d2 = st.columns(2)
    with d1:
        date_from = st.text_input("From date (YYYY-MM-DD)", value="")
    with d2:
        date_to = st.text_input("To date (YYYY-MM-DD)", value="")
    panel_end()

    records = repo.list_change_requests(
        project_id=chosen_project,
        classification=classification or None,
        status=status or None,
        date_from=date_from.strip() or None,
        date_to=date_to.strip() or None,
    )
    if not records:
        st.info("No change requests match these filters.")
        return

    summary = pd.DataFrame(
        [
            {
                "cr_id": item["cr_id"],
                "title": item["request_title"],
                "classification": item["classification"],
                "status": item["approval_status"],
                "created": item["created_at"],
            }
            for item in records
        ]
    )
    panel_start("Register", f"{len(records)} matching change request(s).")
    st.dataframe(summary, use_container_width=True, hide_index=True)
    st.download_button(
        "Download register",
        data=_register_workbook(records),
        file_name="change-register.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        use_container_width=True,
    )
    panel_end()

    for item in records:
        with st.expander(f"{item['cr_id']} — {item['request_title']}", expanded=False):
            project = repo.get_project(item["project_id"])
            status_pill(item["classification"])
            status_pill(item["approval_status"])
            st.write(item["request_description"])
            st.write(f"Effort: {item['estimated_effort'] or 'Not entered'}")
            st.write(item["analysis"].get("analysis_explanation", ""))
            st.caption(f"Analysis source · {item['analysis'].get('source', 'unknown')}")
            if project is not None:
                st.download_button(
                    "Download this Change Request",
                    data=change_request_workbook(project, item),
                    file_name=f"{item['cr_id']}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key=f"cr-file-{item['cr_id']}",
                    use_container_width=True,
                )
            impacts = repo.impacts_for_change_request(item["cr_id"])
            if impacts:
                latest = impacts[0]
                report = latest["impact_report"]
                a, b, c = st.columns(3)
                a.metric("Original", f"{latest['original_duration']} d")
                b.metric("Proposed", f"{latest['proposed_duration']} d")
                c.metric("Delta", f"{latest['duration_difference']:+} d")
                st.caption(f"Latest impact `{latest['impact_id']}` · mitigation source {report.get('mitigation_source', '')}")
                if project is not None:
                    st.download_button(
                        "Download impact workbook",
                        data=impact_workbook(project, item, latest),
                        file_name=f"{latest['impact_id']}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        key=f"impact-file-{latest['impact_id']}",
                        use_container_width=True,
                    )
            else:
                st.write("No impact analysis is linked to this request yet.")
            new_status = st.selectbox(
                "Update status",
                ["DRAFT", "UNDER_REVIEW", "IMPACT_ANALYSED", "APPROVED", "REJECTED"],
                index=["DRAFT", "UNDER_REVIEW", "IMPACT_ANALYSED", "APPROVED", "REJECTED"].index(item["approval_status"]),
                key=f"status-{item['cr_id']}",
            )
            if st.button("Save status", key=f"save-status-{item['cr_id']}", use_container_width=True):
                try:
                    repo.update_change_request_status(item["cr_id"], new_status)
                    st.success("Status updated.")
                    st.rerun()
                except Exception as exc:
                    show_error(exc)


def _register_workbook(records: list[dict]) -> bytes:
    """One-sheet spreadsheet of the rows currently shown in the register."""

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Register"
    sheet.append(["cr_id", "project_id", "title", "classification", "status", "effort", "created"])
    for item in records:
        sheet.append(
            [
                item["cr_id"],
                item["project_id"],
                item["request_title"],
                item["classification"],
                item["approval_status"],
                item["estimated_effort"],
                item["created_at"],
            ]
        )
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
