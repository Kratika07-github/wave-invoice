"""Files attached to invoices and estimates (Wave's "Attachments" box).
Max 20 MB each, 10 per document. One router factory serves both."""

import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.core.file_storage import ATTACHMENT_TYPES, delete_file, existing_file, save_file
from app.db.session import get_db
from app.models.business import Business
from app.models.estimate import Estimate
from app.models.invoice import Invoice
from app.models.invoice_attachment import EstimateAttachment, InvoiceAttachment
from app.schemas.invoice_attachment import AttachmentOut

MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
MAX_ATTACHMENTS_PER_DOCUMENT = 10


def _make_router(parent_model, attachment_model, fk: str, segment: str, label: str) -> APIRouter:
    router = APIRouter(
        prefix=f"/api/businesses/{{business_id}}/{segment}/{{doc_id}}/attachments", tags=[f"{label}-attachments"]
    )
    fk_col = getattr(attachment_model, fk)

    def parent_or_404(db: Session, business_id: uuid.UUID, doc_id: uuid.UUID):
        doc = db.query(parent_model).filter(parent_model.id == doc_id, parent_model.business_id == business_id).first()
        if doc is None:
            raise HTTPException(status_code=404, detail=f"{label.capitalize()} not found")
        return doc

    def attachment_or_404(db: Session, doc_id: uuid.UUID, attachment_id: uuid.UUID):
        att = db.query(attachment_model).filter(attachment_model.id == attachment_id, fk_col == doc_id).first()
        if att is None:
            raise HTTPException(status_code=404, detail="Attachment not found")
        return att

    @router.get("", response_model=list[AttachmentOut])
    def list_attachments(
        doc_id: uuid.UUID, db: Session = Depends(get_db), business: Business = Depends(get_current_business)
    ):
        parent_or_404(db, business.id, doc_id)
        return db.query(attachment_model).filter(fk_col == doc_id).order_by(attachment_model.uploaded_at).all()

    @router.post("", response_model=AttachmentOut, status_code=201)
    async def upload_attachment(
        doc_id: uuid.UUID,
        file: UploadFile = File(...),
        db: Session = Depends(get_db),
        business: Business = Depends(get_current_business),
    ):
        doc = parent_or_404(db, business.id, doc_id)
        if db.query(attachment_model).filter(fk_col == doc.id).count() >= MAX_ATTACHMENTS_PER_DOCUMENT:
            raise HTTPException(status_code=400, detail=f"At most {MAX_ATTACHMENTS_PER_DOCUMENT} attachments allowed")
        if file.content_type not in ATTACHMENT_TYPES:
            raise HTTPException(
                status_code=400,
                detail="Unsupported file type. Upload a PDF, image, Word, Excel, PowerPoint, CSV, text or ZIP file.",
            )
        contents = await file.read()
        if len(contents) > MAX_ATTACHMENT_BYTES:
            raise HTTPException(status_code=400, detail="Attachments can be at most 20 MB")
        if not contents:
            raise HTTPException(status_code=400, detail="The file is empty")
        att = attachment_model(
            business_id=business.id,
            file_path=save_file(f"{label}-attachments", business.id, file.filename, contents),
            original_filename=(file.filename or "attachment")[:255],
            content_type=file.content_type,
            size_bytes=len(contents),
            **{fk: doc.id},
        )
        db.add(att)
        db.commit()
        db.refresh(att)
        return att

    @router.get("/{attachment_id}/file")
    def download_attachment(
        doc_id: uuid.UUID,
        attachment_id: uuid.UUID,
        db: Session = Depends(get_db),
        business: Business = Depends(get_current_business),
    ) -> FileResponse:
        parent_or_404(db, business.id, doc_id)
        att = attachment_or_404(db, doc_id, attachment_id)
        return FileResponse(
            path=existing_file(att.file_path), media_type=att.content_type or "application/octet-stream", filename=att.original_filename
        )

    @router.delete("/{attachment_id}", status_code=204)
    def delete_attachment(
        doc_id: uuid.UUID,
        attachment_id: uuid.UUID,
        db: Session = Depends(get_db),
        business: Business = Depends(get_current_business),
    ) -> None:
        parent_or_404(db, business.id, doc_id)
        att = attachment_or_404(db, doc_id, attachment_id)
        delete_file(att.file_path)
        db.delete(att)
        db.commit()

    return router


router = _make_router(Invoice, InvoiceAttachment, "invoice_id", "invoices", "invoice")
estimate_router = _make_router(Estimate, EstimateAttachment, "estimate_id", "estimates", "estimate")
