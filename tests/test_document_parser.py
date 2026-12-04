"""Document extraction tests. No model calls."""

from __future__ import annotations

import pymupdf
import pytest

from services.document_parser import parse_upload
from services.document_retriever import batch_pages, select_pages
from services.errors import DocumentError
from services.sample_assets import ensure_sample_pdf, sample_sow_path


def test_txt_preserves_page_numbers():
    """Page markers in the sample text file become real page numbers."""

    document = parse_upload("sample_sow.txt", sample_sow_path().read_bytes(), 2_000_000)
    numbers = [page.page_number for page in document.pages]
    assert numbers == [1, 2, 3, 4]
    assert "Included Deliverables" in document.pages[1].text
    assert "Power BI" in document.pages[2].text


def test_pdf_text_extraction_and_page_numbers(tmp_path):
    """A text-based PDF keeps one page of text per PDF page."""

    pdf_path = ensure_sample_pdf(tmp_path / "sample.pdf")
    document = parse_upload(pdf_path.name, pdf_path.read_bytes(), 2_000_000)
    assert document.file_type == "pdf"
    assert [page.page_number for page in document.pages] == [1, 2, 3, 4]
    assert "SharePoint Online Migration" in document.full_text
    assert "Power BI" in document.pages[2].text


def test_empty_pdf_is_rejected(tmp_path):
    """A PDF with no extractable text is refused instead of being sent to a model."""

    empty = pymupdf.open()
    empty.new_page()
    target = tmp_path / "empty.pdf"
    empty.save(target)
    empty.close()
    with pytest.raises(DocumentError, match="scanned|readable text"):
        parse_upload("empty.pdf", target.read_bytes(), 2_000_000)


def test_unsupported_type_and_size_are_rejected():
    """Only PDF and TXT files under the size limit are accepted."""

    with pytest.raises(DocumentError, match="PDF and TXT"):
        parse_upload("notes.docx", b"hello", 2_000_000)
    with pytest.raises(DocumentError, match="larger"):
        parse_upload("notes.txt", b"hello world", 4)


def test_long_document_retrieval_keeps_matching_pages_inside_budget():
    """When the document is too long, only pages that match the keywords are kept, in page order."""

    from services.document_parser import PageText

    pages = [
        PageText(1, "cover page " * 50),
        PageText(2, "included deliverable for migration " * 40),
        PageText(3, "unrelated narrative " * 80),
        PageText(4, "explicit exclusion for reporting " * 40),
    ]
    selected = select_pages(pages, ["deliverable", "exclusion"], char_budget=3000)
    assert [page.page_number for page in selected] == [2, 4]
    batches = batch_pages(selected, char_budget=500)
    assert batches
    assert sum(len(batch) for batch in batches) == len(selected)
