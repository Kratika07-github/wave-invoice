"""Chat assistant endpoint.

POST /api/businesses/{business_id}/assistant/ask
  {"message": "softcom ki overdue invoices", "state": {...}}      typed question
  {"ask": {"intent": "overdue_invoices", "slots": {}}, "state": {...}}  a button
-> {"reply": {"text", "items", "buttons"}, "state": {...}, "intent", "level"}

Questions never change invoice data. Requests to DO something (approve,
reject, record a payment, restore, check mail) are shown as a preview first
and only run on Confirm: {"ask": {"intent": "action_confirm", "slots":
{"action_id"}}} (or a typed "haan" / "yes" right after the preview);
"action_cancel" (or "nahi") drops it. See app/assistant/actions.py. A reply
with "changed": true tells the app to reload its pages.

Typed questions are logged (text + what the assistant made of it), and the
assistant learns new wordings from that by itself (app/assistant/learning.py).
Nothing of this is shown in the app.
"""

from __future__ import annotations

import logging
from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from app.db.sa.orm import Session

from app.api.deps import get_current_business, get_current_user
from app.assistant import actions, learning
from app.assistant import page as P
from app.assistant.engine import answer
from app.db.session import get_db
from app.models.assistant_log import AssistantQuestion
from app.models.business import Business
from app.models.user import User

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/businesses/{business_id}/assistant", tags=["assistant"])
LEARN_KEY = "learn_q"  # in the chat state: the "Did you mean" question a button click answers


class AskButton(BaseModel):
    intent: str = Field(max_length=50)
    slots: dict = Field(default_factory=dict)


class AskIn(BaseModel):
    message: str | None = Field(default=None, max_length=500)
    ask: AskButton | None = None
    state: dict = Field(default_factory=dict)
    page: str | None = Field(default=None, max_length=300)  # the app page that's open ("/sales/invoices/<id>")


def _log(db: Session, business: Business, question: str, res) -> AssistantQuestion | None:
    """Keep the question and what we made of it. Never breaks the answer."""
    try:
        l2 = res.l2 or {}
        row = AssistantQuestion(
            business_id=business.id, question=question[:500], level=res.level, intent=res.intent,
            l1_intent=res.l1_intent, l2_used=bool(res.l2), l2_intent=l2.get("intent"),
            l2_error=(l2.get("error") or None) and str(l2["error"])[:200], l2_tokens=l2.get("tokens"),
            norm_text=(res.norm_text or "").strip()[:500] or None,
        )
        db.add(row)
        db.commit()
        return row
    except Exception:  # noqa: BLE001 - the log is a nice-to-have
        db.rollback()
        log.exception("assistant question log failed")
        return None


def _learn_safely(fn, *args) -> None:
    try:
        fn(*args)
    except Exception:  # noqa: BLE001 - learning must never break the chat
        args[0].rollback()
        log.exception("assistant learning failed")


PENDING_KEY = "pending_action"  # in the chat state: the preview a typed "haan" / "nahi" answers


def _act(intent: str, reply: dict, state: dict, level: int = 1) -> dict:
    return {"reply": reply, "state": state, "intent": intent, "level": level}


@router.post("/ask")
def ask(payload: AskIn, background: BackgroundTasks, db: Session = Depends(get_db),
        business: Business = Depends(get_current_business), user: User = Depends(get_current_user)) -> dict:
    if not payload.message and not payload.ask:
        raise HTTPException(status_code=422, detail="Type a question")
    state = dict(payload.state) if isinstance(payload.state, dict) else {}
    state = P.apply(db, business, state, payload.page)  # the invoice / customer on the open page
    out = _ask(payload, background, db, business, user, dict(state))
    out["state"] = P.keep(state, out.get("state"))
    return out


def _ask(payload: AskIn, background: BackgroundTasks, db: Session, business: Business, user: User, state: dict) -> dict:
    waiting = state.pop(PENDING_KEY, None)
    # Confirm / Cancel of a preview (a button, or a typed yes / no right after it)
    act = payload.ask.intent if payload.ask and payload.ask.intent in ("action_confirm", "action_cancel") else None
    action_id = (payload.ask.slots or {}).get("action_id") if act else None
    if not act and payload.message and waiting:
        if actions.is_yes(payload.message):
            act, action_id = "action_confirm", waiting
        elif actions.is_no(payload.message):
            act, action_id = "action_cancel", waiting
    form = state.pop(actions.FORM_KEY, None)
    if form and "create_customer" in actions.OFF:  # a form started before adding customers was switched off
        form = None
    if form and not act:  # filling in a form (add customer): this message / button answers it
        btn = payload.ask.intent if payload.ask else None
        if btn == "form_cancel" or (payload.message and actions.is_form_cancel(payload.message)):
            return _act("form_cancel", {"text": "Okay, I didn't add anything.", "items": [], "buttons": []},
                        {**state, "misses": 0})
        if btn == "form_skip" or payload.message:
            reply, form, pending_id = actions.form_step(db, business, form, payload.message, skip=btn == "form_skip")
            new = {**state, "misses": 0, "intent": "action_create_customer"}
            if form:
                new[actions.FORM_KEY] = form
            if pending_id:
                new[PENDING_KEY] = pending_id
            return _act("action_create_customer", reply, new, 1)
        # any other button: the form is dropped and that button runs as usual
    if not act and payload.message and str(state.get("intent") or "").startswith("action_") \
            and (actions.is_yes(payload.message) or actions.is_no(payload.message)):
        # "yes" / "no" after a "Which invoice?" question (nothing is waiting for a Confirm)
        text = ("Which one? Pick it from the options above, or type the invoice number (e.g. \"restore INV-0003\")."
                if actions.is_yes(payload.message) else "Okay, I won't do anything.")
        return _act(None, {"text": text, "items": [], "buttons": []}, {**state, "misses": 0}, 3)
    if act:
        state.pop(LEARN_KEY, None)
        if act == "action_confirm" and getattr(db.info.get("member_role"), "value", None) == "viewer":
            return _act(act, {"text": "You have view-only access here, so I can't make changes for you. "
                                      "Ask an Owner or Admin to change your role.", "items": [], "buttons": []},
                        {**state, "misses": 0})
        if act == "action_confirm":
            reply = actions.confirm(db, business, user, action_id, background)
        else:
            reply = actions.cancel(db, business, user.email, action_id)
        return _act(act, reply, {**state, "misses": 0})
    pending = state.pop(LEARN_KEY, None)
    ask_spec = payload.ask.model_dump() if payload.ask else None
    res = answer(db, business, date.today(), payload.message, ask_spec, state)
    if res.intent == "action_check_mail":  # nothing to confirm: it only reads the mailboxes
        res.reply = actions.check_mail(db, business, user.email, background, (payload.message or "").strip() or None)
    out_state = {k: v for k, v in (res.state or {}).items() if k != LEARN_KEY}
    if ask_spec and pending:
        _learn_safely(learning.note_choice, db, business, pending, ask_spec)
    elif payload.message:
        row = _log(db, business, payload.message.strip(), res)
        if row is not None and res.suggested:
            out_state[LEARN_KEY] = str(row.id)  # the next button click tells us what this meant
        elif row is not None and res.level == 2:
            _learn_safely(learning.note_ai, db, business, row)
    return {"reply": res.reply, "state": out_state, "intent": res.intent, "level": res.level}
