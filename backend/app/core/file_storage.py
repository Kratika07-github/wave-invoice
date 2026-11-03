"""Local-disk file storage for uploads (logos, invoice attachments).

Files live under backend/uploads/<area>/<business_id>/. Swap these functions
for S3/GCS at deploy time without touching any router or schema.
"""

import uuid
from pathlib import Path

UPLOAD_ROOT = Path(__file__).resolve().parent.parent.parent / "uploads"

IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
ATTACHMENT_TYPES = IMAGE_TYPES | {
    "application/pdf",
    "text/plain",
    "text/csv",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-powerpoint",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/zip",
}


def save_file(area: str, business_id: uuid.UUID, filename: str | None, contents: bytes) -> str:
    folder = UPLOAD_ROOT / area / str(business_id)
    folder.mkdir(parents=True, exist_ok=True)
    safe_name = Path(filename or "file").name.replace(" ", "_")[-120:]
    dest = folder / f"{uuid.uuid4()}_{safe_name}"
    dest.write_bytes(contents)
    return str(dest)


MISSING_FILE = "This file isn't available any more (the server was restarted or redeployed). Please upload it again."


def existing_file(file_path: str | None) -> str:
    """The path, if the file is still on disk; otherwise a clear 404 (on hosts
    without a permanent disk, uploads go away when the server restarts)."""
    from fastapi import HTTPException

    if not file_path or not Path(file_path).is_file():
        raise HTTPException(status_code=404, detail=MISSING_FILE)
    return file_path


def delete_file(file_path: str | None) -> None:
    if not file_path:
        return
    path = Path(file_path)
    # Only ever delete inside the uploads folder.
    if path.exists() and UPLOAD_ROOT in path.resolve().parents:
        path.unlink()
