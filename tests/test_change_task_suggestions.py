"""Per-project suggested change-task helpers."""

from __future__ import annotations

from helpers import baseline_schedule_path
from services.change_task_suggestions import (
    build_proposed_tasks_for_draft,
    ensure_project_change_tasks,
    load_project_change_tasks,
    MAX_PROPOSED_TASKS,
    suggested_predecessor_overrides,
    suggested_tasks_for_change,
    tasks_from_names,
    tasks_from_proposals,
)
from services.scenario_service import load_schedule_file


def test_new_project_gets_empty_suggested_tasks_file(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOADS_DIR", str(tmp_path / "uploads"))
    from config import get_settings

    get_settings.cache_clear()
    project_id = repo.create_project("Test project", "Client", "Desc")
    path = ensure_project_change_tasks(project_id)
    assert path.exists()
    assert load_project_change_tasks(project_id) == []
    get_settings.cache_clear()


def test_tasks_from_names_anchor_before_uat():
    baseline = load_schedule_file("baseline_schedule.csv", baseline_schedule_path().read_bytes())
    tasks = tasks_from_names(["Assess Hindi support", "Implement Hindi support"], baseline)
    assert [task["task_id"] for task in tasks] == ["CR1", "CR2"]
    assert tasks[0]["predecessors"] == ["T4"]
    assert tasks[1]["predecessors"] == ["CR1"]


def test_draft_tasks_follow_the_proposed_names():
    """A draft turns the model's task names into a short chain, with no per-request template."""

    tasks = build_proposed_tasks_for_draft(
        "We also need a custom Power BI dashboard for employee attendance, integrated with our HR data.",
        ["Power BI Dashboard Development", "Dashboard Testing"],
        [],
    )
    assert [task["task_name"] for task in tasks] == ["Power BI Dashboard Development", "Dashboard Testing"]
    assert [task["task_id"] for task in tasks] == ["CR1", "CR2"]
    assert tasks[1]["predecessors"] == ["CR1"]
    assert build_proposed_tasks_for_draft("Any request", [], []) == []


def test_suggested_tasks_for_change_persists_project_file(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOADS_DIR", str(tmp_path / "uploads"))
    from config import get_settings

    get_settings.cache_clear()
    project_id = repo.create_project("AI Support", "Contoso Technologies", "Desc", "2026-11-02")
    change = {
        "cr_id": "CR-TEST",
        "request_title": "Add Hindi Language Support",
        "request_description": "Add Hindi language support to the chatbot",
        "analysis": {
            "proposed_task_names": ["Assess: Add Hindi Language Support", "Implement approved change: Add Hindi Language Support"],
        },
    }
    baseline = load_schedule_file("baseline_schedule.csv", baseline_schedule_path().read_bytes())
    tasks = suggested_tasks_for_change(project_id, change, baseline)
    assert len(tasks) == 2
    assert tasks[0]["task_name"].startswith("Assess:")
    saved = load_project_change_tasks(project_id)
    assert [item["task_id"] for item in saved] == ["CR1", "CR2"]
    get_settings.cache_clear()


def test_sizes_map_to_default_days_and_bare_names_get_two():
    tasks = tasks_from_proposals(
        [
            {"name": "Quick tweak", "size": "SMALL"},
            {"name": "Core build", "size": "LARGE"},
            {"name": "Middle", "size": "MEDIUM"},
            "Unsized",
        ],
        [],
    )
    assert [task["duration_days"] for task in tasks] == [1, 3, 2, 2]


def test_task_chain_is_capped_and_deduplicated():
    proposals = [{"name": f"Task {n}", "size": "MEDIUM"} for n in range(1, 8)]
    proposals.insert(1, {"name": "task 1", "size": "SMALL"})
    proposals.insert(0, {"name": "  ", "size": "SMALL"})
    tasks = tasks_from_proposals(proposals, [])
    assert len(tasks) == MAX_PROPOSED_TASKS
    assert [task["task_name"] for task in tasks] == ["Task 1", "Task 2", "Task 3", "Task 4"]


def test_uat_waits_for_the_last_new_task_by_default():
    baseline = load_schedule_file("baseline_schedule.csv", baseline_schedule_path().read_bytes())
    tasks = tasks_from_proposals([{"name": "A", "size": "SMALL"}, {"name": "B", "size": "SMALL"}], baseline)
    overrides = suggested_predecessor_overrides(baseline, tasks)
    assert len(overrides) == 1
    gate_id, predecessors = next(iter(overrides.items()))
    assert predecessors[-1] == "CR2"
    assert predecessors[:-1] == next(t["predecessors"] for t in baseline if t["task_id"] == gate_id)
    assert suggested_predecessor_overrides(baseline, []) == {}
    assert suggested_predecessor_overrides([], tasks) == {}
