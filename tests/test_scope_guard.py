"""ScopeGuard tests with a fake model and the deterministic demo path."""

from __future__ import annotations

import pytest

from agents.scope_guard import ScopeGuardAgent
from schemas.scope_models import EvidenceRef, Exclusion, ProjectScope, ScopeClassification, ScopeDeliverable
from services.document_parser import parse_upload
from services.errors import DocumentError, MissingBaselineError
from services.evidence import validate_classification_evidence, validate_scope_evidence
from services.llm_client import TokenUsage
from services.sample_assets import sample_sow_path
from services.schema_utils import strict_json_schema

POWER_BI = (
    "We also need a custom Power BI dashboard for employee attendance, integrated with our HR data. "
    "Please include this in the current SharePoint migration project and complete it before deployment."
)
QUOTE = (
    "Migrate existing SharePoint document libraries from the Contoso Healthcare "
    "on-premises environment to SharePoint Online."
)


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


def _project(repo):
    """A project with no start date. Scope tests do not need a schedule."""

    return repo.create_project("SharePoint Online Migration", "Contoso Healthcare", "Fictional migration")


def _scope(quote: str = QUOTE, page: int = 1) -> dict:
    """A one-deliverable baseline. The quote and page can be changed to test a bad citation."""

    return ProjectScope(
        project_name="SharePoint Online Migration",
        project_objectives=["Migrate SharePoint document libraries"],
        included_deliverables=[
            ScopeDeliverable(
                deliverable_id="D1",
                title="Document migration",
                description=quote,
                source_page=page,
                supporting_quote=quote,
            )
        ],
        explicitly_excluded_items=[],
        assumptions=[],
        acceptance_criteria=[],
        project_constraints=[],
        change_control_terms=[],
    ).model_dump()


def test_strict_schema_marks_every_field_required():
    """Groq strict mode needs every property required and extra properties forbidden."""

    schema = strict_json_schema(ProjectScope)
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])
    deliverable = schema["$defs"]["ScopeDeliverable"]
    assert deliverable["additionalProperties"] is False
    assert set(deliverable["required"]) == set(deliverable["properties"])
    classification = strict_json_schema(ScopeClassification)
    assert classification["additionalProperties"] is False


def test_fabricated_quotation_is_removed():
    """A deliverable whose quotation is not on the cited page is dropped."""

    document = parse_upload(
        "sow.txt",
        f"--- PAGE 1 ---\n{QUOTE}\n".encode(),
        2_000_000,
    )
    scope = ProjectScope.model_validate(_scope())
    scope.included_deliverables.append(
        ScopeDeliverable(
            deliverable_id="D2",
            title="Invented",
            description="Invented work",
            source_page=1,
            supporting_quote="This quotation was not written in the agreement.",
        )
    )
    cleaned, warnings = validate_scope_evidence(scope, document)
    assert [item.deliverable_id for item in cleaned.included_deliverables] == ["D1"]
    assert warnings


def test_fake_evidence_downgrades_classification():
    """In-scope and out-of-scope labels become ambiguous when every quotation is invented."""

    document = parse_upload("sow.txt", f"--- PAGE 1 ---\n{QUOTE}\n".encode(), 2_000_000)
    in_scope = {
        "classification": "IN_SCOPE",
        "reason": "Covered",
        "matched_deliverables": ["D1"],
        "supporting_evidence": [
            {"quote": "This quotation was not written in the agreement.", "source_page": 1, "relevance": "none"}
        ],
        "contradictory_evidence": [],
        "missing_information": [],
        "clarification_questions": [],
        "recommended_action": "Proceed",
    }
    revised, warnings = validate_classification_evidence(in_scope, document)
    assert revised["classification"] == "AMBIGUOUS"
    assert warnings
    out_of_scope = {
        "classification": "OUT_OF_SCOPE",
        "reason": "Excluded",
        "matched_deliverables": [],
        "supporting_evidence": [],
        "contradictory_evidence": [
            {"quote": "A fabricated exclusion that never appears.", "source_page": 1, "relevance": "exclusion"}
        ],
        "missing_information": [],
        "clarification_questions": [],
        "recommended_action": "Raise a formal Change Request",
    }
    revised, _warnings = validate_classification_evidence(out_of_scope, document)
    assert revised["classification"] == "AMBIGUOUS"


def test_verified_quote_keeps_in_scope_classification():
    """A quotation that really is on the cited page keeps the in-scope label."""

    document = parse_upload("sow.txt", f"--- PAGE 1 ---\n{QUOTE}\n".encode(), 2_000_000)
    payload = {
        "classification": "IN_SCOPE",
        "reason": "The migration deliverable covers this request.",
        "matched_deliverables": ["D1"],
        "supporting_evidence": [{"quote": QUOTE, "source_page": 1, "relevance": "deliverable"}],
        "contradictory_evidence": [],
        "missing_information": [],
        "clarification_questions": [],
        "recommended_action": "Track it in the existing scope.",
    }
    revised, warnings = validate_classification_evidence(payload, document)
    assert revised["classification"] == "IN_SCOPE"
    assert not any("rejected" in warning.casefold() for warning in warnings)


def test_extraction_uses_model_then_drops_bad_quotes(repo):
    """The model is called once, and a second upload of the same file reuses the saved extraction."""

    fake = FakeLLM(_scope())
    agent = ScopeGuardAgent(repo, llm=fake, demo=False)
    project_id = _project(repo)
    body = f"--- PAGE 1 ---\nProject Name: SharePoint Online Migration\n{QUOTE}\n".encode()
    result = agent.extract_scope_baseline(project_id, "sow.txt", body)
    assert fake.calls == 1
    assert result["source"] == "groq"
    assert result["scope"].included_deliverables[0].supporting_quote == QUOTE
    cached = agent.extract_scope_baseline(project_id, "sow.txt", body)
    assert cached["cached"] is True
    assert fake.calls == 1


def test_wrong_page_reference_is_rejected(repo):
    """A real sentence cited on the wrong page is still rejected."""

    fake = FakeLLM(_scope(page=9))
    agent = ScopeGuardAgent(repo, llm=fake, demo=False)
    project_id = _project(repo)
    body = f"--- PAGE 1 ---\n{QUOTE}\n".encode()
    result = agent.extract_scope_baseline(project_id, "sow.txt", body)
    assert result["scope"].included_deliverables == []
    assert result["warnings"]


def test_demo_classifications_on_sample_sow(repo):
    """Demo Mode marks the Power BI request out of scope, version history in scope, and a vague request ambiguous."""

    agent = ScopeGuardAgent(repo, demo=True)
    project_id = _project(repo)
    extracted = agent.extract_scope_baseline(project_id, "sample_sow.txt", sample_sow_path().read_bytes())
    assert len(extracted["scope"].included_deliverables) == 6
    assert extracted["scope"].explicitly_excluded_items
    repo.save_verified_scope(extracted["baseline_id"], extracted["scope"].model_dump(), approve=True)

    outside = agent.classify_request(project_id, POWER_BI)
    assert outside["classification"].classification == "OUT_OF_SCOPE"
    assert outside["source"] == "demo"
    assert outside["classification"].contradictory_evidence
    assert "Power BI" in outside["classification"].contradictory_evidence[0].quote

    inside = agent.classify_request(
        project_id,
        "Please preserve document version history while migrating the libraries.",
    )
    assert inside["classification"].classification == "IN_SCOPE"
    assert inside["classification"].supporting_evidence

    ambiguous = agent.classify_request(project_id, "Please improve the user experience.")
    assert ambiguous["classification"].classification == "AMBIGUOUS"
    assert ambiguous["classification"].clarification_questions

    other = agent.classify_request(project_id, "Build a Power Apps leave request form for clinic managers.")
    assert other["classification"].classification == "OUT_OF_SCOPE"
    assert other["classification"].contradictory_evidence == []
    assert other["classification"].supporting_evidence


def test_change_request_generation_persistence_and_duplicates(repo):
    """An out-of-scope draft can be saved once. Saving the same request again returns the existing id."""

    agent = ScopeGuardAgent(repo, demo=True)
    project_id = _project(repo)
    extracted = agent.extract_scope_baseline(project_id, "sample_sow.txt", sample_sow_path().read_bytes())
    repo.save_verified_scope(extracted["baseline_id"], extracted["scope"].model_dump(), approve=True)
    classified = agent.classify_request(project_id, POWER_BI)
    with pytest.raises(DocumentError):
        agent.generate_change_request(
            project_id,
            "Please preserve document version history while migrating the libraries.",
            agent.classify_request(
                project_id, "Please preserve document version history while migrating the libraries."
            )["classification"],
            "demo",
        )
    draft = agent.generate_change_request(project_id, POWER_BI, classified["classification"], "demo")
    assert draft["estimated_effort"] == ""
    communication = draft["analysis"]["communication_draft"].casefold()
    assert "$" not in communication
    assert "budget of" not in communication
    assert "does not" in communication
    saved = agent.save_change_request(draft, "PM estimate: confirm 5 development days and 2 test days.")
    assert saved["duplicate"] is False
    again = agent.save_change_request(draft, "another estimate")
    assert again["duplicate"] is True
    assert again["cr_id"] == saved["cr_id"]
    record = repo.get_change_request(saved["cr_id"])
    assert record["approval_status"] == "UNDER_REVIEW"
    assert record["classification"] == "OUT_OF_SCOPE"


def test_classification_requires_an_approved_baseline(repo):
    """Comparison is refused until the project manager approves a baseline."""

    agent = ScopeGuardAgent(repo, demo=True)
    project_id = _project(repo)
    with pytest.raises(MissingBaselineError):
        agent.classify_request(project_id, POWER_BI)


def test_chunk_consolidation_renumbers_deliverables():
    """Merging two extraction batches renumbers deliverables and keeps the first copy of each item."""

    agent = ScopeGuardAgent(repository=None, demo=True)
    first = ProjectScope(
        project_name="One",
        project_objectives=["First objective"],
        included_deliverables=[
            ScopeDeliverable(deliverable_id="D9", title="Alpha", description="Alpha work", source_page=1, supporting_quote="Alpha work quote")
        ],
        explicitly_excluded_items=[
            Exclusion(exclusion_id="E9", description="No Alpha extra", source_page=1, supporting_quote="No Alpha extra")
        ],
        assumptions=["A"],
        acceptance_criteria=[],
        project_constraints=[],
        change_control_terms=["Control"],
    )
    second = first.model_copy(update={"project_name": ""})
    second.included_deliverables.append(
        ScopeDeliverable(deliverable_id="D4", title="Beta", description="Beta work", source_page=2, supporting_quote="Beta work quote")
    )
    merged = agent.consolidate_scope_chunks([first, second])
    assert [item.deliverable_id for item in merged.included_deliverables] == ["D1", "D2"]
    assert merged.project_objectives == ["First objective"]
    assert merged.explicitly_excluded_items[0].exclusion_id == "E1"


def test_model_output_evidence_reference_type():
    """An evidence reference keeps the page number the model was required to supply."""

    evidence = EvidenceRef(quote=QUOTE, source_page=2, relevance="matches a deliverable")
    assert evidence.source_page == 2
