"""Timesheets by email: connect one or more mailboxes (email + app password),
the switch, allowed senders, how often to check, "Check now" and the log of
emails read.

App passwords are checked by logging in, stored encrypted, and never sent
back to the browser. A mailbox set in the backend .env (IMAP_*) still works
alongside (the older setup)."""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.core import email_intake as intake_core
from app.core.config import settings
from app.db.session import get_db
from app.models.business import Business
from app.models.email_intake import EmailIntake, EmailMailbox, EmailMessage

router = APIRouter(prefix="/api/businesses/{business_id}/email-intake", tags=["email-intake"])

MAX_SENDERS = 100
RECENT = 30


def _intake(db: Session, business: Business, create: bool = False) -> EmailIntake | None:
    row = db.query(EmailIntake).filter(EmailIntake.business_id == business.id).first()
    if row is None and create:
        row = EmailIntake(business_id=business.id, enabled=False, allowed_senders=[], include_documents=False)
        db.add(row)
        db.flush()
    return row


def _iso(value) -> str | None:
    return value.isoformat() if value else None


def _mailboxes(db: Session, business: Business, row: EmailIntake | None) -> list[dict]:
    out = [
        {"id": str(m.id), "source": "app", "address": m.address, "server": m.host, "folder": m.folder,
         "last_checked_at": _iso(m.last_checked_at), "last_error": m.last_error, "connected_at": _iso(m.connected_at)}
        for m in intake_core.app_mailboxes(db, business.id, only_enabled=False)
    ]
    if intake_core.env_mailbox_used(db, business.id):
        out.append({"id": "env", "source": "env", "address": settings.imap_user.strip().lower(),
                    "server": settings.imap_host, "folder": settings.imap_folder or "INBOX",
                    "last_checked_at": _iso(row.last_checked_at) if row else None, "last_error": None,
                    "connected_at": None})
    return out


def _status(db: Session, business: Business) -> dict:
    row = _intake(db, business)
    boxes = _mailboxes(db, business, row)
    first = boxes[0] if boxes else None
    recent = (db.query(EmailMessage).filter(EmailMessage.business_id == business.id)
              .order_by(EmailMessage.created_at.desc()).limit(RECENT).all())
    return {
        "configured": bool(boxes),
        "mailboxes": boxes,
        "max_mailboxes": intake_core.MAX_MAILBOXES,
        # the first mailbox, for a one-line summary
        "source": first["source"] if first else None,
        "mailbox": first["address"] if first else None,
        "folder": first["folder"] if first else "INBOX",
        "server": first["server"] if first else None,
        "connected_at": first["connected_at"] if first else None,
        "poll_minutes": intake_core.poll_minutes(row),
        "poll_choices": list(intake_core.POLL_CHOICES),
        "enabled": bool(row and row.enabled),
        "allowed_senders": list(row.allowed_senders or []) if row else [],
        "include_documents": bool(row and row.include_documents),
        "last_checked_at": _iso(row.last_checked_at) if row else None,
        "last_error": row.last_error if row else None,
        "recent": [
            {
                "id": str(m.id),
                "mailbox": m.mailbox,
                "sender": m.sender,
                "subject": m.subject,
                "received_at": _iso(m.received_at or m.created_at),
                "status": m.status,
                "reason": m.reason,
                "files": [{"filename": f.get("filename"), "result": f.get("result"), "reason": f.get("reason"),
                           "can_take": bool(f.get("take")) and f.get("result") != "taken"}
                          for f in m.files or []],
            }
            for m in recent
        ],
    }


@router.get("")
def get_status(db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> dict:
    return _status(db, business)


class SettingsIn(BaseModel):
    enabled: bool | None = None
    allowed_senders: list[str] | None = Field(default=None, max_length=MAX_SENDERS)
    include_documents: bool | None = None
    poll_minutes: int | None = None


@router.patch("")
def update(payload: SettingsIn, db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> dict:
    row = _intake(db, business, create=True)
    if payload.allowed_senders is not None:
        rules, bad = [], []
        for value in payload.allowed_senders:
            rule = intake_core.normalize_sender_rule(value)
            if rule is None:
                bad.append(value)
            elif rule not in rules:
                rules.append(rule)
        if bad:
            raise HTTPException(status_code=400, detail=f"Not an email address or domain: {', '.join(bad[:3])}")
        row.allowed_senders = rules
    if payload.include_documents is not None:
        row.include_documents = payload.include_documents
    if payload.poll_minutes is not None:
        if payload.poll_minutes not in intake_core.POLL_CHOICES:
            raise HTTPException(status_code=400, detail="Choose 1, 3, 5, 10, 15 or 30 minutes.")
        row.poll_minutes = payload.poll_minutes
    if payload.enabled is not None:
        if payload.enabled and not intake_core.has_mailbox(db, business.id):
            raise HTTPException(status_code=400, detail="Connect a mailbox first.")
        if payload.enabled and intake_core.env_mailbox_used(db, business.id):
            _not_used_elsewhere(db, business, settings.imap_user.strip().lower())
        if payload.enabled and not row.enabled:
            # Switched (back) on: every mailbox starts again from its last week's
            # mails, not from wherever it stopped (could be months of backlog).
            row.mailbox, row.uid_validity, row.last_uid = None, None, None
            for m in intake_core.app_mailboxes(db, business.id, only_enabled=False):
                m.mailbox, m.uid_validity, m.last_uid = None, None, None
        row.enabled = payload.enabled
    db.commit()
    if row.enabled:
        intake_core.start_poller()
    return _status(db, business)


def _not_used_elsewhere(db: Session, business: Business, address: str) -> None:
    """A mailbox feeds one business: else the same timesheet would be billed twice."""
    taken = (db.query(EmailMailbox.id).filter(EmailMailbox.business_id != business.id,
                                              EmailMailbox.address == address).first())
    env_elsewhere = (intake_core.is_configured() and settings.imap_user.strip().lower() == address
                     and db.query(EmailIntake.id).filter(EmailIntake.enabled.is_(True),
                                                         EmailIntake.business_id != business.id).first())
    if taken or env_elsewhere:
        raise HTTPException(status_code=409, detail=f"{address} is already connected to another business.")


class ConnectIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=200)
    server: str | None = Field(default=None, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    folder: str | None = Field(default=None, max_length=255)


@router.post("/connect")
def connect(payload: ConnectIn, db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> dict:
    """Add a mailbox (or update one already connected: new password / folder).
    The login and the folder are checked first; the password is saved encrypted."""
    from app.core.secret_box import SecretError, seal

    address = payload.email.strip().lower()
    if intake_core.normalize_sender_rule(address) != address:
        raise HTTPException(status_code=400, detail="Enter a full email address.")
    if intake_core.is_microsoft(address):
        raise HTTPException(status_code=400, detail="Outlook / Hotmail mailboxes can't be connected with an app "
                                                    "password. Use a Gmail, Zoho or Yahoo mailbox.")
    server = (payload.server or "").strip().lower() or intake_core.guess_host(address)
    if not server:
        raise HTTPException(status_code=400, detail="Enter the mail server (IMAP) for this address, e.g. "
                                                    "imap.gmail.com for a Google Workspace address.")
    if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", server):
        raise HTTPException(status_code=400, detail="The mail server name doesn't look right, e.g. imap.gmail.com.")
    # Default: the whole inbox (only attachments that look like timesheets are taken).
    folder = (payload.folder or "").strip() or "INBOX"
    existing = (db.query(EmailMailbox)
                .filter(EmailMailbox.business_id == business.id, EmailMailbox.address == address).first())
    if existing is None and len(intake_core.app_mailboxes(db, business.id, only_enabled=False)) >= intake_core.MAX_MAILBOXES:
        raise HTTPException(status_code=400, detail=f"You can connect up to {intake_core.MAX_MAILBOXES} mailboxes.")
    _not_used_elsewhere(db, business, address)
    # Gmail shows app passwords in groups of 4 ("abcd efgh ijkl mnop").
    password = payload.password.replace(" ", "") if server == "imap.gmail.com" else payload.password
    box = {"host": server, "port": payload.port or 993, "user": address, "password": password, "folder": folder,
           "source": "app"}
    try:
        sealed = seal(password)
    except SecretError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        label_created = intake_core.try_mailbox(box)
    except intake_core.IntakeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    m = existing or EmailMailbox(business_id=business.id, address=address)
    if existing is None:
        db.add(m)
    m.host, m.port, m.folder, m.password_enc, m.enabled = server, payload.port or 993, folder, sealed, True
    m.connected_at = datetime.now(timezone.utc)
    # A new (or changed) mailbox starts from its last week's mails.
    m.mailbox, m.uid_validity, m.last_uid, m.last_error = None, None, None, None
    row = _intake(db, business, create=True)
    row.enabled = True
    db.commit()
    intake_core.start_poller()
    # label_created: the folder / Gmail label didn't exist and was made now
    return {**_status(db, business), "label_created": label_created}


@router.delete("/mailboxes/{mailbox_id}")
def remove_mailbox(mailbox_id: uuid.UUID, db: Session = Depends(get_db),
                   business: Business = Depends(get_current_business)) -> dict:
    """Disconnect one mailbox: its saved password is deleted, its mails no longer read."""
    m = db.query(EmailMailbox).filter(EmailMailbox.id == mailbox_id, EmailMailbox.business_id == business.id).first()
    if m is None:
        raise HTTPException(status_code=404, detail="Mailbox not found")
    db.delete(m)
    db.flush()
    row = _intake(db, business)
    if row is not None and not intake_core.has_mailbox(db, business.id):
        row.enabled, row.last_error = False, None
    db.commit()
    return _status(db, business)


@router.post("/disconnect")
def disconnect_all(db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> dict:
    """Disconnect every mailbox connected in the app."""
    for m in intake_core.app_mailboxes(db, business.id, only_enabled=False):
        db.delete(m)
    db.flush()
    row = _intake(db, business)
    if row is not None and not intake_core.has_mailbox(db, business.id):
        row.enabled, row.last_error = False, None
    db.commit()
    return _status(db, business)


@router.post("/messages/{message_id}/files/{index}/take")
def take_file(message_id: uuid.UUID, index: int, background: BackgroundTasks, db: Session = Depends(get_db),
              business: Business = Depends(get_current_business)) -> dict:
    """"Take this file": a file that didn't look like a timesheet is taken after all."""
    entry = (db.query(EmailMessage)
             .filter(EmailMessage.id == message_id, EmailMessage.business_id == business.id).first())
    if entry is None:
        raise HTTPException(status_code=404, detail="Email not found")
    try:
        doc_id = intake_core.take_file(db, business.id, entry, index)
    except intake_core.IntakeError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    background.add_task(intake_core.process_documents, [doc_id])
    return _status(db, business)


@router.post("/check")
def check_now(background: BackgroundTasks, db: Session = Depends(get_db),
              business: Business = Depends(get_current_business)) -> dict:
    row = _intake(db, business)
    if row is None or not row.enabled:
        raise HTTPException(status_code=400, detail="Turn on timesheets by email first.")
    result = intake_core.check_mailbox(business.id)
    if result["busy"]:
        raise HTTPException(status_code=409, detail="The mailbox is being checked right now. Try again in a minute.")
    background.add_task(intake_core.process_documents, result["documents"])
    db.expire_all()
    return {**_status(db, business), "new_files": len(result["documents"]), "new_messages": result["messages"]}
