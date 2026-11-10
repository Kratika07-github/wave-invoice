"""For an outside scheduler (Render Cron Job, cron-job.org): runs the daily
notification checks for every business. Needs the header X-Cron-Secret with
CRON_SECRET from .env; with no CRON_SECRET set, this URL doesn't exist (404).
The checks also run by themselves when someone opens the app, so this is only
needed to get them on days nobody signs in."""

import hmac
from datetime import date

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.notification_checks import run_all
from app.db.session import get_db

router = APIRouter(prefix="/api/cron", tags=["cron"])


@router.post("/daily-checks")
def daily_checks(x_cron_secret: str | None = Header(default=None), db: Session = Depends(get_db)) -> dict:
    if not settings.cron_secret:
        raise HTTPException(status_code=404, detail="Not Found")
    if not x_cron_secret or not hmac.compare_digest(x_cron_secret, settings.cron_secret):
        raise HTTPException(status_code=403, detail="Wrong cron secret")
    from app.core import payment_reminders

    out = run_all(db, date.today())  # noqa: DTZ011
    now = payment_reminders.local_now()
    out["reminders"] = (payment_reminders.run_all_due(db, now.date()) if now.hour >= settings.reminders_hour
                        else "later today")
    return out
