"""Project-specific starter schedules."""

from __future__ import annotations

from services.project_schedules import (
    ensure_project_schedule,
    load_project_schedule_file,
    starter_tasks_for_project,
)


def test_sharepoint_project_gets_migration_starter():
    tasks = starter_tasks_for_project("SharePoint Online Migration", "Contoso Healthcare migration")
    assert tasks[0]["task_name"] == "Project Discovery"
    assert tasks[3]["task_name"] == "Document Migration"


def test_ai_and_crm_projects_get_distinct_starters():
    ai = starter_tasks_for_project("AI-Powered Customer Support Automation", "LLM RAG chatbot")
    crm = starter_tasks_for_project("CRM Implementation", "Sales CRM rollout")
    assert "RAG" in ai[2]["task_name"] or "rag" in ai[2]["task_name"].casefold()
    assert "CRM" in crm[0]["task_name"]
    assert ai[0]["task_name"] != crm[0]["task_name"]


def test_new_project_gets_schedule_file(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOADS_DIR", str(tmp_path / "uploads"))
    from config import get_settings

    get_settings.cache_clear()
    project_id = repo.create_project("CRM Implementation", "Contoso", "CRM rollout")
    path = ensure_project_schedule(project_id, "CRM Implementation", "CRM rollout")
    assert path.exists()
    tasks = load_project_schedule_file(project_id)
    assert tasks[0]["task_id"] == "T1"
    assert "CRM" in tasks[0]["task_name"]
    get_settings.cache_clear()


def test_clear_scenarios_allows_baseline_replace(repo):
    project_id = repo.create_project("Temp", "Client", "AI chatbot support")
    tasks = starter_tasks_for_project("Temp", "AI chatbot support")
    repo.replace_tasks(project_id, tasks)
    cr_id = repo.create_change_request(project_id, "Change", "Request text", "OUT_OF_SCOPE", {}, "2 days", "UNDER_REVIEW")
    scenario_id = repo.create_scenario(project_id, cr_id, "Scenario")
    repo.replace_scenario_tasks(scenario_id, [{**tasks[0], "task_type": "BASELINE"}])
    removed = repo.clear_scenarios_for_project(project_id)
    assert removed == 1
    replacement = starter_tasks_for_project("CRM Implementation", "CRM")
    repo.replace_tasks(project_id, replacement)
    assert repo.list_tasks(project_id)[0]["task_name"] == replacement[0]["task_name"]
