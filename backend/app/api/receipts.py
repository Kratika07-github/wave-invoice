import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.core.file_storage import existing_file
from app.core.receipt_storage import (
    ALLOWED_CONTENT_TYPES,
    MAX_RECEIPT_SIZE_BYTES,
    delete_receipt_file,
    save_receipt_file,
)
from app.db.session import get_db
from app.models.bill import Bill
from app.models.business import Business
from app.models.receipt import Receipt
from app.schemas.receipt import ReceiptOut, ReceiptUpdate

router = APIRouter(prefix="/api/businesses/{business_id}/receipts", tags=["receipts"])


def _get_receipt_or_404(db: Session, business_id: uuid.UUID, receipt_id: uuid.UUID) -> Receipt:
    receipt = db.query(Receipt).filter(Receipt.id == receipt_id, Receipt.business_id == business_id).first()
    if receipt is None:
        raise HTTPException(status_code=404, detail="Receipt not found")
    return receipt


@router.post("", response_model=ReceiptOut, status_code=201)
async def upload_receipt(
    file: UploadFile = File(...),
    bill_id: uuid.UUID | None = Form(default=None),
    vendor_name: str | None = Form(default=None),
    amount: str | None = Form(default=None),
    notes: str | None = Form(default=None),
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Receipt:
    if file.content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{file.content_type}'. Allowed: {', '.join(sorted(ALLOWED_CONTENT_TYPES))}",
        )

    contents = await file.read()
    if len(contents) > MAX_RECEIPT_SIZE_BYTES:
        raise HTTPException(status_code=400, detail="Receipt file exceeds the 10 MB limit")

    if bill_id is not None:
        bill = db.query(Bill).filter(Bill.id == bill_id, Bill.business_id == business.id).first()
        if bill is None:
            raise HTTPException(status_code=404, detail="Bill not found for this business")

    file_path = save_receipt_file(business.id, file, contents)

    receipt = Receipt(
        business_id=business.id,
        bill_id=bill_id,
        file_path=file_path,
        original_filename=file.filename or "receipt",
        content_type=file.content_type,
        size_bytes=len(contents),
        vendor_name=vendor_name,
        amount=amount,
        notes=notes,
    )
    db.add(receipt)
    db.commit()
    db.refresh(receipt)
    return receipt


@router.get("", response_model=list[ReceiptOut])
def list_receipts(
    bill_id: uuid.UUID | None = None,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> list[Receipt]:
    query = db.query(Receipt).filter(Receipt.business_id == business.id)
    if bill_id is not None:
        query = query.filter(Receipt.bill_id == bill_id)
    return query.order_by(Receipt.uploaded_at.desc()).all()


@router.get("/{receipt_id}", response_model=ReceiptOut)
def get_receipt(
    receipt_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Receipt:
    return _get_receipt_or_404(db, business.id, receipt_id)


@router.get("/{receipt_id}/file")
def download_receipt_file(
    receipt_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> FileResponse:
    receipt = _get_receipt_or_404(db, business.id, receipt_id)
    return FileResponse(
        path=existing_file(receipt.file_path),
        media_type=receipt.content_type or "application/octet-stream",
        filename=receipt.original_filename,
    )


@router.patch("/{receipt_id}", response_model=ReceiptOut)
def update_receipt(
    receipt_id: uuid.UUID,
    payload: ReceiptUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Receipt:
    """Lets you attach a standalone receipt to a bill after the fact, or
    correct the vendor/amount/date captured at upload time."""
    receipt = _get_receipt_or_404(db, business.id, receipt_id)
    data = payload.model_dump(exclude_unset=True)

    if "bill_id" in data and data["bill_id"] is not None:
        bill = db.query(Bill).filter(Bill.id == data["bill_id"], Bill.business_id == business.id).first()
        if bill is None:
            raise HTTPException(status_code=404, detail="Bill not found for this business")

    for field, value in data.items():
        setattr(receipt, field, value)

    db.commit()
    db.refresh(receipt)
    return receipt


@router.delete("/{receipt_id}", status_code=204)
def delete_receipt(
    receipt_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> None:
    receipt = _get_receipt_or_404(db, business.id, receipt_id)
    delete_receipt_file(receipt.file_path)
    db.delete(receipt)
    db.commit()