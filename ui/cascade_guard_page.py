"""Build a scenario from a Change Request and calculate the impact."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from services.change_task_suggestions import suggested_predecessor_overrides, suggested_tasks_for_change
from services.charts import dependency_figure, duration_figure, gantt_figure
from services.report_generator import impact_workbook
from ui.common import (
    cascade_agent,
    page_header,
    panel_end,
    panel_start,
    repository,
    selected_project,
    show_error,
    show_source,
    status_pill,
    workflow_steps,
)


def render() -> None:
    """Let the project manager edit a scenario and run the impact calculation after confirming it."""

    page_header(
        "CascadeGuard",
        "The scheduler calculates dates. The model only comments after you confirm the scenario.",
        "Impact simulation",
    )
    workflow_steps(["Select CR", "Edit dependencies", "Confirm", "Simulate", "Decide"])
    project = selected_project()
    if project is None:
        return
    changes = repository().list_change_requests(project_id=project["project_id"])
    if not changes:
        st.warning("Save a Change Request in ScopeGuard before running an impact analysis.")
        return
    labels = {
        f"{item['cr_id']} — {item['request_title']} ({item['classification']}, {item['approval_status']})": item
        for item in changes
    }
    selected = labels[st.selectbox("Change Request", list(labels))]
    panel_start("Selected change", "Effort and classification come from the saved Change Request.")
    status_pill(selected["classification"])
    status_pill(selected["approval_status"])
    st.write(selected["request_description"])
    st.caption(f"Effort recorded by the project manager · {selected['estimated_effort'] or 'Not entered'}")
    if not selected["estimated_effort"].strip():
        st.warning("The Change Request has no effort note. You can still simulate once the proposed tasks have durations.")
    panel_end()
    baseline = repository().list_tasks(project["project_id"])
    if not baseline:
        st.warning("Save a baseline schedule before simulating.")
        return
    if not project.get("project_start_date"):
        st.warning("Set the project start date on the Project Schedule page.")
        return

    with st.expander(f"Baseline tasks · {project['project_id']} — {project['project_name']}", expanded=True):
        st.dataframe(_baseline_table(baseline), use_container_width=True, hide_index=True)

    # Suggestions and the matching predecessor edits must be set before those widgets are drawn.
    proposed_state_key = _proposed_key(project["project_id"])
    selected_cr_key = f"proposed-cr-{project['project_id']}"
    if (
        proposed_state_key not in st.session_state
        or st.session_state.get(selected_cr_key) != selected["cr_id"]
    ):
        _apply_suggestions(project, selected, baseline)

    panel_start(
        "Predecessor edits",
        "These edits apply only to the scenario; the saved baseline is not changed. "
        "By default the acceptance-testing task waits for the new work. Clear that entry if the work can run in parallel.",
    )
    _ensure_predecessors(project["project_id"], baseline)
    overrides = {}
    for task in baseline:
        key = _pred_key(project["project_id"], task["task_id"])
        value = st.text_input(f"{task['task_id']} {task['task_name']}", key=key)
        overrides[task["task_id"]] = _split(value)
    panel_end()

    panel_start(
        "Proposed tasks",
        "Suggested from the selected Change Request, sized small, medium, or large. "
        "Durations are editable starting points, not estimates: set them from your own plan before simulating.",
    )
    st.button(
        "Reset to suggested activities for this change",
        use_container_width=True,
        on_click=_reload_suggestions,
        args=(project, selected, baseline),
    )
    notice = st.session_state.pop("suggestion_notice", None)
    if notice:
        (st.warning if notice[0] == "warning" else st.success)(notice[1])
    proposed_frame = st.data_editor(
        _proposed_frame(project["project_id"]),
        num_rows="dynamic",
        use_container_width=True,
        key=f"proposed-editor-{project['project_id']}-{st.session_state.get('proposed_nonce', 0)}",
        column_config={"duration_days": st.column_config.NumberColumn(min_value=1, step=1)},
    )
    proposed = _proposed_from_frame(proposed_frame)
    confirmed = st.checkbox("I confirm these scenario tasks and dependencies.")
    if st.button("Simulate impact", type="primary", disabled=not confirmed, use_container_width=True):
        with st.spinner("Calculating the baseline and the proposed schedule…"):
            try:
                created = cascade_agent().create_scenario(
                    project["project_id"],
                    selected["cr_id"],
                    f"Scenario for {selected['cr_id']}",
                    proposed,
                    overrides,
                )
                report = cascade_agent().simulate_change(project["project_id"], created["scenario_id"])
                st.session_state["impact_report"] = report
                st.session_state["impact_project"] = project["project_id"]
            except Exception as exc:
                show_error(exc)
    panel_end()
    report = st.session_state.get("impact_report")
    if not report or st.session_state.get("impact_project") != project["project_id"]:
        return
    _show_report(project, selected, report)


def _show_report(project: dict, change: dict, report: dict) -> None:
    """Draw the duration comparison, the changed tasks, the mitigation options, and the download."""

    panel_start("Impact result", "Calculated schedule difference plus qualitative mitigation advice.")
    show_source(report.get("mitigation_source"))
    for note in report.get("mitigation_notes", []):
        st.warning(note)
    columns = st.columns(3)
    columns[0].metric("Original", f"{report['original_duration']} working days")
    columns[1].metric("Proposed", f"{report['proposed_duration']} working days")
    columns[2].metric("Difference", f"{report['working_day_difference']:+} working days")
    st.write(f"Completion moves from **{report['original_completion']}** to **{report['proposed_completion']}**.")

    path_tabs = st.tabs(["Critical paths", "Charts", "Changed tasks", "Mitigation", "Decision"])
    with path_tabs[0]:
        st.markdown("**Original**")
        for path in report["original_critical_paths"]:
            st.code(" -> ".join(path))
        st.markdown("**Proposed**")
        for path in report["proposed_critical_paths"]:
            st.code(" -> ".join(path))
        st.write("Newly critical: " + (", ".join(report["newly_critical_tasks"]) or "None"))
        st.write("No longer critical: " + (", ".join(report["tasks_no_longer_critical"]) or "None"))
        st.write("Affected milestones")
        st.write("\n".join(f"- {item}" for item in report["affected_milestones"]) or "None")
    original = report["original_schedule"]
    proposed = report["proposed_schedule"]
    with path_tabs[1]:
        left, right = st.columns(2)
        with left:
            st.plotly_chart(gantt_figure(original, "Original timeline"), use_container_width=True)
        with right:
            st.plotly_chart(gantt_figure(proposed, "Proposed timeline"), use_container_width=True)
        st.plotly_chart(duration_figure(report["original_duration"], report["proposed_duration"]), use_container_width=True)
        proposed_tasks = [task.model_dump() for task in proposed.tasks]
        st.plotly_chart(dependency_figure(proposed_tasks, set(proposed.critical_tasks)), use_container_width=True)
    with path_tabs[2]:
        st.dataframe(pd.DataFrame(report["changed_tasks"]), use_container_width=True, hide_index=True)
    with path_tabs[3]:
        st.write(report["mitigation_summary"])
        for option in report["mitigation_options"]:
            with st.expander(option["title"]):
                st.write(option["description"])
                st.write(option["reason"])
                st.write("Preconditions: " + "; ".join(option["preconditions"]))
                st.write("Potential benefit: " + option["potential_benefit"])
                st.write("Trade-offs: " + "; ".join(option["trade_offs"]))
                st.write("Risks: " + "; ".join(option["risks"]))
        st.caption("To test a mitigation, edit the scenario above and simulate again. The model does not change the schedule.")
    with path_tabs[4]:
        decision = st.text_area("Project manager decision", value=report.get("pm_decision", ""))
        if st.button("Save decision", use_container_width=True):
            repository().update_pm_decision(report["impact_id"], decision)
            st.success("Decision saved on the impact record.")
        impact = repository().get_impact(report["impact_id"])
        if impact is not None:
            workbook = impact_workbook(project, change, impact)
            st.download_button(
                "Download impact workbook",
                data=workbook,
                file_name=f"{impact['impact_id']}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )
    panel_end()


def _apply_suggestions(project: dict, change: dict, baseline: list[dict]) -> int:
    """Load suggested tasks for this Change Request and reset the predecessor boxes to match.

    Call this before the predecessor widgets are drawn, or from a button callback, so Streamlit
    accepts the new widget values. Returns how many tasks were suggested.
    """

    project_id = project["project_id"]
    loaded = suggested_tasks_for_change(project_id, change, baseline)
    st.session_state[_proposed_key(project_id)] = loaded
    st.session_state[f"proposed-cr-{project_id}"] = change["cr_id"]
    st.session_state["proposed_nonce"] = st.session_state.get("proposed_nonce", 0) + 1
    wiring = suggested_predecessor_overrides(baseline, loaded)
    for task in baseline:
        predecessors = wiring.get(task["task_id"], task.get("predecessors", []))
        st.session_state[_pred_key(project_id, task["task_id"])] = ", ".join(predecessors)
    return len(loaded)


def _reload_suggestions(project: dict, change: dict, baseline: list[dict]) -> None:
    """Button callback: reset the scenario to the suggested activities and leave a message for the next run."""

    count = _apply_suggestions(project, change, baseline)
    if count:
        st.session_state["suggestion_notice"] = (
            "success",
            f"Loaded {count} suggested task(s) for {change['cr_id']} and reset the predecessor edits.",
        )
    else:
        st.session_state["suggestion_notice"] = (
            "warning",
            "No suggested tasks were found on this Change Request. Add rows in the table below.",
        )


def _ensure_predecessors(project_id: str, baseline: list[dict]) -> None:
    """Seed each predecessor box from the baseline once, so a rerun does not wipe an edit."""

    for task in baseline:
        key = _pred_key(project_id, task["task_id"])
        if key not in st.session_state:
            st.session_state[key] = ", ".join(task.get("predecessors", []))


def _pred_key(project_id: str, task_id: str) -> str:
    """Session key for one baseline task's predecessor edit, scoped to the project."""

    return f"pred-{project_id}-{task_id}"


def _proposed_key(project_id: str) -> str:
    """Session key for the proposed-task rows of one project."""

    return f"proposed-{project_id}"


def _proposed_frame(project_id: str) -> pd.DataFrame:
    """Table the editor shows. Predecessor lists are flattened into comma-separated text."""

    rows = st.session_state.get(_proposed_key(project_id), [])
    frame = pd.DataFrame(rows)
    for column in ("task_id", "task_name", "duration_days", "predecessors", "owner"):
        if column not in frame.columns:
            frame[column] = "" if column != "duration_days" else 1
    if frame.empty:
        frame = pd.DataFrame(columns=["task_id", "task_name", "duration_days", "predecessors", "owner"])
    else:
        frame["predecessors"] = frame["predecessors"].apply(
            lambda value: ", ".join(value) if isinstance(value, list) else str(value or "")
        )
    return frame[["task_id", "task_name", "duration_days", "predecessors", "owner"]]


def _proposed_from_frame(frame: pd.DataFrame) -> list[dict]:
    """Read the editor back into task dictionaries. A row with no task id is skipped."""

    tasks = []
    cleaned = frame.fillna("")
    for _, row in cleaned.iterrows():
        task_id = str(row.get("task_id", "")).strip()
        if not task_id:
            continue
        try:
            duration = int(float(row.get("duration_days")))
        except (TypeError, ValueError):
            duration = 0
        tasks.append(
            {
                "task_id": task_id,
                "task_name": str(row.get("task_name", "")).strip(),
                "duration_days": duration,
                "predecessors": _split(str(row.get("predecessors", ""))),
                "owner": str(row.get("owner", "")).strip(),
                "status": "Not Started",
            }
        )
    return tasks


def _split(value: str) -> list[str]:
    """Split a comma-separated predecessor box into task ids."""

    return [part.strip() for part in value.split(",") if part.strip()]


def _baseline_table(tasks: list[dict]) -> pd.DataFrame:
    """Read-only view of the saved baseline, with predecessors shown as text."""

    return pd.DataFrame(
        [
            {
                "task_id": task["task_id"],
                "task_name": task["task_name"],
                "duration_days": task["duration_days"],
                "predecessors": ", ".join(task.get("predecessors", [])),
                "owner": task.get("owner", ""),
                "status": task.get("status", ""),
            }
            for task in tasks
        ]
    )
