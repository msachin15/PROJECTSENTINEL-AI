"""Check that model quotations actually occur in the source document.

A quotation is accepted only when its normalised text is a substring of the cited
page. A quote found on a different page is rejected, because the page reference
would be fabricated even if the words exist somewhere else.
"""

from __future__ import annotations

import re

from schemas.scope_models import EvidenceRef, ProjectScope
from services.document_parser import ParsedDocument

_MIN_QUOTE = 12


def normalise(text: str) -> str:
    """Collapse whitespace and case so a quotation still matches the page it was copied from."""

    return re.sub(r"\s+", " ", text).strip().casefold()


def quote_on_page(quote: str, page_text: str) -> bool:
    """True only when the quote is long enough and appears, unchanged, inside this page."""

    cleaned = normalise(quote)
    if len(cleaned) < _MIN_QUOTE:
        return False
    return cleaned in normalise(page_text)


def validate_scope_evidence(scope: ProjectScope, document: ParsedDocument) -> tuple[ProjectScope, list[str]]:
    """Drop deliverables and exclusions whose quotations cannot be found on the cited page."""

    warnings: list[str] = []
    deliverables = []
    for item in scope.included_deliverables:
        if _page_contains(document, item.source_page, item.supporting_quote):
            deliverables.append(item)
        else:
            warnings.append(
                f"Deliverable {item.deliverable_id} ({item.title}) was removed because its quotation "
                f"was not found on page {item.source_page}."
            )
    exclusions = []
    for item in scope.explicitly_excluded_items:
        if _page_contains(document, item.source_page, item.supporting_quote):
            exclusions.append(item)
        else:
            warnings.append(
                f"Exclusion {item.exclusion_id} was removed because its quotation "
                f"was not found on page {item.source_page}."
            )
    cleaned = scope.model_copy(
        update={
            "included_deliverables": deliverables,
            "explicitly_excluded_items": exclusions,
        }
    )
    return cleaned, warnings


def validate_classification_evidence(
    classification_payload: dict,
    document: ParsedDocument,
) -> tuple[dict, list[str]]:
    """Remove unverifiable quotations. Downgrade a claim that no longer has evidence."""

    warnings: list[str] = []
    payload = dict(classification_payload)
    original_contradictory = list(payload.get("contradictory_evidence") or [])
    payload["supporting_evidence"] = _keep_valid(payload.get("supporting_evidence", []), document, warnings)
    payload["contradictory_evidence"] = _keep_valid(original_contradictory, document, warnings)
    label = payload.get("classification")
    if warnings:
        missing = list(payload.get("missing_information") or [])
        missing.append(
            "One or more model quotations were rejected because they were not found on the cited page."
        )
        payload["missing_information"] = missing
    # An in-scope label with no surviving quotation is not evidence. It becomes ambiguous.
    if label == "IN_SCOPE" and not payload["supporting_evidence"]:
        payload["classification"] = "AMBIGUOUS"
        payload["reason"] = (
            "Reclassified to AMBIGUOUS because the in-scope evidence could not be found verbatim "
            "in the source document. " + str(payload.get("reason", ""))
        )
        warnings.append("IN_SCOPE was changed to AMBIGUOUS after evidence validation.")
    # Out of scope is kept only when at least one exclusion quotation still sits on its cited page.
    if label == "OUT_OF_SCOPE" and original_contradictory and not payload["contradictory_evidence"]:
        payload["classification"] = "AMBIGUOUS"
        payload["reason"] = (
            "Reclassified to AMBIGUOUS because every exclusion quotation was rejected. "
            "A request is not marked out of scope on an unverifiable citation. "
            + str(payload.get("reason", ""))
        )
        warnings.append("OUT_OF_SCOPE was changed to AMBIGUOUS after evidence validation.")
    return payload, warnings


def _keep_valid(items: list, document: ParsedDocument, warnings: list[str]) -> list[dict]:
    """Keep evidence whose quote is on the cited page. A page of 0 is filled in only when exactly one page matches."""

    kept: list[dict] = []
    for raw in items:
        try:
            evidence = raw if isinstance(raw, EvidenceRef) else EvidenceRef.model_validate(raw)
        except Exception:
            warnings.append("One evidence item was dropped because it did not match the evidence schema.")
            continue
        page = evidence.source_page
        if page == 0:
            found = [item.page_number for item in document.pages if quote_on_page(evidence.quote, item.text)]
            if len(found) == 1:
                evidence = evidence.model_copy(update={"source_page": found[0]})
                kept.append(evidence.model_dump())
                continue
            warnings.append("A quotation without a verified page reference was rejected.")
            continue
        if _page_contains(document, page, evidence.quote):
            kept.append(evidence.model_dump())
        else:
            warnings.append(f"A quotation cited on page {page} was rejected because it is not on that page.")
    return kept


def _page_contains(document: ParsedDocument, page_number: int, quote: str) -> bool:
    """True when this page number exists and the quote is a substring of that page only."""

    for page in document.pages:
        if page.page_number == page_number and quote_on_page(quote, page.text):
            return True
    return False
