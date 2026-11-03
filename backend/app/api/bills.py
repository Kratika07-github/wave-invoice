import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_business
from app.core.bill_calc import generate_bill_number
from app.core.invoice_calc import calculate_invoice_totals, calculate_line_total
from app.db.session import get_db
from app.models.bill import Bill, BillLineItem, BillStatus
from app.models.business import Business
from app.models.vendor import Vendor
from app.schemas.bill import BillCreate, BillOut, BillStatusUpdate, BillUpdate

router = APIRouter(prefix="/api/businesses/{business_id}/bills", tags=["bills"])


def _get_bill_or_404(db: Session, business_id: uuid.UUID, bill_id: uuid.UUID) -> Bill:
    bill = (
        db.query(Bill)
        .options(selectinload(Bill.line_items))
        .filter(Bill.id == bill_id, Bill.business_id == business_id)
        .first()
    )
    if bill is None:
        raise HTTPException(status_code=404, detail="Bill not found")
    return bill


def _get_vendor_or_404(db: Session, business_id: uuid.UUID, vendor_id: uuid.UUID) -> Vendor:
    vendor = db.query(Vendor).filter(Vendor.id == vendor_id, Vendor.business_id == business_id).first()
    if vendor is None:
        raise HTTPException(status_code=404, detail="Vendor not found for this business")
    return vendor


def _build_line_items(payload_items) -> tuple[list[BillLineItem], list[Decimal]]:
    line_items, line_totals = [], []
    for idx, item in enumerate(payload_items):
        line_total = calculate_line_total(item.quantity, item.unit_price)
        line_items.append(
            BillLineItem(
                description=item.description,
                quantity=item.quantity,
                unit_price=item.unit_price,
                line_total=line_total,
                sort_order=idx,
            )
        )
        line_totals.append(line_total)
    return line_items, line_totals


@router.post("", response_model=BillOut, status_code=201)
def create_bill(
    payload: BillCreate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Bill:
    _get_vendor_or_404(db, business.id, payload.vendor_id)

    line_items, line_totals = _build_line_items(payload.line_items)
    subtotal, total = calculate_invoice_totals(line_totals, payload.discount_amount)

    bill = Bill(
        business_id=business.id,
        vendor_id=payload.vendor_id,
        bill_number=generate_bill_number(db, business.id),
        status=BillStatus.DRAFT,
        issue_date=payload.issue_date or date.today(),
        due_date=payload.due_date,
        subtotal=subtotal,
        discount_amount=payload.discount_amount,
        total=total,
        notes=payload.notes,
        line_items=line_items,
    )
    db.add(bill)
    db.commit()
    db.refresh(bill)
    return bill


@router.get("", response_model=list[BillOut])
def list_bills(
    db: Session = Depends(get_db), business: Business = Depends(get_current_business)
) -> list[Bill]:
    return (
        db.query(Bill)
        .options(selectinload(Bill.line_items))
        .filter(Bill.business_id == business.id)
        .order_by(Bill.created_at.desc())
        .all()
    )


@router.get("/{bill_id}", response_model=BillOut)
def get_bill(
    bill_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Bill:
    return _get_bill_or_404(db, business.id, bill_id)


@router.patch("/{bill_id}", response_model=BillOut)
def update_bill(
    bill_id: uuid.UUID,
    payload: BillUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Bill:
    bill = _get_bill_or_404(db, business.id, bill_id)
    if bill.status != BillStatus.DRAFT:
        raise HTTPException(status_code=400, detail="Only draft bills can be edited")

    data = payload.model_dump(exclude_unset=True)
    if "vendor_id" in data:
        _get_vendor_or_404(db, business.id, data["vendor_id"])
        bill.vendor_id = data["vendor_id"]
    if "issue_date" in data:
        bill.issue_date = data["issue_date"]
    if "due_date" in data:
        bill.due_date = data["due_date"]
    if "notes" in data:
        bill.notes = data["notes"]
    if "discount_amount" in data:
        bill.discount_amount = data["discount_amount"]

    if "line_items" in data:
        bill.line_items.clear()
        db.flush()
        line_items, line_totals = _build_line_items(payload.line_items)
        bill.line_items = line_items
    else:
        line_totals = [li.line_total for li in bill.line_items]

    subtotal, total = calculate_invoice_totals(line_totals, bill.discount_amount)
    bill.subtotal = subtotal
    bill.total = total

    db.commit()
    db.refresh(bill)
    return bill


@router.delete("/{bill_id}", status_code=204)
def delete_bill(
    bill_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> None:
    bill = _get_bill_or_404(db, business.id, bill_id)
    if bill.status != BillStatus.DRAFT:
        raise HTTPException(status_code=400, detail="Only draft bills can be deleted")
    db.delete(bill)
    db.commit()


_ALLOWED_TRANSITIONS: dict[BillStatus, set[BillStatus]] = {
    BillStatus.DRAFT: {BillStatus.UNPAID, BillStatus.CANCELLED},
    BillStatus.UNPAID: {BillStatus.OVERDUE, BillStatus.CANCELLED},
    BillStatus.PARTIALLY_PAID: {BillStatus.OVERDUE, BillStatus.CANCELLED},
    BillStatus.OVERDUE: {BillStatus.CANCELLED},
    BillStatus.PAID: set(),
    BillStatus.CANCELLED: set(),
}


@router.post("/{bill_id}/status", response_model=BillOut)
def update_bill_status(
    bill_id: uuid.UUID,
    payload: BillStatusUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Bill:
    bill = _get_bill_or_404(db, business.id, bill_id)

    if payload.status in (BillStatus.PAID, BillStatus.PARTIALLY_PAID):
        raise HTTPException(
            status_code=400,
            detail="Paid/partially-paid status is derived from recorded payments — use POST /bills/{bill_id}/payments instead.",
        )
    if payload.status not in _ALLOWED_TRANSITIONS.get(bill.status, set()):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot move bill from '{bill.status.value}' to '{payload.status.value}'",
        )

    bill.status = payload.status
    db.commit()
    db.refresh(bill)
    return bill