"""Email an invoice to the customer from a mailbox connected in the app.

The same mailbox + app password that reads timesheets (IMAP) sends the mail
(SMTP), so the invoice really comes from that Gmail / Yahoo / Zoho address, shows
in its Sent folder, and replies come back there. Nothing goes through a third-party
email service.

SMTP needs ports 587 / 465 open: fine on a computer or a paid server, but Render's
free plan blocks them, and then a clear message says so (nothing else breaks).
"""

from __future__ import annotations

import imaplib
import logging
import re
import smtplib
import socket
import ssl
import time
from datetime import date, datetime, timezone
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from sqlalchemy.orm import Session

from app.core import email_intake
from app.core.invoice_pdf import generate_invoice_pdf
from app.models.business import Business
from app.models.customer import Customer
from app.models.invoice import Invoice, InvoiceStatus
from app.models.invoice_email import InvoiceEmail

log = logging.getLogger(__name__)

EMAIL_RE = re.compile(r"^[^@\s,;<>]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
MAX_RECIPIENTS = 10
TIMEOUT = 25

# the mail server for sending, from the one used for reading
SMTP_HOSTS = {
    "imap.gmail.com": "smtp.gmail.com",
    "imap.mail.yahoo.com": "smtp.mail.yahoo.com",
    "imap.zoho.com": "smtp.zoho.com",
    "imap.zoho.in": "smtp.zoho.in",
    "imap.mail.me.com": "smtp.mail.me.com",
    "imap.aol.com": "smtp.aol.com",
    "imap.gmx.com": "mail.gmx.com",
    "imap.rediffmail.com": "smtp.rediffmail.com",
}
# servers that keep a copy in Sent by themselves (others get one put there)
SAVES_SENT_ITSELF = {"smtp.gmail.com"}
SENT_FOLDERS = ("Sent", "Sent Items", "Sent Messages", "INBOX.Sent")


class EmailError(Exception):
    """Something the person can act on (shown as is)."""


def smtp_host_for(imap_host: str) -> str:
    h = (imap_host or "").strip().lower()
    if h in SMTP_HOSTS:
        return SMTP_HOSTS[h]
    return "smtp." + h[len("imap."):] if h.startswith("imap.") else h


# ---------------------------------------------------------------- mailboxes


def senders(db: Session, business: Business) -> list[dict]:
    """Mailboxes this business can send from: [{id, address}] (app ones, then the .env one)."""
    out = [{"id": str(m.id), "address": m.address} for m in email_intake.app_mailboxes(db, business.id, only_enabled=False)]
    if email_intake.env_mailbox_used(db, business.id):
        from app.core.config import settings

        out.append({"id": "env", "address": settings.imap_user.strip().lower()})
    return out


def _login_box(db: Session, business: Business, sender_id: str) -> dict:
    from app.models.email_intake import EmailMailbox

    if sender_id == "env":
        if not email_intake.env_mailbox_used(db, business.id):
            raise EmailError("That mailbox isn't connected any more. Pick another one.")
        return email_intake.box_of(None, "env")
    try:
        box = db.query(EmailMailbox).filter(EmailMailbox.business_id == business.id,
                                            EmailMailbox.id == sender_id).first()
    except Exception:  # noqa: BLE001 — not an id
        box = None
    if box is None:
        raise EmailError("That mailbox isn't connected any more. Pick another one.")
    try:
        return email_intake.box_of(box, "app")
    except email_intake.IntakeError as exc:
        raise EmailError(str(exc)) from exc


# ---------------------------------------------------------------- what's filled in


def _money(amount, currency: str) -> str:
    return f"{currency} {float(amount):,.2f}"


def _nice(d: date | str | None) -> str | None:
    if not d:
        return None
    if isinstance(d, str):
        try:
            d = date.fromisoformat(d[:10])
        except ValueError:
            return d
    return f"{d.day} {d:%b %Y}"


def customer_email(db: Session, business: Business, invoice: Invoice) -> str | None:
    """Where invoices go: "Send invoices to" from their PO / MSA / SOW, else the customer's email."""
    from app.assistant import data as D

    try:
        send_to = D.customer_terms(db, business, date.today(), invoice.customer_id).get("send_to")  # noqa: DTZ011
    except Exception:  # noqa: BLE001
        send_to = None
    for cand in (send_to, (db.get(Customer, invoice.customer_id) or Customer()).email):
        cand = (str(cand or "")).strip()
        first = re.split(r"[\s,;]+", cand)[0] if cand else ""
        if EMAIL_RE.match(first):
            return first.lower()
    return None


def was_emailed(db: Session, invoice: Invoice) -> bool:
    return db.query(InvoiceEmail.id).filter(InvoiceEmail.invoice_id == invoice.id,
                                             InvoiceEmail.status == "sent").first() is not None


def defaults(db: Session, business: Business, invoice: Invoice) -> dict:
    """The dialog, filled in from this invoice: from, to, subject, message."""
    customer = db.get(Customer, invoice.customer_id)
    who = (customer.company or customer.name) if customer else "there"
    due_amount = max(float(invoice.total) - float(invoice.amount_paid or 0), 0)
    fs = invoice.fill_source or {}
    period = None
    if fs.get("period_start") and fs.get("period_end"):
        period = f"{_nice(fs['period_start'])} – {_nice(fs['period_end'])}"
    reminder = was_emailed(db, invoice) and due_amount > 0 and invoice.status != InvoiceStatus.DRAFT
    due = _nice(invoice.due_date)

    if reminder:
        subject = f"Reminder: Invoice {invoice.invoice_number} is due on {due}"
        first = (f"This is a reminder that invoice {invoice.invoice_number} for "
                 f"{_money(due_amount, invoice.currency)} is due on {due}.")
    else:
        subject = f"Invoice {invoice.invoice_number} from {business.name}"
        amount = _money(invoice.total, invoice.currency)
        if float(invoice.amount_paid or 0) > 0 and due_amount > 0:
            amount += f" ({_money(due_amount, invoice.currency)} still due)"
        first = f"Please find attached invoice {invoice.invoice_number} for {amount}"
        first += f" (period: {period})" if period else ""
        first += f", due on {due}." if due else "."
    lines = [f"Hi {who} team,", "", first]
    if invoice.po_number:
        lines += ["", f"PO: {invoice.po_number}"]
    lines += ["", "If you have any questions, just reply to this email.", "", "Thanks,", business.name]

    options = senders(db, business)
    chosen = business.invoice_email_from if any(o["id"] == business.invoice_email_from for o in options) else None
    return {
        "senders": options,
        "from_id": chosen or (options[0]["id"] if options else None),
        "to": customer_email(db, business, invoice),
        "cc": [],
        "subject": subject,
        "message": "\n".join(lines),
        "attachment": f"{_safe_name(invoice.invoice_number)}.pdf",
        "reminder": reminder,
    }


def _safe_name(number: str) -> str:
    return "".join(c for c in number if c.isalnum() or c in "-_") or "invoice"


def history(db: Session, invoice: Invoice) -> list[InvoiceEmail]:
    return (db.query(InvoiceEmail).filter(InvoiceEmail.invoice_id == invoice.id)
            .order_by(InvoiceEmail.sent_at.desc()).limit(20).all())


# ---------------------------------------------------------------- sending


def clean_addresses(values: list[str] | None, what: str) -> list[str]:
    out: list[str] = []
    for v in values or []:
        for part in re.split(r"[\s,;]+", v or ""):
            part = part.strip().lower()
            if not part:
                continue
            if not EMAIL_RE.match(part):
                raise EmailError(f"\"{part}\" in {what} isn't an email address.")
            if part not in out:
                out.append(part)
    return out


def _smtp_send(box: dict, msg: EmailMessage) -> None:
    """Log in to the mailbox's mail server and send. Swapped out in tests."""
    host = smtp_host_for(box["host"])
    context = ssl.create_default_context()
    last: Exception | None = None
    for port in (587, 465):
        try:
            if port == 465:
                server = smtplib.SMTP_SSL(host, port, timeout=TIMEOUT, context=context)
            else:
                server = smtplib.SMTP(host, port, timeout=TIMEOUT)
            with server:
                if port == 587:
                    server.starttls(context=context)
                server.login(box["user"], box["password"])
                server.send_message(msg)
            return
        except smtplib.SMTPAuthenticationError as exc:
            raise EmailError("The mailbox refused the login. Check its app password (Gmail needs an app password, "
                             "not the normal one), or reconnect the mailbox.") from exc
        except smtplib.SMTPRecipientsRefused as exc:
            bad = ", ".join(exc.recipients.keys()) if getattr(exc, "recipients", None) else "a recipient"
            raise EmailError(f"The mail server refused {bad}. Check the address.") from exc
        except smtplib.SMTPDataError as exc:
            text = (exc.smtp_error or b"").decode(errors="ignore")[:200] if isinstance(exc.smtp_error, bytes) else str(exc)
            if exc.smtp_code in (421, 450, 451, 452, 550, 554) and re.search(r"limit|quota|exceed", text, re.I):
                raise EmailError("This mailbox has reached its sending limit for today. Try again tomorrow.") from exc
            raise EmailError(f"The mail server didn't accept the email: {text or exc}") from exc
        except (OSError, socket.timeout, smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError) as exc:
            last = exc  # try the other port
            continue
    raise EmailError(
        f"Couldn't reach the mail server ({host}). If the app runs on Render's free plan, sending email isn't "
        "possible there (Render blocks it); it works on your computer or a paid server."
    ) from last


def _save_to_sent(box: dict, msg: EmailMessage) -> None:
    """Put a copy in the mailbox's Sent folder (Gmail does this by itself). Best effort."""
    if smtp_host_for(box["host"]) in SAVES_SENT_ITSELF:
        return
    try:
        conn = email_intake._connect(box)
    except Exception:  # noqa: BLE001
        return
    try:
        raw = msg.as_bytes()
        for folder in SENT_FOLDERS:
            try:
                typ, _ = conn.append(email_intake._quote(folder), r"(\Seen)", imaplib.Time2Internaldate(time.time()), raw)
            except Exception:  # noqa: BLE001
                continue
            if typ == "OK":
                return
    finally:
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass


def check_sendable(invoice: Invoice) -> None:
    if invoice.deleted_at is not None:
        raise EmailError("This invoice is in the Archive. Restore it first.")
    if invoice.status in (InvoiceStatus.CANCELLED, InvoiceStatus.VOID):
        raise EmailError("This invoice is void, so it can't be emailed.")
    if ((invoice.fill_source or {}).get("ai") or {}).get("awaiting_approval") and invoice.status == InvoiceStatus.DRAFT:
        raise EmailError("This AI invoice is waiting for approval. Approve it first, then email it.")


def deliver(db: Session, business: Business, invoice: Invoice, *, sender_id: str, to: list[str], cc: list[str] | None,
            subject: str, message: str, sent_by: str | None) -> InvoiceEmail:
    """Build the email (PDF attached) and send it. Adds a sent / failed record to `db` (caller commits);
    raises EmailError (after adding the failed record) when it didn't go."""
    to = clean_addresses(to, "To")
    cc = clean_addresses(cc, "CC")
    if not to:
        raise EmailError("Add the customer's email address in To.")
    if len(to) + len(cc) > MAX_RECIPIENTS:
        raise EmailError(f"Send to at most {MAX_RECIPIENTS} addresses at once.")
    subject = re.sub(r"[\r\n]+", " ", (subject or "").strip())[:300]
    if not subject:
        raise EmailError("Add a subject.")
    message = (message or "").strip()[:10000]

    box = _login_box(db, business, sender_id)
    customer = db.get(Customer, invoice.customer_id)
    pdf = generate_invoice_pdf(invoice, business, customer)

    msg = EmailMessage()
    msg["From"] = formataddr((business.name, box["user"]))
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=box["user"].split("@")[-1])
    msg.set_content(message or subject)
    msg.add_attachment(pdf, maintype="application", subtype="pdf", filename=f"{_safe_name(invoice.invoice_number)}.pdf")

    record = InvoiceEmail(business_id=business.id, invoice_id=invoice.id, from_address=box["user"], to=to, cc=cc,
                          subject=subject, sent_by=sent_by)
    db.add(record)
    try:
        _smtp_send(box, msg)
    except EmailError as exc:
        record.status, record.error = "failed", str(exc)
        raise
    record.status = "sent"
    try:
        _save_to_sent(box, msg)
    except Exception:  # noqa: BLE001 — the email went; the Sent copy is a nicety
        log.exception("couldn't save a copy in Sent")
    return record


def send(db: Session, business: Business, user_email: str | None, invoice: Invoice, *, sender_id: str,
         to: list[str], cc: list[str] | None, subject: str, message: str) -> InvoiceEmail:
    """"Send By Email": email the invoice (PDF attached). Saves a record either way; raises EmailError when it didn't go."""
    from app.core.notify import notify
    from app.models.notification import NotificationEvent as E

    check_sendable(invoice)
    try:
        record = deliver(db, business, invoice, sender_id=sender_id, to=to, cc=cc, subject=subject, message=message,
                         sent_by=user_email)
    except EmailError as exc:
        notify(db, business.id, E.INVOICE_EMAIL_FAILED, f"Couldn't email {invoice.invoice_number}: {exc}",
               invoice_id=invoice.id)
        db.commit()
        raise
    if invoice.status == InvoiceStatus.DRAFT:  # it has gone out now
        invoice.status = InvoiceStatus.SENT
    business.invoice_email_from = sender_id
    notify(db, business.id, E.INVOICE_EMAILED, f"{invoice.invoice_number} emailed to {', '.join(record.to)}"
           + (f" by {user_email}" if user_email else ""), invoice_id=invoice.id)
    db.commit()
    db.refresh(record)
    return record


def as_dict(r: InvoiceEmail) -> dict:
    return {"id": str(r.id), "from": r.from_address, "to": r.to, "cc": r.cc, "subject": r.subject, "status": r.status,
            "error": r.error, "sent_by": r.sent_by,
            "sent_at": (r.sent_at or datetime.now(timezone.utc)).isoformat()}
