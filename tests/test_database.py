"""Repository tests for the shared database."""

from __future__ import annotations

import sqlite3

import pytest


def test_project_baseline_and_change_request_round_trip(repo):
    """A project, its baseline, and a draft Change Request can be saved and read back."""

    project_id = repo.create_project("SharePoint Online Migration", "Contoso Healthcare", "Fictional")
    baseline_id = repo.save_baseline(
        project_id,
        "sow.txt",
        "data/sow.txt",
        "abc",
        [{"page_number": 1, "text": "Migrate libraries"}],
        {"project_name": "SharePoint Online Migration", "included_deliverables": []},
        "demo",
    )
    repo.save_verified_scope(baseline_id, {"project_name": "SharePoint Online Migration"}, approve=True)
    approved = repo.get_approved_baseline(project_id)
    assert approved["verification_status"] == "APPROVED"
    assert approved["extracted_scope"]["included_deliverables"] == []
    assert approved["verified_scope"]["project_name"] == "SharePoint Online Migration"
    cr_id = repo.create_change_request(
        project_id,
        "Dashboard",
        "Power BI",
        "OUT_OF_SCOPE",
        {"source": "demo"},
        "",
        "DRAFT",
    )
    assert repo.delete_draft_change_request(cr_id) is True
    assert repo.get_change_request(cr_id) is None


def test_filters_and_activity(repo):
    """The register filters and the overview counts read the same saved requests."""

    project_id = repo.create_project("SharePoint Online Migration", "Contoso Healthcare", "Fictional")
    repo.create_change_request(project_id, "One", "First request", "AMBIGUOUS", {}, "", "DRAFT")
    repo.create_change_request(project_id, "Two", "Second request", "OUT_OF_SCOPE", {}, "2 days", "APPROVED")
    ambiguous = repo.list_change_requests(project_id=project_id, classification="AMBIGUOUS")
    assert len(ambiguous) == 1
    counts = repo.dashboard_counts(project_id)
    assert counts["pending_change_requests"] == 1
    assert counts["approved_change_requests"] == 1
    assert repo.recent_activity(project_id)


def test_scenario_cannot_reference_a_missing_project(repo):
    """A scenario must point at a project and a Change Request that already exist."""

    with pytest.raises(sqlite3.IntegrityError):
        repo.create_scenario("PRJ-MISSING", "CR-MISSING", "Bad")


def test_tasks_are_replaced_only_before_a_scenario_exists(repo):
    """Once a scenario exists, the baseline task rows stay put so that simulation can still be explained."""

    project_id = repo.create_project("SharePoint Online Migration", "Contoso Healthcare", "Fictional")
    tasks = [{
        "task_id": "T1",
        "task_name": "Discovery",
        "duration_days": 2,
        "predecessors": [],
        "owner": "Rahul",
        "status": "Completed",
    }]
    repo.replace_tasks(project_id, tasks)
    assert repo.list_tasks(project_id)[0]["task_id"] == "T1"
    cr_id = repo.create_change_request(project_id, "Change", "Request", "OUT_OF_SCOPE", {}, "1 day", "UNDER_REVIEW")
    scenario_id = repo.create_scenario(project_id, cr_id, "Scenario")
    repo.replace_scenario_tasks(scenario_id, [{**tasks[0], "task_type": "BASELINE"}])
    with pytest.raises(ValueError, match="saved scenarios"):
        repo.replace_tasks(project_id, tasks)
    assert repo.list_scenario_tasks(scenario_id)[0]["task_type"] == "BASELINE"
    assert repo.list_tasks(project_id)[0]["task_name"] == "Discovery"
