"""SQLite repository for projects, scope, schedules, change requests and impacts.

Business rules do not live here. This module only stores and retrieves records.
The original task rows are never updated by a scenario simulation.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from database.db import connect, init_db


def _now() -> str:
    """UTC timestamp stored on every row so activity can be sorted without a local timezone."""

    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _new_id(prefix: str) -> str:
    """Short public id such as PRJ- or CR-. The prefix tells a reader which table the row belongs to."""

    return f"{prefix}-{uuid4().hex[:8].upper()}"


def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    """Turn a SQLite row into a dict. A missing row stays None."""

    return dict(row) if row is not None else None


class Repository:
    """CRUD operations for the shared ProjectSentinel database."""

    def __init__(self, database_path: Path) -> None:
        """Open the shared database and create tables the first time it is used."""

        self.database_path = Path(database_path)
        init_db(self.database_path)

    def create_project(
        self,
        project_name: str,
        client_name: str,
        description: str,
        project_start_date: str | None = None,
    ) -> str:
        """Insert a project and return its id. The start date can be filled in later on the schedule page."""

        project_id = _new_id("PRJ")
        with connect(self.database_path) as connection:
            connection.execute(
                """
                INSERT INTO projects (
                    project_id, project_name, client_name, description, project_start_date, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (project_id, project_name.strip(), client_name.strip(), description.strip(), project_start_date, _now()),
            )
        return project_id

    def list_projects(self) -> list[dict[str, Any]]:
        """Return every project, newest first."""

        with connect(self.database_path) as connection:
            rows = connection.execute(
                "SELECT * FROM projects ORDER BY created_at DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        """Return one project, or None when the id is unknown."""

        with connect(self.database_path) as connection:
            row = connection.execute(
                "SELECT * FROM projects WHERE project_id = ?", (project_id,)
            ).fetchone()
        return _row(row)

    def update_project_start(self, project_id: str, project_start_date: str) -> None:
        """Store the date the schedule engine uses as day zero."""

        with connect(self.database_path) as connection:
            connection.execute(
                "UPDATE projects SET project_start_date = ? WHERE project_id = ?",
                (project_start_date, project_id),
            )

    def save_baseline(
        self,
        project_id: str,
        source_filename: str,
        source_file_path: str,
        file_sha256: str,
        pages: list[dict[str, Any]],
        extracted_scope: dict[str, Any],
        extraction_source: str,
    ) -> str:
        """Store a new extraction as a draft. The original JSON is kept even after a later approval."""

        baseline_id = _new_id("BASE")
        timestamp = _now()
        with connect(self.database_path) as connection:
            connection.execute(
                """
                INSERT INTO scope_baselines (
                    baseline_id, project_id, source_filename, source_file_path, file_sha256,
                    source_pages_json, extracted_scope_json, verified_scope_json,
                    verification_status, extraction_source, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, 'EXTRACTED', ?, ?, ?)
                """,
                (
                    baseline_id,
                    project_id,
                    source_filename,
                    source_file_path,
                    file_sha256,
                    json.dumps(pages),
                    json.dumps(extracted_scope),
                    extraction_source,
                    timestamp,
                    timestamp,
                ),
            )
        return baseline_id

    def find_baseline_by_hash(self, project_id: str, file_sha256: str) -> dict[str, Any] | None:
        """Return the latest extraction of this exact file so a repeat upload can skip the model."""

        with connect(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT * FROM scope_baselines
                WHERE project_id = ? AND file_sha256 = ?
                ORDER BY created_at DESC LIMIT 1
                """,
                (project_id, file_sha256),
            ).fetchone()
        return self._hydrate_baseline(_row(row))

    def get_latest_baseline(self, project_id: str) -> dict[str, Any] | None:
        """Return the newest extraction, whether or not it has been approved."""

        with connect(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT * FROM scope_baselines
                WHERE project_id = ?
                ORDER BY created_at DESC LIMIT 1
                """,
                (project_id,),
            ).fetchone()
        return self._hydrate_baseline(_row(row))

    def get_approved_baseline(self, project_id: str) -> dict[str, Any] | None:
        """Return the baseline ScopeGuard is allowed to compare requests against."""

        with connect(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT * FROM scope_baselines
                WHERE project_id = ? AND verification_status = 'APPROVED'
                ORDER BY updated_at DESC LIMIT 1
                """,
                (project_id,),
            ).fetchone()
        return self._hydrate_baseline(_row(row))

    def save_verified_scope(self, baseline_id: str, verified_scope: dict[str, Any], approve: bool) -> None:
        """Store the project manager's edited scope. Approval is a separate flag from the original extraction."""

        status = "APPROVED" if approve else "EXTRACTED"
        with connect(self.database_path) as connection:
            connection.execute(
                """
                UPDATE scope_baselines
                SET verified_scope_json = ?, verification_status = ?, updated_at = ?
                WHERE baseline_id = ?
                """,
                (json.dumps(verified_scope), status, _now(), baseline_id),
            )

    def replace_tasks(self, project_id: str, tasks: list[dict[str, Any]]) -> None:
        """Replace the immutable baseline task list. Refuses when scenarios already exist."""

        with connect(self.database_path) as connection:
            existing = connection.execute(
                "SELECT COUNT(*) AS total FROM scenarios WHERE project_id = ?",
                (project_id,),
            ).fetchone()
            if existing["total"]:
                raise ValueError(
                    "This project already has saved scenarios. The original schedule is kept so those "
                    "simulations remain explainable."
                )
            connection.execute("DELETE FROM tasks WHERE project_id = ?", (project_id,))
            connection.executemany(
                """
                INSERT INTO tasks (
                    task_id, project_id, task_name, duration_days, predecessors_json, owner, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        task["task_id"],
                        project_id,
                        task["task_name"],
                        int(task["duration_days"]),
                        json.dumps(task.get("predecessors", [])),
                        task.get("owner", ""),
                        task.get("status", ""),
                    )
                    for task in tasks
                ],
            )

    def clear_scenarios_for_project(self, project_id: str) -> int:
        """Delete scenarios, scenario tasks, and impact runs for a project.

        Used when the baseline schedule must be replaced after a wrong sample was saved.
        Returns the number of scenarios removed.
        """

        with connect(self.database_path) as connection:
            scenario_ids = [
                row["scenario_id"]
                for row in connection.execute(
                    "SELECT scenario_id FROM scenarios WHERE project_id = ?",
                    (project_id,),
                ).fetchall()
            ]
            if not scenario_ids:
                return 0
            placeholders = ",".join("?" for _ in scenario_ids)
            connection.execute(
                f"DELETE FROM impact_runs WHERE scenario_id IN ({placeholders})",
                scenario_ids,
            )
            connection.execute(
                f"DELETE FROM scenario_tasks WHERE scenario_id IN ({placeholders})",
                scenario_ids,
            )
            connection.execute(
                "DELETE FROM scenarios WHERE project_id = ?",
                (project_id,),
            )
            # Impact analysis status on related CRs should not stay SIMULATED after the wipe.
            connection.execute(
                """
                UPDATE change_requests
                SET approval_status = CASE
                    WHEN trim(estimated_effort) = '' THEN 'DRAFT'
                    ELSE 'UNDER_REVIEW'
                END,
                updated_at = ?
                WHERE project_id = ? AND approval_status = 'IMPACT_ANALYSED'
                """,
                (_now(), project_id),
            )
        return len(scenario_ids)

    def list_tasks(self, project_id: str) -> list[dict[str, Any]]:
        """Return baseline tasks in the order they were saved. Predecessor JSON is turned back into a list."""

        with connect(self.database_path) as connection:
            rows = connection.execute(
                "SELECT * FROM tasks WHERE project_id = ? ORDER BY task_row_id",
                (project_id,),
            ).fetchall()
        results = []
        for row in rows:
            item = dict(row)
            item["predecessors"] = json.loads(item.pop("predecessors_json"))
            results.append(item)
        return results

    def find_change_request(self, project_id: str, request_description: str) -> dict[str, Any] | None:
        """Find an earlier request with the same text. A rejected record does not block a new one."""

        normalized = " ".join(request_description.split()).casefold()
        for item in self.list_change_requests(project_id=project_id):
            existing = " ".join(item["request_description"].split()).casefold()
            if existing == normalized and item["approval_status"] != "REJECTED":
                return item
        return None

    def create_change_request(
        self,
        project_id: str,
        request_title: str,
        request_description: str,
        classification: str,
        analysis: dict[str, Any],
        estimated_effort: str,
        approval_status: str = "DRAFT",
    ) -> str:
        """Insert a Change Request. The caller decides the status; this method only stores it."""

        cr_id = _new_id("CR")
        timestamp = _now()
        with connect(self.database_path) as connection:
            connection.execute(
                """
                INSERT INTO change_requests (
                    cr_id, project_id, request_title, request_description, classification,
                    analysis_json, estimated_effort, approval_status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cr_id,
                    project_id,
                    request_title.strip(),
                    request_description.strip(),
                    classification,
                    json.dumps(analysis),
                    estimated_effort.strip(),
                    approval_status,
                    timestamp,
                    timestamp,
                ),
            )
        return cr_id

    def update_change_request_status(self, cr_id: str, approval_status: str) -> None:
        """Move a Change Request to one of the known statuses. Anything else is rejected."""

        allowed = {"DRAFT", "UNDER_REVIEW", "IMPACT_ANALYSED", "APPROVED", "REJECTED"}
        if approval_status not in allowed:
            raise ValueError(f"Unknown change request status: {approval_status}")
        with connect(self.database_path) as connection:
            connection.execute(
                "UPDATE change_requests SET approval_status = ?, updated_at = ? WHERE cr_id = ?",
                (approval_status, _now(), cr_id),
            )

    def update_change_request_effort(self, cr_id: str, estimated_effort: str) -> None:
        """Store the effort note the project manager typed. The model never writes this column."""

        with connect(self.database_path) as connection:
            connection.execute(
                "UPDATE change_requests SET estimated_effort = ?, updated_at = ? WHERE cr_id = ?",
                (estimated_effort.strip(), _now(), cr_id),
            )

    def get_change_request(self, cr_id: str) -> dict[str, Any] | None:
        """Return one Change Request with its analysis JSON already decoded."""

        with connect(self.database_path) as connection:
            row = connection.execute(
                "SELECT * FROM change_requests WHERE cr_id = ?", (cr_id,)
            ).fetchone()
        return self._hydrate_change_request(_row(row))

    def list_change_requests(
        self,
        project_id: str | None = None,
        classification: str | None = None,
        status: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> list[dict[str, Any]]:
        """List Change Requests, optionally narrowed by project, label, status, and created date."""

        clauses = ["1 = 1"]
        params: list[Any] = []
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        if classification:
            clauses.append("classification = ?")
            params.append(classification)
        if status:
            clauses.append("approval_status = ?")
            params.append(status)
        if date_from:
            clauses.append("created_at >= ?")
            params.append(date_from)
        if date_to:
            clauses.append("created_at <= ?")
            params.append(date_to + "T23:59:59")
        query = f"SELECT * FROM change_requests WHERE {' AND '.join(clauses)} ORDER BY created_at DESC"
        with connect(self.database_path) as connection:
            rows = connection.execute(query, params).fetchall()
        return [self._hydrate_change_request(dict(row)) for row in rows]

    def delete_draft_change_request(self, cr_id: str) -> bool:
        """Delete a draft that has no scenario. Returns False when the row is protected or not a draft."""

        with connect(self.database_path) as connection:
            linked = connection.execute(
                "SELECT COUNT(*) AS total FROM scenarios WHERE cr_id = ?", (cr_id,)
            ).fetchone()
            if linked["total"]:
                return False
            cursor = connection.execute(
                "DELETE FROM change_requests WHERE cr_id = ? AND approval_status = 'DRAFT'",
                (cr_id,),
            )
        return cursor.rowcount > 0

    def create_scenario(self, project_id: str, cr_id: str, scenario_name: str) -> str:
        """Open an empty scenario linked to a Change Request. Tasks are written separately."""

        scenario_id = _new_id("SCN")
        with connect(self.database_path) as connection:
            connection.execute(
                """
                INSERT INTO scenarios (
                    scenario_id, project_id, cr_id, scenario_name, scenario_status, created_at
                ) VALUES (?, ?, ?, ?, 'DRAFT', ?)
                """,
                (scenario_id, project_id, cr_id, scenario_name, _now()),
            )
        return scenario_id

    def replace_scenario_tasks(self, scenario_id: str, tasks: list[dict[str, Any]]) -> None:
        """Replace the tasks that belong to one scenario. Baseline task rows are not touched."""

        with connect(self.database_path) as connection:
            connection.execute("DELETE FROM scenario_tasks WHERE scenario_id = ?", (scenario_id,))
            connection.executemany(
                """
                INSERT INTO scenario_tasks (
                    scenario_id, task_id, task_name, duration_days, predecessors_json, owner, task_type
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        scenario_id,
                        task["task_id"],
                        task["task_name"],
                        int(task["duration_days"]),
                        json.dumps(task.get("predecessors", [])),
                        task.get("owner", ""),
                        task.get("task_type", "PROPOSED"),
                    )
                    for task in tasks
                ],
            )

    def list_scenario_tasks(self, scenario_id: str) -> list[dict[str, Any]]:
        """Return the copied baseline tasks plus any proposed tasks stored on this scenario."""

        with connect(self.database_path) as connection:
            rows = connection.execute(
                "SELECT * FROM scenario_tasks WHERE scenario_id = ? ORDER BY scenario_task_id",
                (scenario_id,),
            ).fetchall()
        results = []
        for row in rows:
            item = dict(row)
            item["predecessors"] = json.loads(item.pop("predecessors_json"))
            results.append(item)
        return results

    def mark_scenario_simulated(self, scenario_id: str) -> None:
        """Record that this scenario has a calculated impact. The status is a label, not a lock."""

        with connect(self.database_path) as connection:
            connection.execute(
                "UPDATE scenarios SET scenario_status = 'SIMULATED' WHERE scenario_id = ?",
                (scenario_id,),
            )

    def get_scenario(self, scenario_id: str) -> dict[str, Any] | None:
        """Return one scenario header, or None when the id is unknown."""

        with connect(self.database_path) as connection:
            row = connection.execute(
                "SELECT * FROM scenarios WHERE scenario_id = ?", (scenario_id,)
            ).fetchone()
        return _row(row)

    def list_scenarios(self, project_id: str) -> list[dict[str, Any]]:
        """Return every scenario for a project, newest first."""

        with connect(self.database_path) as connection:
            rows = connection.execute(
                "SELECT * FROM scenarios WHERE project_id = ? ORDER BY created_at DESC",
                (project_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_impact(
        self,
        scenario_id: str,
        original_schedule: dict[str, Any],
        proposed_schedule: dict[str, Any],
        report: dict[str, Any],
    ) -> str:
        """Store both calculated schedules and the impact report. A new run does not delete earlier ones."""

        impact_id = _new_id("IMP")
        with connect(self.database_path) as connection:
            connection.execute(
                """
                INSERT INTO impact_runs (
                    impact_id, scenario_id, original_duration, proposed_duration, duration_difference,
                    original_schedule_json, proposed_schedule_json, impact_report_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    impact_id,
                    scenario_id,
                    int(report["original_duration"]),
                    int(report["proposed_duration"]),
                    int(report["working_day_difference"]),
                    json.dumps(original_schedule),
                    json.dumps(proposed_schedule),
                    json.dumps(report),
                    _now(),
                ),
            )
        return impact_id

    def get_impact(self, impact_id: str) -> dict[str, Any] | None:
        """Return one impact run with its schedules and report decoded from JSON."""

        with connect(self.database_path) as connection:
            row = connection.execute(
                "SELECT * FROM impact_runs WHERE impact_id = ?", (impact_id,)
            ).fetchone()
        return self._hydrate_impact(_row(row))

    def list_impacts_for_project(self, project_id: str) -> list[dict[str, Any]]:
        """Return impact runs for a project, newest first, including the Change Request they belong to."""

        with connect(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT impact_runs.*, scenarios.cr_id, scenarios.scenario_name, scenarios.project_id
                FROM impact_runs
                JOIN scenarios ON scenarios.scenario_id = impact_runs.scenario_id
                WHERE scenarios.project_id = ?
                ORDER BY impact_runs.created_at DESC
                """,
                (project_id,),
            ).fetchall()
        return [self._hydrate_impact(dict(row)) for row in rows]

    def latest_impact(self, project_id: str) -> dict[str, Any] | None:
        """Return the newest impact run, or None when the project has not been simulated."""

        impacts = self.list_impacts_for_project(project_id)
        return impacts[0] if impacts else None

    def impacts_for_change_request(self, cr_id: str) -> list[dict[str, Any]]:
        """Return every simulation linked to one Change Request, newest first."""

        with connect(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT impact_runs.*, scenarios.cr_id, scenarios.scenario_name, scenarios.project_id
                FROM impact_runs
                JOIN scenarios ON scenarios.scenario_id = impact_runs.scenario_id
                WHERE scenarios.cr_id = ?
                ORDER BY impact_runs.created_at DESC
                """,
                (cr_id,),
            ).fetchall()
        return [self._hydrate_impact(dict(row)) for row in rows]

    def update_pm_decision(self, impact_id: str, decision: str) -> None:
        """Write the project manager's decision into the stored report. The calculated numbers stay as they were."""

        impact = self.get_impact(impact_id)
        if impact is None:
            raise ValueError("Impact analysis was not found.")
        report = impact["impact_report"]
        report["pm_decision"] = decision.strip()
        with connect(self.database_path) as connection:
            connection.execute(
                "UPDATE impact_runs SET impact_report_json = ? WHERE impact_id = ?",
                (json.dumps(report), impact_id),
            )

    def dashboard_counts(self, project_id: str) -> dict[str, int]:
        """Counts for the overview cards: baseline tasks, open requests, and approved requests."""

        with connect(self.database_path) as connection:
            tasks = connection.execute(
                "SELECT COUNT(*) AS total FROM tasks WHERE project_id = ?", (project_id,)
            ).fetchone()["total"]
            pending = connection.execute(
                """
                SELECT COUNT(*) AS total FROM change_requests
                WHERE project_id = ? AND approval_status IN ('DRAFT', 'UNDER_REVIEW')
                """,
                (project_id,),
            ).fetchone()["total"]
            approved = connection.execute(
                """
                SELECT COUNT(*) AS total FROM change_requests
                WHERE project_id = ? AND approval_status = 'APPROVED'
                """,
                (project_id,),
            ).fetchone()["total"]
        return {"tasks": tasks, "pending_change_requests": pending, "approved_change_requests": approved}

    def recent_activity(self, project_id: str, limit: int = 8) -> list[dict[str, str]]:
        """Build a short timeline from the project, its baseline, recent requests, and recent impacts."""

        events: list[dict[str, str]] = []
        project = self.get_project(project_id)
        if project:
            events.append({"when": project["created_at"], "event": "Project created"})
        baseline = self.get_latest_baseline(project_id)
        if baseline:
            label = "Scope baseline approved" if baseline["verification_status"] == "APPROVED" else "Scope extracted"
            events.append({"when": baseline["updated_at"], "event": label})
        for change in self.list_change_requests(project_id=project_id)[:5]:
            events.append(
                {
                    "when": change["created_at"],
                    "event": f"Change request {change['cr_id']} saved ({change['classification']})",
                }
            )
        for impact in self.list_impacts_for_project(project_id)[:5]:
            events.append(
                {
                    "when": impact["created_at"],
                    "event": (
                        f"Impact {impact['impact_id']} calculated "
                        f"({impact['original_duration']} to {impact['proposed_duration']} working days)"
                    ),
                }
            )
        events.sort(key=lambda item: item["when"], reverse=True)
        return events[:limit]

    @staticmethod
    def _hydrate_baseline(row: dict[str, Any] | None) -> dict[str, Any] | None:
        """Decode the page list and both scope JSON blobs stored on a baseline row."""

        if row is None:
            return None
        row["pages"] = json.loads(row["source_pages_json"])
        row["extracted_scope"] = json.loads(row["extracted_scope_json"])
        raw_verified = row.get("verified_scope_json")
        row["verified_scope"] = json.loads(raw_verified) if raw_verified else None
        return row

    @staticmethod
    def _hydrate_change_request(row: dict[str, Any] | None) -> dict[str, Any] | None:
        """Decode the analysis JSON stored beside the Change Request columns."""

        if row is None:
            return None
        row["analysis"] = json.loads(row["analysis_json"])
        return row

    @staticmethod
    def _hydrate_impact(row: dict[str, Any] | None) -> dict[str, Any] | None:
        """Decode the two schedules and the impact report stored on an impact row."""

        if row is None:
            return None
        row["original_schedule"] = json.loads(row["original_schedule_json"])
        row["proposed_schedule"] = json.loads(row["proposed_schedule_json"])
        row["impact_report"] = json.loads(row["impact_report_json"])
        return row
