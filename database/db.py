"""SQLite connection and schema creation."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

# One database holds the project, the approved scope, the baseline tasks, and every
# scenario. Scenario rows are separate from tasks so a simulation cannot overwrite the baseline.
SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS projects (
    project_id TEXT PRIMARY KEY,
    project_name TEXT NOT NULL,
    client_name TEXT NOT NULL,
    description TEXT NOT NULL,
    project_start_date TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scope_baselines (
    baseline_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    source_filename TEXT NOT NULL,
    source_file_path TEXT NOT NULL,
    file_sha256 TEXT NOT NULL,
    source_pages_json TEXT NOT NULL,
    extracted_scope_json TEXT NOT NULL,
    verified_scope_json TEXT,
    verification_status TEXT NOT NULL,
    extraction_source TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

CREATE TABLE IF NOT EXISTS tasks (
    task_row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    task_name TEXT NOT NULL,
    duration_days INTEGER NOT NULL,
    predecessors_json TEXT NOT NULL,
    owner TEXT NOT NULL,
    status TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(project_id),
    UNIQUE (project_id, task_id)
);

CREATE TABLE IF NOT EXISTS change_requests (
    cr_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    request_title TEXT NOT NULL,
    request_description TEXT NOT NULL,
    classification TEXT NOT NULL,
    analysis_json TEXT NOT NULL,
    estimated_effort TEXT NOT NULL,
    approval_status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

CREATE TABLE IF NOT EXISTS scenarios (
    scenario_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    cr_id TEXT NOT NULL,
    scenario_name TEXT NOT NULL,
    scenario_status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(project_id),
    FOREIGN KEY (cr_id) REFERENCES change_requests(cr_id)
);

CREATE TABLE IF NOT EXISTS scenario_tasks (
    scenario_task_id INTEGER PRIMARY KEY AUTOINCREMENT,
    scenario_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    task_name TEXT NOT NULL,
    duration_days INTEGER NOT NULL,
    predecessors_json TEXT NOT NULL,
    owner TEXT NOT NULL,
    task_type TEXT NOT NULL,
    FOREIGN KEY (scenario_id) REFERENCES scenarios(scenario_id),
    UNIQUE (scenario_id, task_id)
);

CREATE TABLE IF NOT EXISTS impact_runs (
    impact_id TEXT PRIMARY KEY,
    scenario_id TEXT NOT NULL,
    original_duration INTEGER NOT NULL,
    proposed_duration INTEGER NOT NULL,
    duration_difference INTEGER NOT NULL,
    original_schedule_json TEXT NOT NULL,
    proposed_schedule_json TEXT NOT NULL,
    impact_report_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (scenario_id) REFERENCES scenarios(scenario_id)
);

CREATE INDEX IF NOT EXISTS idx_baselines_project ON scope_baselines(project_id);
CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id);
CREATE INDEX IF NOT EXISTS idx_cr_project ON change_requests(project_id);
CREATE INDEX IF NOT EXISTS idx_cr_status ON change_requests(approval_status);
CREATE INDEX IF NOT EXISTS idx_scenarios_project ON scenarios(project_id);
CREATE INDEX IF NOT EXISTS idx_scenario_tasks_scenario ON scenario_tasks(scenario_id);
CREATE INDEX IF NOT EXISTS idx_impacts_scenario ON impact_runs(scenario_id);
"""


def init_db(database_path: Path) -> None:
    """Create the database file and tables if they do not already exist."""

    database_path.parent.mkdir(parents=True, exist_ok=True)
    with connect(database_path) as connection:
        connection.executescript(SCHEMA)


@contextmanager
def connect(database_path: Path) -> Iterator[sqlite3.Connection]:
    """Open a connection, commit on success, and roll back on failure."""

    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
