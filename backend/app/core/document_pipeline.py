"""Background processing of an uploaded customer document.

    upload -> processing --read text--> text_ready --AI--> extracting -> extracted
                  |                                          |
                  +-- scan/photo: vision model reads it ------+   (no key: stays text_ready)
                  +-- no text and no vision model --> scanned
                  +-- unreadable --> failed

Each step is committed on its own so the UI (which polls) shows progress.
Runs in FastAPI background tasks with its own DB session.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.core import document_extract, llm
from app.core.config import settings
from app.core.document_images import MAX_PAGES, page_images
from app.core.document_text import extract_text, guess_doc_type
from app.core.file_storage import MISSING_FILE
from app.core.activity import background_session
from app.models.customer_document import CustomerDocument

log = logging.getLogger(__name__)


def _model_name(vision: bool = False) -> str:
    if llm.provider() == "anthropic":
        return settings.anthropic_model
    return settings.groq_vision_model if vision else settings.groq_model


def process_document(doc_id: uuid.UUID) -> None:
    """Read the file's text (or have the vision model read a scan), then extract."""
    db = background_session("ai")
    try:
        doc = db.get(CustomerDocument, doc_id)
        if doc is None:
            return
        if not doc.file_path or not Path(doc.file_path).is_file():
            # e.g. the server restarted before it was read (no permanent disk)
            doc.status, doc.error = "failed", MISSING_FILE
            db.commit()
            return
        result = extract_text(doc.file_path, doc.original_filename)
        doc.page_count = result.page_count
        doc.error = result.error
        doc.text_content = result.text
        doc.text_source = "text" if result.text else None
        doc.status = result.status

        if result.status == "scanned" and llm.vision_enabled():
            db.commit()  # still "processing" for the user; the vision read is slow
            try:
                images, total = page_images(doc.file_path, doc.original_filename)
                text = document_extract.transcribe_scan(images)
                if total > MAX_PAGES:
                    text += f"\n\n[Only the first {MAX_PAGES} of {total} pages were read.]"
                if text.strip():
                    doc.text_content = text
                    doc.text_source = "ai_vision"
                    doc.status = "text_ready"
                else:
                    doc.error = "The scan couldn't be read. Fill these details in manually."
            except llm.LLMError as exc:
                doc.error = f"Couldn't read the scan: {exc}"[:500]
            except Exception as exc:
                log.exception("vision read failed for %s", doc_id)
                doc.error = f"Couldn't read the scan: {exc}"[:500]

        if doc.doc_type == "other" and doc.text_content:
            doc.doc_type = guess_doc_type(doc.original_filename, doc.text_content)
        db.commit()
    except Exception as exc:
        log.exception("processing failed for %s", doc_id)
        db.rollback()
        doc = db.get(CustomerDocument, doc_id)
        if doc is not None:
            doc.status = "failed"
            doc.error = f"Couldn't read the file: {exc}"[:500]
            db.commit()
        return
    finally:
        db.close()

    extract_document(doc_id)


def extract_document(doc_id: uuid.UUID) -> None:
    """Pull billing facts out of a document that has text. No-op without a key."""
    if not llm.is_enabled():
        return
    db = background_session("ai")
    try:
        doc = db.get(CustomerDocument, doc_id)
        if doc is None or not doc.text_content:
            return
        doc.status = "extracting"
        doc.error = None
        db.commit()

        try:
            values, conf = document_extract.extract(
                doc.text_content, doc.original_filename, doc.doc_type, source=doc.text_source or "text"
            )
        except llm.LLMError as exc:
            doc.status = "text_ready"
            doc.error = f"Extraction failed: {exc}"[:500]
            db.commit()
            return

        if doc.upload_source == "email":
            # The AI call is slow: the user may have picked its customer (or
            # deleted it) meanwhile. Re-read it, locked, before routing it.
            db.refresh(doc, with_for_update=True)

        if doc.user_edits:
            # Keep the user's corrections from "Billing details".
            from app.core.document_edits import reapply

            values, conf, doc.user_edits = reapply(values, conf, doc.user_edits)
        doc.extracted_data = values
        doc.field_confidence = conf
        doc.extraction_model = _model_name()
        doc.extracted_at = datetime.now(timezone.utc)
        doc.status = "extracted"
        # The AI read the whole document; trust its type only where the user
        # (and the file name) left it as "other".
        if doc.doc_type == "other" and values.get("document_type") in document_extract.DOC_TYPES:
            doc.doc_type = values["document_type"]
        # Timesheets uploaded on "Bill from timesheets" have no customer yet:
        # match them before the status flips, so the page never shows an
        # "extracted but unmatched" moment for one that does match.
        if doc.customer_id is None:
            if doc.upload_source == "email":
                # Emailed: timesheet -> Bill from Timesheets, MSA / SOW / PO ->
                # Documents page (if wanted), anything else dropped.
                from app.core.email_intake import route_email_document

                route_email_document(db, doc, values.get("document_type"))
            elif doc.upload_source == "inbox":
                # Documents page: an MSA / SOW / PO, filed by its bill-to.
                from app.core.document_assign import assign_inbox_document

                assign_inbox_document(db, doc)
            else:
                from app.core.billing_assign import auto_assign

                auto_assign(db, doc)
        db.commit()
    except Exception as exc:
        log.exception("extraction failed for %s", doc_id)
        db.rollback()
        doc = db.get(CustomerDocument, doc_id)
        if doc is not None:
            doc.status = "text_ready" if doc.text_content else "failed"
            doc.error = f"Extraction failed: {exc}"[:500]
            db.commit()
    finally:
        db.close()

    _notify_timesheet(doc_id)

    # AI billing (when switched on) picks up a newly read timesheet.
    try:
        from app.core.ai_billing import maybe_run_after_timesheet

        maybe_run_after_timesheet(doc_id)
    except Exception:  # noqa: BLE001 — never let billing break reading a document
        log.exception("AI billing after %s failed", doc_id)


def _notify_timesheet(doc_id) -> None:
    """The bell: a timesheet came in by email, or one has no customer yet (pick one)."""
    from app.core.notify import BILL_PAGE, notify
    from app.core.activity import background_session
    from app.models.customer import Customer
    from app.models.notification import NotificationEvent as E

    db = background_session("ai")
    try:
        doc = db.get(CustomerDocument, doc_id)
        if doc is None or doc.doc_type != "timesheet" or doc.status != "extracted":
            return
        if doc.customer_id is None:
            notify(db, doc.business_id, E.TIMESHEET_NEEDS_INPUT,
                   f"{doc.original_filename}: pick its customer on Bill From Timesheets",
                   link=BILL_PAGE, key=f"ts_input:{doc.id}", commit=True)
        elif doc.upload_source == "email":
            c = db.get(Customer, doc.customer_id)
            who = f" ({c.company or c.name})" if c else ""
            notify(db, doc.business_id, E.TIMESHEET_RECEIVED, f"Timesheet received by email: {doc.original_filename}{who}",
                   link=BILL_PAGE, key=f"ts_in:{doc.id}", commit=True)
    except Exception:  # noqa: BLE001
        log.exception("timesheet notification for %s skipped", doc_id)
    finally:
        db.close()
