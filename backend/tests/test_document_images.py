"""Scanned PDF / photo -> JPEG page images for the vision model."""

import io

import pytest

from app.core.document_images import MAX_SIDE_PX, page_images

canvas = pytest.importorskip("reportlab.pdfgen.canvas")
Image = pytest.importorskip("PIL.Image")


def test_pdf_pages_render(tmp_path):
    p = tmp_path / "scan.pdf"
    c = canvas.Canvas(str(p))
    for i in range(4):
        c.drawString(50, 800, f"page {i}")
        c.showPage()
    c.save()
    images, total = page_images(p, max_pages=3)
    assert total == 4 and len(images) == 3
    img = Image.open(io.BytesIO(images[0]))
    assert img.format == "JPEG" and max(img.size) <= MAX_SIDE_PX


def test_photo_is_downscaled(tmp_path):
    p = tmp_path / "timesheet.png"
    Image.new("RGB", (4000, 3000), "white").save(p)
    images, total = page_images(p)
    assert total == 1
    assert max(Image.open(io.BytesIO(images[0])).size) == MAX_SIDE_PX
