"""Select relevant pages before a model call. This is keyword retrieval, not a vector database."""

from __future__ import annotations

import re

from services.document_parser import PageText

_SCOPE_TERMS = (
    "deliverable",
    "scope",
    "exclusion",
    "excluded",
    "assumption",
    "acceptance",
    "constraint",
    "objective",
    "change",
    "out of scope",
)


def select_pages(pages: list[PageText], keywords: list[str], char_budget: int) -> list[PageText]:
    """Return every page when the document fits. Otherwise keep the highest-scoring pages in order."""

    total = sum(len(page.text) for page in pages)
    # Short documents are sent whole so a later page is not dropped for a weak keyword score.
    if total <= char_budget:
        return list(pages)
    terms = [term.casefold() for term in keywords if term.strip()]
    if not terms:
        terms = list(_SCOPE_TERMS)
    scored = []
    for page in pages:
        haystack = page.text.casefold()
        score = sum(haystack.count(term) for term in terms)
        scored.append((score, page.page_number, page))
    chosen = [page for score, _number, page in scored if score > 0]
    if not chosen:
        chosen = list(pages)
    kept: list[PageText] = []
    used = 0
    for page in sorted(chosen, key=lambda item: item.page_number):
        if kept and used + len(page.text) > char_budget:
            continue
        kept.append(page)
        used += len(page.text)
        if used >= char_budget:
            break
    return kept or pages[:1]


def batch_pages(pages: list[PageText], char_budget: int) -> list[list[PageText]]:
    """Split selected pages into batches that each fit the request budget."""

    batches: list[list[PageText]] = []
    current: list[PageText] = []
    used = 0
    for page in pages:
        page_size = len(page.text) + 20
        if current and used + page_size > char_budget:
            batches.append(current)
            current = []
            used = 0
        current.append(page)
        used += page_size
    if current:
        batches.append(current)
    return batches


def keywords_from_text(text: str) -> list[str]:
    """Pull distinctive words from a client request so page selection can prefer the pages that mention them."""

    words = re.findall(r"[A-Za-z][A-Za-z0-9+]{3,}", text)
    unique: list[str] = []
    seen: set[str] = set()
    for word in words:
        key = word.casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(word)
    return unique[:40]
