"""Sales taxes (GST, VAT, ...) a business can apply to invoice lines."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.db.session import get_db
from app.models.business import Business
from app.models.invoice import InvoiceLineItemTax
from app.models.sales_tax import SalesTax
from app.schemas.sales_tax import SalesTaxCreate, SalesTaxOut, SalesTaxUpdate

router = APIRouter(prefix="/api/businesses/{business_id}/sales-taxes", tags=["sales-taxes"])


def _get_or_404(db: Session, business_id: uuid.UUID, tax_id: uuid.UUID) -> SalesTax:
    tax = db.query(SalesTax).filter(SalesTax.id == tax_id, SalesTax.business_id == business_id).first()
    if tax is None:
        raise HTTPException(status_code=404, detail="Sales tax not found")
    return tax


@router.get("", response_model=list[SalesTaxOut])
def list_sales_taxes(
    include_archived: bool = False,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> list[SalesTax]:
    q = db.query(SalesTax).filter(SalesTax.business_id == business.id)
    if not include_archived:
        q = q.filter(SalesTax.archived.is_(False))
    return q.order_by(SalesTax.name, SalesTax.rate).all()


@router.post("", response_model=SalesTaxOut, status_code=201)
def create_sales_tax(
    payload: SalesTaxCreate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> SalesTax:
    tax = SalesTax(business_id=business.id, **payload.model_dump())
    db.add(tax)
    db.commit()
    db.refresh(tax)
    return tax


@router.patch("/{tax_id}", response_model=SalesTaxOut)
def update_sales_tax(
    tax_id: uuid.UUID,
    payload: SalesTaxUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> SalesTax:
    """Rate changes only affect invoices saved from now on — existing invoice
    lines keep the rate they were saved with."""
    tax = _get_or_404(db, business.id, tax_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        if value is not None or field in ("description", "tax_number"):
            setattr(tax, field, value)
    db.commit()
    db.refresh(tax)
    return tax


@router.delete("/{tax_id}", status_code=204)
def delete_sales_tax(
    tax_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> None:
    """Deletes an unused tax; a tax already on invoices is archived instead,
    so those invoices keep a link to it."""
    tax = _get_or_404(db, business.id, tax_id)
    in_use = db.query(InvoiceLineItemTax.id).filter(InvoiceLineItemTax.sales_tax_id == tax.id).first()
    if in_use:
        tax.archived = True
    else:
        db.delete(tax)
    db.commit()
