"""CascadeGuard coordinates scenarios and impact reports.

The schedule mathematics live in the schedule engine. This agent loads data,
keeps the approved baseline unchanged, asks Groq only for qualitative advice,
and stores the result.
"""

from __future__ import annotations

import copy
from typing import Any

from database.repository import Repository
from schemas.schedule_models import (
    FloatChange,
    MitigationResult,
    ScheduleComparison,
    ScheduleResult,
    TaskDateChange,
)
from services import demo_engine
from services.errors import AppError, ScheduleValidationError
from services.llm_client import GroqLLMClient, read_prompt
from services.mitigation import allowed_day_numbers, sanitize_mitigation
from services.scenario_service import assemble_scenario_tasks, load_schedule_file
from services.schedule_engine import (
    HOLIDAY_NOTE,
    ancestors_of,
    build_dependency_graph,
    calculate_schedule,
    descendants_of,
    topological_order,
    validate_tasks,
)

_MILESTONE_WORDS = ("milestone", "uat", "deploy", "go-live", "acceptance")


class CascadeGuardAgent:
    """Workflow coordinator for dependency and impact analysis."""

    def __init__(
        self,
        repository: Repository,
        llm: GroqLLMClient | None = None,
        demo: bool = False,
        use_fallback: bool = False,
    ) -> None:
        self.repository = repository
        self.llm = llm
        # Demo mode skips Groq and uses the deterministic engine instead.
        self.demo = demo
        # When set, the next live call uses the fallback model rather than the primary one.
        self.use_fallback = use_fallback

    def load_project_schedule(self, filename: str, payload: bytes) -> list[dict[str, Any]]:
        """Read a CSV or XLSX schedule and reject it before anything is saved if the graph is invalid."""

        tasks = load_schedule_file(filename, payload)
        self.validate_dependencies(tasks)
        return tasks

    def validate_dependencies(self, tasks: list[dict[str, Any]]) -> list[str]:
        """Raise when ids, durations, missing predecessors, self-links, or cycles make the schedule unsafe."""

        errors = validate_tasks(tasks)
        if errors:
            raise ScheduleValidationError(errors)
        return []

    def build_dependency_graph(self, tasks: list[dict[str, Any]]):
        """Return a NetworkX graph. An edge means the predecessor must finish before the successor starts."""

        self.validate_dependencies(tasks)
        return build_dependency_graph(tasks)

    def calculate_schedule(self, tasks: list[dict[str, Any]], project_start: str) -> ScheduleResult:
        """Run the critical-path calculation. Dates come from the schedule engine, not from the model."""

        return calculate_schedule(tasks, project_start)

    def calculate_critical_path(self, schedule: ScheduleResult) -> list[list[str]]:
        """Return the critical paths already stored on a calculated schedule."""

        return schedule.critical_paths

    def save_baseline_schedule(self, project_id: str, tasks: list[dict[str, Any]], project_start: str) -> ScheduleResult:
        """Validate, calculate, and replace the project's baseline tasks.

        Later scenarios copy these rows. They do not rewrite them.
        """

        self.validate_dependencies(tasks)
        schedule = self.calculate_schedule(tasks, project_start)
        try:
            self.repository.replace_tasks(project_id, tasks)
        except ValueError as exc:
            raise AppError(str(exc)) from exc
        self.repository.update_project_start(project_id, project_start)
        return schedule

    def create_scenario(
        self,
        project_id: str,
        cr_id: str,
        scenario_name: str,
        proposed_tasks: list[dict[str, Any]],
        predecessor_overrides: dict[str, list[str]] | None = None,
    ) -> dict[str, Any]:
        """Copy the baseline, append proposed tasks, and store that copy as a scenario.

        The in-memory baseline is snapshotted first so a bug that mutates it can be caught
        before the scenario is saved.
        """

        baseline = self.repository.list_tasks(project_id)
        if not baseline:
            raise AppError("Save a baseline schedule before creating a scenario.")
        change = self.repository.get_change_request(cr_id)
        if change is None or change["project_id"] != project_id:
            raise AppError("Select a Change Request that belongs to this project.")
        if not change["estimated_effort"].strip() and not proposed_tasks:
            raise AppError("Enter proposed tasks with durations, or record an effort estimate on the Change Request.")
        original_snapshot = copy.deepcopy(baseline)
        assembled = assemble_scenario_tasks(baseline, proposed_tasks, predecessor_overrides)
        self.validate_dependencies(assembled)
        if baseline != original_snapshot:
            raise AppError("Scenario assembly tried to change the baseline in memory. The simulation was stopped.")
        scenario_id = self.repository.create_scenario(project_id, cr_id, scenario_name)
        self.repository.replace_scenario_tasks(scenario_id, assembled)
        return {"scenario_id": scenario_id, "tasks": assembled}

    def simulate_change(self, project_id: str, scenario_id: str) -> dict[str, Any]:
        """Calculate both schedules, store the impact, and leave the baseline task rows unchanged."""

        project = self.repository.get_project(project_id)
        scenario = self.repository.get_scenario(scenario_id)
        if project is None or scenario is None or scenario["project_id"] != project_id:
            raise AppError("The scenario could not be found for this project.")
        if not project.get("project_start_date"):
            raise AppError("Set a project start date on the schedule page before simulating.")
        # Snapshot the saved tasks so we can prove the simulation did not rewrite the baseline.
        before = copy.deepcopy(self.repository.list_tasks(project_id))
        proposed_tasks = self.repository.list_scenario_tasks(scenario_id)
        original_schedule = self.calculate_schedule(before, project["project_start_date"])
        proposed_schedule = self.calculate_schedule(proposed_tasks, project["project_start_date"])
        comparison = self.compare_schedules(original_schedule, proposed_schedule)
        mitigation, mitigation_source, mitigation_notes = self.generate_mitigation_recommendations(
            comparison, original_schedule, proposed_schedule
        )
        # Stop if the baseline rows changed while the scenario was being calculated.
        after = self.repository.list_tasks(project_id)
        if after != before:
            raise AppError("The simulation changed the saved baseline. Review the database before continuing.")
        report = self.generate_impact_report(
            project=project,
            scenario=scenario,
            comparison=comparison,
            mitigation=mitigation,
            mitigation_source=mitigation_source,
            mitigation_notes=mitigation_notes,
        )
        impact_id = self.repository.save_impact(
            scenario_id,
            original_schedule.model_dump(),
            proposed_schedule.model_dump(),
            report,
        )
        self.repository.mark_scenario_simulated(scenario_id)
        # A draft that has now been simulated moves forward. Approved and rejected records stay as they are.
        change = self.repository.get_change_request(scenario["cr_id"])
        if change and change["approval_status"] in {"DRAFT", "UNDER_REVIEW"}:
            self.repository.update_change_request_status(scenario["cr_id"], "IMPACT_ANALYSED")
        report["impact_id"] = impact_id
        report["original_schedule"] = original_schedule
        report["proposed_schedule"] = proposed_schedule
        return report

    def compare_schedules(self, original: ScheduleResult, proposed: ScheduleResult) -> ScheduleComparison:
        """Diff two calculated schedules into added, removed, and rescheduled tasks.

        Float is recorded for every task, including ones whose dates did not move, so the
        report can show slack that appeared or disappeared.
        """

        original_map = {task.task_id: task for task in original.tasks}
        proposed_map = {task.task_id: task for task in proposed.tasks}
        changed: list[TaskDateChange] = []
        floats: list[FloatChange] = []
        for task_id in list(dict.fromkeys([*original_map, *proposed_map])):
            old = original_map.get(task_id)
            new = proposed_map.get(task_id)
            floats.append(
                FloatChange(
                    task_id=task_id,
                    task_name=(new or old).task_name,
                    original_float=None if old is None else old.total_float,
                    proposed_float=None if new is None else new.total_float,
                )
            )
            if old and new:
                moved = (
                    old.start_date != new.start_date
                    or old.finish_date != new.finish_date
                    or old.predecessors != new.predecessors
                )
                if moved:
                    changed.append(
                        TaskDateChange(
                            task_id=task_id,
                            task_name=new.task_name,
                            change_type="rescheduled",
                            original_start=old.start_date,
                            original_finish=old.finish_date,
                            proposed_start=new.start_date,
                            proposed_finish=new.finish_date,
                            original_float=old.total_float,
                            proposed_float=new.total_float,
                        )
                    )
            elif new is not None:
                changed.append(
                    TaskDateChange(
                        task_id=task_id,
                        task_name=new.task_name,
                        change_type="added",
                        original_start="",
                        original_finish="",
                        proposed_start=new.start_date,
                        proposed_finish=new.finish_date,
                        original_float=None,
                        proposed_float=new.total_float,
                    )
                )
            elif old is not None:
                changed.append(
                    TaskDateChange(
                        task_id=task_id,
                        task_name=old.task_name,
                        change_type="removed",
                        original_start=old.start_date,
                        original_finish=old.finish_date,
                        proposed_start="",
                        proposed_finish="",
                        original_float=old.total_float,
                        proposed_float=None,
                    )
                )
        # Critical-path membership is compared by task id, not by path order.
        newly = [task_id for task_id in proposed.critical_tasks if task_id not in set(original.critical_tasks)]
        no_longer = [task_id for task_id in original.critical_tasks if task_id not in set(proposed.critical_tasks)]
        milestones = []
        for item in changed:
            task = proposed_map.get(item.task_id) or original_map.get(item.task_id)
            name = item.task_name.casefold()
            # A task with no successors is the end of a path, so a date move on it is treated as a milestone.
            terminal = bool(task and not task.successors)
            if terminal or any(word in name for word in _MILESTONE_WORDS):
                milestones.append(f"{item.task_id} {item.task_name}")
        return ScheduleComparison(
            original_duration=original.project_duration_days,
            proposed_duration=proposed.project_duration_days,
            original_completion=original.completion_date,
            proposed_completion=proposed.completion_date,
            working_day_difference=proposed.project_duration_days - original.project_duration_days,
            changed_tasks=changed,
            affected_milestones=milestones,
            newly_critical_tasks=newly,
            tasks_no_longer_critical=no_longer,
            original_critical_paths=original.critical_paths,
            proposed_critical_paths=proposed.critical_paths,
            float_changes=floats,
        )

    def generate_mitigation_recommendations(
        self,
        comparison: ScheduleComparison,
        original: ScheduleResult,
        proposed: ScheduleResult,
    ) -> tuple[MitigationResult, str, list[str]]:
        """Ask for qualitative options, then drop any day-saving claim the scheduler did not produce.

        Returns the cleaned advice, a source label (``demo`` or ``groq``), and notes about removed sentences.
        """

        if self.demo:
            return demo_engine.mitigation_from_comparison(comparison), "demo", []
        messages = [
            {"role": "system", "content": read_prompt("mitigation_prompt.txt")},
            {
                "role": "user",
                "content": (
                    "Calculated schedule summary. Use these figures only.\n\n"
                    f"{comparison.model_dump_json(indent=2)}\n\n"
                    f"Holiday rule: {HOLIDAY_NOTE}"
                ),
            },
        ]
        result, _usage = self._client().complete_structured(messages, MitigationResult, "mitigation_result")
        cleaned, notes = sanitize_mitigation(result, allowed_day_numbers(original, proposed, comparison))
        return cleaned, "groq", notes

    def generate_impact_report(
        self,
        project: dict[str, Any],
        scenario: dict[str, Any],
        comparison: ScheduleComparison,
        mitigation: MitigationResult,
        mitigation_source: str,
        mitigation_notes: list[str],
    ) -> dict[str, Any]:
        """Flatten the comparison and mitigation into the dictionary stored with the impact run."""

        return {
            "project_id": project["project_id"],
            "project_name": project["project_name"],
            "client_name": project["client_name"],
            "scenario_id": scenario["scenario_id"],
            "cr_id": scenario["cr_id"],
            "original_duration": comparison.original_duration,
            "proposed_duration": comparison.proposed_duration,
            "working_day_difference": comparison.working_day_difference,
            "original_completion": comparison.original_completion,
            "proposed_completion": comparison.proposed_completion,
            "changed_tasks": [item.model_dump() for item in comparison.changed_tasks],
            "affected_milestones": comparison.affected_milestones,
            "newly_critical_tasks": comparison.newly_critical_tasks,
            "tasks_no_longer_critical": comparison.tasks_no_longer_critical,
            "original_critical_paths": comparison.original_critical_paths,
            "proposed_critical_paths": comparison.proposed_critical_paths,
            "float_changes": [item.model_dump() for item in comparison.float_changes],
            "mitigation_summary": mitigation.summary,
            "mitigation_options": [item.model_dump() for item in mitigation.options],
            "mitigation_source": mitigation_source,
            "mitigation_notes": mitigation_notes,
            "assumptions": mitigation.assumptions,
            "limitations": mitigation.limitations + [HOLIDAY_NOTE],
            "pm_decision": "",
        }

    def ancestors(self, tasks: list[dict[str, Any]], task_id: str) -> list[str]:
        """Return task ids that must finish before this task, including indirect predecessors."""

        return ancestors_of(tasks, task_id)

    def descendants(self, tasks: list[dict[str, Any]], task_id: str) -> list[str]:
        """Return task ids that wait on this task, including tasks further downstream."""

        return descendants_of(tasks, task_id)

    def ordered_tasks(self, tasks: list[dict[str, Any]]) -> list[str]:
        """Return task ids so every predecessor appears before the task that depends on it."""

        return topological_order(tasks)

    def _client(self) -> GroqLLMClient:
        """Reuse a Groq client, or build one for the primary or fallback model.

        Demo mode never reaches this. The fallback is used only when the sidebar switch is on,
        and only when it names a different model.
        """

        if self.llm is not None:
            return self.llm
        from config import get_settings
        from services.errors import ModelUnavailableError

        settings = get_settings()
        model = settings.groq_fallback_model if self.use_fallback else settings.groq_model
        if self.use_fallback and model == settings.groq_model:
            raise ModelUnavailableError(
                "The fallback model is the same as the primary model. Set GROQ_FALLBACK_MODEL to a different model id."
            )
        self.llm = GroqLLMClient(settings, model)
        return self.llm
