"""Schedule and mitigation models.

Schedule dates and float are calculated in Python. The mitigation model is the
only part of this file that is sent to Groq, and it must not invent day savings.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class TaskInput(BaseModel):
    """One task supplied by a schedule file or the project manager."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    task_name: str
    duration_days: int
    predecessors: list[str] = Field(default_factory=list)
    owner: str = ""
    status: str = ""


class ScheduledTask(BaseModel):
    """Critical Path Method result for one task. Offsets are working days."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    task_name: str
    duration_days: int
    predecessors: list[str]
    successors: list[str]
    owner: str
    status: str
    earliest_start: int
    earliest_finish: int
    latest_start: int
    latest_finish: int
    total_float: int
    is_critical: bool
    start_date: str
    finish_date: str
    exclusive_finish_date: str


class ScheduleResult(BaseModel):
    """Calculated schedule. This object is produced by the schedule engine, never by the model."""

    model_config = ConfigDict(extra="forbid")

    project_start_date: str
    aligned_start_date: str
    alignment_note: str
    holiday_note: str
    project_duration_days: int
    completion_date: str
    exclusive_completion_date: str
    tasks: list[ScheduledTask]
    critical_paths: list[list[str]]
    critical_tasks: list[str]
    topological_order: list[str]


class TaskDateChange(BaseModel):
    """One task that was added, removed, or moved between the baseline and a scenario."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    task_name: str
    change_type: str
    original_start: str
    original_finish: str
    proposed_start: str
    proposed_finish: str
    original_float: int | None = None
    proposed_float: int | None = None


class FloatChange(BaseModel):
    """Slack before and after the scenario. A missing side means the task exists in only one schedule."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    task_name: str
    original_float: int | None = None
    proposed_float: int | None = None


class ScheduleComparison(BaseModel):
    """Difference between an immutable baseline schedule and a proposed scenario."""

    model_config = ConfigDict(extra="forbid")

    original_duration: int
    proposed_duration: int
    original_completion: str
    proposed_completion: str
    working_day_difference: int
    changed_tasks: list[TaskDateChange]
    affected_milestones: list[str]
    newly_critical_tasks: list[str]
    tasks_no_longer_critical: list[str]
    original_critical_paths: list[list[str]]
    proposed_critical_paths: list[list[str]]
    float_changes: list[FloatChange]


class MitigationOption(BaseModel):
    """A qualitative option. It must not claim a calculated day saving."""

    model_config = ConfigDict(extra="forbid")

    title: str
    description: str
    reason: str
    preconditions: list[str]
    potential_benefit: str
    trade_offs: list[str]
    risks: list[str]


class MitigationResult(BaseModel):
    """Recommendations grounded only in the calculated schedule summary supplied by Python."""

    model_config = ConfigDict(extra="forbid")

    summary: str
    options: list[MitigationOption]
    assumptions: list[str]
    limitations: list[str]
