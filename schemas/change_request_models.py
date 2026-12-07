"""Change Request content produced by the model.

Effort, price, budget and promised dates are intentionally absent. The Project
Manager enters effort. Python assigns the id, status and timestamps.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TaskSize = Literal["SMALL", "MEDIUM", "LARGE"]


class ProposedDeliverable(BaseModel):
    """Additional deliverable suggested for a Change Request. No cost or date."""

    model_config = ConfigDict(extra="forbid")

    title: str
    description: str


class ProposedTask(BaseModel):
    """One implementation task with a relative size. Python turns the size into editable default days."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="Short action phrase for work specific to this request, such as 'Build filter component'.")
    size: TaskSize = Field(
        description=(
            "Relative size of this task: SMALL is a few hours to one day, MEDIUM is about two days, "
            "LARGE is about three days. A sizing hint only, not an estimate or a commitment."
        )
    )


class ChangeRequestContent(BaseModel):
    """Narrative content for a Change Request. Numbers that commit the company are forbidden."""

    model_config = ConfigDict(extra="forbid")

    request_title: str = Field(description="Short professional title for the change request.")
    analysis_explanation: str = Field(description="Why the request is or is not covered by the approved baseline.")
    proposed_additional_deliverables: list[ProposedDeliverable]
    proposed_tasks: list[ProposedTask] = Field(
        description=(
            "Two to four implementation tasks in delivery order, only for work this request adds. "
            "Do not repeat testing or deployment that the baseline plan already contains."
        )
    )
    client_communication_draft: str = Field(
        description="Draft the project manager will review. Do not state prices, budgets or guaranteed dates."
    )
    pm_review_notes: str = Field(description="Points the project manager should check before sending anything.")
