import { DocumentForm } from "@/components/invoice-editor/DocumentForm"

// New / edit invoice — the shared editor configured for invoices.
export default function InvoiceForm() {
    return <DocumentForm kind="invoice" />
}
