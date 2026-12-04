"""Upload a schedule, validate the dependency graph, and save the immutable baseline."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from services.charts import dependency_figure, gantt_figure
from services.sample_assets import sample_schedule_path
from services.scenario_service import schedule_template_csv
from ui.common import cascade_agent, repository, selected_project, show_error


def render() -> None:
    """Load a schedule file, calculate it, and save that result as the baseline the simulations copy."""

    st.header("Project schedule")
    st.caption("The baseline schedule is calculated here and is not overwritten by a later simulation.")
    project = selected_project()
    if project is None:
        return
    st.download_button(
        "Download sample schedule",
        data=schedule_template_csv(),
        file_name="sample_project.csv",
        mime="text/csv",
    )
    uploaded = st.file_uploader("Upload CSV or XLSX", type=["csv", "xlsx"])
    use_sample = st.button("Use bundled sample schedule")
    if use_sample or uploaded is not None:
        try:
            if use_sample:
                payload, filename = sample_schedule_path().read_bytes(), sample_schedule_path().name
            else:
                payload, filename = uploaded.getvalue(), uploaded.name
            tasks = cascade_agent().load_project_schedule(filename, payload)
            st.session_state["loaded_tasks"] = tasks
            st.session_state["loaded_project"] = project["project_id"]
            st.success(f"Loaded {len(tasks)} tasks. The graph is acyclic.")
        except Exception as exc:
            show_error(exc)
    tasks = st.session_state.get("loaded_tasks")
    if not tasks or st.session_state.get("loaded_project") != project["project_id"]:
        existing = repository().list_tasks(project["project_id"])
        if existing:
            st.write("Saved baseline")
            st.dataframe(_table(existing), use_container_width=True, hide_index=True)
        return
    st.dataframe(_table(tasks), use_container_width=True, hide_index=True)
    default = _default_date(project.get("project_start_date"))
    start = st.date_input("Project start date", value=default)
    st.caption("If you choose a weekend, calculation starts on the next Monday. Public holidays are not excluded.")
    if st.button("Calculate and save baseline", type="primary"):
        try:
            schedule = cascade_agent().save_baseline_schedule(project["project_id"], tasks, start.isoformat())
            st.session_state["baseline_schedule"] = schedule
        except Exception as exc:
            show_error(exc)
    schedule = st.session_state.get("baseline_schedule")
    if schedule is None:
        return
    st.warning(schedule.holiday_note)
    if schedule.alignment_note:
        st.info(schedule.alignment_note)
    columns = st.columns(3)
    columns[0].metric("Duration", f"{schedule.project_duration_days} working days")
    columns[1].metric("Completion", schedule.completion_date)
    columns[2].metric("Critical tasks", len(schedule.critical_tasks))
    st.write("Critical paths")
    for path in schedule.critical_paths:
        st.code(" -> ".join(path))
    st.plotly_chart(gantt_figure(schedule, "Baseline Gantt — working-day offsets"), use_container_width=True)
    st.plotly_chart(
        dependency_figure(tasks, set(schedule.critical_tasks)),
        use_container_width=True,
    )
    st.dataframe(pd.DataFrame([task.model_dump() for task in schedule.tasks]), use_container_width=True, hide_index=True)


def _table(tasks: list[dict]) -> pd.DataFrame:
    """Show predecessors as a comma-separated cell so the table matches the uploaded file."""

    rows = []
    for task in tasks:
        rows.append(
            {
                "task_id": task["task_id"],
                "task_name": task["task_name"],
                "duration_days": task["duration_days"],
                "predecessors": ", ".join(task.get("predecessors", [])),
                "owner": task.get("owner", ""),
                "status": task.get("status", ""),
            }
        )
    return pd.DataFrame(rows)


def _default_date(value: str | None) -> date:
    """Use the project's stored start date, or 2 November 2026 when none has been set yet."""

    if value:
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    return date(2026, 11, 2)
