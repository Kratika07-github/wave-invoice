"""Turn data into short chat replies.

A reply is {"text": str, "items": [...], "buttons": [...]}:
  * text: the first line says what was understood ("Overdue invoices for
    Softcom Systems:"), so a misunderstanding is easy to spot;
  * items: up to 10 rows {title, subtitle, right, href, tag?} (tag = {text, tone});
  * guides (help list only): [{group, items: [{title, icon, ask}]}];
  * buttons: next steps, either {"label", "ask": {"intent", "slots"}} (runs
    an intent, no typing) or {"label", "href"} (opens a page).
"""

from __future__ import annotations

from datetime import date

from app.assistant import data as D
from app.assistant.intents import BY_NAME, MENU
from app.assistant.matcher import HelpTopic, help_topics


def ask_button(label: str, intent: str, **slots) -> dict:
    return {"label": label, "ask": {"intent": intent, "slots": {k: v for k, v in slots.items() if v is not None}}}


def link_button(label: str, href: str) -> dict:
    return {"label": label, "href": href}


def menu_buttons(skip: str | None = None) -> list[dict]:
    """The main menu: only on the welcome screen and after two misses in a row."""
    return [ask_button(BY_NAME[n].button_text or BY_NAME[n].title, n) for n in MENU if n != skip][:5]


def _inv_href(row: dict) -> str | None:
    return f"/sales/invoices/{row['id']}" if row.get("id") else None


def _for(customer: str | None = None, month_text: str | None = None, person: str | None = None,
         period_text: str | None = None) -> str:
    bits = []
    if customer:
        bits.append(f"for {customer}")
    if person:
        bits.append(f"for {person}")
    if month_text:
        bits.append(f"in {month_text}")
    if period_text:
        bits.append(period_text)
    return (" " + " ".join(bits)) if bits else ""


def _more(n: int) -> str:
    return f"\n…and {n} more. Open Invoices to see them all." if n else ""


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


# ---------------------------------------------------------------- invoices

STATUS_HEAD = {
    "overdue": "overdue invoices", "unpaid": "unpaid invoices", "draft": "draft invoices", "sent": "sent invoices",
    "paid": "paid invoices", "partially_paid": "partially paid invoices", "viewed": "viewed invoices",
    "cancelled": "void invoices", "void": "void invoices", "to_approve": "invoices to approve", "restored": "restored invoices",
}


STATUS_TONE = {"overdue": "red", "partially_paid": "amber", "to_approve": "amber", "paid": "green",
               "draft": "gray", "cancelled": "gray", "void": "red"}


def tag(text: str, tone: str = "blue") -> dict:
    """A small coloured label shown on an item (tone: red / amber / green / blue / gray)."""
    return {"text": text, "tone": tone}


def invoice_rows(rows: list[dict], due_style: bool = False) -> list[dict]:
    items = []
    for r in rows:
        if due_style and r.get("days_late") is not None:
            sub = f"{r['customer']} · due {r['due_date']}"
            right = r["amount_due"]
            label = tag(f"{_plural(r['days_late'], 'day')} overdue", "red")
        else:
            sub = f"{r['customer']} · {r['issue_date']}"
            right = r["total"]
            label = tag(r["status_text"], STATUS_TONE.get(r.get("status") or "", "blue"))
        items.append({"title": r["number"], "subtitle": sub, "right": right, "href": _inv_href(r), "tag": label})
    return items


def invoices_reply(res: dict, status: str | None, customer: str | None, month_text: str | None, person: str | None,
                   period_text: str | None = None, po: str | None = None, amount=None) -> dict:
    what = STATUS_HEAD.get(status or "", "invoices")
    scope = _for(customer, month_text, person, period_text)
    if po:
        scope += f" with PO {po.upper()}"
    if amount is not None:
        scope += f" for {amount:,.2f}"
    if res["count"] == 0:
        text = f"No {what}{scope}."
        if status == "overdue":
            text = f"Nothing is overdue{scope}. 🎉"
        return {"text": text, "items": [], "buttons": []}
    head = f"{_plural(res['count'], what[:-1] if what.endswith('s') else what, what).capitalize()}{scope}"
    if status in ("overdue", "unpaid"):
        head += f", {res['due']} to collect:"
    else:
        head += f", total {res['total']}:"
    buttons = []
    if status == "overdue":
        buttons = [ask_button("Money to collect", "receivables", customer=customer),
                   ask_button("How old is it?", "aging", customer=customer), link_button("Open Invoices", "/sales/invoices")]
    elif status == "to_approve":
        buttons = [link_button("Open Invoices", "/sales/invoices")]
    else:
        buttons = [ask_button("Only overdue", "overdue_invoices", customer=customer), link_button("Open Invoices", "/sales/invoices")]
    return {"text": head + _more(res["more"]), "items": invoice_rows(res["rows"], due_style=status == "overdue"),
            "buttons": buttons}


def work_month_reply(work: dict, none_reply: dict, month_text: str | None) -> dict:
    """No invoice is dated in that month, but some bill work done in it (made at the start of the next one)."""
    n = work["count"]
    text = (f"{none_reply['text'][:-1] if none_reply['text'].endswith('.') else none_reply['text']} by invoice date, "
            f"but {_plural(n, 'invoice')} bill{'s' if n == 1 else ''} work done in {month_text} (total {work['total']}):"
            + _more(work["more"]))
    return {"text": text, "items": invoice_rows(work["rows"]),
            "buttons": [ask_button("Only overdue", "overdue_invoices"), link_button("Open Invoices", "/sales/invoices")]}


def approval_reply(res: dict) -> dict:
    if res["count"] == 0:
        return {"text": "No AI invoices are waiting for approval.", "items": [],
                "buttons": [ask_button("Timesheets that need you", "timesheets_need_input")]}
    return {"text": f"{_plural(res['count'], 'invoice')} made by AI {'is' if res['count'] == 1 else 'are'} waiting for your approval (total {res['total']}). Open one to check and approve:"
            + _more(res["more"]),
            "items": invoice_rows(res["rows"]), "buttons": [link_button("Open Invoices", "/sales/invoices"),
                                                            ask_button("How do I approve?", "help", topic="approve")]}


def archived_reply(res: dict, customer: str | None, period_text: str | None = None) -> dict:
    if res["count"] == 0:
        if period_text:
            return {"text": f"Nothing in the Archive{_for(customer, None, None, period_text)}.", "items": [], "buttons": []}
        return {"text": f"The Archive is empty{_for(customer)}.", "items": [], "buttons": []}
    items = [{"title": r["number"], "subtitle": f"{r['customer']} · {r['status_text']} · archived {r['archived_on']}"
              + (" · made by AI" if r["made_by_ai"] else ""), "right": r["total"], "href": None} for r in res["rows"]]
    return {"text": f"{_plural(res['count'], 'invoice')} in the Archive{_for(customer, None, None, period_text)}. Restore or delete them permanently from the Archive tab:"
            + _more(res["more"]), "items": items,
            "buttons": [link_button("Open Invoices", "/sales/invoices"), ask_button("How does Restore work?", "help", topic="archive")]}


def invoice_detail_reply(d: dict | None, number: str) -> dict:
    if d is None:
        return {"text": f"I couldn't find invoice {number}. Check the number (e.g. INV-0004).", "items": [],
                "buttons": [ask_button("All invoices", "invoice_list")]}
    lines = [f"**{d['number']}** · {d['customer']} · {d['status_text']}" + (" · in the Archive" if d["archived"] else "")]
    lines.append(f"Total {d['total']} · paid {d['paid']} · due {d['amount_due']}")
    lines.append(f"Invoice date {d['issue_date']} · due on {d['due_date']}"
                 + (f" ({d['days_late']} days late)" if d.get("days_late") else ""))
    if d.get("po_number"):
        lines.append(f"PO: {d['po_number']}")
    if d.get("period"):
        lines.append(f"Period: {d['period']}")
    if d["made_by_ai"]:
        lines.append("Made by AI billing" + (f" · {d['review_count']} field(s) marked Review It Once" if d["review_count"] else ""))
    if d.get("ai_note"):
        lines.append(f"Note: {d['ai_note']}")
    items = [{"title": li["name"], "subtitle": f"{li['qty']} {li['unit'] or ''} × {li['rate']}".replace("  ", " "),
              "right": li["amount"], "href": None} for li in d["lines"]]
    for p in d["payments"]:
        items.append({"title": f"Payment {p['date']}", "subtitle": p["method"], "right": p["amount"], "href": None})
    buttons = [link_button(f"Open {d['number']}", f"/sales/invoices/{d['id']}"),
               ask_button("Where did it come from?", "invoice_sources", invoice=d["number"])]
    if not d["archived"]:
        buttons.insert(1, {"label": "Download PDF",
                           "download": {"path": f"/invoices/{d['id']}/pdf", "filename": f"{d['number']}.pdf"}})
    return {"text": "\n".join(lines), "items": items, "buttons": buttons}


def sources_reply(d: dict | None, number: str) -> dict:
    if d is None:
        return invoice_detail_reply(None, number)
    if d["manual"]:
        text = f"{d['number']} was made by hand (not from documents)."
    elif not d["docs"]:
        text = f"{d['number']} was filled from documents that have since been deleted."
    else:
        text = f"{d['number']} was {'made by AI billing' if d['made_by_ai'] else 'filled'} from {_plural(len(d['docs']), 'document')}:"
    if d.get("ai_note"):
        text += f"\nNote: {d['ai_note']}"
    if d.get("review_count"):
        text += f"\n{d['review_count']} field(s) are marked Review It Once; check them before approving."
    items = [{"title": x["filename"], "subtitle": (x["type"] or "document").upper(), "right": "", "href": None} for x in d["docs"]]
    return {"text": text, "items": items, "buttons": [link_button(f"Open {d['number']}", f"/sales/invoices/{d['id']}")]}


# ---------------------------------------------------------------- timesheets


def timesheets_reply(res: dict, scope: str) -> dict:
    if res["count"] == 0 and not res["pending"]:
        return {"text": f"No timesheets{scope}.", "items": [],
                "buttons": [ask_button("Missing timesheets", "timesheets_missing"), link_button("Bill From Timesheets", "/sales/bill-from-timesheets")]}
    items = []
    for r in res["rows"]:
        hrs = f"{r['hours']} hrs" + (f" + {r['ot']} OT" if r["ot"] else "")
        state = f"billed on {r['invoice']}" if r["invoice"] else ("not billed: " + r["note"] if r["note"] else "not billed yet")
        items.append({"title": r["person"], "subtitle": f"{r['customer']} · {r['period']} · {state}",
                      "right": hrs, "href": f"/sales/invoices/{r['invoice_id']}" if r.get("invoice_id") else None})
    for p in res["pending"]:
        items.append({"title": p["file"], "subtitle": "still being read" if p["status"] in ("processing", "extracting")
                      else (p["error"] or "couldn't be read"), "right": "", "href": None})
    text = f"{_plural(res['count'], 'timesheet entry', 'timesheet entries')}{scope}:" + (f"\n…and {res['more']} more." if res["more"] else "")
    return {"text": text, "items": items, "buttons": [ask_button("Missing timesheets", "timesheets_missing"),
                                                      ask_button("Timesheets that need you", "timesheets_need_input")]}


def missing_reply(res: dict, customer: str | None) -> dict:
    if res["count"] == 0:
        return {"text": f"Everyone expected has sent a timesheet for {res['month']}{_for(customer)} ({res['received']} received).",
                "items": [], "buttons": [ask_button("Timesheets received", "timesheets_received")]}
    items = [{"title": r["person"], "subtitle": r["customer"], "right": "", "href": None} for r in res["rows"]]
    return {"text": f"{_plural(res['count'], 'timesheet')} not received yet for {res['month']}{_for(customer)}:\n"
            "(Expected: people who sent one last month or are active in a contract.)",
            "items": items, "buttons": [ask_button("Timesheets received", "timesheets_received"),
                                        link_button("Bill From Timesheets", "/sales/bill-from-timesheets")]}


def need_input_reply(res: dict) -> dict:
    if res["count"] == 0:
        return {"text": "No timesheets are waiting for you. Everything read was billed or skipped for a known reason.",
                "items": [], "buttons": [ask_button("Invoices to approve", "approval_pending")]}
    items = [{"title": r["file"], "subtitle": f"{r['customer']} · {r['reason']}", "right": "", "href": None} for r in res["rows"]]
    return {"text": f"{_plural(res['count'], 'timesheet')} need{'s' if res['count'] == 1 else ''} you:" + _more(res["more"]),
            "items": items, "buttons": [link_button("Bill From Timesheets", "/sales/bill-from-timesheets")]}


def why_reply(res: dict, who: str) -> dict:
    if res["count"] == 0:
        return {"text": f"I didn't find a timesheet for {who}. It may not have arrived yet.", "items": [],
                "buttons": [ask_button("Missing timesheets", "timesheets_missing"), link_button("Bill From Timesheets", "/sales/bill-from-timesheets")]}
    items = []
    for r in res["rows"]:
        if r["billed"]:
            items.append({"title": f"{r['person']} · {r['period'] or ''}", "subtitle": f"Billed on {r['invoice']} ({r['status_text']})",
                          "right": "", "href": f"/sales/invoices/{r['invoice_id']}"})
        else:
            items.append({"title": f"{r['person']} · {r['period'] or ''}", "subtitle": f"Not billed: {r['reason']}",
                          "right": "", "href": None})
    billed = sum(1 for r in res["rows"] if r["billed"])
    n = len(res["rows"])
    if billed == n:
        text = f"{who}'s timesheet is billed:" if n == 1 else f"All {n} of {who}'s timesheets are billed:"
    elif billed == 0:
        text = f"{who}'s timesheet isn't billed yet. Here's why:" if n == 1 else f"{who}'s timesheets aren't billed yet. Here's why:"
    else:
        text = f"Here's what happened to {who}'s timesheets:"
    return {"text": text, "items": items, "buttons": [ask_button("How do I bill it myself?", "help", topic="invoice-from-documents")]}


def hours_reply(res: dict, scope: str) -> dict:
    if res["count"] == 0:
        return {"text": f"No hours found{scope}.", "items": [], "buttons": [ask_button("Timesheets received", "timesheets_received")]}
    items = [{"title": r["person"], "subtitle": r["customer"], "right": f"{r['hours']} hrs" + (f" + {r['ot']} OT" if r["ot"] != "0" else ""),
              "href": None} for r in res["rows"]]
    people = {r["person"] for r in res["rows"]}
    rate = (ask_button("Their rate", "consultant_rate", person=next(iter(people))) if len(people) == 1
            else ask_button("Consultant rates", "consultant_rate"))
    return {"text": f"Hours from timesheets{scope}:", "items": items, "buttons": [rate]}


def email_reply(res: dict) -> dict:
    if not res["boxes"] and not res["on"]:
        return {"text": "Timesheets by email isn't set up yet.", "items": [],
                "buttons": [ask_button("How do I connect a mailbox?", "help", topic="email-intake"),
                            link_button("Bill From Timesheets", "/sales/bill-from-timesheets")]}
    lines = ["Timesheets by email is " + ("**on**." if res["on"] else "**off**.")]
    for b in res["boxes"]:
        lines.append(f"• {b['address']}: {'checking' if b['enabled'] else 'paused'}, last checked {b['last_checked']}"
                     + (f" · problem: {b['error']}" if b["error"] else ""))
    c = res["counts"]
    lines.append(f"Last 7 days: {_plural(res['total'], 'email')}, {_plural(res['files_taken'], 'file')} taken"
                 + (f", {c.get('not_taken', 0) + c.get('ignored', 0) + c.get('failed', 0)} not taken." if res["not_taken"] else "."))
    items = [{"title": n["subject"], "subtitle": f"{n['from']} · {n['date']} · {n['reason']}", "right": "", "href": None}
             for n in res["not_taken"]]
    return {"text": "\n".join(lines), "items": items,
            "buttons": [link_button("Bill From Timesheets", "/sales/bill-from-timesheets"),
                        ask_button("Why wasn't a file taken?", "help", topic="take-email-file")]}


# ---------------------------------------------------------------- money


def receivables_reply(res: dict, customer: str | None) -> dict:
    if res["count"] == 0:
        return {"text": f"Nothing to collect{_for(customer)}. All sent invoices are paid.", "items": [], "buttons": []}
    text = f"{res['total']} to collect{_for(customer)} from {_plural(res['count'], 'unpaid invoice')}"
    text += f", of which {res['overdue']} is overdue." if res["has_overdue"] else ". Nothing is overdue."
    items = [] if customer else [{"title": r["customer"], "subtitle": "", "right": r["due"], "href": None} for r in res["by_customer"]]
    return {"text": text, "items": items,
            "buttons": [ask_button("Overdue invoices", "overdue_invoices", customer=customer), ask_button("How old is it?", "aging")]}


def aging_reply(res: dict, customer: str | None) -> dict:
    if not res["rows"]:
        return {"text": f"Nothing unpaid{_for(customer)}.", "items": [], "buttons": []}
    items = [{"title": r["bucket"], "subtitle": _plural(r["count"], "invoice"), "right": r["amount"], "href": None} for r in res["rows"]]
    return {"text": f"Unpaid money by how late it is{_for(customer)}:", "items": items,
            "buttons": [ask_button("Overdue invoices", "overdue_invoices")]}


def payments_reply(res: dict, scope: str) -> dict:
    if res["count"] == 0:
        return {"text": f"No payments recorded{scope}.", "items": [],
                "buttons": [ask_button("Money to collect", "receivables"), ask_button("How do I record a payment?", "help", topic="record-payment")]}
    items = [{"title": r["number"], "subtitle": f"{r['customer']} · {r['date']}", "right": r["amount"],
              "href": f"/sales/invoices/{r['id']}"} for r in res["rows"]]
    return {"text": f"{res['total']} received{scope} ({_plural(res['count'], 'payment')}):" + _more(res["more"]),
            "items": items, "buttons": [ask_button("Money to collect", "receivables")]}


def summary_reply(res: dict, customer: str | None, by_person: bool) -> dict:
    scope = _for(customer, res["month"])
    if res["count"] == 0 and not res["drafts"]:
        return {"text": f"No invoices{scope}.", "items": [], "buttons": [ask_button("Invoices to approve", "approval_pending")]}
    if res["count"]:
        text = f"Billed{scope}: **{res['total']}** on {_plural(res['count'], 'invoice')}."
        if res["drafts"]:
            text += f"\nPlus {_plural(res['drafts'], 'draft')} not sent yet ({res['draft_total']})."
    else:
        text = f"Nothing sent yet{scope}. {_plural(res['drafts'], 'draft')} not sent yet: {res['draft_total']}."
    rows = res["by_person"] if by_person else res["by_customer"]
    items = [{"title": r["name"], "subtitle": "", "right": r["amount"], "href": None} for r in rows]
    buttons = []
    if res["count"]:  # nothing sent yet: there's nothing to split by consultant / customer
        buttons.append(ask_button("By consultant", "month_summary", by="person") if not by_person
                       else ask_button("By customer", "month_summary", by="customer"))
    else:
        buttons.append(ask_button("Invoices to approve", "approval_pending"))
    buttons.append(ask_button("Payments received", "payments_received"))
    return {"text": text + ("\nBy consultant:" if by_person else "\nBy customer:") if items else text, "items": items,
            "buttons": buttons}


# ---------------------------------------------------------------- customers


def customers_reply(res: dict) -> dict:
    if res["count"] == 0:
        return {"text": "You don't have any customers yet.", "items": [],
                "buttons": [link_button("Open Customers", "/sales/customers")]}
    text = f"You have **{_plural(res['count'], 'customer')}**"
    text += f"; {res['owing']} {'owes' if res['owing'] == 1 else 'owe'} you money:" if res["owing"] else ":"
    if res["more"]:
        text += f"\n…and {res['more']} more in Customers."
    items = [{"title": r["name"], "subtitle": _plural(r["open"], "open invoice") if r["open"] else "Nothing open",
              "right": r["due"] or "", "href": f"/sales/customers/{r['id']}",
              "tag": tag("Overdue", "red") if r["late"] else None} for r in res["rows"]]
    return {"text": text, "items": items,
            "buttons": [ask_button("Money to collect", "receivables"), link_button("Open Customers", "/sales/customers")]}


def customer_reply(p: dict | None) -> dict:
    if p is None:
        return {"text": "I couldn't find that customer.", "items": [], "buttons": [ask_button("Customers", "customer_details")]}
    lines = [f"**{p['name']}**"]
    contact = " · ".join(x for x in (p["contact"], p["email"], p["phone"]) if x)
    lines.append(f"Contact: {contact}" if contact else "Contact: no email or phone saved")
    if p["address"]:
        lines.append(f"Address: {p['address']}")
    if p["invoices"]:
        parts = []
        if p["open"]:
            parts.append(f"{p['open']} open, **{p['due']}** to collect, "
                         + (f"{p['overdue']} overdue" if p["overdue"] else "nothing overdue"))
        if p["to_approve"]:
            parts.append(f"{p['to_approve']} waiting for approval")
        if p["drafts"]:
            parts.append(_plural(p["drafts"], "draft"))
        lines.append(f"Invoices: {p['invoices']} (" + ("; ".join(parts) if parts else "all paid") + ")")
        lines.append(f"Last invoice: {p['last_invoice']} on {p['last_date']}")
    else:
        lines.append("Invoices: none yet")
    if p["docs"]:
        lines.append("Documents: " + ", ".join(f"{n} {D.DOC_TYPE_ONE[t] if n == 1 else D.DOC_TYPE_PLURAL[t]}" for t, n in p["docs"]))
    else:
        lines.append("Documents: none uploaded")
    c = p["name"]
    buttons = [ask_button("Their invoices", "invoice_list", customer=c), ask_button("Their payment terms", "customer_terms", customer=c),
               ask_button("Their documents", "documents", customer=c), link_button("Open Customer", f"/sales/customers/{p['id']}")]
    return {"text": "\n".join(lines), "items": [], "buttons": buttons}


# ---------------------------------------------------------------- documents


def document_reply(d: dict | None) -> dict:
    if d is None:
        return {"text": "I couldn't find that document.", "items": [], "buttons": [ask_button("Documents", "documents")]}
    head = f"**{d['file']}**\n{d['type']}" + (f" for {d['customer']}" if d["customer"] else " (no customer yet)") + f", uploaded {d['uploaded']}."
    open_btn = (link_button("Open Their Documents", f"/sales/customers/{d['customer_id']}?tab=documents") if d["customer_id"]
                else link_button("Open Documents", "/sales/documents"))
    if not d["read"]:
        why = {"Being read": "It's still being read; ask again in a minute.",
               "Couldn't read": f"It couldn't be read{': ' + d['error'] if d['error'] else ''}."}.get(
            d["state"], "Its details haven't been pulled out yet (AI extraction). Open it to extract them.")
        return {"text": f"{head}\n{why}", "items": [], "buttons": [open_btn]}
    lines = [head] + [f"{k}: {v}" for k, v in d["facts"]]
    items = [{"title": p["name"], "subtitle": p["detail"], "right": "", "href": None} for p in d["people"]]
    items += [{"title": s["name"], "subtitle": s["detail"], "right": s["hours"], "href": None} for s in d["sheets"]]
    if d["people"]:
        lines.append("People and rates:")
    elif d["sheets"]:
        lines.append("Hours:")
    if len(lines) == 1 and not items:
        lines.append("Nothing billing-related was found in it.")
    buttons = [open_btn]
    if d["customer"]:
        buttons.append(ask_button("Their payment terms", "customer_terms", customer=d["customer"]))
    buttons.append(ask_button("All documents", "documents"))
    return {"text": "\n".join(lines), "items": items[:TOP], "buttons": buttons}


TOP = 10


def documents_reply(res: dict, customer: str | None, customer_id: str | None, kind: str | None) -> dict:
    what = {"timesheet": "timesheets", "contract": "contract documents"}.get(kind or "", "documents")
    scope = _for(customer)
    open_btn = (link_button("Open Their Documents", f"/sales/customers/{customer_id}?tab=documents") if customer_id
                else link_button("Open Documents", "/sales/documents"))
    if res["count"] == 0:
        return {"text": f"No {what} uploaded{scope} yet.", "items": [],
                "buttons": [open_btn, ask_button("How do I add a PO / SOW?", "help", topic="customer-documents")]}
    kinds = ", ".join(f"{n} {D.DOC_TYPE_ONE[t] if n == 1 else D.DOC_TYPE_PLURAL[t]}" for t, n in res["counts"])
    text = f"{_plural(res['count'], what[:-1] if what.endswith('s') else what, what).capitalize()}{scope}"
    text += f": {kinds}." if kind != "timesheet" or len(res["counts"]) > 1 else "."
    if res["attention"]:
        text += f"\n{_plural(res['attention'], 'file')} {'needs' if res['attention'] == 1 else 'need'} a look."
    if res["more"]:
        text += f"\nNewest {len(res['rows'])} below."
    items = [{"title": r["file"], "subtitle": f"{r['type']} · {r['uploaded']}" if customer
              else f"{r['type']} · {r['customer']} · {r['uploaded']}", "right": "",
              "href": f"/sales/customers/{r['customer_id']}?tab=documents" if r["customer_id"] else "/sales/documents",
              "tag": tag(r["state"], r["tone"])} for r in res["rows"]]
    buttons = [open_btn]
    if res["attention"]:
        buttons.append(ask_button("Timesheets that need you", "timesheets_need_input"))
    if customer_id and kind != "timesheet":
        buttons.append(ask_button("Their payment terms", "customer_terms", customer=customer))
    return {"text": text, "items": items, "buttons": buttons}


# ---------------------------------------------------------------- contracts


def rate_reply(res: dict, person: str) -> dict:
    if res["count"] == 0:
        return {"text": f"I didn't find a rate for {person} in the contracts or past invoices.", "items": [],
                "buttons": [ask_button("How do I add a PO / SOW?", "help", topic="customer-documents")]}
    items = []
    for r in res["rows"]:
        bits = [r["customer"]]
        if r.get("ot"):
            bits.append(f"OT {r['ot']}")
        if r.get("po"):
            bits.append(f"PO {r['po']}")
        if r.get("end_date"):
            bits.append(f"until {r['end_date']}")
        if r.get("from_invoice"):
            bits.append(f"from {r['from_invoice']}")
        elif r.get("file"):
            bits.append(r["file"])
        items.append({"title": r["person"], "subtitle": " · ".join(bits), "right": r["rate"] or "rate not found", "href": None})
    return {"text": f"Rate for {res['rows'][0]['person']}:", "items": items,
            "buttons": [ask_button("Hours worked", "hours_worked", person=res["rows"][0]["person"])]}


def terms_reply(res: dict) -> dict:
    c = res["customer"]
    lines = [f"**{c}**"]
    if res["terms"]:
        lines.append(f"Payment terms: {res['terms']}")
    elif res["last_terms"]:
        lines.append(f"Payment terms (from {res['last_invoice']}): {res['last_terms']}")
    if res["pos"]:
        lines.append("PO: " + ", ".join(res["pos"]))
    if res["split"]:
        lines.append(f"Invoices: {res['split']}")
    if res["frequency"]:
        lines.append(f"Invoice: {res['frequency']}")
    if res["send_to"]:
        lines.append(f"Send invoices to: {res['send_to']}")
    if res["currency"]:
        lines.append(f"Currency: {res['currency']}")
    if res["valid_to"]:
        lines.append(f"Contract valid until: {res['valid_to']}")
    if res["requirements"]:
        lines.append(f"Requirements: {res['requirements']}")
    if len(lines) == 1:
        lines.append("No terms found in this customer's documents yet. Upload the MSA / SOW / PO on the customer's Documents tab.")
    elif res["files"]:
        lines.append("From: " + ", ".join(res["files"][:3]))
    return {"text": "\n".join(lines), "items": [],
            "buttons": [ask_button("Their invoices", "invoice_list", customer=c), ask_button("Money to collect", "receivables", customer=c)]}


def expiry_reply(res: dict) -> dict:
    if not res["soon"] and not res["past"]:
        return {"text": f"No contracts, POs or assignments end in the next {res['days']} days.", "items": [], "buttons": []}
    items = [{"title": r["what"], "subtitle": f"{r['customer']} · ends {r['date']}", "right": f"in {r['days']} days", "href": None}
             for r in res["soon"]]
    items += [{"title": r["what"], "subtitle": f"{r['customer']} · ended {r['date']}", "right": "ended", "href": None} for r in res["past"]]
    return {"text": f"Ending in the next {res['days']} days" + (" (and recently ended)" if res["past"] else "") + ":", "items": items,
            "buttons": [ask_button("Contract documents", "documents", by="contract"), link_button("Open Documents", "/sales/documents")]}


# ---------------------------------------------------------------- help / small talk / fallback


def help_reply(topic: HelpTopic, prefix: str | None = None) -> dict:
    by = {t.slug: t for t in help_topics()}
    buttons = []
    if topic.link:
        buttons.append(link_button(topic.link[1], topic.link[0]))
    for slug in topic.related[:3]:
        if slug in by:
            buttons.append(ask_button(GUIDE_NAME.get(slug, by[slug].title), "help", topic=slug))
    text = f"**{GUIDE_NAME.get(topic.slug, topic.title)}**\n{topic.answer}"
    return {"text": f"{prefix}\n\n{text}" if prefix else text, "items": [], "buttons": buttons}


# The "Guides" list: (group, [(help slug, name shown, icon)]). Icons are names the chat widget knows.
GUIDES = [
    ("Invoices", [("invoice-from-documents", "Create An Invoice From Documents", "file"),
                  ("approve", "Approve AI Invoices", "check"),
                  ("reject", "Reject An AI Invoice", "x"),
                  ("ai-extraction-messages", "Understand AI Messages", "bot")]),
    ("Payments & Archive", [("record-payment", "Record A Payment", "wallet"),
                            ("archive", "Archive, Restore Or Delete", "archive")]),
    ("Setup", [("app-password", "Connect Email With An App Password", "mail"),
               ("billing-details", "Fix Customer Billing Details", "settings")]),
]
GUIDE_NAME = {slug: name for _, rows in GUIDES for slug, name, _ in rows}


def help_index_reply() -> dict:
    """Guides grouped by area, sent as reply["guides"]."""
    by = {t.slug: t for t in help_topics()}
    guides = [{"group": group, "items": [{"title": name, "icon": icon, "ask": {"intent": "help", "slots": {"topic": slug}}}
                                         for slug, name, icon in rows if slug in by]}
              for group, rows in GUIDES]
    return {"text": "Here are the guides people use most. Pick one, or just ask your question.",
            "items": [], "buttons": [], "guides": guides}


def small_talk_reply(text: str, business_name: str) -> dict:
    t = text.lower()
    if any(w in t for w in ("thank", "shukriya", "thanks")):
        return {"text": "You're welcome! Anything else?", "items": [], "buttons": []}
    return {"text": f"Hi! I'm here to help you stay on top of **{business_name}**. Ask me a question, check on something, "
                    "or find out how to get a task done. Where would you like to start?",
            "items": [], "buttons": menu_buttons()}


def not_understood(suggestions: list[dict], repeated: bool) -> dict:
    if repeated or not suggestions:
        return {"text": "Sorry, I didn't get that. Try one of these, or ask like: \"Softcom ki overdue invoices\", "
                        "\"Priya ka rate\", \"Gmail app password kaise banaye\".",
                "items": [], "buttons": menu_buttons()}
    return {"text": "I'm not sure what you mean. Did you want one of these?", "items": [], "buttons": suggestions}


def out_of_scope(repeated: bool = False) -> dict:
    return {"text": "I can only help with this app: invoices, payments, timesheets, contracts and how to use it.",
            "items": [], "buttons": menu_buttons() if repeated else []}


def action_not_yet(invoice: dict | None) -> dict:
    buttons = [link_button(f"Open {invoice['number']}", f"/sales/invoices/{invoice['id']}")] if invoice else []
    buttons.append(link_button("Open Invoices", "/sales/invoices"))
    return {"text": "I can't do that from chat yet. From chat I can approve or reject AI invoices, mark a draft as sent, "
                    "move one to the Archive or restore it, and give you an invoice's PDF. "
                    "For this one, use the app:",
            "items": [], "buttons": buttons}


def clarify(text: str, options: list[dict]) -> dict:
    return {"text": text, "items": [], "buttons": options}


def today_month(today: date) -> tuple[int, int]:
    return today.year, today.month


# ---------------------------------------------------------------- dashboard, AI billing, PDF
_FOCUS = [  # what the question asked about first
    ("cash", r"\bcash\s?flow\b|\bmoney in\b|\binflow\b|\boutflow\b"),
    ("profit", r"\bprofit\b|\bloss\b|\bkamaya\b|\bnet income\b|\bincome\b"),
    ("expenses", r"\bexpenses?\b|\bkharch|\bbreakdown\b|\bspend|\bspent\b"),
    ("owe", r"\bowe\b|\bpayable\b|\bdena hai\b"),
]


def dashboard_reply(d: dict, text: str = "") -> dict:
    import re
    if not d["has_data"]:
        return {"text": "There's nothing on the Dashboard yet: it fills up once invoices are sent and payments or bills "
                        "are recorded.", "items": [], "buttons": [link_button("Open Dashboard", "/")]}
    fy = f"{D.nice_date(d['fy'][0])} – {D.nice_date(d['fy'][1])}"
    cf = f"{D.nice_date(d['cf_start'])} – {D.nice_date(d['cf_end'])}"
    rows = {
        "profit": {"title": "Net income (this financial year)", "subtitle": f"{fy} · income {d['income']} − expenses {d['expenses']} · last year {d['prev_net']}",
                   "right": d["net"], "href": None, "tag": {"text": "Profit" if d["net_value"] >= 0 else "Loss",
                                                            "tone": "green" if d["net_value"] >= 0 else "red"}},
        "cash": {"title": "Cash flow (last 12 months)", "subtitle": f"{cf} · money in {d['inflow']} · money out {d['outflow']}",
                 "right": d["cf_net"], "href": None},
        "pl": {"title": "Profit & loss (last 12 months)", "subtitle": f"income {d['pl_income']} − expenses {d['pl_expenses']}",
               "right": d["pl_profit"], "href": None},
        "owed": {"title": "Customers owe you", "subtitle": f"of which overdue {d['owed_overdue']}", "right": d["owed_total"],
                 "href": "/sales/invoices"},
        "owe": {"title": "You owe (bills)", "subtitle": f"of which overdue {d['owe_overdue']}", "right": d["owe_total"], "href": None},
    }
    rows["expenses"] = {"title": "Expenses (this financial year)",
                        "subtitle": (" · ".join(f"{n} {a}" for n, a, _ in d["top_expenses"][:3]) if d["top_expenses"]
                                     else "No bills or receipts recorded"), "right": d["fy_expenses"], "href": None}
    focus = next((k for k, pat in _FOCUS if re.search(pat, text or "")), None)
    if focus == "expenses":  # the breakdown itself, like the Dashboard's Expenses card
        if not d["top_expenses"]:
            return {"text": f"Expenses this financial year ({fy}): **{d['fy_expenses']}**. No bills or receipts are recorded "
                            "yet, so there's nothing to break down. Expenses come from Purchases → Bills and Receipts.",
                    "items": [], "buttons": [link_button("Open Dashboard", "/")]}
        items = [{"title": n, "subtitle": f"{p} of expenses", "right": a, "href": None} for n, a, p in d["top_expenses"]]
        return {"text": f"Expenses this financial year ({fy}): **{d['fy_expenses']}**, by vendor:", "items": items,
                "buttons": [link_button("Open Dashboard", "/")]}
    order = ["profit", "cash", "pl", "owed", "owe", "expenses"]
    key = {"cash": "cash", "profit": "profit", "expenses": "expenses", "owe": "owe"}.get(focus or "", None)
    if key in rows:
        order.remove(key)
        order.insert(0, key)
    first = rows[order[0]]
    head = {"profit": f"Net income this financial year: **{d['net']}** (income {d['income']}, expenses {d['expenses']}).",
            "cash": f"Cash flow over the last 12 months: **{d['cf_net']}** ({d['inflow']} in, {d['outflow']} out).",
            "expenses": f"Expenses this financial year: **{d['fy_expenses']}**.",
            "owe": f"You owe **{d['owe_total']}** on bills; customers owe you **{d['owed_total']}**."}.get(order[0],
            f"{first['title']}: **{first['right']}**.")
    return {"text": head + "\nFrom the Dashboard (all in " + d["currency"] + "):",
            "items": [rows[k] for k in order if k in rows], "buttons": [link_button("Open Dashboard", "/")]}


def ai_status_reply(d: dict) -> dict:
    state = ("**on**" + (" and running right now" if d["running"] else "")) if d["enabled"] else "**off**"
    lines = [f"AI billing is {state}."]
    if d["reading"]:
        lines.append(f"{_plural(d['reading'], 'timesheet')} still being read.")
    items = []
    last = d["last"]
    if last is None:
        lines.append("It hasn't run yet.")
    else:
        what = {"done": "finished", "failed": "failed", "running": "is running"}.get(last["status"], last["status"])
        lines.append(f"Last run: {last['when']}{(' ' + last['time']) if last['time'] else ''}, started by {last['trigger']} — {what}"
                     + (f" ({last['error']})" if last.get("error") else "") + ".")
        lines.append(f"It made {_plural(len(last['created']), 'invoice')}, {len(last['attention'])} need you, "
                     f"{len(last['skipped'])} skipped.")
        for c in last["created"][:6]:
            items.append({"title": c["number"] or "—", "subtitle": (c["title"] or "") + (f" · {c['review']} to check" if c["review"] else ""),
                          "right": c["total"], "href": f"/sales/invoices/{c['id']}" if c["id"] else None})
        for a in last["attention"][:3]:
            items.append({"title": a["file"] or "Timesheet", "subtitle": a["reason"] or "", "right": "", "href": None,
                          "tag": {"text": "Needs you", "tone": "amber"}})
        for a in last["skipped"][:3]:
            items.append({"title": a["file"] or "Timesheet", "subtitle": a["reason"] or "", "right": "", "href": None,
                          "tag": {"text": "Skipped", "tone": "gray"}})
    if d["waiting"]:
        lines.append(f"{_plural(d['waiting'], 'invoice')} waiting for your approval.")
    buttons = ([ask_button("Invoices To Approve", "approval_pending")] if d["waiting"] else []) + \
              [link_button("Open Bill from Timesheets", "/sales/bill-from-timesheets")]
    if not d["enabled"]:
        buttons.append(ask_button("How do I turn it on?", "help", topic="ai-billing"))
    return {"text": "\n".join(lines), "items": items, "buttons": buttons}


def pdf_reply(d: dict | None, number: str, wants_sending: bool = False) -> dict:
    if d is None:
        return {"text": f"I couldn't find invoice {number}. Check the number (e.g. INV-0004).", "items": [], "buttons": []}
    if d["archived"]:
        return {"text": f"{d['number']} is in the Archive. Restore it first to get its PDF.", "items": [],
                "buttons": [ask_button(f"Restore {d['number']}", "action_restore", invoice=d["number"])]}
    text = f"Here's the PDF of **{d['number']}** ({d['customer']}, {d['total']}, {d['status_text']}):"
    if wants_sending:
        text += "\nTo email it to the customer, open it and press **Send By Email** (from your connected mailbox), or download it and send it yourself."
    return {"text": text, "items": [],
            "buttons": [{"label": "Download PDF", "download": {"path": f"/invoices/{d['id']}/pdf", "filename": f"{d['number']}.pdf"},
                         "style": "primary"},
                        link_button(f"Open {d['number']}", f"/sales/invoices/{d['id']}")]}


def dashboard_query(text: str, month, period_slot) -> tuple[str, str | None, str | None]:
    """Which Dashboard card a question is about, and for which period: (card, period, compare)."""
    import re
    t = f" {text or ''} "
    if re.search(r"\bp ?(&|and|n)? ?l\b|\bpnl\b|\bprofit (and |& |n )?loss\b|\bloss\b", t):
        card = "pl"
    elif re.search(r"\bcash\s?flow\b|\bmoney (in|out)\b|\binflow\b|\boutflow\b", t):
        card = "cash"
    elif re.search(r"\bexpenses?\b|\bkharch|\bbreakdown\b|\bspend|\bspent\b", t) and not re.search(r"\bincome\b", t):
        card = "expenses"
    elif re.search(r"\bowe\b|\bowing\b|\bpayable\b|\bdena hai\b|\bdene hai\b", t):
        card = "owe"
    elif re.search(r"\bnet income\b|\bprofit\b|\bkamaya\b|\bkamai\b|\bearn|\bincome\b", t):
        card = "net"
    else:
        return "overview", None, None
    period = None
    if re.search(r"\b(last|previous|pichle|pichla|pichhle|pichhla) (fiscal |financial )?(year|saal|sal|fy)\b", t):
        period = "previous_fiscal_year"
    elif re.search(r"\b12 months?\b|\btwelve months\b|\bsaal bhar\b", t):
        period = "last_12_months"
    elif re.search(r"\b(fiscal|financial) year\b|\bfy\b|\bis saal\b|\bthis year\b", t) or \
            (period_slot and period_slot[2] == "this year"):
        period = "current_fiscal_year"
    compare = None
    if card == "net":
        if month or (period_slot and period_slot[2] == "month"):
            compare = "month"
        elif re.search(r"\bquarter\b|\bqtr\b|\btimahi\b", t):
            compare = "fiscal_quarter"
    return card, period, compare


_PERIOD_TEXT = {"last_12_months": "the last 12 months", "current_fiscal_year": "this financial year",
                "previous_fiscal_year": "last financial year"}


def _span_text(a, b) -> str:
    return f"{D.nice_date(a)} – {D.nice_date(b)}"


def dashboard_card_reply(d: dict, month=None) -> dict:
    btn = [link_button("Open Dashboard", "/")]
    cur = d["currency"]
    card = d["card"]
    if card in ("pl", "cash"):
        label = f"{_PERIOD_TEXT[d['period']]} ({_span_text(d['start'], d['end'])})"
        rows = list(reversed(d["months"]))  # latest first
        if month:
            rows = [m for m in rows if (m["month"].year, m["month"].month) == tuple(month)]
            if rows:
                label = rows[0]["month"].strftime("%B %Y")
        if card == "pl":
            if month and rows:
                m = rows[0]
                head = (f"Profit & loss for {label}: income {m['income']} − expenses {m['expenses']} = "
                        f"**{D.money(m['value'], cur)}** {'profit' if m['value'] >= 0 else 'loss'}.")
            else:
                head = (f"Profit & loss for {label}: income {d['income']} − expenses {d['expenses']} = **{d['result']}** "
                        f"{'profit' if d['result_value'] >= 0 else 'loss'}.")
            items = [{"title": m["month"].strftime("%b %Y"), "subtitle": f"income {m['income']} · expenses {m['expenses']}",
                      "right": D.money(m["value"], cur), "href": None} for m in rows if m["value"] or m["income"] != D.money(0, cur)]
        else:
            if month and rows:
                m = rows[0]
                head = f"Cash flow for {label}: {m['inflow']} in, {m['outflow']} out, net **{D.money(m['value'], cur)}**."
            else:
                head = f"Cash flow for {label}: {d['inflow']} in, {d['outflow']} out, net **{d['result']}**."
            items = [{"title": m["month"].strftime("%b %Y"), "subtitle": f"in {m['inflow']} · out {m['outflow']}",
                      "right": D.money(m["value"], cur), "href": None} for m in rows
                     if m["inflow"] != D.money(0, cur) or m["outflow"] != D.money(0, cur)]
            if not items:
                head += " No payments came in or went out in this period (cash flow counts recorded payments, not invoices)."
        if items and not month:
            head += "\nMonth by month:"
        return {"text": head, "items": items[:12], "buttons": btn}
    if card == "expenses":
        label = f"{_PERIOD_TEXT[d['period']]} ({_span_text(d['start'], d['end'])})"
        if not d["slices"]:
            return {"text": f"Expenses for {label}: **{d['total']}**. No bills or receipts are recorded for this period, so "
                            "there's nothing to break down. Expenses come from Purchases → Bills and Receipts.",
                    "items": [], "buttons": btn}
        return {"text": f"Expenses for {label}: **{d['total']}**, by vendor:",
                "items": [{"title": n, "subtitle": f"{p} of expenses", "right": a, "href": None} for n, a, p in d["slices"][:10]],
                "buttons": btn}
    if card == "net":
        what = {"fiscal_year": ("this financial year", "last financial year"),
                "fiscal_quarter": ("this quarter", "last quarter"), "month": ("this month", "last month")}[d["compare"]]
        c, p = d["current"], d["previous"]
        change = c["value"] - p["value"]
        head = (f"Net income {what[0]} ({_span_text(c['start'], c['end'])}): **{c['net']}** "
                f"(income {c['income']} − expenses {c['expenses']}). {what[1].capitalize()}: {p['net']}"
                + (f", so {'up' if change > 0 else 'down'} by {D.money(abs(change), cur)}." if change else ", the same."))
        items = [{"title": what[i].capitalize(), "subtitle": f"{_span_text(x['start'], x['end'])} · income {x['income']} · expenses {x['expenses']}",
                  "right": x["net"], "href": None, "tag": {"text": "Profit" if x["value"] >= 0 else "Loss",
                                                          "tone": "green" if x["value"] >= 0 else "red"}}
                 for i, x in enumerate((c, p))]
        return {"text": head, "items": items, "buttons": btn}
    # owe: what customers owe you and what you owe, by how late
    o, w = d["owed"], d["owe"]
    head = f"Customers owe you **{o['total']}**; you owe **{w['total']}** on bills."
    items = [{"title": f"Owed to you · {label}", "subtitle": "", "right": amt, "href": "/sales/invoices"} for label, amt in o["buckets"]] + \
            [{"title": f"You owe · {label}", "subtitle": "", "right": amt, "href": None} for label, amt in w["buckets"]]
    return {"text": head + ("\nBy how late:" if items else ""), "items": items, "buttons": btn}
