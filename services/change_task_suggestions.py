"""Per-project suggested change tasks for CascadeGuard.

Each project keeps its own file under the uploads folder so switching projects
does not reuse another project's proposed tasks.
"""

from __future__ import annotations

import csv
from io import StringIO
from pathlib import Path
from typing import Any

from config import get_settings
from services.scenario_service import load_schedule_file

_HEADER = ("task_id", "task_name", "duration_days", "predecessors", "owner", "status")

# Default working days for the model's relative sizes. They are editable starting points, not estimates.
SIZE_DAYS = {"SMALL": 1, "MEDIUM": 2, "LARGE": 3}
DEFAULT_DAYS = 2
# A change that needs more than a handful of new tasks should be re-planned, not guessed at.
MAX_PROPOSED_TASKS = 4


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
    3. Whatever was last saved for the project
    """

    analysis = change.get("analysis") or {}
    structured = analysis.get("proposed_tasks") or []
    if structured:
        tasks = [
            _normalise_task(item, index)
            for index, item in enumerate(structured[:MAX_PROPOSED_TASKS], start=1)
        ]
        write_project_change_tasks(project_id, tasks)
        return tasks

    names = [str(name).strip() for name in (analysis.get("proposed_task_names") or []) if str(name).strip()]
    if names:
        tasks = tasks_from_names(names, baseline_tasks or [])
        write_project_change_tasks(project_id, tasks)
        return tasks

    existing = load_project_change_tasks(project_id)
    if existing:
        return existing
    return []


def tasks_from_proposals(
    proposals: list[Any],
    baseline_tasks: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Turn proposed tasks into a short CR1 → CR2 → … chain with sensible default durations.

    Each proposal is either a name or a ``{"name", "size"}`` mapping. A size maps to default
    working days (SMALL 1, MEDIUM 2, LARGE 3); a bare name gets two days. Only the first
    ``MAX_PROPOSED_TASKS`` are used, because a long invented chain is the usual reason a
    simulated delay looks unrealistic. The first new task waits on the baseline task that the
    UAT-like task waits on. Durations stay editable; the project manager can change them.
    """

    cleaned = _clean_proposals(proposals)[:MAX_PROPOSED_TASKS]
    anchor = _default_anchor_predecessor(baseline_tasks)
    tasks: list[dict[str, Any]] = []
    for index, (name, days) in enumerate(cleaned, start=1):
        predecessors = [anchor] if index == 1 and anchor else ([f"CR{index - 1}"] if index > 1 else [])
        tasks.append(
            {
                "task_id": f"CR{index}",
                "task_name": name,
                "duration_days": days,
                "predecessors": predecessors,
                "owner": "",
                "status": "Not Started",
            }
        )
    return tasks


def tasks_from_names(names: list[str], baseline_tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Same chain as ``tasks_from_proposals`` for names that carry no size hint."""

    return tasks_from_proposals(list(names), baseline_tasks)


def build_proposed_tasks_for_draft(
    request_text: str,
    proposals: list[Any],
    baseline_tasks: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Create structured proposed tasks when a Change Request draft is generated.

    ``request_text`` is accepted so callers keep one signature; the chain comes from the proposals.
    """

    return tasks_from_proposals(proposals, baseline_tasks or [])


def suggested_predecessor_overrides(
    baseline_tasks: list[dict[str, Any]],
    proposed_tasks: list[dict[str, Any]],
) -> dict[str, list[str]]:
    """Predecessor edit that makes the baseline's UAT-like task wait for the last new task.

    This is the cautious default: the change gates acceptance testing, so the new chain is
    on the critical path. If the work can run in parallel, the project manager removes it.
    Returns an empty mapping when there is nothing to wire.
    """

    if not baseline_tasks or not proposed_tasks:
        return {}
    gate = _gate_task(baseline_tasks)
    if gate is None:
        return {}
    last_id = str(proposed_tasks[-1]["task_id"])
    existing = [str(item) for item in (gate.get("predecessors") or [])]
    if last_id in existing:
        return {}
    return {str(gate["task_id"]): existing + [last_id]}


def _clean_proposals(proposals: list[Any]) -> list[tuple[str, int]]:
    """Normalise names and sizes into ``(name, default_days)`` pairs, dropping blanks and duplicates."""

    result: list[tuple[str, int]] = []
    seen: set[str] = set()
    for item in proposals:
        if isinstance(item, dict):
            name = str(item.get("name") or item.get("task_name") or "").strip()
            size = str(item.get("size") or "").strip().upper()
        else:
            name, size = str(item).strip(), ""
        key = name.casefold()
        if not name or key in seen:
            continue
        seen.add(key)
        result.append((name, SIZE_DAYS.get(size, DEFAULT_DAYS)))
    return result


def _gate_task(baseline_tasks: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The task that new work should hold up: the UAT-like task, else a deploy-like one, that has predecessors."""

    for words in (("uat", "acceptance"), ("deploy", "go-live")):
        for task in baseline_tasks:
            name = str(task.get("task_name", "")).casefold()
            if any(word in name for word in words) and (task.get("predecessors") or []):
                return task
    return None


def _default_anchor_predecessor(baseline_tasks: list[dict[str, Any]]) -> str:
    """Id of the baseline task the first new task should follow."""

    if not baseline_tasks:
        return ""
    gate = _gate_task(baseline_tasks)
    if gate is not None:
        return str(gate["predecessors"][0])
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
