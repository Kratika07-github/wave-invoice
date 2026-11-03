import uuid
from pathlib import Path

from fastapi import UploadFile

# Local-disk storage for MVP — swap the two functions below for an S3/GCS
# client later without touching any router or schema. Root directory is
# gitignored; add "backend/uploads/" to .gitignore if it isn't there yet.
UPLOAD_ROOT = Path(__file__).resolve().parent.parent.parent / "uploads" / "receipts"

MAX_RECEIPT_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB
ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp", "application/pdf"}


def save_receipt_file(business_id: uuid.UUID, upload: UploadFile, contents: bytes) -> str:
    """Writes the uploaded file to disk and returns the path to store in
    the Receipt row. Caller is responsible for validating size/type before
    calling this."""
    business_dir = UPLOAD_ROOT / str(business_id)
    business_dir.mkdir(parents=True, exist_ok=True)

    safe_name = f"{uuid.uuid4()}_{Path(upload.filename or 'receipt').name}"
    dest = business_dir / safe_name
    dest.write_bytes(contents)
    return str(dest)


def delete_receipt_file(file_path: str) -> None:
    path = Path(file_path)
    if path.exists():
        path.unlink()