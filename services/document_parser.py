"""Extract text from PDF and TXT uploads. PyMuPDF runs locally so the model never receives the file bytes."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from services.errors import DocumentError

_PAGE_MARKER = re.compile(r"(?m)^--- PAGE (\d+) ---\s*$")
_ALLOWED = {".pdf", ".txt"}


@dataclass
class PageText:
    """Text from one page, with the 1-based page number the model must cite."""

    page_number: int
    text: str


@dataclass
class ParsedDocument:
    filename: str
    file_type: str
    pages: list[PageText]
    metadata: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    sha256: str = ""

    @property
    def full_text(self) -> str:
        """All pages joined, without page markers. Used to decide whether the file has any text."""

        return "\n\n".join(page.text for page in self.pages)

    @property
    def character_count(self) -> int:
        """Total characters across pages. Retrieval uses this against the request budget."""

        return sum(len(page.text) for page in self.pages)

    def as_prompt_text(self) -> str:
        """Pages labelled so the model can cite a page number that evidence checks can verify."""

        blocks = [f"--- PAGE {page.page_number} ---\n{page.text.strip()}" for page in self.pages]
        return "\n\n".join(blocks)


def parse_upload(filename: str, payload: bytes, max_bytes: int) -> ParsedDocument:
    """Validate an upload and return page-aware text. Scanned PDFs raise a warning and no pages."""

    if not filename:
        raise DocumentError("Choose a file before extracting scope.")
    suffix = Path(filename).suffix.lower()
    if suffix not in _ALLOWED:
        raise DocumentError("Only PDF and TXT files can be used as a Statement of Work.")
    if not payload:
        raise DocumentError("The uploaded file is empty.")
    if len(payload) > max_bytes:
        raise DocumentError(
            f"The file is larger than the {max_bytes // (1024 * 1024)} MB upload limit."
        )
    safe_name = Path(filename).name
    if suffix == ".pdf":
        document = _parse_pdf(safe_name, payload)
    else:
        document = _parse_txt(safe_name, payload)
    document.sha256 = hashlib.sha256(payload).hexdigest()
    if not document.pages or not document.full_text.strip():
        raise DocumentError(
            "No readable text was found. If this is a scanned PDF, export a text-based PDF or paste a TXT file. "
            "The document was not analysed."
        )
    return document


def _parse_pdf(filename: str, payload: bytes) -> ParsedDocument:
    """Pull text from each PDF page. Empty pages are counted and skipped, not sent to the model."""

    if not payload.startswith(b"%PDF"):
        raise DocumentError("The file extension says PDF, but the contents are not a PDF.")
    try:
        opened = pymupdf.open(stream=payload, filetype="pdf")
    except Exception as exc:  # PyMuPDF raises several internal error types.
        raise DocumentError("The PDF could not be opened.") from exc
    pages: list[PageText] = []
    empty_pages = 0
    try:
        metadata = {
            "title": str(opened.metadata.get("title") or ""),
            "author": str(opened.metadata.get("author") or ""),
            "page_count": str(opened.page_count),
        }
        for index, page in enumerate(opened, start=1):
            text = page.get_text("text").strip()
            if text:
                pages.append(PageText(index, text))
            else:
                empty_pages += 1
    finally:
        opened.close()
    warnings: list[str] = []
    if empty_pages and pages:
        warnings.append(
            f"{empty_pages} page(s) contained no extractable text and were skipped."
        )
    if not pages:
        warnings.append("This PDF has no extractable text. It may be a scanned image.")
    return ParsedDocument(filename, "pdf", pages, metadata, warnings)


def _parse_txt(filename: str, payload: bytes) -> ParsedDocument:
    """Read UTF-8 text. A file that already has page markers keeps those page numbers."""

    text = payload.decode("utf-8", errors="replace").strip()
    if "\x00" in text:
        raise DocumentError("The TXT file contains binary data and was not read.")
    marked = _split_marked_pages(text)
    if marked:
        pages = marked
    else:
        pages = [PageText(1, text)] if text else []
    return ParsedDocument(
        filename,
        "txt",
        pages,
        {"page_count": str(len(pages)), "title": filename},
    )


def _split_marked_pages(text: str) -> list[PageText] | None:
    """Split on ``--- PAGE n ---`` markers. Returns None when the file is one unmarked block."""

    matches = list(_PAGE_MARKER.finditer(text))
    if not matches:
        return None
    pages: list[PageText] = []
    for index, match in enumerate(matches):
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        if body:
            pages.append(PageText(int(match.group(1)), body))
    return pages


def save_upload(directory: Path, project_id: str, filename: str, payload: bytes) -> Path:
    """Store an upload under the project folder using a safe file name."""

    target_dir = directory / project_id
    target_dir.mkdir(parents=True, exist_ok=True)
    safe = Path(filename).name.replace("..", "")
    target = target_dir / safe
    target.write_bytes(payload)
    return target
