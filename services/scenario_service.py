"""Load schedule files and assemble a scenario without touching the baseline rows."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pandas as pd

from services.errors import ScheduleValidationError

REQUIRED_COLUMNS = ("task_id", "task_name", "duration_days", "predecessors", "owner", "status")


def load_schedule_file(filename: str, payload: bytes) -> list[dict]:
    """Read CSV or XLSX into task dictionaries. Invalid shapes raise before any calculation."""

    suffix = Path(filename).suffix.lower()
    if suffix not in {".csv", ".xlsx"}:
        raise ScheduleValidationError(["Upload a CSV or XLSX schedule."])
    if not payload:
        raise ScheduleValidationError(["The schedule file is empty."])
    try:
        if suffix == ".csv":
            frame = pd.read_csv(BytesIO(payload))
        else:
            frame = pd.read_excel(BytesIO(payload))
    except Exception as exc:
        raise ScheduleValidationError([f"The schedule file could not be read: {exc.__class__.__name__}."]) from exc
    missing = [column for column in REQUIRED_COLUMNS if column not in frame.columns]
    if missing:
        raise ScheduleValidationError([f"The schedule is missing columns: {', '.join(missing)}."])
    tasks: list[dict] = []
    for row in frame.to_dict(orient="records"):
        task_id = _text(row.get("task_id"))
        if not task_id:
            continue
        tasks.append(
            {
                "task_id": task_id,
                "task_name": _text(row.get("task_name")),
                "duration_days": _duration(row.get("duration_days")),
                "predecessors": _predecessors(row.get("predecessors")),
                "owner": _text(row.get("owner")),
                "status": _text(row.get("status")),
            }
        )
    if not tasks:
        raise ScheduleValidationError(["The schedule file has no task rows."])
    return tasks


def schedule_template_csv() -> str:
    """Return the bundled sample schedule so the schedule page can offer it as a download."""

    path = Path(__file__).resolve().parent.parent / "data" / "sample_project.csv"
    return path.read_text(encoding="utf-8")


def assemble_scenario_tasks(
    baseline_tasks: list[dict],
    proposed_tasks: list[dict],
    predecessor_overrides: dict[str, list[str]] | None = None,
) -> list[dict]:
    """Copy baseline tasks, apply explicit predecessor edits, and append proposed tasks.

    The input lists are not mutated. Baseline rows in the database are not written here.
    """

    overrides = predecessor_overrides or {}
    assembled: list[dict] = []
    for task in baseline_tasks:
        task_id = task["task_id"]
        predecessors = overrides[task_id] if task_id in overrides else task.get("predecessors", [])
        assembled.append(
            {
                "task_id": task_id,
                "task_name": task["task_name"],
                "duration_days": int(task["duration_days"]),
                "predecessors": list(predecessors),
                "owner": task.get("owner", ""),
                "status": task.get("status", ""),
                "task_type": "BASELINE",
            }
        )
    for task in proposed_tasks:
        assembled.append(
            {
                "task_id": str(task["task_id"]).strip(),
                "task_name": str(task["task_name"]).strip(),
                "duration_days": int(task["duration_days"]),
                "predecessors": list(task.get("predecessors") or []),
                "owner": task.get("owner", ""),
                "status": task.get("status") or "Not Started",
                "task_type": "PROPOSED",
            }
        )
    return assembled


def _text(value: object) -> str:
    """Turn a spreadsheet cell into text. Blank and NaN cells become an empty string."""

    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return str(value).strip()


def _duration(value: object) -> int:
    """Read a whole-day duration. Missing cells become 0 and anything else invalid becomes -1 so validation can reject them."""

    if value is None or (isinstance(value, float) and pd.isna(value)) or isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    text = str(value).strip()
    if text.isdigit():
        return int(text)
    return -1


def _predecessors(value: object) -> list[str]:
    """Split a comma-separated predecessor cell. An empty cell means the task has no predecessors."""

    if value is None or (isinstance(value, float) and pd.isna(value)):
        return []
    return [part.strip() for part in str(value).split(",") if part.strip() and part.strip().lower() != "nan"]
