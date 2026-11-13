import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.core.file_storage import delete_file
from app.db.session import get_db
from app.models.business import Business
from app.models.customer import Customer
from app.models.customer_document import CustomerDocument
from app.schemas.customer import CustomerCreate, CustomerOut, CustomerUpdate

router = APIRouter(prefix="/api/businesses/{business_id}/customers", tags=["customers"])


@router.post("", response_model=CustomerOut, status_code=201)
def create_customer(
    payload: CustomerCreate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Customer:
    customer = Customer(business_id=business.id, **payload.model_dump())
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return customer


@router.get("", response_model=list[CustomerOut])
def list_customers(
    db: Session = Depends(get_db), business: Business = Depends(get_current_business)
) -> list[Customer]:
    return db.query(Customer).filter(Customer.business_id == business.id).order_by(Customer.name).all()


@router.get("/archived-match")
def archived_match(
    name: str, db: Session = Depends(get_db), business: Business = Depends(get_current_business)
) -> dict | None:
    """An archived customer with this company name (New Customer warns instead
    of making a second one)."""
    from app.core.document_assign import same_company

    name = (name or "").strip()
    if len(name) < 2:
        return None
    for c in db.query(Customer).filter(Customer.business_id == business.id, Customer.archived_at.isnot(None)):
        if any(n and same_company(name, n) for n in (c.company, c.name, *(c.aliases or []))):
            return {"id": str(c.id), "name": c.company or c.name}
    return None


def _owned(db: Session, business: Business, customer_id: uuid.UUID) -> Customer:
    customer = db.query(Customer).filter(Customer.id == customer_id, Customer.business_id == business.id).first()
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return customer


def _records(db: Session, customer: Customer) -> dict:
    """What this customer has that must be kept (so it can't be deleted)."""
    from app.models.estimate import Estimate
    from app.models.invoice import Invoice, InvoiceStatus

    invoices = (db.query(Invoice).filter(Invoice.customer_id == customer.id)
                .execution_options(include_archived=True).all())
    estimates = (db.query(Estimate.id).filter(Estimate.customer_id == customer.id)
                 .execution_options(include_archived=True).count())
    open_ = {InvoiceStatus.SENT, InvoiceStatus.VIEWED, InvoiceStatus.PARTIALLY_PAID, InvoiceStatus.OVERDUE}
    unpaid = sorted((i for i in invoices if i.deleted_at is None and i.status in open_ and i.amount_due > 0),
                    key=lambda i: i.invoice_number or "")
    totals: dict[str, Decimal] = {}
    for i in unpaid:
        totals[i.currency] = totals.get(i.currency, Decimal("0")) + i.amount_due
    return {
        "invoices": len(invoices),
        "void": sum(1 for i in invoices if i.status == InvoiceStatus.VOID),
        "estimates": estimates,
        "unpaid": [{"id": str(i.id), "number": i.invoice_number, "amount_due": str(i.amount_due), "currency": i.currency}
                   for i in unpaid],
        "unpaid_totals": [{"currency": c, "amount": str(a.quantize(Decimal("0.01")))} for c, a in sorted(totals.items())],
    }


@router.get("/{customer_id}/delete-check")
def delete_check(
    customer_id: uuid.UUID, db: Session = Depends(get_db), business: Business = Depends(get_current_business)
) -> dict:
    """Before Delete: a customer with invoices or estimates is kept for the
    records, so the app offers Archive instead (unless it still owes money)."""
    customer = _owned(db, business, customer_id)
    r = _records(db, customer)
    return {**r, "can_delete": r["invoices"] == 0 and r["estimates"] == 0, "can_archive": True,
            "archived": customer.archived_at is not None}


@router.post("/{customer_id}/archive", response_model=CustomerOut)
def archive_customer(
    customer_id: uuid.UUID, db: Session = Depends(get_db), business: Business = Depends(get_current_business)
) -> Customer:
    """Hide the customer from lists and pickers. Its invoices, documents and
    statements stay. Unpaid invoices stay unpaid (still in Invoices and still
    owed, payments can still be recorded); only their payment reminders stop.
    The app warns about them before archiving (delete-check "unpaid")."""
    customer = _owned(db, business, customer_id)
    if customer.archived_at is None:
        customer.archived_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(customer)
    return customer


@router.post("/{customer_id}/restore", response_model=CustomerOut)
def restore_customer(
    customer_id: uuid.UUID, db: Session = Depends(get_db), business: Business = Depends(get_current_business)
) -> Customer:
    """Back in every list. Documents uploaded for it while archived are filed now."""
    from app.core.document_assign import refile_waiting

    customer = _owned(db, business, customer_id)
    if customer.archived_at is not None:
        customer.archived_at = None
        db.commit()
        refile_waiting(db, business.id)
        db.commit()
        db.refresh(customer)
    return customer


@router.get("/{customer_id}", response_model=CustomerOut)
def get_customer(
    customer_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Customer:
    customer = (
        db.query(Customer)
        .filter(Customer.id == customer_id, Customer.business_id == business.id)
        .first()
    )
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return customer


@router.patch("/{customer_id}", response_model=CustomerOut)
def update_customer(
    customer_id: uuid.UUID,
    payload: CustomerUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Customer:
    customer = (
        db.query(Customer)
        .filter(Customer.id == customer_id, Customer.business_id == business.id)
        .first()
    )
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(customer, field, value)

    db.commit()
    db.refresh(customer)
    return customer


@router.delete("/{customer_id}", status_code=204)
def delete_customer(
    customer_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> None:
    customer = (
        db.query(Customer)
        .filter(Customer.id == customer_id, Customer.business_id == business.id)
        .first()
    )
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")

    # Document rows go with the customer (FK cascade); their files are removed
    # from disk only once the delete has actually gone through.
    paths = [p for (p,) in db.query(CustomerDocument.file_path).filter(CustomerDocument.customer_id == customer.id)]
    db.delete(customer)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        from app.models.invoice import Invoice, InvoiceStatus

        archived = (db.query(Invoice.id).filter(Invoice.customer_id == customer_id, Invoice.deleted_at.isnot(None))
                    .execution_options(include_archived=True).first())
        live = db.query(Invoice.id).filter(Invoice.customer_id == customer_id).first()
        void = (db.query(Invoice.id).filter(Invoice.customer_id == customer_id, Invoice.status == InvoiceStatus.VOID)
                .execution_options(include_archived=True).first())
        if void is not None and live is None:
            raise HTTPException(status_code=400, detail="This customer has void invoices, which are kept for your records, "
                                                        "so the customer can't be deleted.") from None
        if archived is not None and live is None:
            raise HTTPException(status_code=400, detail="This customer has invoices in the Archive. Delete them "
                                                        "permanently first, then delete the customer.") from None
        raise HTTPException(
            status_code=400, detail="This customer has invoices or estimates, so it can't be deleted."
        ) from None
    for path in paths:
        delete_file(path)