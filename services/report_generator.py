"""Excel reports. Figures in an impact workbook come from saved scheduler output."""

from __future__ import annotations

import re
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

_HEADER_FILL = PatternFill("solid", fgColor="0F6CBD")
_HEADER_FONT = Font(color="FFFFFF", bold=True)
_COMMERCIAL = re.compile(
    r"(?i)(\$\s?\d|\b\d[\d,]*\s*(usd|eur|gbp|inr)\b|\bfixed price\b|\bbudget of\b|"
    r"\bguaranteed\b.{0,30}\b(date|delivery)\b)"
)


def strip_commercial_claims(text: str) -> tuple[str, bool]:
    """Drop paragraphs where the model invented a price or a guaranteed date."""

    kept: list[str] = []
    removed = False
    for paragraph in text.split("\n"):
        if _COMMERCIAL.search(paragraph):
            removed = True
            continue
        kept.append(paragraph)
    cleaned = "\n".join(kept).strip()
    if removed:
        cleaned += (
            "\n\nA paragraph that mentioned a price, budget, or guaranteed date was removed. "
            "The project manager must supply commercial terms."
        )
    return cleaned, removed


def change_request_workbook(project: dict[str, Any], change: dict[str, Any]) -> bytes:
    """Build a one-sheet workbook the project manager can download. It does not email anyone."""

    analysis = change["analysis"]
    rows = [
        ["ProjectSentinel AI — Change Request"],
        ["Source", analysis.get("source", "")],
        ["Project", project["project_name"]],
        ["Client", project["client_name"]],
        ["Change request", change["cr_id"]],
        ["Title", change["request_title"]],
        ["Status", change["approval_status"]],
        ["Classification", change["classification"]],
        ["Created", change["created_at"]],
        [],
        ["Client request"],
        [change["request_description"]],
        [],
        ["Analysis"],
        [analysis.get("analysis_explanation", "")],
        [],
        ["Estimated effort entered by the project manager"],
        [change["estimated_effort"] or "Not entered"],
        [],
        ["Proposed deliverables"],
    ]
    for item in analysis.get("proposed_deliverables", []):
        rows.append([item.get("title", ""), item.get("description", "")])
    rows.extend([[], ["Client communication draft (review before use)"], [analysis.get("communication_draft", "")]])
    rows.extend([[], ["Project manager notes"], [analysis.get("pm_review_notes", "")]])
    return _workbook({"Change Request": rows})


def impact_workbook(project: dict[str, Any], change: dict[str, Any], impact: dict[str, Any]) -> bytes:
    """Build the impact workbook from a saved run. Durations are the stored scheduler figures."""

    report = impact["impact_report"]
    original = impact["original_schedule"]
    proposed = impact["proposed_schedule"]
    summary = [
        ["ProjectSentinel AI — Impact analysis"],
        ["Analysis source", report.get("mitigation_source", "")],
        ["Project", project["project_name"]],
        ["Client", project["client_name"]],
        ["Change request", change["cr_id"]],
        ["Request", change["request_title"]],
        ["Classification", change["classification"]],
        ["Original duration (working days)", impact["original_duration"]],
        ["Proposed duration (working days)", impact["proposed_duration"]],
        ["Working-day difference", impact["duration_difference"]],
        ["Original completion", report.get("original_completion", "")],
        ["Proposed completion", report.get("proposed_completion", "")],
        ["Holiday limitation", original.get("holiday_note", "")],
        ["Project manager decision", report.get("pm_decision", "")],
        [],
        ["Original critical paths"],
    ]
    for path in report.get("original_critical_paths", []):
        summary.append([" -> ".join(path)])
    summary.append([])
    summary.append(["Proposed critical paths"])
    for path in report.get("proposed_critical_paths", []):
        summary.append([" -> ".join(path)])
    summary.extend([[], ["Mitigation summary"], [report.get("mitigation_summary", "")]])
    for option in report.get("mitigation_options", []):
        summary.extend(
            [
                [],
                [option.get("title", "")],
                ["Description", option.get("description", "")],
                ["Reason", option.get("reason", "")],
                ["Potential benefit", option.get("potential_benefit", "")],
                ["Preconditions", "; ".join(option.get("preconditions", []))],
                ["Trade-offs", "; ".join(option.get("trade_offs", []))],
                ["Risks", "; ".join(option.get("risks", []))],
            ]
        )
    summary.extend([[], ["Assumptions"]])
    for item in report.get("assumptions", []):
        summary.append([item])
    summary.append(["Limitations"])
    for item in report.get("limitations", []):
        summary.append([item])
    return _workbook(
        {
            "Summary": summary,
            "Original schedule": _schedule_rows(original),
            "Proposed schedule": _schedule_rows(proposed),
            "Affected tasks": _affected_rows(report),
        }
    )


def _schedule_rows(schedule: dict[str, Any]) -> list[list[Any]]:
    """One row per calculated task, including float and whether the task is critical."""

    rows: list[list[Any]] = [[
        "task_id",
        "task_name",
        "duration_days",
        "predecessors",
        "owner",
        "status",
        "earliest_start",
        "earliest_finish",
        "latest_start",
        "latest_finish",
        "total_float",
        "critical",
        "start_date",
        "finish_date",
    ]]
    for task in schedule.get("tasks", []):
        rows.append([
            task["task_id"],
            task["task_name"],
            task["duration_days"],
            ", ".join(task.get("predecessors", [])),
            task.get("owner", ""),
            task.get("status", ""),
            task["earliest_start"],
            task["earliest_finish"],
            task["latest_start"],
            task["latest_finish"],
            task["total_float"],
            "Yes" if task["is_critical"] else "No",
            task["start_date"],
            task["finish_date"],
        ])
    return rows


def _affected_rows(report: dict[str, Any]) -> list[list[Any]]:
    """Rows for tasks that were added, removed, or moved between the baseline and the scenario."""

    rows: list[list[Any]] = [[
        "task_id",
        "task_name",
        "change",
        "original_start",
        "original_finish",
        "proposed_start",
        "proposed_finish",
        "original_float",
        "proposed_float",
    ]]
    for item in report.get("changed_tasks", []):
        rows.append([
            item.get("task_id", ""),
            item.get("task_name", ""),
            item.get("change_type", ""),
            item.get("original_start", ""),
            item.get("original_finish", ""),
            item.get("proposed_start", ""),
            item.get("proposed_finish", ""),
            item.get("original_float", ""),
            item.get("proposed_float", ""),
        ])
    return rows


def _workbook(sheets: dict[str, list[list[Any]]]) -> bytes:
    """Write named sheets and return the xlsx bytes. Sheet titles are capped at Excel's 31-character limit."""

    workbook = Workbook()
    first = True
    for name, rows in sheets.items():
        sheet = workbook.active if first else workbook.create_sheet()
        first = False
        sheet.title = name[:31]
        for row in rows:
            sheet.append(list(row))
        _style(sheet)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _style(sheet) -> None:
    """Colour the header row and widen columns so wrapped text stays readable."""

    if sheet.max_row < 1:
        return
    for cell in sheet[1]:
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    for column in sheet.columns:
        letter = get_column_letter(column[0].column)
        width = 14
        for cell in column:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            width = max(width, min(56, len(str(cell.value or "")) + 2))
        sheet.column_dimensions[letter].width = width
