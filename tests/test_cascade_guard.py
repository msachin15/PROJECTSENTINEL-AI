"""CascadeGuard scenario tests. The 7-day result must come from the graph."""

from __future__ import annotations

from io import BytesIO

import pandas as pd
import pytest

from agents.cascade_guard import CascadeGuardAgent
from helpers import baseline_schedule_path, change_tasks_path, mitigation_payload, routed_llm
from services.errors import ScheduleValidationError
from services.mitigation import allowed_day_numbers, sanitize_mitigation
from services.scenario_service import assemble_scenario_tasks, load_schedule_file
from services.schedule_engine import calculate_schedule
from schemas.schedule_models import MitigationOption, MitigationResult


def _project(repo):
    """A project that already has a start date."""

    project_id = repo.create_project(
        "SharePoint Online Migration",
        "Contoso Healthcare",
        "Fictional migration",
        "2026-11-02",
    )
    return project_id


def _change(repo, project_id):
    """An out-of-scope Change Request with effort already recorded by the project manager."""

    return repo.create_change_request(
        project_id,
        "Attendance dashboard",
        "Power BI attendance dashboard",
        "OUT_OF_SCOPE",
        {"source": "test"},
        "PM estimate recorded",
        "UNDER_REVIEW",
    )


def _power_bi_tasks(baseline):
    """Baseline plus the Power BI tasks, with user acceptance testing waiting on the new work."""

    proposed = load_schedule_file(change_tasks_path().name, change_tasks_path().read_bytes())
    overrides = {task["task_id"]: list(task["predecessors"]) for task in baseline}
    overrides["T5"] = ["T4", "CR2"]
    return assemble_scenario_tasks(baseline, proposed, overrides)


def test_csv_and_xlsx_load_the_same_schedule():
    """The same table loaded as CSV or XLSX produces the same task ids and predecessors."""

    csv_tasks = load_schedule_file("sample_project.csv", baseline_schedule_path().read_bytes())
    frame = pd.read_csv(baseline_schedule_path())
    buffer = BytesIO()
    frame.to_excel(buffer, index=False)
    xlsx_tasks = load_schedule_file("sample_project.xlsx", buffer.getvalue())
    assert [task["task_id"] for task in csv_tasks] == [task["task_id"] for task in xlsx_tasks]
    assert csv_tasks[4]["predecessors"] == ["T4"]


def test_malformed_schedule_file_is_rejected():
    """A file that is missing the required columns is refused before any dates are calculated."""

    with pytest.raises(ScheduleValidationError, match="missing columns"):
        load_schedule_file("bad.csv", b"name,days\nA,1\n")


def test_power_bi_scenario_is_seven_working_days_longer():
    """Inserting the Power BI tasks before testing lengthens the project by seven working days."""

    baseline = load_schedule_file("sample_project.csv", baseline_schedule_path().read_bytes())
    original = calculate_schedule(baseline, "2026-11-02")
    proposed_tasks = _power_bi_tasks(baseline)
    assert baseline[4]["predecessors"] == ["T4"]
    proposed = calculate_schedule(proposed_tasks, "2026-11-02")
    assert original.project_duration_days == 18
    assert proposed.project_duration_days == 25
    assert proposed.project_duration_days - original.project_duration_days == 7
    assert proposed.completion_date == "2026-12-04"
    assert proposed.critical_paths == [["T1", "T2", "T3", "T4", "CR1", "CR2", "T5", "T6"]]


def test_scenario_keeps_the_database_baseline(repo):
    """A simulation stores the impact and leaves the saved baseline predecessors unchanged."""

    project_id = _project(repo)
    cr_id = _change(repo, project_id)
    agent = CascadeGuardAgent(repo, llm=routed_llm(MitigationResult=mitigation_payload()))
    baseline = agent.load_project_schedule("sample_project.csv", baseline_schedule_path().read_bytes())
    agent.save_baseline_schedule(project_id, baseline, "2026-11-02")
    before = repo.list_tasks(project_id)
    created = agent.create_scenario(
        project_id,
        cr_id,
        "Power BI scenario",
        load_schedule_file(change_tasks_path().name, change_tasks_path().read_bytes()),
        {"T5": ["T4", "CR2"]},
    )
    report = agent.simulate_change(project_id, created["scenario_id"])
    after = repo.list_tasks(project_id)
    assert [(task["task_id"], task["predecessors"]) for task in after] == [
        (task["task_id"], task["predecessors"]) for task in before
    ]
    assert report["original_duration"] == 18
    assert report["proposed_duration"] == 25
    assert report["working_day_difference"] == 7
    assert report["mitigation_source"] == "groq"
    assert "7 working days" in report["mitigation_summary"]
    assert "CR1" in report["newly_critical_tasks"]
    saved = repo.list_tasks(project_id)
    assert saved[4]["predecessors"] == ["T4"]
    with pytest.raises(Exception, match="already has saved scenarios"):
        agent.save_baseline_schedule(project_id, baseline, "2026-11-02")


def test_ancestor_and_descendant_queries():
    """Ancestor and descendant lookups follow the dependency graph in both directions."""

    agent = CascadeGuardAgent(repository=None)
    tasks = load_schedule_file("sample_project.csv", baseline_schedule_path().read_bytes())
    assert agent.ancestors(tasks, "T4") == ["T1", "T2", "T3"]
    assert agent.descendants(tasks, "T4") == ["T5", "T6"]
    assert agent.ordered_tasks(tasks)[0] == "T1"


def test_mitigation_sanitizer_removes_invented_savings():
    """A claimed day saving is removed. The calculated seven-day difference is kept."""

    baseline = load_schedule_file("sample_project.csv", baseline_schedule_path().read_bytes())
    original = calculate_schedule(baseline, "2026-11-02")
    proposed = calculate_schedule(_power_bi_tasks(baseline), "2026-11-02")
    from agents.cascade_guard import CascadeGuardAgent

    comparison = CascadeGuardAgent(repository=None).compare_schedules(original, proposed)
    result = MitigationResult(
        summary="The calculated difference is 7 working days.",
        options=[
            MitigationOption(
                title="Add people",
                description="This change could save 4 days.",
                reason="The calculated gap is 7 working days.",
                preconditions=["Capacity is known."],
                potential_benefit="Could reduce the project by 9 days.",
                trade_offs=["Context switching."],
                risks=["No capacity file was supplied."],
            )
        ],
        assumptions=["Durations were supplied."],
        limitations=[],
    )
    cleaned, notes = sanitize_mitigation(result, allowed_day_numbers(original, proposed, comparison))
    text = cleaned.options[0].model_dump_json()
    assert "save 4" not in text.casefold()
    assert "9 days" not in text.casefold()
    assert "7 working days" in cleaned.summary
    assert notes
