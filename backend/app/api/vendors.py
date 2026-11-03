import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.db.session import get_db
from app.models.business import Business
from app.models.vendor import Vendor
from app.schemas.vendor import VendorCreate, VendorOut, VendorUpdate

router = APIRouter(prefix="/api/businesses/{business_id}/vendors", tags=["vendors"])


@router.post("", response_model=VendorOut, status_code=201)
def create_vendor(
    payload: VendorCreate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Vendor:
    vendor = Vendor(business_id=business.id, **payload.model_dump())
    db.add(vendor)
    db.commit()
    db.refresh(vendor)
    return vendor


@router.get("", response_model=list[VendorOut])
def list_vendors(
    db: Session = Depends(get_db), business: Business = Depends(get_current_business)
) -> list[Vendor]:
    return db.query(Vendor).filter(Vendor.business_id == business.id).order_by(Vendor.name).all()


@router.get("/{vendor_id}", response_model=VendorOut)
def get_vendor(
    vendor_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Vendor:
    vendor = db.query(Vendor).filter(Vendor.id == vendor_id, Vendor.business_id == business.id).first()
    if vendor is None:
        raise HTTPException(status_code=404, detail="Vendor not found")
    return vendor


@router.patch("/{vendor_id}", response_model=VendorOut)
def update_vendor(
    vendor_id: uuid.UUID,
    payload: VendorUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Vendor:
    vendor = db.query(Vendor).filter(Vendor.id == vendor_id, Vendor.business_id == business.id).first()
    if vendor is None:
        raise HTTPException(status_code=404, detail="Vendor not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(vendor, field, value)
    db.commit()
    db.refresh(vendor)
    return vendor


@router.delete("/{vendor_id}", status_code=204)
def delete_vendor(
    vendor_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> None:
    vendor = db.query(Vendor).filter(Vendor.id == vendor_id, Vendor.business_id == business.id).first()
    if vendor is None:
        raise HTTPException(status_code=404, detail="Vendor not found")
    db.delete(vendor)
    db.commit()