import re
import logging
import zipfile
from typing import Set
import pytesseract
from PIL import Image
import PyPDF2
import docx
import openpyxl

from app.redis import get_user_keywords

logger = logging.getLogger(__name__)

# Bounds on what a single attachment may cost the extractor. Both are decode
# budgets, not file-size limits: the upload cap says nothing about how large a
# bitmap or how many pages the parser is asked to produce.
MAX_IMAGE_PIXELS = 20_000_000
MAX_PDF_PAGES = 50
# The same reasoning applies to the two zip-based formats: a DOCX or XLSX is a
# compressed archive, so a small file can expand into an unbounded number of
# paragraphs, rows or characters. Extraction stops when either budget runs out
# and returns what it has, which is what keyword alerting actually reads.
# A free instance has 512 MB and one worker. A decoded bitmap is roughly four
# bytes a pixel before any copy, so 20 million pixels is already 80 MB and a
# hundred million would be 400 MB - the whole worker, from one upload.
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
MAX_DOCX_PARAGRAPHS = 5_000
MAX_SHEET_ROWS = 5_000
MAX_EXTRACTED_CHARS = 200_000

def normalize_text(text: str) -> str:
    """Normalize text for keyword matching: lowercase, remove extra whitespace and punctuation."""
    # Convert to lowercase
    text = text.lower()
    # Replace non-alphanumeric characters (except spaces) with space
    text = re.sub(r'[^a-z0-9\s]', ' ', text)
    # Collapse multiple spaces
    text = re.sub(r'\s+', ' ', text).strip()
    return text

def _archive_uncompressed_bytes(path: str) -> int:
    """Total size the archive declares once expanded, from its central directory.

    Reads metadata only. The parsers expand the container before any of their
    own limits apply, so the decision has to be made before the parser is
    called, not during.
    """
    total = 0
    try:
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                total += info.file_size
    except Exception:
        return 0
    return total


def _docx_paragraph_texts(doc, limit: int | None = None) -> list[str]:
    """Paragraph text, stopping at the paragraph or character budget."""
    cap = MAX_DOCX_PARAGRAPHS if limit is None else limit
    text: list[str] = []
    budget = MAX_EXTRACTED_CHARS
    for para in doc.paragraphs[:cap]:
        value = para.text
        if budget - len(value) < 0:
            break
        text.append(value)
        budget -= len(value)
    return text


def _sheet_row_texts(wb, limit: int | None = None) -> list[str]:
    """Row text across every sheet, stopping at the row or character budget.

    openpyxl in read_only mode parses lazily, so breaking out of the loop stops
    the work rather than only discarding it.
    """
    cap = MAX_SHEET_ROWS if limit is None else limit
    text: list[str] = []
    budget = MAX_EXTRACTED_CHARS
    rows = 0
    for sheet in wb.worksheets:
        for row in sheet.iter_rows(values_only=True):
            # Every iterated row counts, empty or not: a sheet can declare
            # millions of empty rows from a dimension entry and a few styled
            # cells, and counting only the rows that produced text would walk
            # all of them without either budget ever running out.
            rows += 1
            if rows > cap or budget < 0:
                return text
            row_text = ' '.join(str(cell) for cell in row if cell is not None)
            if row_text:
                if budget - len(row_text) < 0:
                    return text
                text.append(row_text)
                budget -= len(row_text)
    return text


def _pdf_page_texts(reader, limit: int | None = None) -> list[str]:
    """Text from at most `limit` pages.

    A 50 MiB PDF can declare hundreds of thousands of pages, and extraction
    walks every one of them in the background task that runs it. The cap keeps
    one upload from occupying a worker indefinitely; the first pages are what
    keyword alerting actually reads.
    """
    cap = MAX_PDF_PAGES if limit is None else limit
    return [page.extract_text() for page in reader.pages[:cap]]


def extract_text(file_path: str, mime_type: str) -> str:
    """
    Extract text from a file based on its MIME type.
    Supports: images (via Tesseract), PDF, DOCX, XLSX, TXT.
    Returns empty string on failure.
    """
    try:
        if mime_type.startswith('image/'):
            # Use Tesseract OCR for images
            img = Image.open(file_path)
            width, height = img.size
            if width * height > MAX_IMAGE_PIXELS:
                logger.info("ocr_skipped_oversized_image: %s x %s", width, height)
                return ""
            # Configure Tesseract to use English and Arabic (if needed)
            # We'll use the default language (eng) but can be extended
            text = pytesseract.image_to_string(img, lang='eng+ara')
            return text

        elif mime_type == 'application/pdf':
            with open(file_path, 'rb') as f:
                reader = PyPDF2.PdfReader(f)
                return '\n'.join(_pdf_page_texts(reader))

        elif mime_type in ['application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                           'application/msword']:
            # .docx
            if _archive_uncompressed_bytes(file_path) > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
                logger.info("ocr_skipped_oversized_archive: %s", file_path)
                return ""
            doc = docx.Document(file_path)
            return '\n'.join(_docx_paragraph_texts(doc))

        elif mime_type in ['application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                           'application/vnd.ms-excel']:
            # .xlsx
            if _archive_uncompressed_bytes(file_path) > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
                logger.info("ocr_skipped_oversized_archive: %s", file_path)
                return ""
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            return '\n'.join(_sheet_row_texts(wb))

        elif mime_type.startswith('text/'):
            # Plain text, CSV, etc.
            with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                return f.read()

        else:
            logger.warning(f"Unsupported MIME type for OCR: {mime_type}")
            return ""

    except Exception as e:
        logger.error(f"OCR extraction failed for {file_path} ({mime_type}): {e}")
        return ""

def contains_keywords(text: str, keywords: Set[str]) -> bool:
    """
    Check if any of the keywords (already normalized) appear in the normalized text.
    """
    normalized = normalize_text(text)
    # Split into words and check for any keyword
    words = set(normalized.split())
    return bool(words & keywords)

async def load_user_keywords(user_id: str) -> Set[str]:
    """
    Load OCR keywords for a user from Redis.
    Returns an empty set if none or on error.

    Async because the underlying store is the application's async Redis client
    (app/redis.py). It was previously declared sync while its caller in
    media.py used it as a plain value, which worked only because the call it
    delegated to could never succeed.
    """
    return await get_user_keywords(user_id)
