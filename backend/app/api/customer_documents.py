"""Customer documents: MSA / SOW / PO / timesheets uploaded once per customer.

Upload saves the file and returns at once with status "processing"; reading
and AI extraction run in a background task (see core/document_pipeline.py).
The UI polls the list while anything is still processing / extracting.
"""

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.core import llm
from app.core.billed_periods import overlapping_invoice
from app.core.document_extract import low_confidence_paths
from app.core.document_pipeline import extract_document, process_document
from app.core.document_text import guess_doc_type, unsupported_reason
from app.core.file_storage import delete_file, existing_file, save_file
from app.core.invoice_fill import SourceDoc, build_proposals
from app.db.session import get_db
from app.models.business import Business
from app.models.customer import Customer
from app.models.customer_document import CustomerDocument
from app.schemas.customer_document import (
    CustomerDocumentOut,
    CustomerDocumentText,
    CustomerDocumentUpdate,
    DocumentExtraction,
    FillRequest,
    UploadRejection,
    UploadResult,
)

MAX_DOCUMENT_BYTES = 25 * 1024 * 1024
MAX_FILES_PER_UPLOAD = 20
MAX_DOCUMENTS_PER_CUSTOMER = 200
STORAGE_AREA = "customer-documents"

router = APIRouter(
    prefix="/api/businesses/{business_id}/customers/{customer_id}/documents", tags=["customer-documents"]
)
counts_router = APIRouter(prefix="/api/businesses/{business_id}", tags=["customer-documents"])


# ---------------------------------------------------------------- helpers


def _customer_or_404(db: Session, business_id: uuid.UUID, customer_id: uuid.UUID) -> Customer:
    customer = db.query(Customer).filter(Customer.id == customer_id, Customer.business_id == business_id).first()
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return customer


def _document_or_404(db: Session, business_id: uuid.UUID, customer_id: uuid.UUID, doc_id: uuid.UUID) -> CustomerDocument:
    doc = (
        db.query(CustomerDocument)
        .filter(
            CustomerDocument.id == doc_id,
            CustomerDocument.customer_id == customer_id,
            CustomerDocument.business_id == business_id,
        )
        .first()
    )
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


# ---------------------------------------------------------------- endpoints


@router.get("", response_model=list[CustomerDocumentOut])
def list_documents(
    customer_id: uuid.UUID, db: Session = Depends(get_db), business: Business = Depends(get_current_business)
):
    _customer_or_404(db, business.id, customer_id)
    return (
        db.query(CustomerDocument)
        .filter(CustomerDocument.customer_id == customer_id, CustomerDocument.business_id == business.id)
        .order_by(CustomerDocument.uploaded_at.desc())
        .all()
    )


@router.post("", response_model=UploadResult, status_code=201)
async def upload_documents(
    customer_id: uuid.UUID,
    background: BackgroundTasks,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
):
    """Upload one or many files. Bad files are reported in `rejected`; the good
    ones are still saved."""
    customer = _customer_or_404(db, business.id, customer_id)
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise HTTPException(status_code=400, detail=f"Upload at most {MAX_FILES_PER_UPLOAD} files at a time")
    existing = db.query(CustomerDocument).filter(CustomerDocument.customer_id == customer.id).count()
    if existing + len(files) > MAX_DOCUMENTS_PER_CUSTOMER:
        raise HTTPException(
            status_code=400, detail=f"A customer can have at most {MAX_DOCUMENTS_PER_CUSTOMER} documents"
        )

    uploaded: list[CustomerDocument] = []
    rejected: list[UploadRejection] = []
    for upload in files:
        name = (upload.filename or "document")[:255]
        reason = unsupported_reason(name)
        contents = b"" if reason else await upload.read()
        if not reason and not contents:
            reason = "The file is empty"
        if not reason and len(contents) > MAX_DOCUMENT_BYTES:
            reason = "Files can be at most 25 MB"
        if reason:
            rejected.append(UploadRejection(filename=name, reason=reason))
            continue
        doc = CustomerDocument(
            business_id=business.id,
            customer_id=customer.id,
            doc_type=guess_doc_type(name),
            status="processing",
            file_path=save_file(STORAGE_AREA, business.id, name, contents),
            original_filename=name,
            content_type=upload.content_type,
            size_bytes=len(contents),
        )
        db.add(doc)
        uploaded.append(doc)

    db.commit()
    for doc in uploaded:
        db.refresh(doc)
        background.add_task(process_document, doc.id)
    return UploadResult(
        uploaded=[CustomerDocumentOut.model_validate(d) for d in uploaded],
        rejected=rejected,
    )


@router.patch("/{doc_id}", response_model=CustomerDocumentOut)
def update_document(
    customer_id: uuid.UUID,
    doc_id: uuid.UUID,
    payload: CustomerDocumentUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
):
    doc = _document_or_404(db, business.id, customer_id, doc_id)
    doc.doc_type = payload.doc_type
    db.commit()
    db.refresh(doc)
    return doc


@router.post("/{doc_id}/reprocess", response_model=CustomerDocumentOut)
def reprocess_document(
    customer_id: uuid.UUID,
    doc_id: uuid.UUID,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
):
    """Retry reading a file that failed (e.g. after installing a library)."""
    doc = _document_or_404(db, business.id, customer_id, doc_id)
    doc.status = "processing"
    doc.error = None
    db.commit()
    db.refresh(doc)
    background.add_task(process_document, doc.id)
    return doc


@router.post("/{doc_id}/extract", response_model=CustomerDocumentOut)
def extract_again(
    customer_id: uuid.UUID,
    doc_id: uuid.UUID,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
):
    """Run AI extraction again (after a rate limit, a model change, or a type fix)."""
    doc = _document_or_404(db, business.id, customer_id, doc_id)
    if not llm.is_enabled():
        raise HTTPException(status_code=400, detail="AI extraction is off. Add GROQ_API_KEY to backend/.env and restart.")
    if not doc.text_content:
        raise HTTPException(status_code=400, detail="This document has no readable text to extract from.")
    doc.status = "extracting"
    doc.error = None
    db.commit()
    db.refresh(doc)
    background.add_task(extract_document, doc.id)
    return doc


@router.post("/fill-invoice")
def fill_invoice(
    customer_id: uuid.UUID,
    payload: FillRequest,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> dict:
    """Invoice drafts built from this customer's extracted documents. Nothing
    is saved: the editor fills its form with these and the user saves."""
    customer = _customer_or_404(db, business.id, customer_id)
    q = db.query(CustomerDocument).filter(
        CustomerDocument.customer_id == customer.id,
        CustomerDocument.business_id == business.id,
        CustomerDocument.status == "extracted",
    )
    if payload.document_ids is not None:
        q = q.filter(CustomerDocument.id.in_(payload.document_ids))
    docs = q.all()
    result = build_proposals(
        [
            SourceDoc(
                id=str(d.id),
                doc_type=d.doc_type,
                uploaded_at=d.uploaded_at,
                values=d.extracted_data or {},
                confidence=d.field_confidence or {},
            )
            for d in docs
        ],
        customer_name=customer.company or customer.name,
    )
    for p in result["proposals"]:
        dup = overlapping_invoice(db, business.id, customer.id, p["label"], p.get("period_start"), p.get("period_end"),
                                  [ln["name"] for ln in p["lines"]], exclude_id=payload.invoice_id)
        p["existing_invoice"] = {"id": str(dup.id), "number": dup.invoice_number} if dup else None
    result["document_ids"] = [str(d.id) for d in docs]
    return result


@router.get("/{doc_id}/extraction", response_model=DocumentExtraction)
def document_extraction(
    customer_id: uuid.UUID,
    doc_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
):
    doc = _document_or_404(db, business.id, customer_id, doc_id)
    conf = doc.field_confidence or {}
    data = dict(doc.extracted_data or {})
    data.pop("evidence", None)  # quotes stay server-side; the UI shows values only
    return DocumentExtraction(
        id=doc.id,
        status=doc.status,
        values=data or None,
        confidence=conf,
        review_fields=low_confidence_paths(conf),
        model=doc.extraction_model,
        extracted_at=doc.extracted_at,
    )


@router.get("/{doc_id}/text", response_model=CustomerDocumentText)
def document_text(
    customer_id: uuid.UUID,
    doc_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
):
    doc = _document_or_404(db, business.id, customer_id, doc_id)
    return CustomerDocumentText(id=doc.id, status=doc.status, text=doc.text_content)


@router.get("/{doc_id}/file")
def download_document(
    customer_id: uuid.UUID,
    doc_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> FileResponse:
    doc = _document_or_404(db, business.id, customer_id, doc_id)
    return FileResponse(
        path=existing_file(doc.file_path),
        media_type=doc.content_type or "application/octet-stream",
        filename=doc.original_filename,
    )


@router.delete("/{doc_id}", status_code=204)
def delete_document(
    customer_id: uuid.UUID,
    doc_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> None:
    doc = _document_or_404(db, business.id, customer_id, doc_id)
    delete_file(doc.file_path)
    db.delete(doc)
    db.commit()


@counts_router.get("/ai-status")
def ai_status(business: Business = Depends(get_current_business)) -> dict:
    """Whether AI extraction is set up (provider + model names, never the key)."""
    return llm.describe()


@counts_router.get("/customer-document-counts", response_model=dict[str, int])
def document_counts(db: Session = Depends(get_db), business: Business = Depends(get_current_business)):
    """{customer_id: number of documents} for the Customers list column."""
    rows = (
        db.query(CustomerDocument.customer_id, func.count(CustomerDocument.id))
        .filter(CustomerDocument.business_id == business.id)
        .group_by(CustomerDocument.customer_id)
        .all()
    )
    return {str(cid): n for cid, n in rows}

