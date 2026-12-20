"""Decode budgets for uploaded media.

The upload cap bounds bytes on disk, not the work the server does with them.
A few kilobytes of PNG can declare a bitmap of tens of gigabytes, and a 50 MiB
PDF can declare more pages than a worker can walk. These tests pin the budgets
that stop one attachment from consuming a worker, and pin that an ordinary
photo still gets exactly what it got before: a recompressed copy and a
thumbnail, and OCR text where OCR is enabled.
"""

from __future__ import annotations

import io

import pytest
from PIL import Image

from app.api.routes import media as media_routes
import app.ocr as ocr


def _png(width: int, height: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (12, 34, 56)).save(buf, format="PNG")
    return buf.getvalue()


def test_oversized_image_is_stored_untouched_and_gets_no_thumbnail(monkeypatch):
    """Over the budget the bytes are kept and only the thumbnail is skipped."""
    monkeypatch.setattr(media_routes, "MAX_DECODE_PIXELS", 1_000)
    data = _png(40, 40)  # 1,600 pixels

    stored, thumbnail = media_routes._process_image(data, "image/png")

    assert stored == data, "the uploader's file must be stored exactly as sent"
    assert thumbnail is None


def test_image_inside_the_budget_still_gets_its_thumbnail():
    """The feature survives: a normal photo is recompressed and thumbnailed."""
    data = _png(64, 64)

    stored, thumbnail = media_routes._process_image(data, "image/png")

    assert stored is not None
    assert thumbnail is not None
    assert thumbnail[:2] == b"\xff\xd8", "thumbnail is still a JPEG"
    assert Image.open(io.BytesIO(thumbnail)).size <= (320, 320)


def test_pixel_budget_is_read_from_the_header_not_the_file_size():
    """A tiny file can declare a huge bitmap, which is the whole problem."""
    data = _png(1, 1)
    img = Image.open(io.BytesIO(data))
    assert len(data) < 1_000
    assert media_routes._pixel_count_exceeds(img, 0) is True
    assert media_routes._pixel_count_exceeds(img, 1) is False


def test_ocr_skips_an_oversized_image(monkeypatch, tmp_path):
    monkeypatch.setattr(ocr, "MAX_IMAGE_PIXELS", 1_000)
    path = tmp_path / "large.png"
    path.write_bytes(_png(40, 40))

    assert ocr.extract_text(str(path), "image/png") == ""


def test_ocr_still_reads_an_image_inside_the_budget(monkeypatch, tmp_path):
    monkeypatch.setattr(ocr.pytesseract, "image_to_string", lambda *a, **k: "hello")
    path = tmp_path / "small.png"
    path.write_bytes(_png(8, 8))

    assert ocr.extract_text(str(path), "image/png") == "hello"


def _pdf_with_pages(count: int) -> bytes:
    from PyPDF2 import PdfWriter

    writer = PdfWriter()
    for _ in range(count):
        writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_pdf_extraction_stops_at_the_page_cap():
    from PyPDF2 import PdfReader

    reader = PdfReader(io.BytesIO(_pdf_with_pages(5)))

    assert len(ocr._pdf_page_texts(reader, limit=2)) == 2
    assert len(ocr._pdf_page_texts(reader, limit=99)) == 5


def test_extract_text_uses_the_page_cap(monkeypatch, tmp_path):
    monkeypatch.setattr(ocr, "MAX_PDF_PAGES", 1)
    path = tmp_path / "many.pdf"
    path.write_bytes(_pdf_with_pages(4))

    seen: list[int] = []
    real = ocr._pdf_page_texts

    def spy(reader, limit=None):
        pages = real(reader, limit)
        seen.append(len(pages))
        return pages

    monkeypatch.setattr(ocr, "_pdf_page_texts", spy)
    ocr.extract_text(str(path), "application/pdf")

    assert seen == [1], "the configured cap must reach the parser"


def _docx_with_paragraphs(count: int, size: int) -> bytes:
    import docx

    document = docx.Document()
    for _ in range(count):
        document.add_paragraph("x" * size)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def test_docx_extraction_stops_at_the_paragraph_budget(monkeypatch, tmp_path):
    """A compressed archive can expand into more paragraphs than a worker has time for."""
    monkeypatch.setattr(ocr, "MAX_DOCX_PARAGRAPHS", 5)
    path = tmp_path / "many.docx"
    path.write_bytes(_docx_with_paragraphs(40, 10))

    text = ocr.extract_text(
        str(path),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )

    assert text.count("\n") <= 5, "extraction must stop at the paragraph budget"


def test_docx_extraction_stops_at_the_character_budget(monkeypatch, tmp_path):
    monkeypatch.setattr(ocr, "MAX_EXTRACTED_CHARS", 50)
    path = tmp_path / "wide.docx"
    path.write_bytes(_docx_with_paragraphs(20, 100))

    text = ocr.extract_text(
        str(path),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )

    assert len(text) <= 200, "extraction must stop at the character budget"


def _xlsx_with_rows(count: int) -> bytes:
    import openpyxl

    book = openpyxl.Workbook()
    sheet = book.active
    for index in range(count):
        sheet.append([f"row{index}", "value"])
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()


def test_xlsx_extraction_stops_at_the_row_budget(monkeypatch, tmp_path):
    monkeypatch.setattr(ocr, "MAX_SHEET_ROWS", 10)
    path = tmp_path / "many.xlsx"
    path.write_bytes(_xlsx_with_rows(200))

    text = ocr.extract_text(
        str(path),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    assert text.count("\n") <= 10, "extraction must stop at the row budget"


def _xlsx_with_gap(empty_until: int, marker: str) -> bytes:
    """A small workbook that declares many rows, almost all of them empty."""
    import openpyxl

    book = openpyxl.Workbook()
    sheet = book.active
    sheet.cell(row=1, column=1, value="first")
    sheet.cell(row=empty_until, column=1, value=marker)
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()


def test_xlsx_empty_rows_count_against_the_row_budget(monkeypatch, tmp_path):
    """Empty rows are still rows: a declared range must not be walked in full."""
    monkeypatch.setattr(ocr, "MAX_SHEET_ROWS", 10)
    path = tmp_path / "gap.xlsx"
    path.write_bytes(_xlsx_with_gap(500, "MARKER"))

    text = ocr.extract_text(
        str(path),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    assert "MARKER" not in text, "extraction must stop before walking empty rows"


def test_docx_does_not_overshoot_the_character_budget(monkeypatch, tmp_path):
    monkeypatch.setattr(ocr, "MAX_EXTRACTED_CHARS", 50)
    path = tmp_path / "one-long.docx"
    path.write_bytes(_docx_with_paragraphs(1, 500))

    text = ocr.extract_text(
        str(path),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )

    assert len(text) <= 50, "a paragraph longer than the budget must not be added"


def test_the_pixel_budget_fits_the_deployment_worker():
    """A 24 MP image must be refused: 400 MB of bitmap kills a 512 MB worker."""
    class _Header:
        size = (6000, 4000)  # 24,000,000 pixels

    assert media_routes._pixel_count_exceeds(_Header(), media_routes.MAX_DECODE_PIXELS)
    assert 6000 * 4000 > ocr.MAX_IMAGE_PIXELS


def test_archive_uncompressed_size_is_read_before_parsing(tmp_path):
    import zipfile as _zip

    path = tmp_path / "declared.docx"
    with _zip.ZipFile(path, "w", _zip.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", "a" * 5000)

    assert ocr._archive_uncompressed_bytes(str(path)) == 5000


def test_ocr_skips_a_document_whose_archive_expands_past_the_budget(monkeypatch, tmp_path):
    monkeypatch.setattr(ocr, "MAX_ARCHIVE_UNCOMPRESSED_BYTES", 1_000)
    path = tmp_path / "big.docx"
    path.write_bytes(_docx_with_paragraphs(5, 10))

    assert ocr.extract_text(
        str(path),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ) == ""


def test_ocr_still_extracts_a_document_inside_the_archive_budget(tmp_path):
    path = tmp_path / "small.docx"
    path.write_bytes(_docx_with_paragraphs(2, 5))

    text = ocr.extract_text(
        str(path),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )

    assert text.strip() != "", "an ordinary document must still be extracted"
