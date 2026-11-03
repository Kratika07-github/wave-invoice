import uuid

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
        from app.models.invoice import Invoice

        archived = (db.query(Invoice.id).filter(Invoice.customer_id == customer_id, Invoice.deleted_at.isnot(None))
                    .execution_options(include_archived=True).first())
        live = db.query(Invoice.id).filter(Invoice.customer_id == customer_id).first()
        if archived is not None and live is None:
            raise HTTPException(status_code=400, detail="This customer has invoices in the Archive. Delete them "
                                                        "permanently first, then delete the customer.") from None
        raise HTTPException(
            status_code=400, detail="This customer has invoices or estimates, so it can't be deleted."
        ) from None
    for path in paths:
        delete_file(path)