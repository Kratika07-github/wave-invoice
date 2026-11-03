"""Text every new invoice starts with. Edit here to change the default;
each invoice can still be changed on its own."""

from __future__ import annotations


def default_invoice_notes(business_email: str | None = None) -> str:
    contact = f"contact us at {business_email}" if business_email else "please contact us"
    return (
        "Kindly remit payment as per the agreed payment terms, quoting the invoice number as reference.\n"
        "Hours billed are as per the client-approved timesheets for the period shown.\n"
        f"For any questions about this invoice, {contact}.\n"
        "Thank you for your business."
    )
