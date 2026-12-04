"""Critical Path Method and working-day calendar.

This module is deterministic. It does not call a language model. Durations are
planned working days supplied by the project manager. Task status is preserved
for display and is not treated as a percent-complete calculation.

Offset convention
-----------------
- Offset 0 is the project start, moved forward to Monday when the chosen date is a weekend.
- Earliest finish is an exclusive working-day offset: the first working-day slot after the task.
- The displayed finish date is the last working day the task occupies, which is offset EF - 1.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import networkx as nx

from schemas.schedule_models import ScheduledTask, ScheduleResult
from services.errors import ScheduleValidationError

HOLIDAY_NOTE = (
    "Public holidays are not excluded in this version. The calendar uses Monday to Friday working days only."
)


def parse_iso_date(value: str) -> date:
    """Parse YYYY-MM-DD. Any other shape is a schedule error the project manager can correct."""

    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError) as exc:
        raise ScheduleValidationError(["Enter a project start date in YYYY-MM-DD format."]) from exc


def is_working_day(day: date) -> bool:
    """Monday to Friday count. Saturday and Sunday do not."""

    return day.weekday() < 5


def align_to_working_day(day: date) -> date:
    """Move a weekend date forward to the next Monday. A weekday is returned unchanged."""

    current = day
    while not is_working_day(current):
        current += timedelta(days=1)
    return current


def working_day_at_offset(start: date, offset: int) -> date:
    """Return the calendar date of the working day at ``offset``. Offset 0 is the aligned start."""

    if offset < 0:
        raise ValueError("Working-day offset cannot be negative.")
    current = align_to_working_day(start)
    remaining = offset
    while remaining:
        current += timedelta(days=1)
        if is_working_day(current):
            remaining -= 1
    return current


def validate_tasks(tasks: list[dict]) -> list[str]:
    """Return human-readable errors. An empty list means the schedule can be calculated."""

    errors: list[str] = []
    if not tasks:
        return ["The schedule has no tasks."]
    seen: set[str] = set()
    ids: list[str] = []
    for task in tasks:
        task_id = str(task.get("task_id", "")).strip()
        name = str(task.get("task_name", "")).strip()
        if not task_id:
            errors.append("A task is missing a task id.")
            continue
        if task_id in seen:
            errors.append(f"Duplicate task id: {task_id}.")
        seen.add(task_id)
        ids.append(task_id)
        if not name:
            errors.append(f"{task_id} is missing a task name.")
        duration = task.get("duration_days")
        if not isinstance(duration, int) or isinstance(duration, bool) or duration < 1:
            errors.append(f"{task_id} has an invalid duration. Use a whole number of working days greater than zero.")
        predecessors = task.get("predecessors") or []
        if not isinstance(predecessors, list):
            errors.append(f"{task_id} has a malformed predecessor list.")
            continue
        for predecessor in predecessors:
            if predecessor == task_id:
                errors.append(f"{task_id} depends on itself.")
    known = set(ids)
    for task in tasks:
        task_id = str(task.get("task_id", "")).strip()
        for predecessor in task.get("predecessors") or []:
            if predecessor not in known:
                errors.append(f"{task_id} references missing predecessor {predecessor}.")
    if not errors:
        graph = build_dependency_graph(tasks)
        if not nx.is_directed_acyclic_graph(graph):
            cycles = list(nx.simple_cycles(graph))
            rendered = ", ".join(" -> ".join(cycle) for cycle in cycles[:3])
            errors.append(f"Circular dependency detected: {rendered}.")
    return errors


def build_dependency_graph(tasks: list[dict]) -> nx.DiGraph:
    """Directed edge predecessor -> successor. An edge means the predecessor must finish first."""

    graph = nx.DiGraph()
    for task in tasks:
        graph.add_node(task["task_id"], name=task.get("task_name", ""))
    for task in tasks:
        for predecessor in task.get("predecessors") or []:
            if graph.has_node(predecessor):
                graph.add_edge(predecessor, task["task_id"])
    return graph


def topological_order(tasks: list[dict]) -> list[str]:
    """Return task ids so every predecessor appears before the task that depends on it."""

    graph = build_dependency_graph(tasks)
    if not nx.is_directed_acyclic_graph(graph):
        raise ScheduleValidationError(validate_tasks(tasks) or ["Circular dependency detected."])
    return list(nx.topological_sort(graph))


def calculate_schedule(tasks: list[dict], project_start: str) -> ScheduleResult:
    """Forward pass, backward pass and critical paths for an acyclic task graph."""

    errors = validate_tasks(tasks)
    if errors:
        raise ScheduleValidationError(errors)
    start = parse_iso_date(project_start)
    aligned = align_to_working_day(start)
    note = ""
    # A Saturday or Sunday start is shifted, and the note tells the project manager what moved.
    if aligned != start:
        note = (
            f"The selected start date {start.isoformat()} is not a working day. "
            f"Calculations begin on {aligned.isoformat()}."
        )
    graph = build_dependency_graph(tasks)
    order = list(nx.topological_sort(graph))
    by_id = {task["task_id"]: task for task in tasks}
    # Forward pass: a task starts when its last predecessor finishes. Offset 0 is the project start.
    earliest_start: dict[str, int] = {}
    earliest_finish: dict[str, int] = {}
    for task_id in order:
        predecessors = list(graph.predecessors(task_id))
        earliest_start[task_id] = 0 if not predecessors else max(earliest_finish[item] for item in predecessors)
        earliest_finish[task_id] = earliest_start[task_id] + int(by_id[task_id]["duration_days"])
    project_duration = max(earliest_finish.values())
    # Backward pass: walk from the project end so float is how long a task can slip without moving the end date.
    latest_start: dict[str, int] = {}
    latest_finish: dict[str, int] = {}
    for task_id in reversed(order):
        successors = list(graph.successors(task_id))
        latest_finish[task_id] = project_duration if not successors else min(latest_start[item] for item in successors)
        latest_start[task_id] = latest_finish[task_id] - int(by_id[task_id]["duration_days"])
    scheduled: list[ScheduledTask] = []
    critical_ids: list[str] = []
    for task_id in order:
        task = by_id[task_id]
        total_float = latest_start[task_id] - earliest_start[task_id]
        # Zero float means the task sits on a critical path: any slip moves the project end.
        is_critical = total_float == 0
        if is_critical:
            critical_ids.append(task_id)
        # Earliest finish is exclusive, so the calendar date shown is the last working day the task occupies.
        finish_offset = earliest_finish[task_id] - 1
        scheduled.append(
            ScheduledTask(
                task_id=task_id,
                task_name=str(task["task_name"]),
                duration_days=int(task["duration_days"]),
                predecessors=list(task.get("predecessors") or []),
                successors=list(graph.successors(task_id)),
                owner=str(task.get("owner") or ""),
                status=str(task.get("status") or ""),
                earliest_start=earliest_start[task_id],
                earliest_finish=earliest_finish[task_id],
                latest_start=latest_start[task_id],
                latest_finish=latest_finish[task_id],
                total_float=total_float,
                is_critical=is_critical,
                start_date=working_day_at_offset(start, earliest_start[task_id]).isoformat(),
                finish_date=working_day_at_offset(start, finish_offset).isoformat(),
                exclusive_finish_date=working_day_at_offset(start, earliest_finish[task_id]).isoformat(),
            )
        )
    paths = _critical_paths(graph, {task.task_id: task for task in scheduled})
    completion_offset = project_duration - 1
    return ScheduleResult(
        project_start_date=start.isoformat(),
        aligned_start_date=aligned.isoformat(),
        alignment_note=note,
        holiday_note=HOLIDAY_NOTE,
        project_duration_days=project_duration,
        completion_date=working_day_at_offset(start, completion_offset).isoformat(),
        exclusive_completion_date=working_day_at_offset(start, project_duration).isoformat(),
        tasks=scheduled,
        critical_paths=paths,
        critical_tasks=critical_ids,
        topological_order=order,
    )


def _critical_paths(graph: nx.DiGraph, scheduled: dict[str, ScheduledTask]) -> list[list[str]]:
    """Follow driving edges only. A driving edge is one whose predecessor finish equals the successor start."""

    critical_ids = {task_id for task_id, task in scheduled.items() if task.total_float == 0}

    def driving_successors(task_id: str) -> list[str]:
        """Critical successors whose start equals this task's finish. Those edges define the path."""

        found: list[str] = []
        for successor in graph.successors(task_id):
            if successor not in critical_ids:
                continue
            if scheduled[task_id].earliest_finish == scheduled[successor].earliest_start:
                found.append(successor)
        return found

    # A critical path starts at a critical task whose predecessors are not driving it.
    sources = [
        node
        for node in graph.nodes
        if node in critical_ids
        and not any(
            predecessor in critical_ids
            and scheduled[predecessor].earliest_finish == scheduled[node].earliest_start
            for predecessor in graph.predecessors(node)
        )
    ]
    paths: list[list[str]] = []

    def walk(path: list[str]) -> None:
        # Cap the walk so a dense graph cannot return an unbounded list of paths.
        if len(paths) >= 30:
            return
        next_nodes = driving_successors(path[-1])
        if not next_nodes:
            paths.append(list(path))
            return
        for successor in next_nodes:
            if successor in path:
                continue
            path.append(successor)
            walk(path)
            path.pop()

    for source in sources:
        walk([source])
    return _unique_paths(paths)


def _unique_paths(paths: list[list[str]]) -> list[list[str]]:
    """Drop duplicate paths while keeping the order they were discovered."""

    unique: list[list[str]] = []
    seen: set[tuple[str, ...]] = set()
    for path in paths:
        key = tuple(path)
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


def ancestors_of(tasks: list[dict], task_id: str) -> list[str]:
    """Return every task that must finish before this one, including indirect predecessors."""

    graph = build_dependency_graph(tasks)
    if task_id not in graph:
        return []
    return sorted(nx.ancestors(graph, task_id))


def descendants_of(tasks: list[dict], task_id: str) -> list[str]:
    """Return every task that waits on this one, including tasks further downstream."""

    graph = build_dependency_graph(tasks)
    if task_id not in graph:
        return []
    return sorted(nx.descendants(graph, task_id))
