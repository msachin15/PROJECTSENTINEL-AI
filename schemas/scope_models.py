"""Structured scope and classification models.

These models are the application contract. Groq must fill them, and Pydantic
rejects anything that does not match. Every field is required so the generated
JSON Schema can be sent to Groq strict mode. Empty lists mean "none found".
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ScopeDeliverable(BaseModel):
    """One included deliverable, tied to a verbatim quotation and page."""

    model_config = ConfigDict(extra="forbid")

    deliverable_id: str = Field(description="Stable id such as D1.")
    title: str = Field(description="Short deliverable title taken from the document.")
    description: str = Field(description="What the deliverable includes, based only on the document.")
    source_page: int = Field(description="1-based page number that contains supporting_quote.")
    supporting_quote: str = Field(
        description="Verbatim contiguous excerpt from that page. Do not paraphrase."
    )


class Exclusion(BaseModel):
    """Work the agreement explicitly places outside the project."""

    model_config = ConfigDict(extra="forbid")

    exclusion_id: str = Field(description="Stable id such as E1.")
    description: str = Field(description="What is excluded, based only on the document.")
    source_page: int = Field(description="1-based page number that contains supporting_quote.")
    supporting_quote: str = Field(description="Verbatim contiguous excerpt from that page.")


class ProjectScope(BaseModel):
    """Structured baseline extracted from a Statement of Work."""

    model_config = ConfigDict(extra="forbid")

    project_name: str = Field(description="Project name as written in the document. Empty string if absent.")
    project_objectives: list[str] = Field(description="Objectives explicitly stated in the document.")
    included_deliverables: list[ScopeDeliverable]
    explicitly_excluded_items: list[Exclusion]
    assumptions: list[str]
    acceptance_criteria: list[str]
    project_constraints: list[str]
    change_control_terms: list[str]


class EvidenceRef(BaseModel):
    """A quotation the model uses to justify a classification."""

    model_config = ConfigDict(extra="forbid")

    quote: str = Field(description="Verbatim excerpt from the source document or approved baseline.")
    source_page: int = Field(description="1-based page number. Use 0 only when the quote is baseline text without a page.")
    relevance: str = Field(description="Why this excerpt matters to the classification.")


ClassificationLabel = Literal["IN_SCOPE", "OUT_OF_SCOPE", "AMBIGUOUS"]


class ScopeClassification(BaseModel):
    """Result of comparing one client request with an approved baseline."""

    model_config = ConfigDict(extra="forbid")

    classification: ClassificationLabel
    reason: str = Field(description="Plain-language explanation. Do not invent a confidence percentage.")
    matched_deliverables: list[str] = Field(description="Deliverable ids or titles that cover the request.")
    supporting_evidence: list[EvidenceRef]
    contradictory_evidence: list[EvidenceRef] = Field(
        description="Excerpts that conflict with the request, such as an explicit exclusion."
    )
    missing_information: list[str]
    clarification_questions: list[str]
    recommended_action: str
