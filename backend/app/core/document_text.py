"""Read plain text out of customer documents (MSA, SOW, PO, timesheets).

Pure functions on a file path, so they're easy to test and reuse. Phase 2
feeds this text to the LLM; spreadsheets come out as " | "-separated rows so
timesheet columns stay lined up.

Libraries: pdfplumber (PDF), python-docx (Word), openpyxl (Excel). They're
imported lazily so a missing package fails one upload with a clear message
instead of crashing the whole API at start-up.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

MAX_TEXT_CHARS = 500_000  # ~150 pages; more than any MSA we expect
MAX_SHEET_ROWS = 5_000
# A PDF page with less text than this is treated as a scanned image.
MIN_CHARS_PER_PAGE = 25

PDF_EXT = {".pdf"}
WORD_EXT = {".docx"}
EXCEL_EXT = {".xlsx", ".xlsm"}
CSV_EXT = {".csv"}
TEXT_EXT = {".txt"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
SUPPORTED_EXT = PDF_EXT | WORD_EXT | EXCEL_EXT | CSV_EXT | TEXT_EXT | IMAGE_EXT

# Old binary Office formats need extra system tools to read; ask for the
# modern format instead of silently failing.
LEGACY_EXT = {".doc": "Word .docx", ".xls": "Excel .xlsx"}


@dataclass
class TextResult:
    status: str  # "text_ready" | "scanned" | "failed"
    text: str | None = None
    page_count: int | None = None
    error: str | None = None


def extension(filename: str | None) -> str:
    return Path(filename or "").suffix.lower()


def unsupported_reason(filename: str | None) -> str | None:
    """Why this file can't be accepted, or None if it's fine."""
    ext = extension(filename)
    if ext in LEGACY_EXT:
        return f"{ext} is an old format. Please save it as {LEGACY_EXT[ext]} and upload again."
    if ext not in SUPPORTED_EXT:
        return "Unsupported file type. Upload a PDF, Word (.docx), Excel (.xlsx), CSV, text or image file."
    return None


def extract_text(path: str | Path, filename: str | None = None) -> TextResult:
    path = Path(path)
    ext = extension(filename or path.name)
    try:
        if ext in PDF_EXT:
            return _pdf(path)
        if ext in WORD_EXT:
            return _ready(_docx(path))
        if ext in EXCEL_EXT:
            return _ready(_xlsx(path))
        if ext in CSV_EXT:
            return _ready(_csv(path.read_bytes()))
        if ext in TEXT_EXT:
            return _ready(_decode(path.read_bytes()))
        if ext in IMAGE_EXT:
            return TextResult(status="scanned", page_count=1)
        return TextResult(status="failed", error=unsupported_reason(ext) or "Unsupported file type")
    except ImportError as exc:  # library not installed
        return TextResult(status="failed", error=f"Server is missing a library: {exc.name}. Run pip install -r requirements.txt")
    except Exception as exc:  # noqa: BLE001 — any parser error means "couldn't read"
        msg = str(exc) or exc.__class__.__name__
        if "password" in msg.lower() or "encrypt" in msg.lower():
            msg = "The file is password-protected. Remove the password and upload again."
        return TextResult(status="failed", error=f"Couldn't read the file: {msg}"[:500])


def _ready(text: str, page_count: int | None = None) -> TextResult:
    text = _tidy(text)
    if not text:
        return TextResult(status="failed", error="The file has no readable text.", page_count=page_count)
    return TextResult(status="text_ready", text=text[:MAX_TEXT_CHARS], page_count=page_count)


def _tidy(text: str) -> str:
    text = text.replace("\x00", "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ---------------------------------------------------------------- PDF


def _pdf(path: Path) -> TextResult:
    import pdfplumber

    pages: list[str] = []
    with pdfplumber.open(path) as pdf:
        for i, page in enumerate(pdf.pages, start=1):
            pages.append(f"--- Page {i} ---\n{page.extract_text() or ''}")
            if sum(len(p) for p in pages) > MAX_TEXT_CHARS:
                break
        count = len(pdf.pages)
    body_chars = sum(len(re.sub(r"--- Page \d+ ---|\s", "", p)) for p in pages)
    if count and body_chars < MIN_CHARS_PER_PAGE * count:
        return TextResult(status="scanned", page_count=count)
    return _ready("\n\n".join(pages), page_count=count)


# ---------------------------------------------------------------- Word


def _docx(path: Path) -> str:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = docx.Document(str(path))
    out: list[str] = []
    # Walk the body in order so tables stay next to the clause they belong to.
    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            text = Paragraph(child, document).text.strip()
            if text:
                out.append(text)
        elif tag == "tbl":
            for row in Table(child, document).rows:
                cells = _dedupe_merged([c.text.strip() for c in row.cells])
                if any(cells):
                    out.append(" | ".join(cells))
    return "\n".join(out)


def _dedupe_merged(cells: list[str]) -> list[str]:
    """Merged Word cells repeat their text once per grid column."""
    out: list[str] = []
    for c in cells:
        if not out or c != out[-1] or not c:
            out.append(c)
    return out


# ---------------------------------------------------------------- Excel / CSV


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == datetime.min.time() else value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return f"{value:.4f}".rstrip("0").rstrip(".")
    return str(value).strip()


def _rows_to_text(rows) -> list[str]:
    out: list[str] = []
    for row in rows:
        cells = [_cell(v) for v in row]
        while cells and not cells[-1]:
            cells.pop()
        if any(cells):
            out.append(" | ".join(cells))
        if len(out) >= MAX_SHEET_ROWS:
            out.append("... (more rows not shown)")
            break
    return out


def _xlsx(path: Path) -> str:
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        parts: list[str] = []
        for ws in wb.worksheets:
            lines = _rows_to_text(ws.iter_rows(values_only=True))
            if lines:
                parts.append(f"## Sheet: {ws.title}\n" + "\n".join(lines))
        return "\n\n".join(parts)
    finally:
        wb.close()


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _csv(raw: bytes) -> str:
    text = _decode(raw)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return "\n".join(_rows_to_text(csv.reader(io.StringIO(text), dialect)))


# ---------------------------------------------------------------- type guess

_NAME_PATTERNS: list[tuple[str, str]] = [
    ("timesheet", r"time[\s_-]?sheet|timecard|time[\s_-]?card|attendance|hours"),
    ("rate_card", r"rate[\s_-]?card"),
    ("po", r"(?<![a-z])p\.?o(?![a-z])|purchase[\s_-]?order"),
    ("sow", r"(?<![a-z])sow(?![a-z])|statement[\s_-]?of[\s_-]?work|work[\s_-]?order"),
    ("msa", r"(?<![a-z])msa(?![a-z])|master[\s_-]?(services?|staffing|consulting)?[\s_-]?agreement"),
]

_TEXT_PATTERNS: list[tuple[str, str]] = [
    ("timesheet", r"time\s?sheet|timecard|hours worked|total hours"),
    ("rate_card", r"rate card"),
    ("po", r"purchase order"),
    ("sow", r"statement of work|work order"),
    ("msa", r"master (services?|staffing|consulting)? ?agreement|services agreement"),
]


def guess_doc_type(filename: str | None, text: str | None = None) -> str:
    """Best guess from the file name, then from the document's opening lines.
    The user can always change it."""
    name = Path(filename or "").stem.lower()
    for doc_type, pattern in _NAME_PATTERNS:
        if re.search(pattern, name):
            return doc_type
    if text:
        head = text[:800].lower()
        # A SOW's title often says "...under the Master Services Agreement",
        # so the phrase that appears *first* is the document's own title.
        hits = [(m.start(), t) for t, p in _TEXT_PATTERNS if (m := re.search(p, head))]
        if hits:
            return min(hits)[1]
        if extension(filename) in EXCEL_EXT | CSV_EXT and re.search(r"\bhours?\b|\bhrs\b", text[:3000].lower()):
            return "timesheet"
    return "other"
