"""Documents page: MSAs, SOWs and POs for every customer, uploaded in one
place. Each one is read, then filed under its customer by its bill-to (see
app/core/document_assign.py). Unclear ones wait for the user.

The customer's own Documents tab and Bill from Timesheets are untouched:
filed documents simply show up on the customer's tab as well.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.core import document_edits, llm
from app.core.document_assign import (
    MAX_DOCUMENTS_PER_CUSTOMER,
    assign_inbox_document,
    customer_name_in,
    is_own_name,
    learn_alias,
    own_names,
    refile_waiting,
    same_company,
)
from app.core.document_pipeline import extract_document, process_document
from app.core.document_text import guess_doc_type, unsupported_reason
from app.core.file_storage import delete_file, existing_file, save_file
from app.db.session import get_db
from app.models.business import Business
from app.models.customer import Customer
from app.models.customer_document import CustomerDocument
from app.schemas.customer_document import DocType

router = APIRouter(prefix="/api/businesses/{business_id}/document-inbox", tags=["documents"])

SOURCE = "inbox"
MAX_FILES = 50
MAX_BYTES = 25 * 1024 * 1024
MAX_LISTED = 500


def _doc_or_404(db: Session, business_id: uuid.UUID, doc_id: uuid.UUID) -> CustomerDocument:
    doc = db.query(CustomerDocument).filter(CustomerDocument.id == doc_id, CustomerDocument.business_id == business_id).first()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


def _customer_or_404(db: Session, business_id: uuid.UUID, customer_id: uuid.UUID) -> Customer:
    c = db.query(Customer).filter(Customer.id == customer_id, Customer.business_id == business_id).first()
    if c is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return c


def _out(d: CustomerDocument, names: dict[str, str]) -> dict:
    a = d.assignment or {}
    if d.customer_id is not None:
        state = "assigned"
    elif d.status in ("processing", "extracting"):
        state = "reading"
    elif d.status != "extracted":
        state = "unread"  # couldn't read / AI off: pick the customer by hand
        if not d.error and d.status == "text_ready":
            a = {**a, "reason": "AI extraction is off, so the customer couldn't be found. Pick it."}
    else:
        state = a.get("state") or "needs_input"
    return {
        "id": str(d.id),
        "original_filename": d.original_filename,
        "doc_type": d.doc_type,
        "status": d.status,
        "error": d.error,
        "size_bytes": d.size_bytes,
        "page_count": d.page_count,
        "text_source": d.text_source,
        "uploaded_at": d.uploaded_at.isoformat() if d.uploaded_at else None,
        "source": d.upload_source or "customer",
        "customer_id": str(d.customer_id) if d.customer_id else None,
        "customer_name": names.get(str(d.customer_id)) if d.customer_id else None,
        "state": state,
        "reason": a.get("reason"),
        "note": a.get("note"),
        "filed_by_user": bool(a.get("by_user")),
        "bill_to": a.get("bill_to"),
        "suggestions": [s for s in (a.get("suggestions") or []) if s in names],
        "new_customer": a.get("new_customer"),
        "archived": a.get("archived") if state == "archived" else None,
        "review_count": document_edits.review_count(d.extracted_data, d.field_confidence, d.user_edits)
        if d.status == "extracted" else 0,
    }


def _already(c: Customer, then: str) -> str:
    if c.archived_at is not None:
        return f"{c.company or c.name} is already a customer (archived). Restore it and save the documents there instead."
    return f"{c.company or c.name} is already a customer. {then}"


def _names(db: Session, business_id: uuid.UUID) -> dict[str, str]:
    return {str(c.id): (c.company or c.name) + (" (archived)" if c.archived_at else "")
            for c in db.query(Customer).filter(Customer.business_id == business_id)}


# ------------------------------------------------------------------ list / upload


@router.get("")
def list_documents(db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> list[dict]:
    """Every contract document (MSA / SOW / PO / rate card / other) of every
    customer, plus everything uploaded here. Timesheets from Bill from
    Timesheets and a customer's tab are not listed."""
    docs = (
        db.query(CustomerDocument)
        .filter(
            CustomerDocument.business_id == business.id,
            or_(
                CustomerDocument.upload_source == SOURCE,
                and_(CustomerDocument.customer_id.isnot(None), CustomerDocument.doc_type != "timesheet"),
            ),
        )
        .order_by(CustomerDocument.uploaded_at.desc())
        .limit(MAX_LISTED)
        .all()
    )
    # A suggested new customer may have been added elsewhere since: file those now.
    if any(d.customer_id is None and (d.assignment or {}).get("state") == "new_customer" for d in docs):
        if refile_waiting(db, business.id):
            db.commit()
            for d in docs:
                db.refresh(d)
        else:
            db.rollback()
    names = _names(db, business.id)
    return [_out(d, names) for d in docs]


@router.post("", status_code=201)
async def upload_documents(
    background: BackgroundTasks,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> dict:
    if len(files) > MAX_FILES:
        raise HTTPException(status_code=400, detail=f"Upload at most {MAX_FILES} files at a time")
    created, rejected = [], []
    for upload in files:
        name = (upload.filename or "document")[:255]
        reason = unsupported_reason(name)
        contents = b"" if reason else await upload.read()
        if not reason and not contents:
            reason = "The file is empty"
        if not reason and len(contents) > MAX_BYTES:
            reason = "Files can be at most 25 MB"
        if reason:
            rejected.append({"filename": name, "reason": reason})
            continue
        doc = CustomerDocument(
            business_id=business.id,
            customer_id=None,
            doc_type=guess_doc_type(name),
            status="processing",
            file_path=save_file("customer-documents", business.id, name, contents),
            original_filename=name,
            content_type=upload.content_type,
            size_bytes=len(contents),
            upload_source=SOURCE,
        )
        db.add(doc)
        created.append(doc)
    db.commit()
    names = _names(db, business.id)
    out = []
    for doc in created:
        db.refresh(doc)
        background.add_task(process_document, doc.id)
        out.append(_out(doc, names))
    return {"uploaded": out, "rejected": rejected}


# ------------------------------------------------------------------ filing


class FileIn(BaseModel):
    customer_id: uuid.UUID | None = None
    doc_type: DocType | None = None


@router.patch("/{doc_id}")
def file_document(
    doc_id: uuid.UUID,
    payload: FileIn,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> dict:
    """Pick (or change) the customer, and/or the document type."""
    doc = _doc_or_404(db, business.id, doc_id)
    data = payload.model_dump(exclude_unset=True)
    if doc.upload_source != SOURCE and (doc.customer_id is None or doc.doc_type == "timesheet"):
        raise HTTPException(status_code=404, detail="Document not found")  # not one of this page's documents
    if "customer_id" in data and doc.upload_source != SOURCE:
        raise HTTPException(status_code=400, detail="Move documents uploaded on a customer's tab from that tab")
    if data.get("doc_type"):
        doc.doc_type = data["doc_type"]
    if "customer_id" in data:
        if data["customer_id"] is None:
            if doc.upload_source != SOURCE:
                raise HTTPException(status_code=400, detail="Only documents uploaded here can be unfiled")
            doc.customer_id = None
            doc.assignment = {**(doc.assignment or {}), "state": "needs_input", "by_user": False, "unfiled": True,
                              "reason": "Unfiled by you. Pick the customer."}
        else:
            customer = _customer_or_404(db, business.id, data["customer_id"])
            if customer.id != doc.customer_id:
                count = db.query(CustomerDocument).filter(CustomerDocument.customer_id == customer.id).count()
                if count >= MAX_DOCUMENTS_PER_CUSTOMER:
                    raise HTTPException(status_code=400, detail=f"A customer can have at most {MAX_DOCUMENTS_PER_CUSTOMER} documents")
            doc.customer_id = customer.id
            own = own_names(business)
            learn_alias(customer, customer_name_in(doc, own), own)
            doc.assignment = {**(doc.assignment or {}), "state": "assigned", "by_user": True, "unfiled": False,
                              "reason": "Filed by you"}
    db.commit()
    if data.get("customer_id"):
        refile_waiting(db, business.id)  # others with the same bill-to follow
        db.commit()
    db.refresh(doc)
    return _out(doc, _names(db, business.id))


class NewCustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    company: str | None = Field(default=None, max_length=255)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=50)
    billing_address: str | None = Field(default=None, max_length=500)


@router.post("/{doc_id}/create-customer")
def create_customer_from_document(
    doc_id: uuid.UUID,
    payload: NewCustomerIn,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> dict:
    """Create the customer this document names (details checked by the user)
    and file it there, along with any other waiting document for them."""
    doc = _doc_or_404(db, business.id, doc_id)
    if doc.upload_source != SOURCE:
        raise HTTPException(status_code=404, detail="Document not found")
    own = own_names(business)
    if is_own_name(payload.company, own) or (not payload.company and is_own_name(payload.name, own)):
        raise HTTPException(status_code=400, detail="That's your own company. It can't be added as a customer.")
    wanted = payload.company or payload.name
    for c in db.query(Customer).filter(Customer.business_id == business.id):
        if same_company(wanted, c.company) or (not c.company and same_company(wanted, c.name)):
            raise HTTPException(status_code=409, detail=_already(c, "File the document under it instead."))
    customer = Customer(business_id=business.id, **payload.model_dump())
    db.add(customer)
    db.flush()
    learn_alias(customer, customer_name_in(doc, own), own)
    doc.customer_id = customer.id
    doc.assignment = {**(doc.assignment or {}), "state": "assigned", "by_user": True, "reason": "Filed by you (new customer)"}
    db.commit()
    filed = refile_waiting(db, business.id)
    db.commit()
    db.refresh(doc)
    return {"customer_id": str(customer.id), "also_filed": filed, "document": _out(doc, _names(db, business.id))}


# ------------------------------------------------------------------ New Customer -> "Fill from documents"


class DraftIn(BaseModel):
    document_ids: list[uuid.UUID] = Field(min_length=1, max_length=10)


def _draft_docs(db: Session, business: Business, ids: list[uuid.UUID]) -> list[CustomerDocument]:
    docs = db.query(CustomerDocument).filter(CustomerDocument.business_id == business.id, CustomerDocument.id.in_(ids)).all()
    if len(docs) != len(set(ids)):
        raise HTTPException(status_code=404, detail="Document not found")
    return sorted(docs, key=lambda d: d.uploaded_at)


@router.post("/customer-draft")
def customer_draft(payload: DraftIn, db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> dict:
    """The New Customer form filled from these documents (uploaded here first).
    Poll it: "reading" until every document has been read."""
    from app.core import customer_from_docs
    from app.core.document_assign import customer_keys

    docs = _draft_docs(db, business, payload.document_ids)
    files = [{"id": str(d.id), "filename": d.original_filename, "doc_type": d.doc_type, "status": d.status, "error": d.error,
              "read": d.status not in ("processing", "extracting")} for d in docs]
    if not all(f["read"] for f in files):
        return {"state": "reading", "documents": files}
    read = [{"id": str(d.id), "filename": d.original_filename, "doc_type": d.doc_type,
             "values": d.extracted_data or {}, "confidence": d.field_confidence or {}}
            for d in docs if d.status == "extracted"]
    customers = db.query(Customer).filter(Customer.business_id == business.id).all()
    out = customer_from_docs.build(read, own_names(business), customer_keys(customers))
    if not read:
        out["note"] = ("The documents couldn't be read by the AI (it may be switched off, or the files are unclear), "
                       "so fill in the details yourself.")
    return {"state": "ready", "documents": files, **out}


class CustomerFromDocsIn(NewCustomerIn):
    document_ids: list[uuid.UUID] = Field(min_length=1, max_length=10)


@router.post("/create-customer-from-documents")
def create_customer_from_documents(
    payload: CustomerFromDocsIn,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> dict:
    """Create the customer (details checked by the user) and file these
    documents under it, plus any other waiting document for them."""
    docs = _draft_docs(db, business, payload.document_ids)
    own = own_names(business)
    if is_own_name(payload.company, own) or (not payload.company and is_own_name(payload.name, own)):
        raise HTTPException(status_code=400, detail="That's your own company. It can't be added as a customer.")
    wanted = payload.company or payload.name
    for c in db.query(Customer).filter(Customer.business_id == business.id):
        if same_company(wanted, c.company) or (not c.company and same_company(wanted, c.name)):
            raise HTTPException(status_code=409, detail=_already(c, "Save the documents there instead."))
    customer = Customer(business_id=business.id, **payload.model_dump(exclude={"document_ids"}))
    db.add(customer)
    db.flush()
    for doc in docs:
        learn_alias(customer, customer_name_in(doc, own), own)
        doc.customer_id = customer.id
        doc.assignment = {**(doc.assignment or {}), "state": "assigned", "by_user": True, "unfiled": False,
                          "reason": "Filed by you (new customer)"}
    db.commit()
    filed = refile_waiting(db, business.id)
    db.commit()
    return {"customer_id": str(customer.id), "filed": len(docs), "also_filed": filed}


# ------------------------------------------------------------------ billing details (review / correct)


def _details_out(doc: CustomerDocument) -> dict:
    return {
        "id": str(doc.id),
        "original_filename": doc.original_filename,
        "doc_type": doc.doc_type,
        "status": doc.status,
        "error": doc.error,
        "fields": document_edits.details(doc.extracted_data, doc.field_confidence, doc.user_edits),
        "review_count": document_edits.review_count(doc.extracted_data, doc.field_confidence, doc.user_edits),
    }


@router.get("/{doc_id}/details")
def get_details(doc_id: uuid.UUID, db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> dict:
    return _details_out(_doc_or_404(db, business.id, doc_id))


class DetailsIn(BaseModel):
    changes: dict[str, Any] = Field(default_factory=dict, max_length=300)
    undo: list[str] = Field(default_factory=list, max_length=300)


_FILING_FIELDS = ("bill_to.name", "bill_to.email", "invoicing.send_to_email")
_MANUAL = "__entered_by_hand__"  # in user_edits: the status the document had before


@router.patch("/{doc_id}/details")
def save_details(doc_id: uuid.UUID, payload: DetailsIn, db: Session = Depends(get_db),
                 business: Business = Depends(get_current_business)) -> dict:
    """Save corrections. Every invoice made from this document afterwards uses them."""
    doc = _doc_or_404(db, business.id, doc_id)
    if doc.status in ("processing", "extracting"):
        raise HTTPException(status_code=409, detail="This document is still being read. Try again in a moment.")
    values, conf, edits = doc.extracted_data or {}, doc.field_confidence or {}, doc.user_edits or {}
    try:
        if payload.undo:
            values, conf, edits = document_edits.undo(values, conf, edits, payload.undo)
        if payload.changes:
            values, conf, edits = document_edits.apply_changes(values, conf, edits, payload.changes)
    except document_edits.EditError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    manual = edits.pop(_MANUAL, None)
    if doc.status != "extracted" and document_edits.has_billing_content(values):
        # Filled in by hand (AI off / couldn't read): usable like an extracted document.
        manual = {"status": doc.status, "error": doc.error}
        doc.status, doc.error = "extracted", None
    elif manual and not document_edits.has_billing_content(values):
        doc.status, doc.error = manual["status"], manual["error"]  # emptied again: back to how it was
        manual = None
    if manual:
        edits[_MANUAL] = manual
    doc.extracted_data, doc.field_confidence, doc.user_edits = values, conf, edits or None
    doc.extracted_at = datetime.now(timezone.utc)  # open invoices see "documents changed"
    touched = set(payload.changes) | set(payload.undo)
    if (doc.upload_source == SOURCE and doc.customer_id is None and touched & set(_FILING_FIELDS)
            and not (doc.assignment or {}).get("unfiled")):
        assign_inbox_document(db, doc)  # a corrected customer name may file it now
    db.commit()
    db.refresh(doc)
    return _details_out(doc)


# ------------------------------------------------------------------ by customer / invoice details


_TIMESHEETS_SHOWN = 3


@router.get("/by-customer")
def by_customer(db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> list[dict]:
    """Each customer's documents together (contracts + latest timesheets), with
    whether everything the invoice needs has been checked. Read only."""
    from sqlalchemy.orm import defer

    from app.core.field_sources import invoice_details

    docs = (
        db.query(CustomerDocument)
        .options(defer(CustomerDocument.text_content))
        .filter(CustomerDocument.business_id == business.id, CustomerDocument.customer_id.isnot(None))
        .order_by(CustomerDocument.uploaded_at.desc())
        .all()
    )
    customers = {c.id: c for c in db.query(Customer).filter(Customer.business_id == business.id)}
    groups: dict = {}
    for d in docs:
        groups.setdefault(d.customer_id, []).append(d)
    out = []
    for cid, items in groups.items():
        c = customers.get(cid)
        if c is None:
            continue
        contracts = [d for d in items if d.doc_type != "timesheet"]
        sheets = [d for d in items if d.doc_type == "timesheet"][:_TIMESHEETS_SHOWN]
        info = invoice_details(items, business.currency, snippets=False)
        out.append({
            "customer_id": str(cid),
            "name": c.company or c.name,
            "archived": c.archived_at is not None,
            "documents": [{
                "id": str(d.id), "original_filename": d.original_filename, "doc_type": d.doc_type, "status": d.status,
                "uploaded_at": d.uploaded_at.isoformat() if d.uploaded_at else None,
                "review_count": document_edits.review_count(d.extracted_data, d.field_confidence, d.user_edits)
                if d.status == "extracted" else 0,
            } for d in contracts + sheets],
            "timesheets_total": sum(1 for d in items if d.doc_type == "timesheet"),
            "reading": any(d.status in ("processing", "extracting") for d in items),
            "to_check": info["to_check"],
            "waiting_timesheet": info["waiting_timesheet"],
            "latest_timesheet": info["latest_timesheet"],
        })
    out.sort(key=lambda g: (g["archived"], g["name"].lower()))
    return out


@router.get("/invoice-details/{customer_id}")
def customer_invoice_details(customer_id: uuid.UUID, db: Session = Depends(get_db),
                             business: Business = Depends(get_current_business)) -> dict:
    """What this customer's invoice will be filled with, and the line in the
    document each value comes from. Read only: no AI, nothing saved."""
    from app.core.field_sources import invoice_details

    c = _customer_or_404(db, business.id, customer_id)
    docs = db.query(CustomerDocument).filter(CustomerDocument.business_id == business.id,
                                             CustomerDocument.customer_id == c.id).all()
    info = invoice_details(docs, business.currency)
    return {"customer_id": str(c.id), "name": c.company or c.name, "archived": c.archived_at is not None, **info}


# ------------------------------------------------------------------ retry / file / delete


@router.post("/{doc_id}/retry")
def retry(
    doc_id: uuid.UUID,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> dict:
    """Read the file again, or run the AI again if the text is already there."""
    doc = _doc_or_404(db, business.id, doc_id)
    if doc.text_content and doc.status in ("text_ready", "extracted"):
        if not llm.is_enabled():
            raise HTTPException(status_code=400, detail="AI extraction is off. Add GROQ_API_KEY to backend/.env and restart.")
        doc.status, doc.error = "extracting", None
        task = extract_document
    else:
        doc.status, doc.error = "processing", None
        task = process_document
    db.commit()
    background.add_task(task, doc.id)
    db.refresh(doc)
    return _out(doc, _names(db, business.id))


@router.get("/{doc_id}/file")
def download(doc_id: uuid.UUID, db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> FileResponse:
    doc = _doc_or_404(db, business.id, doc_id)
    return FileResponse(path=existing_file(doc.file_path), media_type=doc.content_type or "application/octet-stream", filename=doc.original_filename)


@router.delete("/{doc_id}", status_code=204)
def delete(doc_id: uuid.UUID, db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> None:
    doc = _doc_or_404(db, business.id, doc_id)
    delete_file(doc.file_path)
    db.delete(doc)
    db.commit()


# ------------------------------------------------------------------ our own names


class CompanyNamesIn(BaseModel):
    other_names: list[str] = Field(default_factory=list, max_length=20)


@router.get("/company-names")
def get_company_names(business: Business = Depends(get_current_business)) -> dict:
    return {"name": business.name, "other_names": business.other_names or []}


@router.post("/company-names")
def set_company_names(payload: CompanyNamesIn, db: Session = Depends(get_db),
                      business: Business = Depends(get_current_business)) -> dict:
    seen, clean = set(), []
    for n in payload.other_names:
        n = n.strip()[:255]
        if n and n.lower() not in seen and n.lower() != (business.name or "").strip().lower():
            seen.add(n.lower())
            clean.append(n)
    business.other_names = clean
    db.commit()
    # Waiting documents may now be clear (e.g. we were read as the customer).
    for d in db.query(CustomerDocument).filter(CustomerDocument.business_id == business.id,
                                               CustomerDocument.upload_source == SOURCE,
                                               CustomerDocument.customer_id.is_(None),
                                               CustomerDocument.status == "extracted"):
        if not (d.assignment or {}).get("unfiled"):
            d.assignment = None
    refile_waiting(db, business.id)
    db.commit()
    return {"name": business.name, "other_names": clean}
