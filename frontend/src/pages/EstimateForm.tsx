import { DocumentForm } from "@/components/invoice-editor/DocumentForm"

// New / edit estimate — the same editor as invoices, with estimate labels:
// Estimate number, Customer ref, Date, Valid until (Within 30 days).
export default function EstimateForm() {
    return <DocumentForm kind="estimate" />
}
