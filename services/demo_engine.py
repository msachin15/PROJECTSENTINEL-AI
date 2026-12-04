"""Deterministic stand-ins used when agents are constructed with ``demo=True`` (tests).

These functions read the supplied document and baseline. They do not call Groq
and they do not invent quotations. The interface must label their output as simulated.
"""

from __future__ import annotations

import re

from schemas.change_request_models import ChangeRequestContent, ProposedDeliverable
from schemas.schedule_models import MitigationOption, MitigationResult, ScheduleComparison
from schemas.scope_models import EvidenceRef, Exclusion, ProjectScope, ScopeClassification, ScopeDeliverable
from services.document_parser import PageText
from services.evidence import normalise, quote_on_page

_HEADING = re.compile(r"^#{1,3}\s+(.*)$")
_NUMBERED = re.compile(r"^\d+\.\s+(.*)$")
_BULLET = re.compile(r"^[-*]\s+(.*)$")
_STOP = {
    "the", "and", "for", "with", "this", "that", "from", "into", "your", "our", "please",
    "need", "also", "have", "will", "been", "are", "was", "were", "can", "you", "include",
    "current", "project", "before", "after", "while", "during", "them", "they", "their",
    "should", "would", "could", "about", "onto", "over", "under", "than", "then", "just",
    "in", "on", "of", "to", "or", "an", "we", "it", "be", "as", "at", "by", "do", "if",
    "is", "so", "us", "a",
}
_VAGUE = {"improve", "better", "enhance", "optimise", "optimize", "stuff", "something", "nicer", "soon"}
_SECTIONS = (
    ("objectives", ("project objective", "objective")),
    ("deliverables", ("included deliverable", "deliverable")),
    ("exclusions", ("explicit exclusion", "exclusion", "out of scope")),
    ("assumptions", ("assumption",)),
    ("acceptance", ("acceptance",)),
    ("constraints", ("constraint",)),
    ("change", ("change control", "change-control")),
)


def extract_scope_from_pages(pages: list[PageText]) -> ProjectScope:
    """Read headings and lists. A heading that is not present produces an empty list."""

    sections: dict[str, list[tuple[int, str]]] = {name: [] for name, _aliases in _SECTIONS}
    project_name = ""
    current: str | None = None
    for page in pages:
        for raw_line in page.text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            name_match = re.match(r"(?i)^project name:\s*(.+)$", line)
            if name_match:
                project_name = name_match.group(1).strip()
            heading = _HEADING.match(line)
            if heading:
                current = _section_for(heading.group(1))
                continue
            if current:
                sections[current].append((page.page_number, line))
    deliverables = _deliverables(sections["deliverables"])
    exclusions = _exclusions(sections["exclusions"])
    return ProjectScope(
        project_name=project_name,
        project_objectives=_bullet_text(sections["objectives"]),
        included_deliverables=deliverables,
        explicitly_excluded_items=exclusions,
        assumptions=_bullet_text(sections["assumptions"]),
        acceptance_criteria=_bullet_text(sections["acceptance"]),
        project_constraints=_bullet_text(sections["constraints"]),
        change_control_terms=_bullet_text(sections["change"]),
    )


def classify_request(scope: ProjectScope, request: str, pages: list[PageText]) -> ScopeClassification:
    """Classify from the approved baseline text. Explicit exclusions win over a loose deliverable match."""

    exclusion_hits = [item for item in scope.explicitly_excluded_items if _overlaps(request, item.description)]
    deliverable_hits = [
        item
        for item in scope.included_deliverables
        if _overlaps(request, f"{item.title} {item.description}")
    ]
    vague = _is_vague(request)
    if exclusion_hits:
        evidence = [
            EvidenceRef(
                quote=item.supporting_quote,
                source_page=item.source_page,
                relevance="The approved baseline explicitly excludes this kind of work.",
            )
            for item in exclusion_hits
        ]
        return ScopeClassification(
            classification="OUT_OF_SCOPE",
            reason=(
                "The request matches an explicit exclusion in the approved baseline. "
                "That is different from an item that is merely unmentioned."
            ),
            matched_deliverables=[],
            supporting_evidence=[],
            contradictory_evidence=evidence,
            missing_information=[],
            clarification_questions=[],
            recommended_action="Raise a formal Change Request before any of this work is accepted.",
        )
    if deliverable_hits and not vague:
        evidence = [
            EvidenceRef(
                quote=item.supporting_quote,
                source_page=item.source_page,
                relevance="This approved deliverable describes the requested work.",
            )
            for item in deliverable_hits
        ]
        return ScopeClassification(
            classification="IN_SCOPE",
            reason="The request is covered by one or more included deliverables in the approved baseline.",
            matched_deliverables=[item.deliverable_id for item in deliverable_hits],
            supporting_evidence=evidence,
            contradictory_evidence=[],
            missing_information=[],
            clarification_questions=[],
            recommended_action="Track the request against the matched deliverable. A Change Request is not required.",
        )
    if vague:
        return ScopeClassification(
            classification="AMBIGUOUS",
            reason=(
                "The request does not identify a concrete deliverable, so it cannot be classified as inside "
                "or outside the agreement."
            ),
            matched_deliverables=[item.deliverable_id for item in deliverable_hits],
            supporting_evidence=[],
            contradictory_evidence=[],
            missing_information=["The client request is too general to compare with the baseline."],
            clarification_questions=[
                "Which approved deliverable should change, and what exact outcome is required?"
            ],
            recommended_action="Ask the clarification question before accepting or rejecting the request.",
        )
    change_quote = _find_term(scope.change_control_terms, pages)
    if change_quote is not None:
        return ScopeClassification(
            classification="OUT_OF_SCOPE",
            reason=(
                "No included deliverable matches this request. The change-control terms require a written "
                "Change Request for work that is not listed. This is not an assumption that every unmentioned "
                "idea is excluded; it follows the change-control sentence in the baseline."
            ),
            matched_deliverables=[],
            supporting_evidence=[
                EvidenceRef(
                    quote=change_quote[0],
                    source_page=change_quote[1],
                    relevance="Change control defines how unlisted work is handled.",
                )
            ],
            contradictory_evidence=[],
            missing_information=["The approved deliverables do not describe this request."],
            clarification_questions=[],
            recommended_action="Raise a formal Change Request.",
        )
    return ScopeClassification(
        classification="AMBIGUOUS",
        reason=(
            "The baseline has no matching deliverable, no matching exclusion, and no change-control rule "
            "that classifies unlisted work."
        ),
        matched_deliverables=[],
        supporting_evidence=[],
        contradictory_evidence=[],
        missing_information=["The Statement of Work does not say how unlisted work should be treated."],
        clarification_questions=["Is this request intended to extend an existing deliverable, or is it new work?"],
        recommended_action="Request clarification and do not treat the item as either accepted or rejected.",
    )


def change_request_content(classification: ScopeClassification, request: str) -> ChangeRequestContent:
    """Draft review text. Durations, prices and dates are intentionally omitted."""

    title = _title(request)
    if "power bi" in request.casefold():
        names = ["Power BI Dashboard Development", "Dashboard Testing"]
        proposed = [
            ProposedDeliverable(
                title="Employee attendance dashboard",
                description=(
                    "A custom Power BI dashboard for employee attendance, using the client's HR data, "
                    "to be considered only if a Change Request is approved."
                ),
            )
        ]
    else:
        names = [f"Assess: {title}", f"Implement approved change: {title}"]
        proposed = [ProposedDeliverable(title=title, description=request.strip())]
    communication = (
        "Hello,\n\n"
        f"Thank you for the request below.\n\n\"{request.strip()}\"\n\n"
        f"Our review classifies it as {classification.classification}. {classification.reason}\n\n"
        "This message is a draft for the project manager. It does not accept the work, state a price, "
        "state a budget, or promise a delivery date. Please wait for written confirmation before "
        "planning on this change.\n\n"
        "Regards,\nProject Manager"
    )
    return ChangeRequestContent(
        request_title=title,
        analysis_explanation=classification.reason,
        proposed_additional_deliverables=proposed,
        proposed_task_names=names,
        client_communication_draft=communication,
        pm_review_notes=(
            "Confirm the evidence, enter an effort estimate yourself, and edit the client draft before sharing it. "
            "Nothing is sent automatically."
        ),
    )


def mitigation_from_comparison(comparison: ScheduleComparison) -> MitigationResult:
    """Recommend options without claiming a day saving. The summary repeats calculated figures only."""

    diff = comparison.working_day_difference
    direction = "longer" if diff > 0 else "shorter" if diff < 0 else "unchanged"
    summary = (
        f"The scheduler calculated {comparison.original_duration} working days for the baseline and "
        f"{comparison.proposed_duration} working days for this scenario. The project duration is {direction} "
        f"by {abs(diff)} working days ({comparison.original_completion} to {comparison.proposed_completion}). "
        "None of the options below assumes a numeric saving. Enter the changed assumption and run the scheduler again."
    )
    options = [
        MitigationOption(
            title="Assign an additional developer",
            description="Staff the proposed work with another person only when real availability is known.",
            reason="Extra effort sits on the path that user acceptance testing waits for, so capacity is the first thing to test.",
            preconditions=["A named person and their free working days have been supplied by the project manager."],
            potential_benefit="The scenario can be edited so a task has a shorter planned duration or a parallel predecessor, then recalculated.",
            trade_offs=["The extra person still needs context on the existing migration."],
            risks=["No capacity record was supplied, so this option is not evidence that the date will move."],
        ),
        MitigationOption(
            title="Move the new feature to a later phase",
            description="Keep deployment tied to the original migration path and schedule the new feature afterwards.",
            reason="The duration changes because the new tasks were inserted before a downstream task.",
            preconditions=["The client agrees that the new feature is not a predecessor of deployment."],
            potential_benefit="The original deployment path can be restored in a new scenario by removing the extra predecessor.",
            trade_offs=["The client does not receive the feature in the first deployment."],
            risks=["A verbal agreement is not a baseline change. The scheduler must be rerun after the dependency edit."],
        ),
        MitigationOption(
            title="Run independent work in parallel",
            description="Look for proposed tasks that do not need to wait for each other.",
            reason="Only a dependency edit changes the graph. The model cannot discover parallelism that was not entered.",
            preconditions=["The project manager can name tasks that have no real predecessor between them."],
            potential_benefit="Removing an unnecessary predecessor can be measured by the next simulation.",
            trade_offs=["Parallel work needs people who are free at the same time."],
            risks=["Marking tasks parallel when they share a hidden dependency would understate the duration."],
        ),
        MitigationOption(
            title="Negotiate a revised deployment date",
            description="Use the calculated completion dates as the basis for a client conversation.",
            reason="The proposed completion date is the scheduler output, not a promise.",
            preconditions=["The project manager accepts the proposed durations and dependencies as realistic."],
            potential_benefit="The client can approve the calculated date, reject the change, or reduce the request.",
            trade_offs=["A later date may affect a downstream programme."],
            risks=["Do not present the calculated date as a contractual guarantee until it is approved."],
        ),
        MitigationOption(
            title="Reassess delivery priority",
            description="Decide whether every original deliverable must stay on the same critical path as the new work.",
            reason="Tasks with zero float have no spare working days inside this scenario.",
            preconditions=["The sponsor can say which outcome is allowed to move."],
            potential_benefit="A smaller scenario can be calculated after the scope of the change is reduced.",
            trade_offs=["Deferring original work can be as sensitive as deferring the new request."],
            risks=["Priority changes still need an edited scenario. They are not applied automatically."],
        ),
    ]
    return MitigationResult(
        summary=summary,
        options=options,
        assumptions=[
            "Durations are planned working days supplied by the project manager.",
            "Task status is informational and was not converted into remaining effort.",
            "Monday to Friday is the working calendar. Public holidays are not removed.",
        ],
        limitations=[
            "Recommendations do not change the schedule.",
            "No team capacity was inferred.",
            "No cost, probability, or unsourced day saving is included.",
        ],
    )


def _section_for(heading: str) -> str | None:
    """Map a markdown heading to a scope section. Unknown headings are ignored."""

    lowered = heading.casefold()
    for name, aliases in _SECTIONS:
        if any(alias in lowered for alias in aliases):
            return name
    return None


def _bullet_text(lines: list[tuple[int, str]]) -> list[str]:
    """Turn bullet or numbered lines into plain strings, keeping the first copy of each line."""

    values: list[str] = []
    for _page, line in lines:
        match = _BULLET.match(line) or _NUMBERED.match(line)
        text = match.group(1).strip() if match else line
        if text and text not in values:
            values.append(text)
    return values


def _deliverables(lines: list[tuple[int, str]]) -> list[ScopeDeliverable]:
    """Build deliverables from list items. The line itself is the quotation, so nothing is invented."""

    items: list[ScopeDeliverable] = []
    for page, line in lines:
        match = _NUMBERED.match(line) or _BULLET.match(line)
        if not match:
            continue
        text = match.group(1).strip()
        items.append(
            ScopeDeliverable(
                deliverable_id=f"D{len(items) + 1}",
                title=_title(text),
                description=text,
                source_page=page,
                supporting_quote=text,
            )
        )
    return items


def _exclusions(lines: list[tuple[int, str]]) -> list[Exclusion]:
    """Build exclusions from list items. The line itself is the quotation."""

    items: list[Exclusion] = []
    for page, line in lines:
        match = _BULLET.match(line) or _NUMBERED.match(line)
        if not match:
            continue
        text = match.group(1).strip()
        items.append(
            Exclusion(
                exclusion_id=f"E{len(items) + 1}",
                description=text,
                source_page=page,
                supporting_quote=text,
            )
        )
    return items


def _title(text: str) -> str:
    """Use the sentence as a title, or cut it at a word boundary when it is longer than 72 characters."""

    words = text.replace("\n", " ").strip().rstrip(".")
    if len(words) <= 72:
        return words[:1].upper() + words[1:] if words else "Client request"
    return words[:72].rsplit(" ", 1)[0]


def _tokens(text: str) -> list[str]:
    """Keep meaningful words. Stop-words and single letters would match almost any sentence."""

    return [word for word in re.findall(r"[a-z0-9]+", text.casefold()) if word not in _STOP and len(word) > 1]


def _overlaps(request: str, candidate: str) -> bool:
    """True when a two-word phrase from the request appears inside the candidate text."""

    words = _tokens(request)
    phrases = {f"{words[index]} {words[index + 1]}" for index in range(len(words) - 1)}
    haystack = candidate.casefold()
    return any(len(phrase) >= 7 and phrase in haystack for phrase in phrases)


def _is_vague(request: str) -> bool:
    """A short request, or one built from words like 'improve', cannot be matched to a deliverable."""

    words = _tokens(request)
    return len(words) < 5 or any(word in _VAGUE for word in words)


def _find_term(terms: list[str], pages: list[PageText]) -> tuple[str, int] | None:
    """Return the first change-control sentence that still appears verbatim on a stored page."""

    for term in terms:
        if len(normalise(term)) < 12:
            continue
        for page in pages:
            if quote_on_page(term, page.text):
                return term, page.page_number
    return None
