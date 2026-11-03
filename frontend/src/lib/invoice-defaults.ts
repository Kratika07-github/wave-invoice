// Text every new invoice starts with. Edit here to change the default;
// each invoice can still be changed on its own. Keep in step with
// backend/app/core/invoice_defaults.py (used by Bill from Timesheets).
export function defaultInvoiceNotes(businessEmail?: string | null): string {
    const contact = businessEmail ? `contact us at ${businessEmail}` : "please contact us"
    return [
        "Kindly remit payment as per the agreed payment terms, quoting the invoice number as reference.",
        "Hours billed are as per the client-approved timesheets for the period shown.",
        `For any questions about this invoice, ${contact}.`,
        "Thank you for your business.",
    ].join("\n")
}
