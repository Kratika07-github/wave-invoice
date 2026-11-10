"""Stands in for Groq. Replies the way a good model would for our dummy files:
values + exact quotes copied from the document text."""
import re
from app.core import llm

FAIL = []  # put an LLMError here to make the next call fail


def F(v, q): return {"v": v, "q": q}


def ts(name, reg, ot, days, leave, bill_to=None):
    t = {"name": F(name, f"Consultant Name | {name}"),
         "period_start": F("2026-10-01", "01-Oct-2026 to 31-Oct-2026"),
         "period_end": F("2026-10-31", "01-Oct-2026 to 31-Oct-2026"),
         "regular_hours": F(reg, f"Total Regular Hours | {reg}"),
         "overtime_hours": F(ot, f"Total Overtime Hours | {ot}"),
         "days_worked": F(days, f"Days Worked | {days}"),
         "leave_days": F(leave, f"Leave Days | {leave}"),
         "approved": F(True, "Approval Status | Approved")}
    out = {"document_type": F("timesheet", "TIMESHEET" if "Waseem" not in name else "TIME CARD"), "timesheets": [t]}
    if bill_to:
        out["bill_to"] = {"name": F(bill_to, f"Bill To | {bill_to}")}
    return out


BRIGHTLINE_SOW = {
    "document_type": F("sow", "Statement of Work"),
    "bill_to": {"name": F("Brightline Technologies Inc.", 'issued by Brightline Technologies Inc. ("Client")')},
    "vendor": {"name": F("Dwellfox LLC", 'to Dwellfox LLC ("Vendor")')},
    "po_number": F("BL-PO-4471", "Purchase Order No. : BL-PO-4471"),
    "currency": F("USD", "Rate (USD)"),
    "payment_terms_days": F(30, "Payment Terms: Net 30 days"),
    "invoicing": {"frequency": F("monthly", "one consolidated invoice per month"),
                  "separate_invoice_per": F("none", "one consolidated invoice per month covering all consultants")},
    "resources": [
        {"name": F("Arjun Mehta", "Arjun Mehta"), "kind": F("person", "Arjun Mehta"), "role": F("Senior Java Developer", "Senior Java Developer"),
         "rate": F("72.00", "$72.00 per hour"), "rate_unit": F("hour", "$72.00 per hour"),
         "overtime_rate": F("90.00", "billed at $90.00 per hour"), "overtime_rate_unit": F("hour", "$90.00 per hour"),
         "start_date": F("2026-09-01", "Sep 1, 2026"), "end_client": F("Harbor Logistics Group", "end customer Harbor Logistics Group")},
        {"name": F("Kavya Rao", "Kavya Rao"), "kind": F("person", "Kavya Rao"), "role": F("Project Manager", "Project Manager"),
         "rate": F("9500.00", "$9,500.00 per month"), "rate_unit": F("month", "$9,500.00 per month"),
         "start_date": F("2026-09-01", "Sep 1, 2026"), "end_client": F("Harbor Logistics Group", "end customer Harbor Logistics Group")},
    ],
}

PRIYA_PO = {
    "document_type": F("po", "Purchase Order"),
    "bill_to": {"name": F("Softcom Systems, Inc.", "Softcom Systems, Inc., is pleased")},
    "po_number": F("PO-SS-2026-118", "PO Number : PO-SS-2026-118"),
    "currency": F("USD", "$65.00 per hour"),
    "payment_terms_days": F(35, "Net 35 days"),
    "invoicing": {"frequency": F("monthly", "once in every month")},
    "resources": [{"name": F("Priya Nair", "Priya Nair"), "role": F("QA Lead", "QA Lead"), "kind": F("person", "Priya Nair"),
                   "rate": F("65.00", "$65.00 per hour"), "rate_unit": F("hour", "$65.00 per hour"),
                   "overtime_rate": F("85.00", "$85.00 per hour"), "start_date": F("2026-08-03", "August 3rd, 2026"),
                   "end_client": F("Northwind Health Systems", "Northwind Health Systems")}],
}

REPLIES = {
    "Brightline_SOW_Arjun_Kavya.pdf": BRIGHTLINE_SOW,
    "Dwellfox LLC_Priya Nair_PO.pdf": PRIYA_PO,
    "Timesheet_Arjun_Mehta_Oct2026.xlsx": ts("Arjun Mehta", 176, 6, 22, 0, "Brightline Technologies Inc."),
    "Timesheet_Kavya_Rao_Oct2026.xlsx": ts("Kavya Rao", 176, 0, 22, 0, "Brightline Technologies Inc."),
    "Timesheet_Kavya_Rao_Oct2026_with_leave.xlsx": ts("Kavya Rao", 160, 0, 20, 2, "Brightline Technologies Inc."),
    "Timesheet_Priya_Nair_Oct2026.xlsx": ts("Priya Nair", 176, 4, 22, 0, "Softcom Systems, Inc."),
    "Timesheet_Neha_Gupta_Oct2026.xlsx": ts("Neha Gupta", 168, 0, 21, 1, "Fabrikam Staffing LLC"),
}

CALLS = []


def complete_json(system, user, max_tokens=6000):
    if FAIL:
        raise FAIL.pop(0)
    name = re.search(r"File name: (.*)", user).group(1).strip()
    CALLS.append(name)
    if name not in REPLIES:
        return {"document_type": F("other", "")}
    return REPLIES[name]


PCB_MSA = {
    "document_type": F("msa", "MASTER SERVICE AGREEMENT"),
    "bill_to": {"name": F("PCB Apps LLC", "between PCB Apps LLC with offices at 265 Davidson Avenue"),
                "address": F("265 Davidson Avenue, Suite 215, Somerset, NJ 08873 USA", "265 Davidson Avenue, Suite 215, Somerset, NJ 08873 USA")},
    "vendor": {"name": F("Wellaar LLC", "and Wellaar LLC located at")},
    "agreement_date": F("2024-10-30", "30th Day of October, 2024"),
}
PCB_WO = {
    "document_type": F("sow", "WORK ORDER - SCHEDULE A"),
    "bill_to": {"name": F("PCB Apps, LLC", "By: PCB Apps, LLC")},
    "vendor": {"name": F("Wellaar LLC", "COMPANY NAME : Wellaar LLC")},
    "currency": F("USD", "RATE : USD $85 Per Hour"),
    "payment_terms_days": F(30, "PAYMENT TERMS : Net 30"),
    "invoicing": {"frequency": F("monthly", "INVOICING TERMS : Monthly"),
                  "separate_invoice_per": F("none", "Consultant company will send 1 single invoice"),
                  "send_to_email": F("accounts@pentafourgroup.com", "accounts@pentafourgroup.com")},
    "resources": [{"name": F("Jamal Zaidi", "CONSULTANT FULL NAME : Jamal Zaidi"), "kind": F("person", "Jamal Zaidi"),
                   "role": F("ServiceNow Architect", "CONSULTANT ROLE : ServiceNow Architect"),
                   "rate": F("85", "RATE : USD $85 Per Hour"), "rate_unit": F("hour", "USD $85 Per Hour"),
                   "start_date": F("2024-11-11", "COMMENCEMENT DATE : 11/11/2024"),
                   "end_client": F("Rimini Street", "END CLIENT : Rimini Street")}],
}
REPLIES["PCB_MSA.pdf"] = PCB_MSA
REPLIES["PCB_WO_Jamal.pdf"] = PCB_WO
REPLIES["Timesheet_Jamal_Zaidi_Oct2026.xlsx"] = ts("Jamal Zaidi", 176, 0, 22, 0, "PCB Apps, LLC")
