"""Turn scanned PDFs and photos into page images the vision model can read.

Uses pypdfium2 and Pillow, which pdfplumber already installs, so there is
nothing extra to set up.
"""

from __future__ import annotations

import io
from pathlib import Path

from app.core.document_text import IMAGE_EXT, PDF_EXT, extension

MAX_PAGES = 12  # 4 vision calls of 3 pages; enough for POs and timesheets
MAX_SIDE_PX = 1600  # readable text, small upload
MAX_IMAGE_BYTES = 3_500_000  # stay under Groq's 4 MB base64 limit
RENDER_DPI = 150


def page_images(path: str | Path, filename: str | None = None, max_pages: int = MAX_PAGES) -> tuple[list[bytes], int]:
    """JPEG bytes for the first `max_pages` pages, plus the total page count."""
    ext = extension(filename or str(path))
    if ext in PDF_EXT:
        return _pdf_pages(Path(path), max_pages)
    if ext in IMAGE_EXT:
        from PIL import Image, ImageOps

        with Image.open(path) as img:
            return [_to_jpeg(ImageOps.exif_transpose(img))], 1
    raise ValueError(f"Can't make page images from {ext or 'this file'}")


def _pdf_pages(path: Path, max_pages: int) -> tuple[list[bytes], int]:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(path))
    try:
        total = len(pdf)
        out = []
        for i in range(min(total, max_pages)):
            page = pdf[i]
            try:
                out.append(_to_jpeg(page.render(scale=RENDER_DPI / 72).to_pil()))
            finally:
                page.close()
        return out, total
    finally:
        pdf.close()


def _to_jpeg(img) -> bytes:
    img = img.convert("RGB")
    img.thumbnail((MAX_SIDE_PX, MAX_SIDE_PX))
    for quality in (80, 65, 50):
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality, optimize=True)
        if buf.tell() <= MAX_IMAGE_BYTES:
            return buf.getvalue()
    return buf.getvalue()
