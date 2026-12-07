"""Project-specific starter schedules.

Each project gets a starter plan that matches its name and description so
CascadeGuard does not reuse another project's task list by accident.
"""

from __future__ import annotations

import csv
import re
from io import StringIO
from pathlib import Path
from typing import Any

from config import get_settings
from services.scenario_service import load_schedule_file

_HEADER = ("task_id", "task_name", "duration_days", "predecessors", "owner", "status")


def project_schedule_path(project_id: str) -> Path:
    """Return the project-specific baseline schedule CSV path."""

    return get_settings().uploads_dir / project_id / "baseline_schedule.csv"


def sharepoint_migration_tasks() -> list[dict[str, Any]]:
    """Starter plan for a SharePoint document-library migration."""

    rows = [
        ("T1", "Project Discovery", 2, "Rahul", "Completed"),
        ("T2", "Tenant Architecture", 3, "Ankit", "Completed"),
        ("T3", "SharePoint Configuration", 4, "Rohan", "Completed"),
        ("T4", "Document Migration", 5, "Priya", "In Progress"),
        ("T5", "User Acceptance Testing", 3, "Team", "Not Started"),
        ("T6", "Production Deployment", 1, "Rahul", "Not Started"),
    ]
    tasks: list[dict[str, Any]] = []
    previous = ""
    for task_id, name, duration, owner, status in rows:
        tasks.append(
            {
                "task_id": task_id,
                "task_name": name,
                "duration_days": duration,
                "predecessors": [previous] if previous else [],
                "owner": owner,
                "status": status,
            }
        )
        previous = task_id
    return tasks


def starter_tasks_for_project(project_name: str, description: str = "") -> list[dict[str, Any]]:
    """Choose a starter baseline from the project name and description."""

    text = f"{project_name} {description}".casefold()
    if _looks_like_sharepoint(text):
        return sharepoint_migration_tasks()
    if _looks_like_ai_support(text):
        return _chain(
            [
                ("T1", "Discovery and requirements", 5, "Priya"),
                ("T2", "Architecture and design", 5, "Ankit"),
                ("T3", "Knowledge ingestion and RAG build", 10, "Rohan"),
                ("T4", "Agent workflow and support interface", 10, "Priya"),
                ("T5", "User Acceptance Testing", 5, "Team"),
                ("T6", "Deployment and handover", 3, "Rahul"),
            ]
        )
    if _looks_like_crm(text):
        return _chain(
            [
                ("T1", "CRM discovery and process workshops", 4, "Priya"),
                ("T2", "Solution design and data model", 5, "Ankit"),
                ("T3", "CRM configuration and integrations", 10, "Rohan"),
                ("T4", "Data migration and cutover prep", 8, "Priya"),
                ("T5", "User Acceptance Testing", 5, "Team"),
                ("T6", "Go-live and hypercare", 3, "Rahul"),
            ]
        )
    # Generic consulting delivery chain for any other project.
    return _chain(
        [
            ("T1", "Project discovery", 3, "PM"),
            ("T2", "Solution design", 5, "Architect"),
            ("T3", "Build and configuration", 10, "Dev"),
            ("T4", "Integration and data setup", 5, "Dev"),
            ("T5", "User Acceptance Testing", 5, "Team"),
            ("T6", "Production deployment", 2, "PM"),
        ]
    )


def write_project_schedule(project_id: str, tasks: list[dict[str, Any]]) -> Path:
    """Persist a baseline schedule CSV under the project uploads folder."""

    path = project_schedule_path(project_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=_HEADER, lineterminator="\n")
    writer.writeheader()
    for task in tasks:
        writer.writerow(
            {
                "task_id": task["task_id"],
                "task_name": task["task_name"],
                "duration_days": int(task["duration_days"]),
                "predecessors": ", ".join(task.get("predecessors") or []),
                "owner": task.get("owner", ""),
                "status": task.get("status", "Not Started"),
            }
        )
    path.write_text(buffer.getvalue(), encoding="utf-8")
    return path


def ensure_project_schedule(project_id: str, project_name: str, description: str = "") -> Path:
    """Create a starter schedule file for a new project when one does not exist yet."""

    path = project_schedule_path(project_id)
    if path.exists() and path.stat().st_size > 0:
        return path
    tasks = starter_tasks_for_project(project_name, description)
    return write_project_schedule(project_id, tasks)


def load_project_schedule_file(project_id: str) -> list[dict[str, Any]]:
    """Load the project-specific schedule CSV, or an empty list when missing."""

    path = project_schedule_path(project_id)
    if not path.exists() or path.stat().st_size == 0:
        return []
    return load_schedule_file(path.name, path.read_bytes())


def schedule_label_for_project(project_name: str, description: str = "") -> str:
    """Short label for the schedule-page starter button."""

    text = f"{project_name} {description}".casefold()
    if _looks_like_sharepoint(text):
        return "SharePoint migration starter schedule"
    if _looks_like_ai_support(text):
        return "AI support starter schedule"
    if _looks_like_crm(text):
        return "CRM starter schedule"
    return "generic delivery starter schedule"


def _looks_like_sharepoint(text: str) -> bool:
    return "sharepoint" in text or ("contoso healthcare" in text and "migration" in text)


def _looks_like_ai_support(text: str) -> bool:
    return bool(re.search(r"\b(ai|llm|rag|chatbot|customer support automation)\b", text))


def _looks_like_crm(text: str) -> bool:
    return "crm" in text or "salesforce" in text or "dynamics" in text


def _chain(rows: list[tuple[str, str, int, str]]) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    previous = ""
    for task_id, name, duration, owner in rows:
        tasks.append(
            {
                "task_id": task_id,
                "task_name": name,
                "duration_days": duration,
                "predecessors": [previous] if previous else [],
                "owner": owner,
                "status": "Not Started",
            }
        )
        previous = task_id
    return tasks
