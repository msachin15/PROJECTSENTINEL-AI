"""Per-project suggested change tasks for CascadeGuard.

The Contoso Power BI CSV in ``data/sample_change_tasks.csv`` stays as a demo
template. Each project keeps its own file under the uploads folder so switching
projects does not reuse another project's proposed tasks.
"""

from __future__ import annotations

import csv
from io import StringIO
from pathlib import Path
from typing import Any

from config import get_settings
from services.sample_assets import sample_change_path
from services.scenario_service import load_schedule_file

_HEADER = ("task_id", "task_name", "duration_days", "predecessors", "owner", "status")
_POWER_BI_NAMES = {
    "power bi dashboard development",
    "dashboard testing",
}


def project_change_tasks_path(project_id: str) -> Path:
    """Return the project-specific suggested change-tasks CSV path."""

    return get_settings().uploads_dir / project_id / "suggested_change_tasks.csv"


def ensure_project_change_tasks(project_id: str) -> Path:
    """Create an empty suggested-tasks file when a project is first created."""

    path = project_change_tasks_path(project_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        _write_tasks(path, [])
    return path


def write_project_change_tasks(project_id: str, tasks: list[dict[str, Any]]) -> Path:
    """Replace the project's suggested change-tasks CSV."""

    path = ensure_project_change_tasks(project_id)
    _write_tasks(path, tasks)
    return path


def load_project_change_tasks(project_id: str) -> list[dict[str, Any]]:
    """Load suggested tasks for one project. Empty file yields an empty list."""

    path = project_change_tasks_path(project_id)
    if not path.exists() or path.stat().st_size == 0:
        return []
    text = path.read_text(encoding="utf-8").strip()
    if not text or text == ",".join(_HEADER):
        return []
    return load_schedule_file(path.name, path.read_bytes())


def suggested_tasks_for_change(
    project_id: str,
    change: dict[str, Any],
    baseline_tasks: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Build suggested tasks for the selected Change Request and persist them on the project.

    Preference order:
    1. Structured ``proposed_tasks`` already stored on the Change Request analysis
    2. Task names from the Change Request, turned into a short chain
    3. Contoso Power BI template when the request is the Power BI attendance demo
    """

    analysis = change.get("analysis") or {}
    structured = analysis.get("proposed_tasks") or []
    if structured:
        tasks = [_normalise_task(item, index) for index, item in enumerate(structured, start=1)]
        write_project_change_tasks(project_id, tasks)
        return tasks

    names = [str(name).strip() for name in (analysis.get("proposed_task_names") or []) if str(name).strip()]
    request = f"{change.get('request_title', '')} {change.get('request_description', '')}"
    if _is_power_bi_request(request, names):
        tasks = contoso_power_bi_tasks()
        write_project_change_tasks(project_id, tasks)
        return tasks

    if names:
        tasks = tasks_from_names(names, baseline_tasks or [])
        write_project_change_tasks(project_id, tasks)
        return tasks

    existing = load_project_change_tasks(project_id)
    if existing:
        return existing
    return []


def tasks_from_names(names: list[str], baseline_tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Turn proposed task names into a simple CR1 → CR2 → … chain.

    The first new task waits on the baseline task that UAT currently waits on,
    or on the last baseline task when no UAT-like task exists. Durations stay
    editable defaults; the project manager can change them before simulating.
    """

    anchor = _default_anchor_predecessor(baseline_tasks)
    tasks: list[dict[str, Any]] = []
    for index, name in enumerate(names, start=1):
        task_id = f"CR{index}"
        predecessors = [anchor] if index == 1 and anchor else ([f"CR{index - 1}"] if index > 1 else [])
        tasks.append(
            {
                "task_id": task_id,
                "task_name": name,
                "duration_days": 2 if index == 1 else 3,
                "predecessors": predecessors,
                "owner": "",
                "status": "Not Started",
            }
        )
    return tasks


def contoso_power_bi_tasks() -> list[dict[str, Any]]:
    """Return the bundled Contoso Power BI proposed tasks."""

    return load_schedule_file(sample_change_path().name, sample_change_path().read_bytes())


def build_proposed_tasks_for_draft(
    request_text: str,
    proposed_task_names: list[str],
    baseline_tasks: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Create structured proposed tasks when a Change Request draft is generated."""

    names = [name.strip() for name in proposed_task_names if str(name).strip()]
    if _is_power_bi_request(request_text, names):
        return contoso_power_bi_tasks()
    if names:
        return tasks_from_names(names, baseline_tasks or [])
    return []


def _is_power_bi_request(request: str, names: list[str]) -> bool:
    lowered = request.casefold()
    if "power bi" in lowered and ("attendance" in lowered or "hr" in lowered):
        return True
    normalised = {name.casefold() for name in names}
    return _POWER_BI_NAMES.issubset(normalised) or normalised == _POWER_BI_NAMES


def _default_anchor_predecessor(baseline_tasks: list[dict[str, Any]]) -> str:
    if not baseline_tasks:
        return ""
    for task in baseline_tasks:
        name = str(task.get("task_name", "")).casefold()
        if "uat" in name or "acceptance" in name:
            preds = task.get("predecessors") or []
            if preds:
                return str(preds[0])
    # Prefer the task before a terminal deploy/go-live when the chain is linear.
    for task in baseline_tasks:
        name = str(task.get("task_name", "")).casefold()
        if "deploy" in name or "go-live" in name:
            preds = task.get("predecessors") or []
            if preds:
                return str(preds[0])
    return str(baseline_tasks[-1]["task_id"])


def _normalise_task(item: dict[str, Any], index: int) -> dict[str, Any]:
    predecessors = item.get("predecessors") or []
    if isinstance(predecessors, str):
        predecessors = [part.strip() for part in predecessors.split(",") if part.strip()]
    duration = item.get("duration_days", 2)
    try:
        duration = int(duration)
    except (TypeError, ValueError):
        duration = 2
    return {
        "task_id": str(item.get("task_id") or f"CR{index}").strip() or f"CR{index}",
        "task_name": str(item.get("task_name") or f"Proposed task {index}").strip(),
        "duration_days": max(1, duration),
        "predecessors": [str(part).strip() for part in predecessors if str(part).strip()],
        "owner": str(item.get("owner") or "").strip(),
        "status": str(item.get("status") or "Not Started").strip() or "Not Started",
    }


def _write_tasks(path: Path, tasks: list[dict[str, Any]]) -> None:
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
