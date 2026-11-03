import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.db.session import get_db
from app.models.business import Business
from app.models.product_service import ProductService
from app.schemas.product_service import ProductServiceCreate, ProductServiceOut, ProductServiceUpdate

router = APIRouter(prefix="/api/businesses/{business_id}/products-services", tags=["products-services"])


@router.post("", response_model=ProductServiceOut, status_code=201)
def create_product_service(
    payload: ProductServiceCreate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> ProductService:
    item = ProductService(business_id=business.id, **payload.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.get("", response_model=list[ProductServiceOut])
def list_products_services(
    db: Session = Depends(get_db), business: Business = Depends(get_current_business)
) -> list[ProductService]:
    return (
        db.query(ProductService)
        .filter(ProductService.business_id == business.id)
        .order_by(ProductService.name)
        .all()
    )


@router.get("/{item_id}", response_model=ProductServiceOut)
def get_product_service(
    item_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> ProductService:
    item = (
        db.query(ProductService)
        .filter(ProductService.id == item_id, ProductService.business_id == business.id)
        .first()
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Product/service not found")
    return item


@router.patch("/{item_id}", response_model=ProductServiceOut)
def update_product_service(
    item_id: uuid.UUID,
    payload: ProductServiceUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> ProductService:
    item = (
        db.query(ProductService)
        .filter(ProductService.id == item_id, ProductService.business_id == business.id)
        .first()
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Product/service not found")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(item, field, value)

    db.commit()
    db.refresh(item)
    return item


@router.delete("/{item_id}", status_code=204)
def delete_product_service(
    item_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> None:
    item = (
        db.query(ProductService)
        .filter(ProductService.id == item_id, ProductService.business_id == business.id)
        .first()
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Product/service not found")

    db.delete(item)
    db.commit()