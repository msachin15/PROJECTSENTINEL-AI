"""Overview metrics calculated from SQLite."""

from __future__ import annotations

import streamlit as st

from ui.common import repository, selected_project


def render() -> None:
    """Show counts, the latest impact, and recent activity for the selected project."""

    st.header("Overview")
    st.caption("ScopeGuard checks the agreement. CascadeGuard calculates the schedule impact. Both read the same database.")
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
    left, right = st.columns(2)
    with left:
        st.subheader(project["project_name"])
        st.write(project["client_name"])
        st.write(project["description"])
        st.write(f"Start date: {project['project_start_date'] or 'Not set'}")
    with right:
        st.subheader("Latest impact")
        if impact is None:
            st.write("No impact analysis has been saved.")
        else:
            st.metric("Original duration", f"{impact['original_duration']} working days")
            st.metric("Proposed duration", f"{impact['proposed_duration']} working days")
            difference = impact["duration_difference"]
            st.metric("Difference", f"{difference:+} working days")
            st.caption(f"Saved {impact['created_at']} as {impact['impact_id']}.")
    st.subheader("Recent activity")
    activity = repo.recent_activity(project["project_id"])
    if not activity:
        st.write("No activity yet.")
    else:
        st.dataframe(activity, use_container_width=True, hide_index=True)
