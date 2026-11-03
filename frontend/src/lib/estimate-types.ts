import type { ColumnSettings, InvoiceLine, TaxBreakdown } from "./invoice-types"

// Shape of backend/app/schemas/estimate.py (EstimateOut).
export type EstimateFull = {
    id: string
    business_id: string
    customer_id: string
    converted_invoice_id: string | null
    estimate_number: string
    status: "draft" | "sent" | "accepted" | "declined"
    issue_date: string
    expiry_date: string | null
    title: string | null
    summary: string | null
    customer_ref: string | null
    validity_terms: string | null
    currency: string
    exchange_rate: string
    subtotal: string
    discount_type: "amount" | "percent" | null
    discount_value: string
    discount_amount: string
    tax_total: string
    tax_breakdown: TaxBreakdown[]
    total: string
    notes: string | null
    footer: string | null
    tags: string[]
    column_settings: ColumnSettings | null
    line_items: InvoiceLine[]
}

function todayISO() {
    const d = new Date()
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`
}

/** What to show as an estimate's status: Converted and Expired take priority. */
export function estimateDisplayStatus(e: Pick<EstimateFull, "status" | "converted_invoice_id" | "expiry_date">): string {
    if (e.converted_invoice_id) return "converted"
    if ((e.status === "draft" || e.status === "sent") && e.expiry_date && e.expiry_date < todayISO()) return "expired"
    return e.status
}
