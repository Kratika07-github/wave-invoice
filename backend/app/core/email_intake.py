"""Timesheets by email (IMAP).

Every few minutes (and on "Check now") the mailbox in .env is opened, read
only, and just one folder / Gmail label is looked at (IMAP_FOLDER). For each
new email (headers are looked at first, the body is downloaded only if they pass):

    too big?                                            --yes--> logged, skipped
    sender in the allowed list?                         --no--> logged as ignored
    sender verified? (DMARC / SPF / DKIM as recorded by
      the receiving mail server, aligned with From)     --no--> logged as ignored
    each attachment: right file type and size, not a signature image,
                     not a file already received --> saved as a document

Saved files go through the normal pipeline (read text -> AI extraction ->
matched to a customer by what's written in them, never by who sent them),
so with AI billing on they turn into invoices waiting for approval. A file
the AI says isn't a timesheet is dropped (or, if "also take MSA / SOW / PO"
is on, filed on the Documents page).

Mails are never changed: the folder is opened read-only and bodies are read
with BODY.PEEK, so nothing is marked read, moved or deleted. Progress is kept
by UID; one check per business at a time, across processes.
"""

from __future__ import annotations

import base64
import email
import hashlib
import imaplib
import logging
import re
import socket
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from email import policy
from email.message import EmailMessage as MimeMessage
from email.utils import parseaddr, parsedate_to_datetime

from sqlalchemy.orm import Session

from app.core.config import settings

log = logging.getLogger(__name__)

MAX_MESSAGES_PER_CHECK = 50
MAX_FILES_PER_MESSAGE = 20
MAX_BYTES = 25 * 1024 * 1024  # per file, same as uploads
MAX_MESSAGE_BYTES = 60 * 1024 * 1024  # bigger emails aren't downloaded
FIRST_RUN_DAYS = 7  # when switched on: only mails from the last week
SMALL_IMAGE_BYTES = 30 * 1024  # small inline images are logos / signatures
TINY_IMAGE_BYTES = 5 * 1024  # tiny images are never timesheets
DUPLICATE_LOOKBACK_DAYS = 90
STUCK_AFTER = timedelta(minutes=15)  # an emailed file still "being read" after this is read again
DOCUMENT_TYPES = ("msa", "sow", "po", "rate_card")
_TYPE_LABEL = {"msa": "an MSA", "sow": "a SOW", "po": "a PO", "rate_card": "a rate card"}


class IntakeError(Exception):
    """A problem the user can fix or that goes away (login, folder, server)."""


# ---------------------------------------------------------------- settings


def is_configured() -> bool:
    """A mailbox in the backend .env (the older way to set it up)."""
    return bool(settings.imap_host and settings.imap_user and settings.imap_password)


# Mail server for the common providers; others (a company domain) give it.
_HOSTS = {
    "gmail.com": "imap.gmail.com", "googlemail.com": "imap.gmail.com",
    "yahoo.com": "imap.mail.yahoo.com", "yahoo.in": "imap.mail.yahoo.com", "ymail.com": "imap.mail.yahoo.com",
    "zoho.com": "imap.zoho.com", "zohomail.com": "imap.zoho.com", "zoho.in": "imap.zoho.in", "zohomail.in": "imap.zoho.in",
    "icloud.com": "imap.mail.me.com", "me.com": "imap.mail.me.com", "mac.com": "imap.mail.me.com",
    "aol.com": "imap.aol.com", "gmx.com": "imap.gmx.com", "rediffmail.com": "imap.rediffmail.com",
}
_MICROSOFT = ("outlook.com", "hotmail.com", "live.com", "msn.com")


def guess_host(address: str) -> str | None:
    return _HOSTS.get(address.rpartition("@")[2].strip().lower())


def is_microsoft(address: str) -> bool:
    return address.rpartition("@")[2].strip().lower() in _MICROSOFT


MAX_MAILBOXES = 10  # per business


def app_mailboxes(db: Session, business_id, only_enabled: bool = True) -> list:
    from app.models.email_intake import EmailMailbox

    q = db.query(EmailMailbox).filter(EmailMailbox.business_id == business_id)
    if only_enabled:
        q = q.filter(EmailMailbox.enabled.is_(True))
    return q.order_by(EmailMailbox.created_at, EmailMailbox.address).all()


def env_mailbox_used(db: Session, business_id) -> bool:
    """The .env mailbox (older setup) is read too, unless the same address is connected in the app.
    It belongs to one business only: with several businesses on one login, the
    first one made (else the same timesheet would be taken into each of them)."""
    if not is_configured():
        return False
    user = settings.imap_user.strip().lower()
    if any(m.address == user for m in app_mailboxes(db, business_id, only_enabled=False)):
        return False
    return _first_business_of_its_people(db, business_id)


def _first_business_of_its_people(db: Session, business_id) -> bool:
    from app.models.business import Business, BusinessMember

    me = db.get(Business, business_id)
    if me is None:
        return False
    people = db.query(BusinessMember.user_id).filter(BusinessMember.business_id == business_id)
    older = (
        db.query(Business.id)
        .join(BusinessMember, BusinessMember.business_id == Business.id)
        .filter(BusinessMember.user_id.in_(people), Business.id != business_id,
                (Business.created_at < me.created_at) | ((Business.created_at == me.created_at) & (Business.id < me.id)))
        .first()
    )
    return older is None


def has_mailbox(db: Session, business_id) -> bool:
    return bool(app_mailboxes(db, business_id)) or env_mailbox_used(db, business_id)


def box_of(position, kind: str) -> dict:
    """Login details for one mailbox: an app one (password decrypted) or the .env one."""
    if kind == "env":
        return {"host": settings.imap_host, "port": settings.imap_port, "user": settings.imap_user.strip().lower(),
                "password": settings.imap_password, "folder": settings.imap_folder or "INBOX", "source": "env"}
    from app.core.secret_box import SecretError, unseal

    try:
        password = unseal(position.password_enc)
    except SecretError as exc:
        raise IntakeError(str(exc)) from exc
    return {"host": position.host, "port": position.port or 993, "user": position.address, "password": password,
            "folder": position.folder or "INBOX", "source": "app"}


_SENDER = re.compile(r"^[^@\s]+@[a-z0-9.-]+\.[a-z]{2,}$")
_DOMAIN = re.compile(r"^@?([a-z0-9-]+\.)+[a-z]{2,}$")


def normalize_sender_rule(value: str) -> str | None:
    """'Name@Co.com' -> 'name@co.com'; 'co.com' or '@co.com' -> '@co.com'. None if invalid."""
    v = (value or "").strip().lower()
    if _SENDER.match(v):
        return v
    if _DOMAIN.match(v):
        return "@" + v.lstrip("@")
    return None


def sender_allowed(address: str, rules: list[str]) -> bool:
    address = (address or "").strip().lower()
    if "@" not in address:
        return False
    domain = address.rsplit("@", 1)[1]
    return any(r == address or (r.startswith("@") and r[1:] == domain) for r in rules or [])


def _aligned(a: str, b: str) -> bool:
    """Same domain, or one is a subdomain of the other (relaxed alignment)."""
    a, b = a.strip(".").lower(), b.strip(".").lower()
    return bool(a and b) and (a == b or a.endswith("." + b) or b.endswith("." + a))


def verification_problem(msg: MimeMessage) -> str | None:
    """Whether the mail really comes from the From domain, as recorded by the
    mailbox's own server in the top Authentication-Results header (any header
    further down could have been written by the sender). Accepted: DMARC pass,
    or an SPF / DKIM pass for the From domain."""
    headers = msg.get_all("Authentication-Results") or []
    domain = parseaddr(str(msg.get("From") or ""))[1].rpartition("@")[2].lower()
    if not headers:
        if not settings.imap_require_verified_sender:
            return None
        return "The sender couldn't be verified (the mail server recorded no sender check)."
    top = str(headers[0]).lower()
    if re.search(r"\bdmarc=pass\b", top):
        return None
    if re.search(r"\bdmarc=fail\b", top):
        return "The sender couldn't be verified (DMARC failed), so it may not really be from them."
    for m in re.finditer(r"\bdkim=pass\b[^;]*?\bheader\.[di]=@?([a-z0-9.-]+)", top):
        if _aligned(m.group(1), domain):
            return None
    for m in re.finditer(r"\bspf=pass\b[^;]*?\bsmtp\.mailfrom=(?:[^@\s;]*@)?([a-z0-9.-]+)", top):
        if _aligned(m.group(1), domain):
            return None
    return f"The sender couldn't be verified (no SPF / DKIM pass for {domain or 'the sender'}), so it may not really be from them."


def sender_problem(msg: MimeMessage, rules: list[str]) -> str | None:
    """Why this mail isn't taken, or None. An empty allowed-senders list means
    anyone may send (the sender is still verified)."""
    sender = parseaddr(str(msg.get("From") or ""))[1].lower()
    if rules and not sender_allowed(sender, rules):
        return NOT_ALLOWED
    return verification_problem(msg)


NOT_ALLOWED = "The sender isn't in your allowed senders list."


def is_smart(folder: str | None) -> bool:
    """Reading a whole inbox: only attachments that look like timesheets go to the AI."""
    return (folder or "").strip().upper() == "INBOX"


# ---------------------------------------------------------------- reading a mail


_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


def _text(value: object, limit: int) -> str:
    """Safe to store: no NUL / control characters (Postgres refuses NUL), trimmed."""
    return _CONTROL.sub(" ", str(value or "")).strip()[:limit]


def _clean_name(name: str) -> str:
    name = _text(name, 255).replace("/", "_").replace("\\", "_")
    return name or "attachment"


def attachments(msg: MimeMessage) -> list[dict]:
    """Every attached file, including those inside a forwarded email.
    Each: {filename, data, content_type, signature_image}."""
    out = []
    for part in msg.walk():
        if part.is_multipart() or part.get_content_maintype() == "message":
            continue
        filename = part.get_filename()
        if not filename:
            continue
        try:
            data = part.get_payload(decode=True) or b""
        except Exception:  # noqa: BLE001 — a broken part shouldn't stop the rest
            data = b""
        ctype = part.get_content_type()
        inline = (part.get_content_disposition() or "") == "inline" or bool(part.get("Content-ID"))
        image = ctype.startswith("image/")
        out.append({
            "filename": _clean_name(filename),
            "data": data,
            "content_type": _text(ctype, 100),
            # logos / signature pictures: small inline images, or any tiny image.
            # A phone photo of a timesheet is big, so it's kept.
            "signature_image": image and (len(data) < TINY_IMAGE_BYTES or (inline and len(data) < SMALL_IMAGE_BYTES)),
        })
    return out


def doc_type_hint(filename: str) -> str:
    """From the file name only: an MSA / SOW / PO, or (most attachments) a timesheet."""
    from app.core.document_text import guess_doc_type

    guess = guess_doc_type(filename)
    return guess if guess in DOCUMENT_TYPES else "timesheet"


def _named_like_timesheet(filename: str) -> bool:
    from app.core.document_text import guess_doc_type

    return guess_doc_type(filename) == "timesheet"


def _headers(msg: MimeMessage, fallback_id: str) -> dict:
    try:
        received = parsedate_to_datetime(str(msg.get("Date"))) if msg.get("Date") else None
        if received is not None and received.tzinfo is None:
            received = received.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError, IndexError):
        received = None
    return {
        "message_id": _text(msg.get("Message-ID"), 500) or _text(fallback_id, 500),
        "sender": _text(parseaddr(str(msg.get("From") or ""))[1].lower(), 320),
        "subject": _text(msg.get("Subject"), 500),
        "received_at": received,
    }


def _logged(db: Session, business_id, message_id: str) -> bool:
    from app.models.email_intake import EmailMessage

    return db.query(EmailMessage.id).filter(EmailMessage.business_id == business_id,
                                            EmailMessage.message_id == message_id).first() is not None


def log_only(db: Session, intake, msg: MimeMessage, fallback_id: str, reason: str, status: str = "ignored",
             mailbox: str | None = None, source: dict | None = None) -> None:
    """Record an email that isn't taken (not allowed, not verified, too big, unreadable)."""
    from app.models.email_intake import EmailMessage

    h = _headers(msg, fallback_id)
    if _logged(db, intake.business_id, h["message_id"]):
        return
    db.add(EmailMessage(business_id=intake.business_id, status=status, reason=_text(reason, 500), files=[],
                        mailbox=mailbox, **_source_cols(source), **h))
    db.commit()


def _source_cols(source: dict | None) -> dict:
    """Where the mail is in its mailbox, so a file not taken can be fetched again."""
    source = source or {}
    return {"source_mailbox": source.get("mailbox_id"), "uid": source.get("uid"), "uid_validity": source.get("uid_validity")}


def _usable(att: dict) -> bool:
    from app.core.document_text import unsupported_reason

    return bool(att["data"]) and not unsupported_reason(att["filename"])


def _save_doc(db: Session, business_id, att: dict, hint: str, h: dict):
    from app.core.file_storage import save_file
    from app.models.customer_document import CustomerDocument

    path = save_file("customer-documents", business_id, att["filename"], att["data"])
    doc = CustomerDocument(
        business_id=business_id,
        customer_id=None,
        doc_type=hint,
        status="processing",
        file_path=path,
        original_filename=att["filename"],
        content_type=att["content_type"],
        size_bytes=len(att["data"]),
        upload_source="email",
        source_detail={"via": "email", "from": h.get("sender"), "subject": h.get("subject"),
                       "received_at": h["received_at"].isoformat() if h.get("received_at") else None},
    )
    db.add(doc)
    db.flush()
    return doc, path


def ingest_message(db: Session, intake, raw: bytes, fallback_id: str, mailbox: str | None = None,
                   smart: bool = False, source: dict | None = None) -> list[uuid.UUID]:
    """Log one email and save its usable attachments. Returns new document ids
    (to be read by the pipeline). Never saves the same email twice. If saving
    fails, files already written are removed again.

    smart (a whole inbox is read): each attachment is first checked here, without
    the AI, for looking like a timesheet; others are listed as "not taken" (and
    can be taken by hand). Emails with no usable attachment aren't logged at all,
    so the rest of the inbox leaves no trace."""
    from app.core import llm
    from app.core.document_text import unsupported_reason
    from app.core.file_storage import delete_file
    from app.models.email_intake import EmailMessage

    msg = email.message_from_bytes(raw, policy=policy.default)
    h = _headers(msg, fallback_id)
    if _logged(db, intake.business_id, h["message_id"]):
        return []  # e.g. the same email also came to another connected mailbox
    found = [a for a in attachments(msg) if not a["signature_image"]]
    problem = sender_problem(msg, intake.allowed_senders)
    if smart and (problem == NOT_ALLOWED or not any(_usable(a) for a in found)):
        return []  # not for us: leave no trace of it
    entry = EmailMessage(business_id=intake.business_id, status="no_files", files=[], mailbox=mailbox,
                         **_source_cols(source), **h)
    db.add(entry)
    db.flush()  # a duplicate (another check) fails here, before any file is written

    if problem:
        entry.status, entry.reason = "ignored", problem
        db.commit()
        return []
    ctx = None
    if smart:
        from app.core import timesheet_detect

        ctx = timesheet_detect.Context(subject=h["subject"], body=timesheet_detect.body_text(msg), sender=h["sender"],
                                       **timesheet_detect.business_context(db, intake.business_id))

    ai_on = llm.is_enabled()
    files, new_docs, written, taken_shas = [], [], [], set()
    not_taken = 0
    try:
        for i, att in enumerate(found):
            name, data = att["filename"], att["data"]
            sha = hashlib.sha256(data).hexdigest() if data else None
            item = {"filename": name, "result": "skipped", "reason": None, "doc_id": None, "sha256": sha}
            files.append(item)
            if i >= MAX_FILES_PER_MESSAGE:
                item["reason"] = f"Only the first {MAX_FILES_PER_MESSAGE} files of an email are taken."
                continue
            reason = unsupported_reason(name)
            if not reason and not data:
                reason = "The file is empty."
            if not reason and len(data) > MAX_BYTES:
                reason = "Files can be at most 25 MB."
            if reason:
                item["reason"] = reason
                continue
            hint = doc_type_hint(name)
            if hint != "timesheet" and not intake.include_documents:
                item["reason"] = f"Looks like {_TYPE_LABEL[hint]}, not a timesheet. Upload it on the Documents page."
                continue
            if not ai_on and not _named_like_timesheet(name):
                item["reason"] = "AI reading is off (no key), so only files named like timesheets are taken."
                continue
            if sha in taken_shas:
                item["reason"] = "The same file is attached twice in this email."
                continue
            earlier = _already_received(db, intake.business_id, sha)
            if earlier:
                item["reason"] = f"The same file already came in{earlier}."
                continue
            if ctx is not None and hint == "timesheet":
                from app.core.timesheet_detect import looks_like_timesheet

                ok, why = looks_like_timesheet(name, data, ctx)
                if not ok:
                    item.update(reason=why, take=True, part=i)  # "Take this file" can still take it
                    not_taken += 1
                    continue
            doc, path = _save_doc(db, intake.business_id, att, hint, h)
            written.append(path)
            item.update(result="taken", doc_id=str(doc.id))
            taken_shas.add(sha)
            new_docs.append(doc.id)
        entry.files = files
        if new_docs:
            entry.status = "taken"
        elif not_taken:
            entry.status = "not_taken"
        if not_taken:  # the bell: files that looked like timesheets but weren't taken ("Take This File")
            from app.core.notify import BILL_PAGE, notify
            from app.models.notification import NotificationEvent as E

            db.flush()
            for i, f in enumerate(files):
                if f.get("take") and f.get("result") != "taken":
                    notify(db, intake.business_id, E.EMAIL_FILE_NOT_TAKEN,
                           f"File from email not taken: {f.get('filename')}. {f.get('reason') or ''} "
                           "You can take it on Bill From Timesheets.", link=BILL_PAGE, key=f"mail_file:{entry.id}:{i}")
        elif not found:
            entry.reason = "No attachments."
        db.commit()
    except Exception:
        db.rollback()
        for path in written:
            delete_file(path)
        raise
    return new_docs


def _already_received(db: Session, business_id, sha: str | None) -> str:
    """' on 30 Oct' if this exact file came by email before and is still kept, else ''."""
    from app.models.customer_document import CustomerDocument
    from app.models.email_intake import EmailMessage

    if not sha:
        return ""
    since = datetime.now(timezone.utc) - timedelta(days=DUPLICATE_LOOKBACK_DAYS)
    rows = (db.query(EmailMessage)
            .filter(EmailMessage.business_id == business_id, EmailMessage.created_at >= since,
                    EmailMessage.files.contains([{"sha256": sha, "result": "taken"}]))
            .all())
    for m in rows:
        for f in m.files or []:
            if f.get("sha256") == sha and f.get("result") == "taken" and f.get("doc_id"):
                try:
                    kept = db.get(CustomerDocument, uuid.UUID(f["doc_id"]))
                except ValueError:
                    kept = None
                if kept is not None:
                    when = m.received_at or m.created_at
                    return f" on {when.strftime('%d %b')}" if when else ""
    return ""


# ---------------------------------------------------------------- after the AI read it


def _note_file(db: Session, doc, result: str, reason: str) -> None:
    """Update the email log entry for this document."""
    from app.models.email_intake import EmailMessage

    m = (db.query(EmailMessage)
         .filter(EmailMessage.business_id == doc.business_id, EmailMessage.files.contains([{"doc_id": str(doc.id)}]))
         .first())
    if m is None:
        return
    files = [dict(f) for f in m.files or []]
    for f in files:
        if f.get("doc_id") == str(doc.id):
            f.update(result=result, reason=reason)
            if result != "taken":
                f["doc_id"] = None
    m.files = files
    if not any(f.get("result") == "taken" for f in files) and m.status == "taken":
        m.status = "no_files"


def _intake_of(db: Session, business_id):
    from app.models.email_intake import EmailIntake

    return db.query(EmailIntake).filter(EmailIntake.business_id == business_id).first()


def route_email_document(db: Session, doc, ai_type: str | None) -> None:
    """Pipeline, after the AI read it: timesheet -> Bill from Timesheets (matched
    to its customer); MSA / SOW / PO -> Documents page if wanted; else dropped."""
    from app.core import document_extract
    from app.core.file_storage import delete_file

    if ai_type in document_extract.DOC_TYPES:
        doc.doc_type = ai_type  # the AI read the whole file: trust it over the name
    if doc.doc_type == "timesheet":
        from app.core.billing_assign import auto_assign

        auto_assign(db, doc)
        return
    intake = _intake_of(db, doc.business_id)
    if doc.doc_type in DOCUMENT_TYPES and intake is not None and intake.include_documents:
        from app.core.document_assign import assign_inbox_document

        doc.upload_source = "inbox"  # now a Documents-page document
        assign_inbox_document(db, doc)
        _note_file(db, doc, "taken", "Filed on the Documents page.")
        return
    reason = (f"Looks like {_TYPE_LABEL[doc.doc_type]}, not a timesheet. Upload it on the Documents page."
              if doc.doc_type in DOCUMENT_TYPES else "This file isn't a timesheet.")
    _note_file(db, doc, "skipped", reason)
    delete_file(doc.file_path)
    db.delete(doc)


# ---------------------------------------------------------------- the mailbox


def _connect(box: dict):
    """Log in to the mailbox. Swapped out in tests."""
    try:
        conn = imaplib.IMAP4_SSL(box["host"], int(box["port"] or 993), timeout=30)
    except (OSError, socket.timeout) as exc:
        raise IntakeError(f"Couldn't reach the mail server {box['host']}. Check the server name.") from exc
    try:
        conn.login(box["user"], box["password"])
    except imaplib.IMAP4.error as exc:
        where = "the app password" if box.get("source") == "app" else "IMAP_USER and IMAP_PASSWORD in the backend .env"
        raise IntakeError(f"Couldn't log in to the mailbox. Check {where} (for Gmail use an app password, "
                          "not the normal password).") from exc
    return conn


def try_mailbox(box: dict) -> bool:
    """Log in and open the folder (read-only), as a check before saving.
    A missing folder / Gmail label is created. Returns True if it was created.
    Raises IntakeError."""
    conn = _connect(box)
    try:
        typ, _ = conn.select(_quote(box["folder"]), readonly=True)
        if typ == "OK":
            return False
        if box["folder"].strip().upper() != "INBOX":
            try:
                ctyp, _ = conn.create(_quote(box["folder"]))
            except Exception:  # noqa: BLE001 — the server refused: explained below
                ctyp = "NO"
            if ctyp == "OK":
                typ, _ = conn.select(_quote(box["folder"]), readonly=True)
                if typ == "OK":
                    return True
        raise IntakeError(f"The folder or label \"{box['folder']}\" wasn't found in this mailbox and couldn't be "
                          "created. Create it in the mailbox, or use INBOX.")
    finally:
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass


def imap_utf7(text: str) -> str:
    """Folder names in IMAP use 'modified UTF-7' (e.g. a label with é or Hindi letters)."""
    out, buf = [], []

    def flush():
        if buf:
            b64 = base64.b64encode("".join(buf).encode("utf-16-be")).decode().rstrip("=").replace("/", ",")
            out.append(f"&{b64}-")
            buf.clear()

    for ch in text:
        if 0x20 <= ord(ch) <= 0x7E:
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            buf.append(ch)
    flush()
    return "".join(out)


def _quote(folder: str) -> str:
    return '"' + imap_utf7(folder).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _uids(data) -> list[int]:
    out = []
    for chunk in data or []:
        if isinstance(chunk, bytes):
            out += [int(x) for x in chunk.split() if x.isdigit()]
    return out


def _code(conn, name: str) -> int | None:
    try:
        _, data = conn.response(name)
    except Exception:  # noqa: BLE001
        return None
    found = _uids(data)
    return found[0] if found else None


def _raw(data) -> bytes | None:
    for item in data or []:
        if isinstance(item, tuple) and len(item) > 1 and isinstance(item[1], (bytes, bytearray)):
            return bytes(item[1])
    return None


def _size(data) -> int | None:
    for item in data or []:
        head = item[0] if isinstance(item, tuple) else item
        if isinstance(head, (bytes, bytearray)):
            m = re.search(rb"RFC822\.SIZE (\d+)", head)
            if m:
                return int(m.group(1))
    return None


_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


@contextmanager
def _check_lock(business_id):
    """One check per business at a time: in this process (thread lock) and
    across processes / the poller ("Check now" on another worker) with a
    Postgres advisory lock on its own connection. Yields False if busy."""
    from sqlalchemy import text

    from app.db.session import engine

    with _locks_guard:
        local = _locks.setdefault(str(business_id), threading.Lock())
    if not local.acquire(blocking=False):
        yield False
        return
    key = (uuid.UUID(str(business_id)).int ^ 0x6D61696C) & 0x7FFFFFFFFFFFFFFF  # "mail"
    conn = None
    try:
        conn = engine.connect()
        got = conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": key}).scalar()
        conn.commit()
        try:
            yield bool(got)
        finally:
            if got:
                try:
                    conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})
                    conn.commit()
                except Exception:  # noqa: BLE001 — a dropped connection releases it anyway
                    conn.invalidate()
    finally:
        if conn is not None:
            conn.close()
        local.release()


def check_mailbox(business_id) -> dict:
    """Read new mails for this business. Returns {"documents": [ids], "messages": n,
    "error": str | None, "busy": bool}. The new documents still need reading
    (process_documents)."""
    from app.core.activity import background_session

    with _check_lock(business_id) as free:
        if not free:
            return {"documents": [], "messages": 0, "error": None, "busy": True}
        db = background_session("mail")
        try:
            intake = _intake_of(db, business_id)
            if intake is None or not intake.enabled:
                return {"documents": [], "messages": 0, "error": None, "busy": False}
            # Every connected mailbox, one after the other; a problem with one
            # (wrong password, missing label) never stops the others.
            targets = [("app", m.id) for m in app_mailboxes(db, business_id)]
            if env_mailbox_used(db, business_id):
                targets.append(("env", None))
            if not targets:
                intake.last_error = "No mailbox is connected. Connect one on Bill from Timesheets."
                intake.last_checked_at = datetime.now(timezone.utc)
                db.commit()
                return {"documents": [], "messages": 0, "error": intake.last_error, "busy": False}
            docs: list[uuid.UUID] = []
            counter = [0]
            errors: list[str] = []
            for kind, mailbox_id in targets:
                error = _read_one(db, business_id, kind, mailbox_id, docs, counter)
                if error:
                    errors.append(error)
            intake = _intake_of(db, business_id)
            intake.last_error = _text("; ".join(errors), 500) or None
            intake.last_checked_at = datetime.now(timezone.utc)
            db.commit()
            # docs saved before a failure are kept (and still need reading)
            return {"documents": docs, "messages": counter[0], "error": intake.last_error, "busy": False}
        finally:
            db.close()


def _position(db: Session, business_id, kind: str, mailbox_id):
    from app.models.email_intake import EmailMailbox

    return _intake_of(db, business_id) if kind == "env" else db.get(EmailMailbox, mailbox_id)


def _read_one(db: Session, business_id, kind: str, mailbox_id, docs: list, counter: list) -> str | None:
    """Read one mailbox. Returns its problem ("address: what went wrong") or None."""
    position = _position(db, business_id, kind, mailbox_id)
    if position is None:
        return None  # disconnected meanwhile
    label = settings.imap_user if kind == "env" else position.address
    try:
        box = box_of(position, kind)
        _read_new(db, _intake_of(db, business_id), position, box, docs, counter)
        error = None
    except IntakeError as exc:
        db.rollback()
        error = _text(exc, 400)
    except Exception as exc:  # noqa: BLE001
        log.exception("email intake failed for %s (%s)", business_id, label)
        db.rollback()
        error = _text(f"Couldn't read the mailbox: {exc}", 400)
    if kind == "app":
        position = _position(db, business_id, kind, mailbox_id)
        if position is not None:
            position.last_error = error
            position.last_checked_at = datetime.now(timezone.utc)
            db.commit()
    if error:  # the bell: a mailbox can't be read (told at most once a day per mailbox)
        from app.core.notify import BILL_PAGE, notify
        from app.models.notification import NotificationEvent as E

        notify(db, business_id, E.MAILBOX_ERROR, f"Couldn't check {label}: {error}", link=BILL_PAGE,
               key=f"mailbox:{mailbox_id or 'env'}:{datetime.now(timezone.utc).date().isoformat()}", commit=True)
    return f"{label}: {error}" if error else None


def _read_new(db: Session, intake, position, box: dict, new_docs: list, counter: list) -> None:
    """Read new mails of one mailbox; `position` keeps how far it was read."""
    conn = _connect(box)
    try:
        folder = box["folder"]
        typ, _ = conn.select(_quote(folder), readonly=True)
        if typ != "OK":
            raise IntakeError(f"The folder or label \"{folder}\" wasn't found in the mailbox. Create it in the "
                              "mailbox, or connect again with another folder.")
        validity = _code(conn, "UIDVALIDITY")
        uidnext = _code(conn, "UIDNEXT")
        key = f"{box['user']}/{folder}"[:255]
        fresh = position.mailbox != key or position.uid_validity != validity or position.last_uid is None
        if fresh:
            # Switched on (or a new mailbox): only the last week's mails, then
            # carry on from the newest mail in the folder, never older ones.
            since = (datetime.now(timezone.utc) - timedelta(days=FIRST_RUN_DAYS)).strftime("%d-%b-%Y")
            typ, data = conn.uid("SEARCH", None, "SINCE", since)
            if typ != "OK":
                raise IntakeError("The mailbox didn't answer the search. It will be tried again.")
            uids = sorted(set(_uids(data)))[-MAX_MESSAGES_PER_CHECK:]
            if uidnext:
                top = uidnext - 1
            else:
                typ, data = conn.uid("SEARCH", None, "ALL")
                top = max(_uids(data), default=0)
            top = max([top, *uids])
            position.last_uid = None
        else:
            last = int(position.last_uid)
            typ, data = conn.uid("SEARCH", None, "UID", f"{last + 1}:*")
            if typ != "OK":
                raise IntakeError("The mailbox didn't answer the search. It will be tried again.")
            uids = sorted(u for u in set(_uids(data)) if u > last)[:MAX_MESSAGES_PER_CHECK]
            top = None
        position.mailbox, position.uid_validity = key, validity
        db.commit()
        for uid in uids:
            new_docs += _take(db, intake, conn, uid, validity, box["user"], smart=is_smart(folder),
                              mailbox_id=str(position.id) if hasattr(position, "password_enc") else "env")
            counter[0] += 1
            position.last_uid = max(position.last_uid or 0, uid)
            db.commit()
        if fresh:
            position.last_uid = max(position.last_uid or 0, top)
            db.commit()
    finally:
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass


def _take(db: Session, intake, conn, uid: int, validity, mailbox_user: str, smart: bool = False,
          mailbox_id: str | None = None) -> list[uuid.UUID]:
    """One mail: headers first (size, sender), then the body if they pass.
    A download failure raises (the mail is tried again next time); a mail
    that can't be read is logged and passed over, so it never blocks the rest."""
    fallback = f"<uid-{validity}-{uid}@{mailbox_user}>"
    typ, data = conn.uid("FETCH", str(uid), "(RFC822.SIZE BODY.PEEK[HEADER])")
    if typ != "OK":
        raise IntakeError("Couldn't download an email from the mailbox. It will be tried again on the next check.")
    head = _raw(data)
    if head is None:
        return []  # gone from the folder meanwhile
    head_msg = email.message_from_bytes(head, policy=policy.default)
    size = _size(data) or 0
    source = {"mailbox_id": mailbox_id, "uid": uid, "uid_validity": validity}
    has_files = head_msg.get_content_type() == "multipart/mixed"
    if size > MAX_MESSAGE_BYTES:
        if not smart or has_files:
            log_only(db, intake, head_msg, fallback, "The email is bigger than 60 MB, so it wasn't read.",
                     mailbox=mailbox_user, source=source)
        return []
    problem = sender_problem(head_msg, intake.allowed_senders)
    if problem:
        # Reading a whole inbox: mails from others aren't logged; unverified
        # ones only if they carry files (so a lost timesheet can be seen).
        if not smart or (problem != NOT_ALLOWED and has_files):
            log_only(db, intake, head_msg, fallback, problem, mailbox=mailbox_user, source=source)
        return []
    typ, data = conn.uid("FETCH", str(uid), "(BODY.PEEK[])")
    raw = _raw(data) if typ == "OK" else None
    if raw is None:
        raise IntakeError("Couldn't download an email from the mailbox. It will be tried again on the next check.")
    try:
        return ingest_message(db, intake, raw, fallback, mailbox=mailbox_user, smart=smart, source=source)
    except Exception:  # noqa: BLE001 — a broken mail is logged and passed over
        log.exception("couldn't take email uid %s", uid)
        db.rollback()
        try:
            log_only(db, intake, head_msg, fallback, "This email couldn't be read.", status="failed",
                     mailbox=mailbox_user, source=source)
        except Exception:  # noqa: BLE001
            db.rollback()
        return []


def take_file(db: Session, business_id, entry, index: int) -> uuid.UUID:
    """"Take this file": fetch a file that wasn't taken from its email again
    (the mail is still in the mailbox) and send it on like any timesheet."""
    from app.models.email_intake import EmailMailbox

    files = [dict(f) for f in entry.files or []]
    if not (0 <= index < len(files)) or not files[index].get("take") or files[index].get("result") == "taken":
        raise IntakeError("This file can't be taken.")
    item = files[index]
    if entry.source_mailbox == "env":
        position, kind = _intake_of(db, business_id), "env"
    else:
        try:
            position = db.get(EmailMailbox, uuid.UUID(str(entry.source_mailbox)))
        except (TypeError, ValueError):
            position = None
        kind = "app"
        if position is None or position.business_id != business_id:
            raise IntakeError("The mailbox this email came to isn't connected any more.")
    box = box_of(position, kind)
    conn = _connect(box)
    try:
        typ, _ = conn.select(_quote(box["folder"]), readonly=True)
        if typ != "OK" or _code(conn, "UIDVALIDITY") != entry.uid_validity:
            raise IntakeError("The email isn't in the mailbox any more (moved or deleted). Download the file and "
                              "upload it on Bill from Timesheets.")
        typ, data = conn.uid("FETCH", str(entry.uid), "(BODY.PEEK[])")
        raw = _raw(data) if typ == "OK" else None
    finally:
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass
    if raw is None:
        raise IntakeError("The email isn't in the mailbox any more (moved or deleted).")
    msg = email.message_from_bytes(raw, policy=policy.default)
    found = [a for a in attachments(msg) if not a["signature_image"]]
    match = next((a for a in found if a["data"] and hashlib.sha256(a["data"]).hexdigest() == item.get("sha256")), None)
    if match is None:
        raise IntakeError("That file wasn't found in the email any more.")
    h = {"sender": entry.sender, "subject": entry.subject, "received_at": entry.received_at}
    doc, _ = _save_doc(db, business_id, match, doc_type_hint(match["filename"]), h)
    item.update(result="taken", doc_id=str(doc.id), reason="Taken by hand.", take=False)
    files[index] = item
    entry.files = files
    entry.status = "taken"
    db.commit()
    return doc.id


NOT_TAKEN_DAYS = 15  # "not taken" entries (file names from a whole inbox) are kept this long


def forget_old_not_taken(db: Session) -> None:
    from app.models.email_intake import EmailMessage

    cutoff = datetime.now(timezone.utc) - timedelta(days=NOT_TAKEN_DAYS)
    db.query(EmailMessage).filter(EmailMessage.status == "not_taken", EmailMessage.created_at < cutoff).delete(
        synchronize_session=False)
    db.commit()


def process_documents(doc_ids: list[uuid.UUID]) -> None:
    """Read the saved attachments one by one (text -> AI -> customer)."""
    from app.core.document_pipeline import process_document

    for doc_id in doc_ids:
        try:
            process_document(doc_id)
        except Exception:  # noqa: BLE001
            log.exception("reading emailed document %s failed", doc_id)


def stuck_documents(business_id) -> list[uuid.UUID]:
    """Emailed files left "being read" (e.g. the backend restarted meanwhile)."""
    from app.core.activity import background_session
    from app.models.customer_document import CustomerDocument

    now = datetime.now(timezone.utc)
    db = background_session("mail")
    try:
        return [r[0] for r in db.query(CustomerDocument.id).filter(
            CustomerDocument.business_id == business_id, CustomerDocument.upload_source == "email",
            CustomerDocument.status.in_(("processing", "extracting")),
            CustomerDocument.updated_at < now - STUCK_AFTER, CustomerDocument.uploaded_at > now - timedelta(days=2))]
    finally:
        db.close()


# ---------------------------------------------------------------- background checks


_poller: threading.Thread | None = None
_stop = threading.Event()


POLL_CHOICES = (1, 3, 5, 10, 15, 30)  # minutes, chosen on Bill from Timesheets


def poll_minutes(intake) -> int:
    """How often this business's mailbox is checked: its own choice, else
    IMAP_POLL_MINUTES from .env, else 3."""
    if intake is not None and intake.poll_minutes:
        return int(intake.poll_minutes)
    return max(1, int(settings.imap_poll_minutes or 3))


def _due(intake, now: datetime) -> bool:
    if intake.last_checked_at is None:
        return True
    last = intake.last_checked_at if intake.last_checked_at.tzinfo else intake.last_checked_at.replace(tzinfo=timezone.utc)
    return now - last >= timedelta(minutes=poll_minutes(intake)) - timedelta(seconds=15)


def poll_once() -> None:
    """One round (every minute): check each switched-on mailbox whose time has come."""
    from app.core.activity import background_session
    from app.models.email_intake import EmailIntake

    now = datetime.now(timezone.utc)
    db = background_session("mail")
    try:
        ids = [i.business_id for i in db.query(EmailIntake).filter(EmailIntake.enabled.is_(True)) if _due(i, now)]
        forget_old_not_taken(db)
    finally:
        db.close()
    for business_id in ids:
        result = check_mailbox(business_id)
        if result["busy"]:
            continue  # another worker / "Check now" is on it
        process_documents(result["documents"] + stuck_documents(business_id))


def _loop() -> None:
    while not _stop.is_set():
        try:
            poll_once()
        except Exception:  # noqa: BLE001 — keep polling
            log.exception("email intake poll failed")
        _stop.wait(60)  # each mailbox is checked when its own interval is up (see _due)


def start_poller() -> None:
    """Called at app start-up (and when a mailbox is connected). Each round it
    reads the mailboxes switched on; it costs nothing while there are none."""
    global _poller
    if not settings.email_poller or (_poller is not None and _poller.is_alive()):
        return
    _stop.clear()
    _poller = threading.Thread(target=_loop, name="email-intake", daemon=True)
    _poller.start()
    log.info("email intake: checking connected mailboxes in the background")


def stop_poller() -> None:
    _stop.set()
