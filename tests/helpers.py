"""Shared test helpers: fixture file paths, a fake Groq client, and canned model payloads.

Tests never call Groq. The fake client validates each canned payload with the same
Pydantic model the live client uses, so a payload that drifts from the schema fails here.
"""

from __future__ import annotations

from pathlib import Path

import pymupdf

from services.document_parser import parse_upload
from services.llm_client import TokenUsage

FIXTURES = Path(__file__).resolve().parent / "fixtures"

POWER_BI = (
    "We also need a custom Power BI dashboard for employee attendance, integrated with our HR data. "
    "Please include this in the current SharePoint migration project and complete it before deployment."
)

_QUOTES = {
    "D1": "Migrate existing SharePoint document libraries from the Contoso Healthcare on-premises environment to SharePoint Online.",
    "D2": "Configure document permissions so that library access matches the approved Contoso security groups.",
    "D3": "Configure metadata columns required for the migrated document libraries.",
    "D4": "Preserve document version history for files included in the migration.",
    "D5": "Conduct User Acceptance Testing (UAT) of the migrated SharePoint environment.",
    "D6": "Deploy the migrated environment to the production tenant after UAT acceptance.",
}
_TITLES = {
    "D1": "Document library migration",
    "D2": "Document permissions",
    "D3": "Metadata columns",
    "D4": "Version history",
    "D5": "User Acceptance Testing",
    "D6": "Production deployment",
}
EXCLUSION_QUOTE = (
    "Business intelligence dashboards, Power BI reports, and integrations with human resources "
    "or attendance systems are excluded from this Statement of Work."
)
CHANGE_CONTROL_QUOTE = (
    "Any work that is not listed in the included deliverables, or that is listed as an exclusion, "
    "requires a written Change Request before it can be accepted."
)


def sow_path() -> Path:
    """Fictional Statement of Work with page markers."""

    return FIXTURES / "sow.txt"


def baseline_schedule_path() -> Path:
    """Six-task baseline schedule that totals 18 working days."""

    return FIXTURES / "baseline_schedule.csv"


def change_tasks_path() -> Path:
    """Two proposed tasks that lengthen the baseline by seven working days."""

    return FIXTURES / "change_tasks.csv"


def write_sow_pdf(target: Path) -> Path:
    """Write a text-based PDF of the fixture agreement so PDF parsing can be tested."""

    document = parse_upload(sow_path().name, sow_path().read_bytes(), 10 * 1024 * 1024)
    pdf = pymupdf.open()
    try:
        for page in document.pages:
            pdf_page = pdf.new_page()
            unused = pdf_page.insert_textbox(
                pymupdf.Rect(54, 54, 558, 788),
                page.text,
                fontsize=11,
                fontname="helv",
            )
            if unused < 0:
                raise RuntimeError(f"Fixture page {page.page_number} did not fit in the PDF page.")
        pdf.save(target)
    finally:
        pdf.close()
    return target


class FakeLLM:
    """Stand-in for Groq. It returns a fixed payload and counts how many times it was called."""

    def __init__(self, payload):
        """Store either a dict or a function that builds the next response."""

        self.payload = payload
        self.calls = 0
        self.model = "fake"

    def complete_structured(self, messages, response_model, schema_name):
        """Validate the canned payload with the same Pydantic model the live client uses."""

        self.calls += 1
        data = self.payload(messages, response_model) if callable(self.payload) else self.payload
        return response_model.model_validate(data), TokenUsage(12, 8, 20, "fake")


def routed_llm(**payloads) -> FakeLLM:
    """A fake client that answers each schema with its own payload.

    Keys are the Pydantic model names: ``ProjectScope``, ``ScopeClassification``,
    ``ChangeRequestContent`` and ``MitigationResult``. A value may be a dict or a function
    that receives the messages and returns a dict.
    """

    def respond(messages, response_model):
        value = payloads[response_model.__name__]
        return value(messages) if callable(value) else value

    return FakeLLM(respond)


def request_text(messages) -> str:
    """The client request inside a comparison prompt, without the baseline or document blocks."""

    content = messages[-1]["content"]
    start = content.index("<client_request>") + len("<client_request>")
    return content[start : content.index("</client_request>")].strip()


def sample_scope_payload() -> dict:
    """Scope extraction result for the fixture agreement, with quotations on the correct pages."""

    return {
        "project_name": "SharePoint Online Migration",
        "project_objectives": [
            "Migrate SharePoint document libraries to SharePoint Online.",
            "Preserve document version history.",
        ],
        "included_deliverables": [
            {
                "deliverable_id": key,
                "title": _TITLES[key],
                "description": _QUOTES[key],
                "source_page": 2,
                "supporting_quote": _QUOTES[key],
            }
            for key in _QUOTES
        ],
        "explicitly_excluded_items": [
            {
                "exclusion_id": "E1",
                "description": "Business intelligence dashboards, Power BI reports, and HR or attendance integrations.",
                "source_page": 3,
                "supporting_quote": EXCLUSION_QUOTE,
            }
        ],
        "assumptions": ["Contoso Healthcare will provide repository access and a test tenant."],
        "acceptance_criteria": ["UAT is completed and accepted before production deployment."],
        "project_constraints": ["Delivery uses Monday to Friday working days."],
        "change_control_terms": [CHANGE_CONTROL_QUOTE],
    }


def out_of_scope_payload() -> dict:
    """Classification for the Power BI request, citing the real exclusion on page 3."""

    return {
        "classification": "OUT_OF_SCOPE",
        "reason": "The agreement explicitly excludes Power BI dashboards and attendance integrations.",
        "matched_deliverables": [],
        "supporting_evidence": [],
        "contradictory_evidence": [
            {"quote": EXCLUSION_QUOTE, "source_page": 3, "relevance": "Explicit exclusion"}
        ],
        "missing_information": [],
        "clarification_questions": [],
        "recommended_action": "Raise a formal Change Request.",
    }


def in_scope_payload() -> dict:
    """Classification for a version-history request, citing deliverable D4 on page 2."""

    return {
        "classification": "IN_SCOPE",
        "reason": "Deliverable D4 already covers version history.",
        "matched_deliverables": ["D4"],
        "supporting_evidence": [
            {"quote": _QUOTES["D4"], "source_page": 2, "relevance": "Deliverable D4"}
        ],
        "contradictory_evidence": [],
        "missing_information": [],
        "clarification_questions": [],
        "recommended_action": "Track it inside the existing scope.",
    }


def ambiguous_payload() -> dict:
    """Classification for a request that names no deliverable and no exclusion."""

    return {
        "classification": "AMBIGUOUS",
        "reason": "The request does not name a deliverable or an exclusion.",
        "matched_deliverables": [],
        "supporting_evidence": [],
        "contradictory_evidence": [],
        "missing_information": ["Which part of the solution should change?"],
        "clarification_questions": ["What outcome does the client expect from this improvement?"],
        "recommended_action": "Ask the client to clarify before any work starts.",
    }


def change_control_payload() -> dict:
    """Out-of-scope result that rests on the change-control clause, with no named exclusion."""

    return {
        "classification": "OUT_OF_SCOPE",
        "reason": "The work is not listed, and the agreement requires a Change Request for unlisted work.",
        "matched_deliverables": [],
        "supporting_evidence": [
            {"quote": CHANGE_CONTROL_QUOTE, "source_page": 4, "relevance": "Change-control clause"}
        ],
        "contradictory_evidence": [],
        "missing_information": [],
        "clarification_questions": [],
        "recommended_action": "Raise a formal Change Request.",
    }


def classify_by_request(messages) -> dict:
    """Pick a canned classification from the client's own words, like a model reading the request."""

    text = request_text(messages).casefold()
    if "power bi" in text:
        return out_of_scope_payload()
    if "version history" in text:
        return in_scope_payload()
    if "power apps" in text:
        return change_control_payload()
    return ambiguous_payload()


def change_request_payload() -> dict:
    """Narrative for a Power BI Change Request. Effort, price, and dates are not in the schema."""

    return {
        "request_title": "Power BI attendance dashboard",
        "analysis_explanation": "The agreement excludes dashboards and HR or attendance integrations.",
        "proposed_additional_deliverables": [
            {
                "title": "Attendance dashboard",
                "description": "Power BI dashboard connected to the client's HR data.",
            }
        ],
        "proposed_tasks": [
            {"name": "Power BI Dashboard Development", "size": "MEDIUM"},
            {"name": "Dashboard Testing", "size": "SMALL"},
        ],
        "client_communication_draft": (
            "Thank you for the request. The current agreement does not include a Power BI attendance "
            "dashboard, so we would raise a Change Request to review it."
        ),
        "pm_review_notes": "Confirm effort and timing with the delivery team before replying.",
    }


def mitigation_payload() -> dict:
    """Qualitative advice that repeats the calculated difference and claims no savings."""

    return {
        "summary": "The calculated difference is 7 working days.",
        "options": [
            {
                "title": "Move the dashboard to a later phase",
                "description": "Remove the dashboard tasks as predecessors of UAT and run the scenario again.",
                "reason": "The new tasks sit on the critical path in front of UAT.",
                "preconditions": ["The client agrees to a later phase."],
                "potential_benefit": "UAT would no longer wait on the dashboard work.",
                "trade_offs": ["The dashboard is delivered later."],
                "risks": ["The client may expect it at launch."],
            }
        ],
        "assumptions": ["Durations were supplied by the project manager."],
        "limitations": [],
    }
