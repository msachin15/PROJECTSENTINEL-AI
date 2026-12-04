"""Build the bundled sample PDF from the text Statement of Work."""

from __future__ import annotations

from pathlib import Path

import pymupdf

from config import ROOT
from services.document_parser import parse_upload


def sample_sow_path() -> Path:
    """Path to the bundled Statement of Work used by the setup page and the tests."""

    return ROOT / "data" / "sample_sow.txt"


def sample_schedule_path() -> Path:
    """Path to the bundled baseline schedule."""

    return ROOT / "data" / "sample_project.csv"


def sample_change_path() -> Path:
    """Path to the Contoso Power BI proposed-task template.

    Live projects use ``data/uploads/<project_id>/suggested_change_tasks.csv``.
    This file is only the Contoso attendance-dashboard demo template.
    """

    return ROOT / "data" / "sample_change_tasks.csv"


def ensure_sample_pdf(target: Path | None = None) -> Path:
    """Write a text-based PDF so the upload demonstration does not depend on a scanned file."""

    payload = sample_sow_path().read_bytes()
    document = parse_upload(sample_sow_path().name, payload, 10 * 1024 * 1024)
    destination = target or (ROOT / "data" / "sample_sow.pdf")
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
                raise RuntimeError(f"Sample page {page.page_number} did not fit in the PDF page.")
        pdf.save(destination)
    finally:
        pdf.close()
    return destination
