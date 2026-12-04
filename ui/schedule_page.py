"""Upload a schedule, validate the dependency graph, and save the immutable baseline."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from services.charts import dependency_figure, gantt_figure
from services.project_schedules import (
    ensure_project_schedule,
    load_project_schedule_file,
    schedule_label_for_project,
    starter_tasks_for_project,
    write_project_schedule,
)
from services.sample_assets import sample_schedule_path
from services.scenario_service import schedule_template_csv
from ui.common import cascade_agent, page_header, panel_end, panel_start, repository, selected_project, show_error, workflow_steps


def render() -> None:
    """Load a schedule file, calculate it, and save that result as the baseline the simulations copy."""

    page_header(
        "Project schedule",
        "Calculate and save the immutable baseline. Later simulations copy these tasks; they do not overwrite them.",
        "Schedule baseline",
    )
    workflow_steps(["Select project", "Load plan", "Set start date", "Calculate", "Save"])
    project = selected_project()
    if project is None:
        return
    ensure_project_schedule(project["project_id"], project["project_name"], project.get("description") or "")
    starter_label = schedule_label_for_project(project["project_name"], project.get("description") or "")
    panel_start("Load a schedule", "Use the project starter, the Contoso demo CSV, or your own file.")
    st.download_button(
        "Download Contoso SharePoint sample CSV",
        data=schedule_template_csv(),
        file_name="sample_project.csv",
        mime="text/csv",
        help="This download is the Contoso SharePoint migration demo file. Prefer the project starter below for other projects.",
        use_container_width=True,
    )
    uploaded = st.file_uploader("Upload CSV or XLSX", type=["csv", "xlsx"])
    col_a, col_b = st.columns(2)
    use_project_starter = col_a.button(f"Use {starter_label}", use_container_width=True)
    use_contoso = col_b.button("Use Contoso SharePoint sample", use_container_width=True)
    if use_project_starter or use_contoso or uploaded is not None:
        try:
            if use_project_starter:
                tasks = starter_tasks_for_project(project["project_name"], project.get("description") or "")
                write_project_schedule(project["project_id"], tasks)
                filename = "baseline_schedule.csv"
            elif use_contoso:
                tasks = cascade_agent().load_project_schedule(
                    sample_schedule_path().name,
                    sample_schedule_path().read_bytes(),
                )
                write_project_schedule(project["project_id"], tasks)
                filename = sample_schedule_path().name
            else:
                payload, filename = uploaded.getvalue(), uploaded.name
                tasks = cascade_agent().load_project_schedule(filename, payload)
                write_project_schedule(project["project_id"], tasks)
            st.session_state["loaded_tasks"] = tasks
            st.session_state["loaded_project"] = project["project_id"]
            st.success(f"Loaded {len(tasks)} tasks for {project['project_name']}. The graph is acyclic.")
        except Exception as exc:
            show_error(exc)
    panel_end()

    tasks = st.session_state.get("loaded_tasks")
    if not tasks or st.session_state.get("loaded_project") != project["project_id"]:
        existing = repository().list_tasks(project["project_id"])
        if existing:
            panel_start("Saved baseline", f"{project['project_id']} — {project['project_name']}")
            st.dataframe(_table(existing), use_container_width=True, hide_index=True)
            panel_end()
            return
        starter = load_project_schedule_file(project["project_id"]) or starter_tasks_for_project(
            project["project_name"], project.get("description") or ""
        )
        if starter:
            st.info(f"No baseline is saved yet. A {starter_label} is ready to calculate.")
            st.session_state["loaded_tasks"] = starter
            st.session_state["loaded_project"] = project["project_id"]
            tasks = starter
        else:
            return

    panel_start("Calculate baseline", "Weekends are skipped. Public holidays are not excluded in this version.")
    st.dataframe(_table(tasks), use_container_width=True, hide_index=True)
    default = _default_date(project.get("project_start_date"))
    start = st.date_input("Project start date", value=default)
    if st.button("Calculate and save baseline", type="primary", use_container_width=True):
        with st.spinner("Running critical-path calculation…"):
            try:
                schedule = cascade_agent().save_baseline_schedule(project["project_id"], tasks, start.isoformat())
                write_project_schedule(project["project_id"], tasks)
                st.session_state["baseline_schedule"] = schedule
                st.session_state["baseline_schedule_project"] = project["project_id"]
            except Exception as exc:
                show_error(exc)
    panel_end()

    schedule = st.session_state.get("baseline_schedule")
    if schedule is None or st.session_state.get("baseline_schedule_project") != project["project_id"]:
        return
    st.warning(schedule.holiday_note)
    if schedule.alignment_note:
        st.info(schedule.alignment_note)
    columns = st.columns(3)
    columns[0].metric("Duration", f"{schedule.project_duration_days} working days")
    columns[1].metric("Completion", schedule.completion_date)
    columns[2].metric("Critical tasks", len(schedule.critical_tasks))
    chart_tabs = st.tabs(["Gantt", "Dependencies", "Task detail", "Critical paths"])
    with chart_tabs[0]:
        st.plotly_chart(gantt_figure(schedule, "Baseline Gantt — working-day offsets"), use_container_width=True)
    with chart_tabs[1]:
        st.plotly_chart(dependency_figure(tasks, set(schedule.critical_tasks)), use_container_width=True)
    with chart_tabs[2]:
        st.dataframe(pd.DataFrame([task.model_dump() for task in schedule.tasks]), use_container_width=True, hide_index=True)
    with chart_tabs[3]:
        for path in schedule.critical_paths:
            st.code(" -> ".join(path))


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
