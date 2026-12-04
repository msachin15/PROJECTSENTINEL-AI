"""Change register, filters and workbook downloads."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from services.report_generator import change_request_workbook, impact_workbook
from ui.common import repository, show_error


def render() -> None:
    """List saved Change Requests, filter them, and download a request or its latest impact."""

    st.header("Change register and reports")
    st.caption("Every saved request stays here, with the impact runs that reference it.")
    repo = repository()
    projects = repo.list_projects()
    project_options = {"All projects": None}
    project_options.update({item["project_name"]: item["project_id"] for item in projects})
    chosen_project = project_options[st.selectbox("Project filter", list(project_options))]
    classification = st.selectbox("Classification", ["", "IN_SCOPE", "OUT_OF_SCOPE", "AMBIGUOUS"])
    status = st.selectbox("Status", ["", "DRAFT", "UNDER_REVIEW", "IMPACT_ANALYSED", "APPROVED", "REJECTED"])
    date_from = st.text_input("From date (YYYY-MM-DD)", value="")
    date_to = st.text_input("To date (YYYY-MM-DD)", value="")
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
    st.dataframe(summary, use_container_width=True, hide_index=True)
    st.download_button(
        "Download register",
        data=_register_workbook(records),
        file_name="change-register.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    for item in records:
        with st.expander(f"{item['cr_id']} — {item['request_title']}"):
            project = repo.get_project(item["project_id"])
            st.write(item["request_description"])
            st.write(f"Classification: {item['classification']}")
            st.write(f"Status: {item['approval_status']}")
            st.write(f"Effort: {item['estimated_effort'] or 'Not entered'}")
            st.write(item["analysis"].get("analysis_explanation", ""))
            st.caption(f"Analysis source: {item['analysis'].get('source', 'unknown')}")
            if project is not None:
                st.download_button(
                    "Download this Change Request",
                    data=change_request_workbook(project, item),
                    file_name=f"{item['cr_id']}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key=f"cr-file-{item['cr_id']}",
                )
            impacts = repo.impacts_for_change_request(item["cr_id"])
            if impacts:
                latest = impacts[0]
                report = latest["impact_report"]
                st.write(
                    f"Latest impact {latest['impact_id']}: {latest['original_duration']} to "
                    f"{latest['proposed_duration']} working days ({latest['duration_difference']:+})."
                )
                st.write(f"Mitigation source: {report.get('mitigation_source', '')}")
                if project is not None:
                    st.download_button(
                        "Download impact workbook",
                        data=impact_workbook(project, item, latest),
                        file_name=f"{latest['impact_id']}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        key=f"impact-file-{latest['impact_id']}",
                    )
            else:
                st.write("No impact analysis is linked to this request yet.")
            new_status = st.selectbox(
                "Update status",
                ["DRAFT", "UNDER_REVIEW", "IMPACT_ANALYSED", "APPROVED", "REJECTED"],
                index=["DRAFT", "UNDER_REVIEW", "IMPACT_ANALYSED", "APPROVED", "REJECTED"].index(item["approval_status"]),
                key=f"status-{item['cr_id']}",
            )
            if st.button("Save status", key=f"save-status-{item['cr_id']}"):
                try:
                    repo.update_change_request_status(item["cr_id"], new_status)
                    st.success("Status updated.")
                    st.rerun()
                except Exception as exc:
                    show_error(exc)


def _register_workbook(records: list[dict]) -> bytes:
    """One-sheet spreadsheet of the rows currently shown in the register."""

    from openpyxl import Workbook
    from io import BytesIO

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Register"
    sheet.append(["cr_id", "project_id", "title", "classification", "status", "effort", "created"])
    for item in records:
        sheet.append([
            item["cr_id"],
            item["project_id"],
            item["request_title"],
            item["classification"],
            item["approval_status"],
            item["estimated_effort"],
            item["created_at"],
        ])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
