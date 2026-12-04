"""Overview metrics calculated from SQLite."""

from __future__ import annotations

import streamlit as st

from ui.common import page_header, panel_end, panel_start, repository, selected_project, status_pill, workflow_steps


def render() -> None:
    """Show counts, the latest impact, and recent activity for the selected project."""

    page_header(
        "Overview",
        "ScopeGuard checks the agreement. CascadeGuard calculates the schedule impact. Both read the same database.",
        "Command centre",
    )
    workflow_steps(["Pick project", "Review health", "Open ScopeGuard or CascadeGuard"])
    project = selected_project()
    if project is None:
        return

    repo = repository()
    counts = repo.dashboard_counts(project["project_id"])
    impact = repo.latest_impact(project["project_id"])
    baseline = repo.get_approved_baseline(project["project_id"])

    columns = st.columns(4)
    columns[0].metric("Tasks in baseline", counts["tasks"])
    columns[1].metric("Pending change requests", counts["pending_change_requests"])
    columns[2].metric("Approved change requests", counts["approved_change_requests"])
    columns[3].metric("Approved scope", "Yes" if baseline else "No")

    left, right = st.columns(2, gap="large")
    with left:
        panel_start("Project profile", "Identity and planning anchors for the selected engagement.")
        st.markdown(f"### {project['project_name']}")
        st.write(project["client_name"])
        st.write(project["description"])
        st.caption(f"Start date · {project['project_start_date'] or 'Not set'}")
        st.caption(f"Project id · `{project['project_id']}`")
        if baseline:
            status_pill("APPROVED")
        else:
            status_pill("DRAFT")
        panel_end()
    with right:
        panel_start("Latest impact", "Most recent CascadeGuard simulation stored for this project.")
        if impact is None:
            st.info("No impact analysis has been saved yet. Run CascadeGuard after a Change Request exists.")
        else:
            a, b, c = st.columns(3)
            a.metric("Original", f"{impact['original_duration']} d")
            b.metric("Proposed", f"{impact['proposed_duration']} d")
            c.metric("Delta", f"{impact['duration_difference']:+} d")
            st.caption(f"Saved {impact['created_at']} as `{impact['impact_id']}`.")
            with st.expander("Open next actions", expanded=False):
                st.write("1. Review mitigation options on CascadeGuard.")
                st.write("2. Record a project-manager decision.")
                st.write("3. Download the impact workbook from Change Register.")
        panel_end()

    panel_start("Recent activity", "Newest project, scope, change-request, and impact events.")
    activity = repo.recent_activity(project["project_id"])
    if not activity:
        st.write("No activity yet.")
    else:
        st.dataframe(activity, use_container_width=True, hide_index=True)
    panel_end()
