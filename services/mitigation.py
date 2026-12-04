"""Remove schedule numbers that the model was not given.

Python passes an allow-list built from the scheduler output. A sentence that
claims a saving in days is dropped even when that integer also happens to be a
task duration.
"""

from __future__ import annotations

import re

from schemas.schedule_models import MitigationResult, ScheduleComparison, ScheduleResult

_DAY_NUMBER = re.compile(r"\b(\d+)\s*(?:working\s+)?days?\b", re.IGNORECASE)
_SAVING = re.compile(
    r"\b(save|saves|saving|reduce|reduces|reduction|shorten|shortens|recover|recovers)\b",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def allowed_day_numbers(
    original: ScheduleResult,
    proposed: ScheduleResult,
    comparison: ScheduleComparison,
) -> set[int]:
    """Every day count the model is allowed to repeat: durations, offsets, float, and the project difference."""

    numbers = {
        comparison.original_duration,
        comparison.proposed_duration,
        comparison.working_day_difference,
        abs(comparison.working_day_difference),
        0,
    }
    for schedule in (original, proposed):
        for task in schedule.tasks:
            numbers.update(
                {
                    task.duration_days,
                    task.earliest_start,
                    task.earliest_finish,
                    task.latest_start,
                    task.latest_finish,
                    task.total_float,
                }
            )
    return numbers


def sanitize_mitigation(result: MitigationResult, allowed: set[int]) -> tuple[MitigationResult, list[str]]:
    """Remove sentences that claim a day saving, and rewrite any other day count the scheduler did not produce."""

    notes: list[str] = []

    def clean(text: str) -> str:
        """Keep a sentence unless it both talks about a saving and names a number of days."""

        kept: list[str] = []
        for sentence in _SENTENCE.split(text.strip()):
            if not sentence:
                continue
            if _SAVING.search(sentence) and _DAY_NUMBER.search(sentence):
                notes.append("Removed a sentence that claimed a numeric schedule reduction.")
                continue
            rewritten, removed = _replace_unknown_days(sentence, allowed)
            if removed:
                notes.append("Removed a day count that was not in the calculated schedule.")
            kept.append(rewritten)
        return " ".join(kept).strip()

    options = []
    for option in result.options:
        options.append(
            option.model_copy(
                update={
                    "title": clean(option.title) or option.title,
                    "description": clean(option.description),
                    "reason": clean(option.reason),
                    "preconditions": [clean(item) for item in option.preconditions if clean(item)],
                    "potential_benefit": clean(option.potential_benefit),
                    "trade_offs": [clean(item) for item in option.trade_offs if clean(item)],
                    "risks": [clean(item) for item in option.risks if clean(item)],
                }
            )
        )
    limitations = list(result.limitations)
    if notes:
        limitations.append("At least one model sentence was removed because it introduced an unsupported day count.")
    cleaned = result.model_copy(
        update={
            "summary": clean(result.summary),
            "options": options,
            "assumptions": [clean(item) for item in result.assumptions if clean(item)],
            "limitations": limitations,
        }
    )
    return cleaned, notes


def _replace_unknown_days(sentence: str, allowed: set[int]) -> tuple[str, bool]:
    """Swap a day count that is not in the allow-list for a phrase that does not invent a number."""

    removed = False

    def replace(match: re.Match[str]) -> str:
        nonlocal removed
        number = int(match.group(1))
        if number in allowed:
            return match.group(0)
        removed = True
        return "a duration the scheduler must recalculate"

    return _DAY_NUMBER.sub(replace, sentence), removed
