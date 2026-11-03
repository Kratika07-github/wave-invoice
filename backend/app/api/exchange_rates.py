"""GET the day's exchange rate into the business's home currency, so the
invoice / estimate editor can fill "1 USD = ? INR" by itself."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.deps import get_current_business
from app.core.fx_rates import FxError, get_rate
from app.models.business import Business

router = APIRouter(prefix="/api/businesses/{business_id}", tags=["exchange-rates"])


@router.get("/exchange-rate")
def exchange_rate(
    currency: str = Query(..., pattern=r"^[A-Za-z]{3}$"),
    on: date | None = Query(default=None, alias="date"),
    business: Business = Depends(get_current_business),
) -> dict:
    home = (business.currency or "INR").upper()
    try:
        fx = get_rate(currency, home, on or date.today())  # noqa: DTZ011 — local invoice date
    except FxError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    return {
        "from": fx.base,
        "to": fx.quote,
        "rate": str(fx.rate.normalize()),
        "rate_date": fx.rate_date.isoformat(),
        "source": fx.source,
    }
