"""Per-project suggested change-task helpers."""

from __future__ import annotations

from services.change_task_suggestions import (
    build_proposed_tasks_for_draft,
    ensure_project_change_tasks,
    load_project_change_tasks,
    suggested_tasks_for_change,
    tasks_from_names,
    write_project_change_tasks,
)
from services.sample_assets import sample_schedule_path
from services.scenario_service import load_schedule_file


def test_new_project_gets_empty_suggested_tasks_file(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOADS_DIR", str(tmp_path / "uploads"))
    from config import get_settings

    get_settings.cache_clear()
    project_id = repo.create_project("Demo", "Client", "Desc")
    path = ensure_project_change_tasks(project_id)
    assert path.exists()
    assert load_project_change_tasks(project_id) == []
    get_settings.cache_clear()


def test_tasks_from_names_anchor_before_uat():
    baseline = load_schedule_file("sample_project.csv", sample_schedule_path().read_bytes())
    tasks = tasks_from_names(["Assess Hindi support", "Implement Hindi support"], baseline)
    assert [task["task_id"] for task in tasks] == ["CR1", "CR2"]
    assert tasks[0]["predecessors"] == ["T4"]
    assert tasks[1]["predecessors"] == ["CR1"]


def test_power_bi_request_uses_contoso_template():
    tasks = build_proposed_tasks_for_draft(
        "We also need a custom Power BI dashboard for employee attendance, integrated with our HR data.",
        ["Power BI Dashboard Development", "Dashboard Testing"],
        [],
    )
    assert tasks[0]["task_id"] == "CR1"
    assert tasks[0]["duration_days"] == 5
    assert tasks[1]["task_id"] == "CR2"
    assert tasks[1]["duration_days"] == 2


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
    baseline = load_schedule_file("sample_project.csv", sample_schedule_path().read_bytes())
    tasks = suggested_tasks_for_change(project_id, change, baseline)
    assert len(tasks) == 2
    assert tasks[0]["task_name"].startswith("Assess:")
    saved = load_project_change_tasks(project_id)
    assert [item["task_id"] for item in saved] == ["CR1", "CR2"]
    get_settings.cache_clear()
