"""Level 1 assistant: question -> intent + slots -> data -> reply.

The conversation memory ("state") lives in the chat widget and is sent back
with every message: last intent, customer, person, invoice, month. It only
holds names and ids that the data functions re-check against the business,
so a tampered state can't reach another business's data.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy.orm import Session

from app.assistant import actions as A
from app.assistant import data as D
from app.assistant import goto as G
from app.assistant import howto as H
from app.assistant import llm_intent as L2
from app.assistant import page as P
from app.assistant import replies as R
from app.assistant.intents import ACTION_WORDS, BY_NAME, DOMAIN_WORDS
from app.assistant.matcher import Scored, help_topics, is_how_question, score_help, score_intents, taught_vectors
from app.assistant.normalize import normalize
from app.assistant.slots import Slots, extract
from app.models.business import Business

SURE = 0.40  # best intent score needed to answer
MARGIN = 0.05  # ... and its lead over the next one
HELP_SURE = 0.60
HELP_HOW = 0.30  # enough for help when the question is a "how / what does" one
FOLLOW_UP = re.compile(r"^(aur|and|or|what about|how about|toh|to|phir|also|wahi|same)\b")
THIS_MONTH = re.compile(r"\b(this|is|iss|current|ye|yeh) (month|mahine|mahina|maheene|mahinay)\b")
PAGE_KINDS = ("approve", "reject", "payment", "restore", "mark_sent", "cancel_invoice", "archive")  # about one invoice
PRONOUN = re.compile(r"\b(uska|uski|uske|iska|iski|iske|unka|unki|inka|inki|ye|yeh|is|that|its|their|this one|wo|woh|inme|isme|usme)\b")


@dataclass
class Result:
    reply: dict
    state: dict
    intent: str | None
    level: int  # 1 = answered by our own matcher, 2 = understood with the LLM's help, 3 = not understood / clarify
    score: float = 0.0
    l1_intent: str | None = None  # what our matcher thought (for the question log)
    l2: dict | None = None  # {"intent", "sure", "tokens"} or {"error"} when Level 2 was tried
    norm_text: str | None = None  # the question with <customer>/<month>... placeholders (learned examples use it)
    suggested: bool = False  # a "Did you mean" list: the button picked next says what the question meant


def _month_default(today: date) -> tuple[int, int]:
    """Timesheets and billing for a month arrive at the start of the next one."""
    if today.day <= 10:
        return (today.year - (today.month == 1), 12 if today.month == 1 else today.month - 1)
    return today.year, today.month


def _uuid(v):
    try:
        return uuid.UUID(str(v)) if v else None
    except ValueError:
        return None


def _slots_from_state(state: dict) -> Slots:
    s = Slots()
    s.customer_id = _uuid(state.get("customer_id"))
    s.customer = state.get("customer") if s.customer_id else None
    s.person = state.get("person")
    s.invoice = state.get("invoice")
    m = state.get("month")
    if isinstance(m, list) and len(m) == 2:
        s.month = (int(m[0]), int(m[1]))
    s.status = state.get("status")
    return s


def _apply_ask(s: Slots, slots: dict, db: Session, business: Business) -> None:
    if slots.get("customer_id"):
        s.customer_id = _uuid(slots["customer_id"])
        s.customer = D.customer_names(db, business.id).get(s.customer_id)
    elif slots.get("customer"):
        names = D.customer_names(db, business.id)
        hit = next(((cid, n) for cid, n in names.items() if n == slots["customer"]), None)
        if hit:
            s.customer_id, s.customer = hit
    if slots.get("person"):
        s.person = slots["person"]
    if slots.get("invoice"):
        s.invoice = slots["invoice"]
    if slots.get("month"):
        m = slots["month"]
        s.month = (int(m[0]), int(m[1]))
    if slots.get("status"):
        s.status = slots["status"]
    if slots.get("document_id"):
        s.document_id = _uuid(slots["document_id"])


def _taught(db: Session, business: Business) -> dict:
    from app.models.assistant_log import AssistantExample  # noqa: PLC0415 (keeps the engine importable without the DB models)
    rows = db.query(AssistantExample.text, AssistantExample.intent).filter(AssistantExample.business_id == business.id).all()
    return taught_vectors([(t, i) for t, i in rows])


def answer(db: Session, business: Business, today: date, message: str | None = None, ask: dict | None = None,
           state: dict | None = None) -> Result:
    state = dict(state or {})
    misses = int(state.get("misses") or 0)
    if ask:  # a button: run that intent directly
        intent = ask.get("intent")
        slots = dict(ask.get("slots") or {})
        if intent == "help":
            topic = next((t for t in help_topics() if t.slug == slots.get("topic")), None)
            if topic:
                return _help(topic, state, 1, 1.0)
            return Result(R.help_index_reply(), {**state, "intent": "help", "misses": 0}, "help", 1, 1.0)
        if intent in A.INTENT.values() and intent[len("action_"):] in A.OFF:  # switched off for now
            return Result(A.off_reply(intent[len("action_"):]), {**state, "misses": 0}, "action_request", 3)
        if intent in A.INTENT.values() and intent != "action_check_mail":  # an action picked from a list
            s = Slots()
            _apply_ask(s, slots, db, business)
            try:
                s.amount = Decimal(str(slots["amount"])) if slots.get("amount") else None
            except InvalidOperation:
                s.amount = None
            return _action(db, business, today, intent[len("action_"):], s, state, None, slots.get("all") == "1", slots)
        if intent not in BY_NAME:
            return Result(R.not_understood([], True), state, None, 3)
        s = _slots_from_state(state) if intent == state.get("intent") else Slots()
        _apply_ask(s, slots, db, business)
        return _run(db, business, today, intent, s, state, slots.get("by"), 1.0)

    text_in = (message or "").strip()
    if not text_in:
        return Result(R.small_talk_reply("", business.name), state, "small_talk", 1, 1.0)
    customers = D.customer_aliases(db, business.id)
    people = list(D.known_people(db, business.id))
    s = extract(text_in, today, customers, people, D.document_names(db, business.id))
    norm = normalize(text_in)
    text = s.text
    s.this_month = bool(THIS_MONTH.search(text_in.lower()))  # "this month" said in words (not "november")
    page_inv = P.on_open_invoice(state)
    if page_inv and not s.invoice and not (s.customer_id or s.customer_options or s.person or s.person_options) \
            and P.means_this_invoice(text_in):
        s.invoice = page_inv  # "iski pdf", "ye kab due hai" on an invoice's page
    page_cust = P.on_open_customer(state)
    if page_cust and not (s.customer_id or s.customer_options) and P.THIS_CUSTOMER.search(text):
        s.customer_id, s.customer = _uuid(page_cust[0]), page_cust[1]  # "is customer ki invoices" on a customer's page
        s.text = text = P.THIS_CUSTOMER.sub("<customer>", text)

    has_slots = bool(s.customer_id or s.customer_options or s.person or s.person_options or s.invoice or s.month)
    how = is_how_question(norm, has_slots)
    # guides for app tasks: a follow-up to the last guide, a "how do I…", or a task chat can't do
    last_guide = state.get("help_topic") if state.get("intent") == "help" else None
    follow_slug = H.follow_up_guide(text_in, last_guide) if last_guide else None
    if follow_slug:  # "aur delete kaise kare?" right after "Add a customer"
        return _help(follow_slug, state, 1, 1.0)
    task = H.task_guide(text_in, s.text)
    if task and (how or H.asks_how(text_in)):
        return _help(task, state, 1, 1.0)
    if task in H.GUIDE_ONLY and not H.is_data_question(text_in):  # "delete customer softcom", "edit INV-0003"
        res = _help(task, state, 1, 1.0, "I can't do that from chat, but here's how to do it in the app:")
        return _with_goto(res, db, business, s, text_in)
    # someone asking us to DO something (Phase 3): a preview with Confirm / Cancel
    kind = None if how else A.detect(text_in)
    if kind in A.OFF:  # switched off for now: say where to do it in the app
        inv = None
        if s.invoice or P.on_open_invoice(state):
            d = D.find_invoice(db, business, s.invoice or P.on_open_invoice(state))
            inv = {"number": d.invoice_number, "id": str(d.id)} if d else None
        guide = {"payment": "record-payment", "create_customer": "customer-add", "cancel_invoice": "cancel-invoice"}.get(kind)
        reply = G.add_buttons(A.off_reply(kind, inv), G.task_buttons(text_in, s.customer_id, s.customer, inv))
        return Result(reply, {**state, "misses": 0, "intent": "help", "help_topic": guide} if guide
                      else {**state, "misses": 0}, "action_request", 3)
    if kind == "check_mail":  # run by the API (it needs the mailbox task runner); nothing to confirm
        return Result({"text": "", "items": [], "buttons": []}, {**state, "misses": 0}, "action_check_mail", 1, 1.0)
    if kind:
        return _action(db, business, today, kind, s, state, text_in)
    if not how and s.invoice and re.search(r"\bpdf\b", norm):  # "INV-0004 ki pdf bhejo" = give me the PDF
        res = _run(db, business, today, "invoice_pdf", s, state, None, 1.0)
        return _meta(res, "invoice_pdf", None, text)
    if not how and A.wants_reminders(text_in):  # the app can't send reminders yet: say so plainly
        return Result(A.reminders_reply(db, business), {**state, "misses": 0}, "action_request", 3)
    if not how and task and not H.is_data_question(text_in) \
            and any(re.search(p, text.replace("<invoice>", "invoiceref")) for p in ACTION_WORDS):
        res = _help(task, state, 1, 1.0, "I can't do that from chat, but here's how to do it in the app:")
        d = D.find_invoice(db, business, s.invoice) if s.invoice else None
        if d:  # "INV-0001 bhej do": that invoice first
            res.reply["buttons"].insert(0, R.link_button(f"Open {d.invoice_number}", f"/sales/invoices/{d.id}"))
        return _with_goto(res, db, business, s, text_in, after_first=bool(d))
    if not how and any(re.search(p, text.replace("<invoice>", "invoiceref")) for p in ACTION_WORDS):
        inv = None
        if s.invoice:
            d = D.find_invoice(db, business, s.invoice)
            inv = {"number": d.invoice_number, "id": str(d.id)} if d else None
        reply = G.add_buttons(R.action_not_yet(inv), G.task_buttons(text_in, s.customer_id, s.customer, inv))
        return Result(reply, {**state, "misses": 0}, "action_request", 3)
    if not how and not H.is_data_question(text_in) and G.write_request(text_in):
        # "invoice banao", "north ka invoice banao", "mailbox connect karo", "timesheet upload karni hai"
        reply = G.write_reply(text_in, s.customer_id, s.customer)
        if reply:
            return Result(reply, {**state, "misses": 0}, "action_request", 3)

    taught = _taught(db, business)
    scored = score_intents(text, taught)
    if s.invoice and scored[0].name == "documents":  # "INV-0004 ke documents" = what it was made from
        scored = [Scored("invoice_sources", scored[0].score, scored[0].ex, scored[0].kw)] + \
                 [x for x in scored[1:] if x.name not in ("invoice_sources", "invoice_detail")]
    if (s.month or s.period) and scored[0].name == "customer_details":  # "har customer ka is mahine ka bill"
        scored = [Scored("month_summary", scored[0].score, scored[0].ex, scored[0].kw)] + \
                 [x for x in scored[1:] if x.name != "month_summary"]
    best, second = scored[0], scored[1]
    helps = score_help(text, taught)
    top_help, help_score = helps[0]
    follow = bool(FOLLOW_UP.search(norm)) or bool(PRONOUN.search(norm))
    new_slot = any([s.customer_id, s.customer_options, s.person, s.person_options, s.invoice, s.month, s.period, s.status])

    intent = None
    strong_how = bool(re.search(r"\b(kaise|kese|how to|how do|how can|how does|kya hota|matlab|meaning|tarika|tareeka|galti se)\b", norm))
    on_topic = bool(set(text.split()) & DOMAIN_WORDS)
    taught_help = [(t, sc) for t, sc in helps if "help:" + t.slug in taught]
    if taught_help and taught_help[0][1] >= 0.85 and taught_help[0][1] >= best.score:  # a wording it learned
        return _help(taught_help[0][0], state, 1, taught_help[0][1])
    if how and help_score >= (HELP_HOW if strong_how else 0.4) and (strong_how or on_topic) \
            and (help_score >= best.score - 0.05 if (has_slots or not strong_how) else True):
        return _help(top_help, state, 1, help_score)
    if state.get("intent") in BY_NAME and state["intent"] not in ("help", "small_talk") and new_slot \
            and FOLLOW_UP.search(norm) and _bare_follow_up(text):
        intent = state["intent"]  # "what about PCB?" right after Softcom's invoices = PCB's invoices
    elif re.search(EXPLAIN, norm) and _doc_types(norm) and not s.invoice and not s.document_id:
        intent = "document_detail"  # "PO samjhao", "explain the MSA": which one? (asks)
    elif best.name == "small_talk" and best.score >= SURE and not new_slot:
        return Result(R.small_talk_reply(norm, business.name), {**state, "misses": 0}, "small_talk", 1, best.score)
    elif best.score >= SURE and best.score - second.score >= MARGIN and best.name != "small_talk":
        intent = best.name
        if intent in ("overdue_invoices", "receivables") and s.days:
            intent = "aging"  # "kitna paisa 60 din se zyada late hai"
    elif help_score >= HELP_SURE and help_score >= best.score and on_topic and not has_slots:
        return _help(top_help, state, 1, help_score)
    elif state.get("intent") in BY_NAME and new_slot and (follow or len(norm.split()) <= 4):
        intent = state["intent"]  # "aur november ka?", "aur arjun ka?"
    elif s.invoice and best.score < SURE:
        intent = "invoice_detail"
    elif (s.customer_id or s.customer_options) and len(norm.split()) <= 3:
        intent = "invoice_list"  # just a customer's name
    elif (s.person or s.person_options) and len(norm.split()) <= 3:
        opts = s.person_options or [s.person]
        if len(opts) == 1:
            p = opts[0]
            return Result(R.clarify(f"What about {p}?", [
                R.ask_button("Rate", "consultant_rate", person=p), R.ask_button("Hours", "hours_worked", person=p),
                R.ask_button("Timesheets", "timesheets_received", person=p), R.ask_button("Was it billed?", "why_not_billed", person=p),
                R.ask_button("Invoices", "invoice_list", person=p)]), {**state, "misses": 0}, None, 3)

    l2_info = None
    if intent is None:
        # Level 2: let the LLM work out what was asked (only the question text is sent)
        try:
            g = L2.guess(text_in, today, state.get("intent") if state.get("intent") in BY_NAME else None)
            l2_info = {"intent": g.intent, "sure": g.sure, "tokens": g.tokens}
        except L2.Unavailable as exc:
            g, l2_info = None, ({"error": str(exc)[:200]} if str(exc) != "off" else None)
        if g is not None:
            res = _from_level2(db, business, today, g, s, state, misses, customers, people, scored, helps)
            if isinstance(res, Result):
                return _meta(res, best.name, l2_info, text)
            intent = res  # an intent name: answer it below like a Level 1 one
    if intent is None:
        # Level 3: closest options
        words = set(text.split())
        named = any([s.customer_id, s.customer_options, s.person, s.person_options, s.invoice, s.month])
        if not (words & DOMAIN_WORDS) and not named and best.score < 0.3:
            return _meta(Result(R.out_of_scope(misses >= 1), {**state, "misses": misses + 1}, None, 3, best.score),
                         best.name, l2_info, text)
        sugg = []
        for sc in scored[:4]:
            if sc.score >= 0.18 and sc.name != "small_talk":
                i = BY_NAME[sc.name]
                sugg.append(R.ask_button(i.button_text or i.title, sc.name))
        for t, hs in helps[:2]:
            if hs >= 0.25:
                sugg.append(R.ask_button(t.title, "help", topic=t.slug))
        res = Result(R.not_understood(sugg[:4], misses >= 1), {**state, "misses": misses + 1}, None, 3, best.score)
        res.suggested = bool(sugg) and misses < 1  # not the main menu
        return _meta(res,
                     best.name, l2_info, text)

    # keep what the conversation already knows
    mem = _slots_from_state(state)
    needs = BY_NAME[intent].needs
    same_topic = intent == state.get("intent")
    if follow or same_topic:
        if not (s.customer_id or s.customer_options) and mem.customer_id and (follow or "customer" in needs):
            s.customer_id, s.customer = mem.customer_id, mem.customer
        if not (s.person or s.person_options) and mem.person and (follow or "person" in needs):
            s.person = mem.person
        if not s.month and mem.month and follow:
            s.month = mem.month
    if "invoice" in needs and not s.invoice and mem.invoice:
        s.invoice = mem.invoice
    if "person" in needs and not (s.person or s.person_options) and mem.person:
        s.person = mem.person
    if "customer" in needs and not (s.customer_id or s.customer_options):
        if mem.customer_id:
            s.customer_id, s.customer = mem.customer_id, mem.customer
        elif s.invoice or mem.invoice:
            inv = D.find_invoice(db, business, s.invoice or mem.invoice)
            if inv:
                s.customer_id, s.customer = inv.customer_id, D.customer_names(db, business.id).get(inv.customer_id)
    by = "person" if re.search(r"\b(consultant|person|people|candidate)[ -]?(wise)?\b", norm) else None
    if re.search(EXPLAIN, norm) and not s.invoice and (intent == "documents" or (
            intent in ("customer_terms", "customer_details", "consultant_rate", "contract_expiry", "documents") and _doc_types(norm))):
        intent = "document_detail"  # "explain the document" / "explain the PO": which one? (asks)
    res = _run(db, business, today, intent, s, state, by, best.score)
    if l2_info and res.level == 1:
        res.level = 2
    return _meta(res, best.name, l2_info, text)


def _with_goto(res: Result, db: Session, business: Business, s: Slots, question: str, after_first: bool = False) -> Result:
    """A task chat can't do: add a button to where it's done (that invoice / customer, or the page)."""
    inv = None
    if s.invoice:
        d = D.find_invoice(db, business, s.invoice)
        inv = {"number": d.invoice_number, "id": str(d.id)} if d else None
    extra = G.task_buttons(question, s.customer_id, s.customer, inv)
    if after_first and res.reply.get("buttons"):
        first, rest = res.reply["buttons"][0], res.reply["buttons"][1:]
        res.reply["buttons"] = [first] + G.add_buttons({"buttons": rest}, [b for b in extra if b["href"] != first.get("href")])["buttons"]
    else:
        G.add_buttons(res.reply, extra)
    return res


def _help(topic, state: dict, level: int, score: float, prefix: str | None = None) -> Result:
    """A guide as the answer; the chat remembers it, so "aur delete kaise kare?" follows on from it."""
    if isinstance(topic, str):
        topic = next(t for t in help_topics() if t.slug == topic)
    return Result(R.help_reply(topic, prefix), {**state, "intent": "help", "help_topic": topic.slug, "misses": 0},
                  "help", level, score)


def _action(db: Session, business: Business, today: date, kind: str, s: Slots, state: dict, question: str | None,
            all_ready: bool = False, extra: dict | None = None) -> Result:
    if s.customer_options and not s.invoice:  # "approve all for bright..." with two Brights
        return Result(_clarify_customer(A.INTENT[kind], s.customer_options, {"all": "1"} if all_ready else {}),
                      {**state, "misses": 0}, A.INTENT[kind], 3)
    if not s.invoice and state.get("invoice") and question and A.refers_back(question):
        s.invoice = state["invoice"]  # "restore that invoice" right after talking about one
    page_inv = P.on_open_invoice(state)
    if not s.invoice and page_inv and question and kind in PAGE_KINDS and not all_ready and not P.wants_all(question) \
            and not (s.customer_id or s.person or s.person_options):
        s.invoice = page_inv  # "record payment of 5000" while that invoice's page is open
    reply = A.preview(db, business, today, kind, s, question, all_ready, extra)
    new_state = {k: v for k, v in state.items() if k != "pending_action"}
    new_state["misses"] = 0
    new_state["intent"] = A.INTENT[kind]  # a "yes" to a "Which invoice?" question gets a helpful answer
    pending = reply.pop("pending", None)
    form = reply.pop("form", None)
    if form:
        new_state[A.FORM_KEY] = form  # the next message answers the form's question
    if pending:
        new_state["pending_action"] = pending  # a typed "haan" / "yes" confirms it, "nahi" cancels
    if s.invoice:
        new_state["invoice"] = s.invoice
    return Result(reply, new_state, A.INTENT[kind], 1 if pending else 3, 1.0)


def _meta(res: Result, l1_intent: str | None, l2: dict | None, norm_text: str) -> Result:
    res.l1_intent, res.l2, res.norm_text = l1_intent, l2, norm_text
    return res


def _from_level2(db: Session, business: Business, today: date, g: "L2.Guess", s: Slots, state: dict, misses: int,
                 customers, people, scored, helps) -> "Result | str | None":
    """Use the LLM's reading. Returns a finished Result, an intent name to answer, or None (go to Level 3)."""
    if g.intent is None:
        if not g.sure:
            return None  # it wasn't sure either: show the closest options
        return Result(R.out_of_scope(misses >= 1), {**state, "misses": misses + 1}, None, 3, 0.0)
    # names / numbers it spotted that our own extractor missed (always checked against our data)
    if not (s.customer_id or s.customer_options) and g.customer:
        c = extract(g.customer, today, customers, [])
        s.customer_id, s.customer, s.customer_options = c.customer_id, c.customer, c.customer_options
    if not (s.person or s.person_options) and g.person:
        pp = extract(g.person, today, [], people)
        s.person, s.person_options = pp.person, pp.person_options
    if not s.invoice and g.invoice:
        s.invoice = g.invoice
    if not s.month and not s.period and g.month:
        s.month = g.month
    if g.intent.startswith("help:"):
        topic = next(t for t in help_topics() if t.slug == g.intent[5:])
        if g.sure:
            return _help(topic, state, 2, 0.0)
        first = R.ask_button(topic.title, "help", topic=topic.slug)
    elif g.sure:
        return g.intent
    else:
        i = BY_NAME[g.intent]
        first = R.ask_button(i.button_text or i.title, g.intent)
    # not sure: its guess first, then our own closest options
    sugg = [first]
    for sc in scored[:3]:
        if sc.score >= 0.18 and sc.name not in ("small_talk", g.intent):
            i = BY_NAME[sc.name]
            sugg.append(R.ask_button(i.button_text or i.title, sc.name))
    return Result(R.not_understood(sugg[:4], False), {**state, "misses": misses + 1}, None, 3, 0.0, suggested=True)


def _clarify_customer(intent: str, options: list[tuple], extra: dict) -> dict:
    return R.clarify("Which customer?", [R.ask_button(n, intent, customer_id=str(cid), **extra) for cid, n in options[:6]])


def month_bounds_or_none(month) -> tuple:
    return D.month_bounds(month) if month else (None, None)


EXPLAIN = r"\b(explain|summary|summarise|summarize|samjhao|samjha do|what is in|what does .* say|kya likha|batao kya hai)\b"
_DOC_WORDS = {"po": {"po"}, "pos": {"po"}, "purchase order": {"po"}, "msa": {"msa"}, "sow": {"sow"}, "sows": {"sow"},
              "statement of work": {"sow"}, "rate card": {"rate_card"}, "timesheet": {"timesheet"},
              "contract": {"po", "sow", "msa", "rate_card"}, "agreement": {"po", "sow", "msa", "rate_card"}}
_FOLLOW_FILLER = {"what", "about", "how", "and", "aur", "or", "toh", "to", "phir", "also", "wahi", "same", "ka", "ki", "ke",
                  "for", "of", "the", "uska", "uski", "uske", "unka", "unki", "unke", "bhi", "then", "kya"}


def _doc_types(text: str) -> set[str] | None:
    """Which kinds of document the question names ("explain the PO" -> {"po"}), or None."""
    t = f" {text or ''} "
    out: set[str] = set()
    for w, kinds in _DOC_WORDS.items():
        if f" {w} " in t:
            out |= kinds
    return out or None


def _bare_follow_up(text: str) -> bool:
    """Nothing but a follow-up and a name / month: "what about <customer>", "aur <month> ka"."""
    words = [w for w in re.findall(r"[<\w>]+", text or "") if not w.startswith("<")]
    return all(w in _FOLLOW_FILLER for w in words)


def _doc_kind(text: str) -> str | None:
    """Which documents: "timesheet", "contract" (PO / MSA / SOW...) or None for all."""
    t = f" {text or ''} "
    if " timesheet" in t:
        return "timesheet"
    if any(f" {w} " in t or f" {w}s " in t for w in ("po", "msa", "sow", "contract", "rate card", "agreement")):
        return "contract"
    return None


def _run(db: Session, business: Business, today: date, intent: str, s: Slots, state: dict, by: str | None,
         score: float) -> Result:
    if intent == "documents" and s.invoice:  # "INV-0004 ke documents" = what it was made from
        intent = "invoice_sources"
    if intent in ("documents", "customer_terms", "customer_details", "consultant_rate") and (s.document_id or s.document_options):
        intent = "document_detail"  # a file was named: talk about that file
    if intent == "archived_invoices" and s.status == "restored":  # "how many are restored": the Restored tab
        intent = "invoice_list"
    extra = {"month": list(s.month)} if s.month else {}
    # ambiguous names -> ask
    if s.customer_options:
        return Result(_clarify_customer(intent, s.customer_options, extra), state, intent, 3, score)
    if s.person_options:
        return Result(R.clarify("Which person?", [R.ask_button(p, intent, person=p, **extra) for p in s.person_options[:6]]),
                      state, intent, 3, score)
    # missing must-haves -> ask
    needs = BY_NAME[intent].needs
    if "customer" in needs and not s.customer_id:
        names = D.customer_names(db, business.id)
        return Result(_clarify_customer(intent, list(names.items()), extra) if names
                      else R.clarify("You don't have any customers yet.", []), state, intent, 3, score)
    if "person" in needs and not s.person:
        people = list(D.known_people(db, business.id))[:6]
        return Result(R.clarify("Which consultant?", [R.ask_button(p, intent, person=p) for p in people])
                      if people else R.clarify("I don't know any consultants yet: upload their PO / SOW or timesheets first.", []),
                      state, intent, 3, score)
    if "document" in needs and not s.document_id:
        opts = s.document_options or D.document_names(db, business.id, _doc_types(s.text), s.customer_id)[:5] \
            or D.document_names(db, business.id, None, s.customer_id)[:5]
        return Result(R.clarify("Which document?" if opts else "No documents are uploaded yet.",
                                [R.ask_button(n, intent, document_id=str(i)) for i, n in opts[:5]]), state, intent, 3, score)
    if "invoice" in needs and not s.invoice:
        recent = D.invoices(db, business, today)["rows"][:5]
        return Result(R.clarify("Which invoice? Type its number (e.g. INV-0004) or pick one:",
                                [R.ask_button(r["number"], intent, invoice=r["number"]) for r in recent]), state, intent, 3, score)

    month_text = D.month_label(s.month) if s.month else None
    cid, cust = s.customer_id, s.customer
    b = business
    # a day / date range / "aaj" / "is hafte" (a whole month comes as s.month)
    p_start, p_end, p_text = s.period if s.period and s.period[2] != "month" else (None, None, None)
    if intent == "overdue_invoices":
        reply = R.invoices_reply(D.invoices(db, b, today, "overdue", cid, s.month, s.person, p_start, p_end, s.po, s.amount),
                                 "overdue", cust, month_text, s.person, p_text, s.po, s.amount)
    elif intent == "approval_pending":
        reply = R.approval_reply(D.invoices(db, b, today, "to_approve", cid, s.month, None, p_start, p_end))
    elif intent == "invoice_list":
        st = s.status if s.status != "overdue" else "overdue"
        res = D.invoices(db, b, today, st, cid, s.month, s.person, p_start, p_end, s.po, s.amount)
        reply = R.invoices_reply(res, st, cust, month_text, s.person, p_text, s.po, s.amount)
        if res["count"] == 0 and s.month:  # "October ki invoices": none dated October, but October's work billed in November
            work = D.invoices(db, b, today, st, cid, s.month, s.person, None, None, s.po, s.amount, work_month=True)
            if work["count"]:
                reply = R.work_month_reply(work, reply, month_text)
    elif intent == "archived_invoices":
        a_start, a_end = (p_start, p_end) if p_start else (month_bounds_or_none(s.month))
        reply = R.archived_reply(D.archived(db, b, today, cid, a_start, a_end, s.status), cust, p_text or (f"in {month_text}" if month_text else None))
    elif intent == "invoice_detail":
        reply = R.invoice_detail_reply(D.invoice_detail(db, b, today, s.invoice), s.invoice)
    elif intent == "invoice_sources":
        reply = R.sources_reply(D.invoice_sources(db, b, today, s.invoice), s.invoice)
    elif intent == "timesheets_received":
        month = s.month or (None if s.person else _month_default(today))
        res = D.timesheets(db, b, today, month, cid, s.person)
        reply = R.timesheets_reply(res, R._for(cust, D.month_label(month) if month else None, s.person))
        if res["count"] == 0 and not res["pending"] and month == (today.year, today.month) and getattr(s, "this_month", False):
            # "this month": early in the month what came in is last month's timesheets
            prev = (today.year - (today.month == 1), 12 if today.month == 1 else today.month - 1)
            last = D.timesheets(db, b, today, prev, cid, s.person)
            if last["count"]:
                reply = R.timesheets_reply(last, R._for(cust, D.month_label(prev), s.person))
                reply["text"] = f"No timesheets for {D.month_label(month)} work yet. " + reply["text"]
                month = prev
        s.month = month
    elif intent == "timesheets_missing":
        month = s.month or _month_default(today)
        reply = R.missing_reply(D.timesheets_missing(db, b, today, month, cid), cust)
        s.month = month
    elif intent == "timesheets_need_input":
        reply = R.need_input_reply(D.needs_input(db, b, today))
    elif intent == "why_not_billed":
        if not s.person and not cid:
            reply = R.need_input_reply(D.needs_input(db, b, today))
        else:
            reply = R.why_reply(D.why_not_billed(db, b, today, s.person, cid, s.month), s.person or cust)
    elif intent == "hours_worked":
        month = s.month or (None if s.person else _month_default(today))
        reply = R.hours_reply(D.hours_worked(db, b, today, s.person, month, cid),
                              R._for(cust, D.month_label(month) if month else None, s.person))
        s.month = month
    elif intent == "email_intake":
        reply = R.email_reply(D.email_intake(db, b, today))
    elif intent == "receivables":
        reply = R.receivables_reply(D.receivables(db, b, today, cid), cust)
    elif intent == "aging":
        reply = R.aging_reply(D.aging(db, b, today, cid), cust)
    elif intent == "payments_received":
        if s.period:
            start, end, label = s.period
            scope_txt = f"in {D.month_label(s.month)}" if label == "month" and s.month else label
        else:
            start, end = date(today.year, today.month, 1), today
            scope_txt = "this month"
        reply = R.payments_reply(D.payments_received(db, b, today, start, end, cid), R._for(cust, None, None, scope_txt))
    elif intent == "month_summary":
        month = s.month or (today.year, today.month)
        reply = R.summary_reply(D.month_summary(db, b, today, month, cid), cust, by == "person")
        s.month = month
    elif intent == "consultant_rate":
        reply = R.rate_reply(D.consultant_rate(db, b, today, s.person), s.person)
    elif intent == "customer_terms":
        reply = R.terms_reply(D.customer_terms(db, b, today, cid))
    elif intent == "contract_expiry":
        reply = R.expiry_reply(D.contract_expiry(db, b, today, s.days or 60, cid))
    elif intent == "document_detail":
        reply = R.document_reply(D.document_detail(db, b, today, s.document_id))
    elif intent == "dashboard_numbers":
        card, period, compare = R.dashboard_query(s.text, s.month, s.period)
        reply = (R.dashboard_reply(D.dashboard_overview(db, b, today), "") if card == "overview"
                 else R.dashboard_card_reply(D.dashboard_card(db, b, today, card, period, compare), s.month))
    elif intent == "ai_billing_status":
        reply = R.ai_status_reply(D.ai_billing_status(db, b, today))
    elif intent == "invoice_pdf":
        reply = R.pdf_reply(D.invoice_pdf(db, b, today, s.invoice), s.invoice,
                            bool(re.search(r"\b(send|bhejo|bhej do|email|mail)\b", s.text or "")))
    elif intent == "customer_details":
        reply = (R.customer_reply(D.customer_profile(db, b, today, cid)) if cid
                 else R.customers_reply(D.customers_overview(db, b, today)))
    elif intent == "documents":
        kind = by if by in ("timesheet", "contract") else _doc_kind(s.text)
        reply = R.documents_reply(D.documents(db, b, today, cid, kind), cust, str(cid) if cid else None, kind)
    elif intent == "small_talk":
        reply = R.small_talk_reply("", b.name)
    else:
        reply = R.not_understood([], True)
    new_state = {"intent": intent, "misses": 0, "customer_id": str(cid) if cid else None, "customer": cust,
                 "person": s.person, "invoice": s.invoice, "month": list(s.month) if s.month else None, "status": s.status}
    return Result(reply, {k: v for k, v in new_state.items() if v is not None}, intent, 1, score)
