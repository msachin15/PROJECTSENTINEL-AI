"""Deterministic Critical Path Method tests."""

from __future__ import annotations

from datetime import date

import pytest

from services.errors import ScheduleValidationError
from services.schedule_engine import (
    align_to_working_day,
    calculate_schedule,
    topological_order,
    validate_tasks,
    working_day_at_offset,
)


def _task(task_id, name, duration, predecessors=None):
    """One task dictionary in the shape the schedule engine expects."""

    return {
        "task_id": task_id,
        "task_name": name,
        "duration_days": duration,
        "predecessors": predecessors or [],
        "owner": "Ari",
        "status": "Not Started",
    }


def _chain():
    """Six tasks in a single line, so the whole chain is critical."""

    return [
        _task("T1", "Project Discovery", 2),
        _task("T2", "Tenant Architecture", 3, ["T1"]),
        _task("T3", "SharePoint Configuration", 4, ["T2"]),
        _task("T4", "Document Migration", 5, ["T3"]),
        _task("T5", "User Acceptance Testing", 3, ["T4"]),
        _task("T6", "Production Deployment", 1, ["T5"]),
    ]


def test_sequential_schedule_and_working_days():
    """A straight chain sums durations and lands on the expected calendar dates."""

    schedule = calculate_schedule(_chain(), "2026-11-02")
    by_id = {task.task_id: task for task in schedule.tasks}
    assert schedule.project_duration_days == 18
    assert schedule.completion_date == "2026-11-25"
    assert schedule.exclusive_completion_date == "2026-11-26"
    assert by_id["T1"].earliest_start == 0
    assert by_id["T1"].earliest_finish == 2
    assert by_id["T1"].latest_start == 0
    assert by_id["T1"].latest_finish == 2
    assert by_id["T1"].total_float == 0
    assert by_id["T1"].start_date == "2026-11-02"
    assert by_id["T1"].finish_date == "2026-11-03"
    assert by_id["T6"].earliest_start == 17
    assert by_id["T6"].earliest_finish == 18
    assert by_id["T6"].finish_date == "2026-11-25"
    assert schedule.critical_paths == [["T1", "T2", "T3", "T4", "T5", "T6"]]
    assert topological_order(_chain()) == ["T1", "T2", "T3", "T4", "T5", "T6"]


def test_parallel_task_has_float_and_only_the_long_path_is_critical():
    """A shorter parallel task keeps slack, and only the longer path is critical."""

    tasks = [
        _task("A", "Long", 5),
        _task("B", "Short", 3),
        _task("C", "Join", 1, ["A", "B"]),
    ]
    schedule = calculate_schedule(tasks, "2026-11-02")
    by_id = {task.task_id: task for task in schedule.tasks}
    assert by_id["A"].earliest_finish == 5
    assert by_id["B"].earliest_finish == 3
    assert by_id["C"].earliest_start == 5
    assert by_id["C"].latest_finish == 6
    assert by_id["B"].latest_start == 2
    assert by_id["B"].total_float == 2
    assert by_id["B"].is_critical is False
    assert schedule.project_duration_days == 6
    assert schedule.critical_paths == [["A", "C"]]


def test_two_equal_paths_are_both_critical():
    """Two paths of the same length are both critical."""

    tasks = [
        _task("A", "Left", 3),
        _task("B", "Right", 3),
        _task("E", "Join", 1, ["A", "B"]),
    ]
    schedule = calculate_schedule(tasks, "2026-11-02")
    assert schedule.project_duration_days == 4
    assert sorted(schedule.critical_paths) == [["A", "E"], ["B", "E"]]


def test_multiple_terminal_tasks_use_the_longer_finish():
    """The project end follows the longer branch, and the shorter branch gets float."""

    tasks = [
        _task("A", "Start", 2),
        _task("B", "Short branch", 3, ["A"]),
        _task("C", "Long branch", 8, ["A"]),
    ]
    schedule = calculate_schedule(tasks, "2026-11-02")
    by_id = {task.task_id: task for task in schedule.tasks}
    assert schedule.project_duration_days == 10
    assert by_id["B"].total_float == 5
    assert by_id["C"].total_float == 0
    assert by_id["A"].latest_finish == 2
    assert schedule.critical_paths == [["A", "C"]]


def test_weekend_start_moves_to_monday():
    """A Saturday start is shifted to the next Monday, and the note says so."""

    schedule = calculate_schedule([_task("T1", "Only", 1)], "2026-11-07")
    assert schedule.aligned_start_date == "2026-11-09"
    assert "not a working day" in schedule.alignment_note
    assert schedule.tasks[0].start_date == "2026-11-09"
    assert schedule.tasks[0].finish_date == "2026-11-09"


def test_working_day_offset_skips_the_weekend():
    """Counting five working days from a Monday lands on the following Monday."""

    monday = date(2026, 11, 2)
    assert align_to_working_day(date(2026, 11, 7)) == date(2026, 11, 9)
    assert working_day_at_offset(monday, 5) == date(2026, 11, 9)


@pytest.mark.parametrize(
    "tasks, message",
    [
        ([_task("T1", "A", 1, ["T1"])], "itself"),
        ([_task("T1", "A", 2, ["T2"]), _task("T2", "B", 2, ["T1"])], "Circular"),
        ([_task("T1", "A", 2, ["T9"])], "missing predecessor"),
        ([_task("T1", "A", 2), _task("T1", "B", 2)], "Duplicate"),
        ([_task("T1", "A", 0)], "invalid duration"),
        ([_task("T1", "", 2)], "missing a task name"),
    ],
)
def test_invalid_schedules_are_rejected(tasks, message):
    """Self-links, cycles, missing predecessors, duplicates, and bad durations are refused."""

    with pytest.raises(ScheduleValidationError, match=message):
        calculate_schedule(tasks, "2026-11-02")


def test_missing_start_date_is_rejected():
    """Calculation needs a YYYY-MM-DD start date."""

    with pytest.raises(ScheduleValidationError, match="start date"):
        calculate_schedule([_task("T1", "A", 1)], "")


def test_validation_list_without_raising():
    """validate_tasks returns messages instead of raising, so callers can show every problem."""

    errors = validate_tasks([_task("T1", "A", 1, ["T1"])])
    assert errors
