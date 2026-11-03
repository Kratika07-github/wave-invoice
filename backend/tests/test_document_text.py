"""Text reading + type guessing for customer documents. Builds small sample
files on the fly (PDF via reportlab, Word, Excel, CSV)."""

from datetime import date

import pytest

from app.core.document_text import extract_text, guess_doc_type, unsupported_reason

docx = pytest.importorskip("docx")
openpyxl = pytest.importorskip("openpyxl")
canvas = pytest.importorskip("reportlab.pdfgen.canvas")


def _pdf(path, lines):
    c = canvas.Canvas(str(path))
    y = 800
    for line in lines:
        c.drawString(50, y, line)
        y -= 20
    c.showPage()
    c.save()


def test_text_pdf(tmp_path):
    p = tmp_path / "msa.pdf"
    _pdf(p, ["MASTER SERVICES AGREEMENT", "Payment terms: Net 45 days from invoice date.", "Currency: INR"])
    r = extract_text(p)
    assert r.status == "text_ready"
    assert r.page_count == 1
    assert "Net 45" in r.text


def test_scanned_pdf_has_no_text(tmp_path):
    p = tmp_path / "scan.pdf"
    c = canvas.Canvas(str(p))
    c.rect(50, 50, 400, 600, fill=1)  # an "image" with no text layer
    c.showPage()
    c.save()
    r = extract_text(p)
    assert r.status == "scanned"
    assert r.text is None


def test_docx_keeps_tables(tmp_path):
    p = tmp_path / "sow.docx"
    d = docx.Document()
    d.add_paragraph("Statement of Work No. 3 under the Master Services Agreement")
    t = d.add_table(rows=2, cols=3)
    for i, v in enumerate(["Resource", "Role", "Rate"]):
        t.cell(0, i).text = v
    for i, v in enumerate(["Rahul Sharma", "Java Developer", "1200/hour"]):
        t.cell(1, i).text = v
    d.save(p)
    r = extract_text(p)
    assert r.status == "text_ready"
    assert "Rahul Sharma | Java Developer | 1200/hour" in r.text
    assert guess_doc_type("contract.docx", r.text) == "sow"


def test_xlsx_rows(tmp_path):
    p = tmp_path / "oct.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "October"
    ws.append(["Date", "Candidate", "Hours"])
    ws.append([date(2026, 10, 1), "Rahul Sharma", 8.0])
    ws.append([date(2026, 10, 2), "Rahul Sharma", 7.5])
    wb.save(p)
    r = extract_text(p)
    assert r.status == "text_ready"
    assert "## Sheet: October" in r.text
    assert "2026-10-01 | Rahul Sharma | 8" in r.text
    assert "7.5" in r.text
    assert guess_doc_type("oct.xlsx", r.text) == "timesheet"


def test_csv_semicolon(tmp_path):
    p = tmp_path / "ts.csv"
    p.write_bytes("Name;Hours\nPriya;160\n".encode("utf-8-sig"))
    r = extract_text(p)
    assert r.text == "Name | Hours\nPriya | 160"


def test_empty_text_file_fails(tmp_path):
    p = tmp_path / "blank.txt"
    p.write_text("   \n")
    assert extract_text(p).status == "failed"


def test_image_is_scanned(tmp_path):
    p = tmp_path / "photo.jpg"
    p.write_bytes(b"\xff\xd8\xff")
    assert extract_text(p).status == "scanned"


def test_broken_file_fails_cleanly(tmp_path):
    p = tmp_path / "bad.pdf"
    p.write_bytes(b"not really a pdf")
    r = extract_text(p)
    assert r.status == "failed"
    assert r.error


@pytest.mark.parametrize(
    "name,expected",
    [
        ("MSA_ABC_2026.pdf", "msa"),
        ("Master Services Agreement - ABC.pdf", "msa"),
        ("SOW_Rahul.pdf", "sow"),
        ("Work Order 12.docx", "sow"),
        ("PO_4520.pdf", "po"),
        ("Purchase-Order-88.pdf", "po"),
        ("Timesheet_Oct.xlsx", "timesheet"),
        ("time sheet oct.csv", "timesheet"),
        ("rate card 2026.xlsx", "rate_card"),
        ("photo_profile.pdf", "other"),  # "po" inside a word isn't a PO
        ("report.pdf", "other"),
    ],
)
def test_guess_from_name(name, expected):
    assert guess_doc_type(name) == expected


def test_guess_from_text_prefers_title():
    assert guess_doc_type("x.pdf", "MASTER SERVICES AGREEMENT\nThis agreement ... statement of work") == "msa"
    assert guess_doc_type("x.pdf", "PURCHASE ORDER 4520\nissued under the Master Services Agreement") == "po"


def test_unsupported():
    assert unsupported_reason("a.pdf") is None
    assert "docx" in unsupported_reason("old.doc")
    assert "xlsx" in unsupported_reason("old.xls")
    assert unsupported_reason("run.exe")
