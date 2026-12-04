"""End-to-end workflow through SQLite, without Groq."""

from __future__ import annotations

from agents.cascade_guard import CascadeGuardAgent
from agents.scope_guard import ScopeGuardAgent
from services.report_generator import change_request_workbook, impact_workbook, strip_commercial_claims
from services.sample_assets import sample_change_path, sample_schedule_path, sample_sow_path
from services.scenario_service import load_schedule_file

POWER_BI = (
    "We also need a custom Power BI dashboard for employee attendance, integrated with our HR data. "
    "Please include this in the current SharePoint migration project and complete it before deployment."
)


def test_full_demonstration_workflow(repo):
    """Demo Mode can extract, classify, save a request, simulate, and write both workbooks."""

    scope = ScopeGuardAgent(repo, demo=True)
    cascade = CascadeGuardAgent(repo, demo=True)
    project_id = repo.create_project(
        "SharePoint Online Migration",
        "Contoso Healthcare",
        "Fictional healthcare document migration.",
        None,
    )
    extracted = scope.extract_scope_baseline(project_id, "sample_sow.txt", sample_sow_path().read_bytes())
    assert extracted["source"] == "demo"
    assert extracted["warnings"] == []
    repo.save_verified_scope(extracted["baseline_id"], extracted["scope"].model_dump(), approve=True)

    classified = scope.classify_request(project_id, POWER_BI)
    assert classified["classification"].classification == "OUT_OF_SCOPE"
    draft = scope.generate_change_request(project_id, POWER_BI, classified["classification"], classified["source"])
    saved = scope.save_change_request(draft, "Project manager estimate: 5 development days and 2 testing days.")
    change = saved["record"]
    project = repo.get_project(project_id)
    workbook = change_request_workbook(project, change)
    assert workbook[:2] == b"PK"

    baseline = cascade.load_project_schedule("sample_project.csv", sample_schedule_path().read_bytes())
    cascade.save_baseline_schedule(project_id, baseline, "2026-11-02")
    proposed = load_schedule_file(sample_change_path().name, sample_change_path().read_bytes())
    created = cascade.create_scenario(project_id, change["cr_id"], "Contoso Power BI", proposed, {"T5": ["T4", "CR2"]})
    report = cascade.simulate_change(project_id, created["scenario_id"])
    assert report["working_day_difference"] == 7
    assert repo.list_tasks(project_id)[4]["predecessors"] == ["T4"]
    assert repo.get_change_request(change["cr_id"])["approval_status"] == "IMPACT_ANALYSED"

    impact = repo.get_impact(report["impact_id"])
    impact_file = impact_workbook(project, change, impact)
    assert impact_file[:2] == b"PK"
    reloaded = repo.latest_impact(project_id)
    assert reloaded["duration_difference"] == 7
    cleaned, removed = strip_commercial_claims("The fee is $25000 and work is guaranteed delivery on Friday.")
    assert removed
    assert "$" not in cleaned


def test_agents_share_the_change_request_record(repo):
    """A Change Request saved by ScopeGuard is the same row later pages read from the database."""

    scope = ScopeGuardAgent(repo, demo=True)
    project_id = repo.create_project("SharePoint Online Migration", "Contoso Healthcare", "Fictional", None)
    extracted = scope.extract_scope_baseline(project_id, "sample_sow.txt", sample_sow_path().read_bytes())
    repo.save_verified_scope(extracted["baseline_id"], extracted["scope"].model_dump(), approve=True)
    classified = scope.classify_request(project_id, POWER_BI)
    draft = scope.generate_change_request(project_id, POWER_BI, classified["classification"], "demo")
    saved = scope.save_change_request(draft, "Recorded by the project manager.")
    visible = repo.list_change_requests(project_id=project_id)
    assert visible[0]["cr_id"] == saved["cr_id"]
    assert visible[0]["analysis"]["source"] == "demo"
