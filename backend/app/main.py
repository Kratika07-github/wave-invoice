from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api import (
    auth, businesses, customers, estimates, invoices,
    payments, products_services, recurring_invoices, reminders,
    vendors, bills, bill_payments, receipts, dashboard, statements, sales_taxes, invoice_attachments,
    customer_documents, exchange_rates, billing_runs, document_inbox, ai_billing, email_intake, assistant,
    cron, search, activity, team, admin,
)
from app.core.config import settings
from app.models import _all as _models  # noqa: F401,E402 - every model loaded before the first request

app = FastAPI(title=settings.app_name)

# All Activity: every committed change is written to the activity log.
from app.core.activity import register as _register_activity  # noqa: E402

_register_activity()

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(businesses.router)
app.include_router(customers.router)
app.include_router(products_services.router)
app.include_router(invoices.router)
app.include_router(estimates.router)
app.include_router(recurring_invoices.router)
app.include_router(payments.router)
app.include_router(reminders.router)
app.include_router(vendors.router)        # NEW
app.include_router(bills.router)          # NEW
app.include_router(bill_payments.router)  # NEW
app.include_router(receipts.router)       # NEW
app.include_router(dashboard.router)
app.include_router(statements.router)
app.include_router(sales_taxes.router)
app.include_router(invoice_attachments.router)
app.include_router(invoice_attachments.estimate_router)
app.include_router(customer_documents.router)
app.include_router(customer_documents.counts_router)
app.include_router(exchange_rates.router)
app.include_router(billing_runs.router)
app.include_router(document_inbox.router)
app.include_router(ai_billing.router)
app.include_router(email_intake.router)
app.include_router(assistant.router)
app.include_router(search.router)
app.include_router(activity.router)
app.include_router(team.router)
app.include_router(team.invites_router)
app.include_router(admin.router)
app.include_router(cron.router)  # daily notification checks for an outside cron


@app.on_event("startup")
def _mongodb_indexes() -> None:
    # MongoDB: unique keys and lookup indexes (quick when they already exist)
    import logging

    from app.db.indexes import ensure_indexes

    try:
        ensure_indexes()
    except Exception:  # noqa: BLE001 - the app still starts; the log says why
        logging.getLogger(__name__).exception("couldn't create the MongoDB indexes")


@app.on_event("startup")
def _start_email_intake() -> None:
    # Timesheets by email: checks the mailbox in the background (only when
    # IMAP_HOST / IMAP_USER / IMAP_PASSWORD are set in .env).
    from app.core.email_intake import start_poller
    from app.core import payment_reminders

    start_poller()
    payment_reminders.start()  # payment reminders: once a day, after REMINDERS_HOUR


@app.on_event("shutdown")
def _stop_email_intake() -> None:
    from app.core.email_intake import stop_poller
    from app.core import payment_reminders

    stop_poller()
    payment_reminders.stop()


@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "app": settings.app_name}