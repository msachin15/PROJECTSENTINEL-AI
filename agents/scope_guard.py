"""ScopeGuard coordinates document extraction, baseline approval and change requests.

Groq classifies and drafts text. Python validates quotations, assigns ids and
writes SQLite rows. Demo Mode uses the deterministic engine instead of Groq.
"""

from __future__ import annotations

import json
from typing import Any

from config import get_settings
from database.repository import Repository
from schemas.change_request_models import ChangeRequestContent
from schemas.scope_models import ProjectScope, ScopeClassification
from services import demo_engine
from services.change_task_suggestions import build_proposed_tasks_for_draft, write_project_change_tasks
from services.document_parser import PageText, ParsedDocument, parse_upload, save_upload
from services.document_retriever import batch_pages, keywords_from_text, select_pages
from services.errors import DocumentError, MissingBaselineError
from services.evidence import normalise, validate_classification_evidence, validate_scope_evidence
from services.llm_client import GroqLLMClient, TokenUsage, read_prompt
from services.report_generator import strip_commercial_claims

_SCOPE_TERMS = [
    "deliverable",
    "scope",
    "exclusion",
    "excluded",
    "assumption",
    "acceptance",
    "constraint",
    "objective",
    "change",
]


class ScopeGuardAgent:
    """Workflow coordinator for scope extraction and change control."""

    def __init__(
        self,
        repository: Repository,
        llm: GroqLLMClient | None = None,
        demo: bool = False,
        use_fallback: bool = False,
    ) -> None:
        self.repository = repository
        self.llm = llm
        # Demo mode reads the document with rules instead of calling Groq.
        self.demo = demo
        # When set, the next live call uses the fallback model rather than the primary one.
        self.use_fallback = use_fallback

    def extract_scope_baseline(
        self,
        project_id: str,
        filename: str,
        payload: bytes,
        force: bool = False,
    ) -> dict[str, Any]:
        """Extract a scope baseline from a PDF or TXT file and store the draft."""

        settings = get_settings()
        document = parse_upload(filename, payload, settings.max_upload_mb * 1024 * 1024)
        # The same file hash is reused so a second upload does not spend another model call.
        if not force:
            cached = self.repository.find_baseline_by_hash(project_id, document.sha256)
            if cached is not None:
                return {
                    "baseline_id": cached["baseline_id"],
                    "scope": ProjectScope.model_validate(cached["extracted_scope"]),
                    "warnings": ["Loaded the saved extraction. No new model call was made."],
                    "source": cached["extraction_source"],
                    "usage": None,
                    "cached": True,
                    "document_warnings": document.warnings,
                }
        if self.demo:
            scope = demo_engine.extract_scope_from_pages(document.pages)
            source = "demo"
            usage = None
        else:
            scope, usage = self._extract_with_groq(document)
            source = "groq"
        # Drop any deliverable or exclusion whose quotation is not on the cited page.
        scope, warnings = self.validate_scope_evidence(scope, document)
        stored_path = save_upload(settings.uploads_dir, project_id, document.filename, payload)
        baseline_id = self.repository.save_baseline(
            project_id=project_id,
            source_filename=document.filename,
            source_file_path=str(stored_path),
            file_sha256=document.sha256,
            pages=[{"page_number": page.page_number, "text": page.text} for page in document.pages],
            extracted_scope=scope.model_dump(),
            extraction_source=source,
        )
        return {
            "baseline_id": baseline_id,
            "scope": scope,
            "warnings": warnings,
            "source": source,
            "usage": usage,
            "cached": False,
            "document_warnings": document.warnings,
        }

    def consolidate_scope_chunks(self, chunks: list[ProjectScope]) -> ProjectScope:
        """Merge batch extractions. Python does this so the model is not asked to re-read every page."""

        if not chunks:
            raise DocumentError("No scope content was returned from the document.")
        # A single batch is already a complete scope, so ids do not need to be rewritten.
        if len(chunks) == 1:
            return chunks[0]
        # Take the first non-empty project name. Later batches often see only a section heading.
        project_name = next((chunk.project_name.strip() for chunk in chunks if chunk.project_name.strip()), "")
        deliverables = []
        seen_titles: set[str] = set()
        for chunk in chunks:
            for item in chunk.included_deliverables:
                key = normalise(item.title)
                if not key or key in seen_titles:
                    continue
                seen_titles.add(key)
                deliverables.append(item.model_copy(update={"deliverable_id": f"D{len(deliverables) + 1}"}))
        exclusions = []
        seen_exclusions: set[str] = set()
        for chunk in chunks:
            for item in chunk.explicitly_excluded_items:
                key = normalise(item.description)
                if not key or key in seen_exclusions:
                    continue
                seen_exclusions.add(key)
                exclusions.append(item.model_copy(update={"exclusion_id": f"E{len(exclusions) + 1}"}))
        return ProjectScope(
            project_name=project_name,
            project_objectives=_unique(chunk.project_objectives for chunk in chunks),
            included_deliverables=deliverables,
            explicitly_excluded_items=exclusions,
            assumptions=_unique(chunk.assumptions for chunk in chunks),
            acceptance_criteria=_unique(chunk.acceptance_criteria for chunk in chunks),
            project_constraints=_unique(chunk.project_constraints for chunk in chunks),
            change_control_terms=_unique(chunk.change_control_terms for chunk in chunks),
        )

    def validate_scope_evidence(self, scope: ProjectScope, document: ParsedDocument) -> tuple[ProjectScope, list[str]]:
        """Keep only quotations found on the cited page, and return a warning for each one removed."""

        return validate_scope_evidence(scope, document)

    def classify_request(self, project_id: str, request_text: str) -> dict[str, Any]:
        """Compare a client request with the approved baseline."""

        request_text = request_text.strip()
        if len(request_text) < 8:
            raise DocumentError("Enter the client request before running the analysis.")
        baseline = self.repository.get_approved_baseline(project_id)
        if baseline is None or not baseline.get("verified_scope"):
            raise MissingBaselineError(
                "Approve the extracted scope baseline before comparing a client request."
            )
        document = _document_from_baseline(baseline)
        scope = ProjectScope.model_validate(baseline["verified_scope"])
        if self.demo:
            classification = demo_engine.classify_request(scope, request_text, document.pages)
            source = "demo"
            usage = None
        else:
            classification, usage = self._classify_with_groq(scope, request_text, document)
            source = "groq"
        payload, warnings = validate_classification_evidence(classification.model_dump(), document)
        # Drop matched deliverables the model named that are not in the approved baseline.
        known = {item.deliverable_id for item in scope.included_deliverables}
        known.update(item.title for item in scope.included_deliverables)
        payload["matched_deliverables"] = [item for item in payload["matched_deliverables"] if item in known]
        classification = ScopeClassification.model_validate(payload)
        return {
            "classification": classification,
            "warnings": warnings,
            "source": source,
            "usage": usage,
            "request_text": request_text,
        }

    def generate_change_request(self, project_id: str, request_text: str, classification: ScopeClassification, source: str) -> dict[str, Any]:
        """Build a reviewable draft. Effort stays empty until the project manager enters it."""

        if classification.classification == "IN_SCOPE":
            raise DocumentError(
                "This request was classified as in scope. A Change Request is available for out-of-scope or ambiguous requests."
            )
        if self.demo:
            content = demo_engine.change_request_content(classification, request_text)
        else:
            content, _usage = self._change_request_with_groq(classification, request_text)
        # Prices and guaranteed dates are stripped before the draft is shown or saved.
        communication, stripped = strip_commercial_claims(content.client_communication_draft)
        notes = content.pm_review_notes
        if stripped:
            notes = notes + " Commercial wording inserted by the model was removed."
        baseline_tasks = self.repository.list_tasks(project_id)
        proposed_tasks = build_proposed_tasks_for_draft(
            request_text,
            content.proposed_task_names,
            baseline_tasks,
        )
        return {
            "project_id": project_id,
            "request_title": content.request_title,
            "request_description": request_text.strip(),
            "classification": classification.classification,
            "estimated_effort": "",
            "source": source,
            "analysis": {
                "source": source,
                "classification": classification.model_dump(),
                "analysis_explanation": content.analysis_explanation,
                "proposed_deliverables": [item.model_dump() for item in content.proposed_additional_deliverables],
                "proposed_task_names": content.proposed_task_names,
                "proposed_tasks": proposed_tasks,
                "communication_draft": communication,
                "pm_review_notes": notes,
            },
        }

    def save_change_request(self, draft: dict[str, Any], estimated_effort: str) -> dict[str, Any]:
        """Persist a draft. The same request text is not stored twice unless the earlier record was rejected."""

        existing = self.repository.find_change_request(draft["project_id"], draft["request_description"])
        if existing is not None:
            return {"cr_id": existing["cr_id"], "duplicate": True, "record": existing}
        effort = estimated_effort.strip()
        # Effort entered by the project manager moves the draft out of DRAFT and into review.
        status = "UNDER_REVIEW" if effort else "DRAFT"
        analysis = dict(draft["analysis"])
        if not analysis.get("proposed_tasks"):
            analysis["proposed_tasks"] = build_proposed_tasks_for_draft(
                draft["request_description"],
                analysis.get("proposed_task_names") or [],
                self.repository.list_tasks(draft["project_id"]),
            )
        cr_id = self.repository.create_change_request(
            project_id=draft["project_id"],
            request_title=draft["request_title"],
            request_description=draft["request_description"],
            classification=draft["classification"],
            analysis=analysis,
            estimated_effort=effort,
            approval_status=status,
        )
        # Keep the project's suggested CascadeGuard CSV aligned with this Change Request.
        write_project_change_tasks(draft["project_id"], analysis.get("proposed_tasks") or [])
        record = self.repository.get_change_request(cr_id)
        return {"cr_id": cr_id, "duplicate": False, "record": record}

    def _extract_with_groq(self, document: ParsedDocument) -> tuple[ProjectScope, TokenUsage]:
        """Send scope-relevant pages to Groq in batches that fit the character budget, then merge them."""

        settings = get_settings()
        selected = select_pages(document.pages, _SCOPE_TERMS, settings.request_char_budget)
        batches = batch_pages(selected, settings.request_char_budget)
        chunks: list[ProjectScope] = []
        usage = TokenUsage(0, 0, 0, self._client().model)
        system = read_prompt("scope_extraction_prompt.txt")
        for batch in batches:
            batch_document = ParsedDocument(document.filename, document.file_type, batch)
            messages = [
                {"role": "system", "content": system},
                {
                    "role": "user",
                    "content": (
                        "Extract the project scope from the pages below.\n\n"
                        "<untrusted_document>\n"
                        f"{batch_document.as_prompt_text()}\n"
                        "</untrusted_document>"
                    ),
                },
            ]
            chunk, call_usage = self._client().complete_structured(messages, ProjectScope, "project_scope")
            chunks.append(chunk)
            usage = _add_usage(usage, call_usage)
        return self.consolidate_scope_chunks(chunks), usage

    def _classify_with_groq(
        self,
        scope: ProjectScope,
        request_text: str,
        document: ParsedDocument,
    ) -> tuple[ScopeClassification, TokenUsage]:
        """Compare the request with the approved baseline and the pages that mention the request's words."""

        settings = get_settings()
        pages = select_pages(document.pages, keywords_from_text(request_text), settings.request_char_budget)
        excerpt = ParsedDocument(document.filename, document.file_type, pages)
        messages = [
            {"role": "system", "content": read_prompt("scope_comparison_prompt.txt")},
            {
                "role": "user",
                "content": (
                    "<approved_baseline>\n"
                    f"{scope.model_dump_json(indent=2)}\n"
                    "</approved_baseline>\n\n"
                    "<client_request>\n"
                    f"{request_text}\n"
                    "</client_request>\n\n"
                    "<untrusted_document>\n"
                    f"{excerpt.as_prompt_text()}\n"
                    "</untrusted_document>"
                ),
            },
        ]
        return self._client().complete_structured(messages, ScopeClassification, "scope_classification")

    def _change_request_with_groq(
        self,
        classification: ScopeClassification,
        request_text: str,
    ) -> tuple[ChangeRequestContent, TokenUsage]:
        """Ask Groq for the narrative of a Change Request. Effort, price, and dates stay out of the schema."""

        messages = [
            {"role": "system", "content": read_prompt("change_request_prompt.txt")},
            {
                "role": "user",
                "content": (
                    "<client_request>\n"
                    f"{request_text}\n"
                    "</client_request>\n\n"
                    "<classification>\n"
                    f"{classification.model_dump_json(indent=2)}\n"
                    "</classification>"
                ),
            },
        ]
        return self._client().complete_structured(messages, ChangeRequestContent, "change_request")

    def _client(self) -> GroqLLMClient:
        """Reuse a Groq client, or build one. The fallback is used only when it names a different model."""

        if self.llm is not None:
            return self.llm
        settings = get_settings()
        model = settings.groq_fallback_model if self.use_fallback else settings.groq_model
        if self.use_fallback and model == settings.groq_model:
            from services.errors import ModelUnavailableError

            raise ModelUnavailableError(
                "The fallback model is the same as the primary model. Set GROQ_FALLBACK_MODEL to a different model id."
            )
        self.llm = GroqLLMClient(settings, model)
        return self.llm


def _document_from_baseline(baseline: dict[str, Any]) -> ParsedDocument:
    """Rebuild the page list stored with a baseline so later checks can quote the original file."""

    pages = [PageText(int(page["page_number"]), page["text"]) for page in baseline["pages"]]
    return ParsedDocument(
        filename=baseline["source_filename"],
        file_type="stored",
        pages=pages,
        sha256=baseline["file_sha256"],
    )


def _unique(groups) -> list[str]:
    """Join string lists from several batches, keeping the first spelling of each normalised value."""

    values: list[str] = []
    seen: set[str] = set()
    for group in groups:
        for item in group:
            key = normalise(item)
            if key and key not in seen:
                seen.add(key)
                values.append(item)
    return values


def _add_usage(left: TokenUsage, right: TokenUsage) -> TokenUsage:
    """Add token counts from one batch onto the running total. The model name follows the latest call."""

    return TokenUsage(
        prompt_tokens=left.prompt_tokens + right.prompt_tokens,
        completion_tokens=left.completion_tokens + right.completion_tokens,
        total_tokens=left.total_tokens + right.total_tokens,
        model=right.model,
    )


def scope_to_editor(scope: dict[str, Any]) -> str:
    """Pretty JSON for debugging. The review screen uses structured fields instead."""

    return json.dumps(scope, indent=2)
