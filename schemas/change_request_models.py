"""Change Request content produced by the model.

Effort, price, budget and promised dates are intentionally absent. The Project
Manager enters effort. Python assigns the id, status and timestamps.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ProposedDeliverable(BaseModel):
    """Additional deliverable suggested for a Change Request. No cost or date."""

    model_config = ConfigDict(extra="forbid")

    title: str
    description: str


class ChangeRequestContent(BaseModel):
    """Narrative content for a Change Request. Numbers that commit the company are forbidden."""

    model_config = ConfigDict(extra="forbid")

    request_title: str = Field(description="Short professional title for the change request.")
    analysis_explanation: str = Field(description="Why the request is or is not covered by the approved baseline.")
    proposed_additional_deliverables: list[ProposedDeliverable]
    proposed_task_names: list[str] = Field(
        description="Names of possible implementation tasks. Do not include durations, costs or dates."
    )
    client_communication_draft: str = Field(
        description="Draft the project manager will review. Do not state prices, budgets or guaranteed dates."
    )
    pm_review_notes: str = Field(description="Points the project manager should check before sending anything.")
