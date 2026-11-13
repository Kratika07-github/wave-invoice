import type { SourceRef } from "@/lib/field-sources"

// "From documents" tab: shapes of POST /customers/{id}/documents/fill-invoice
// (backend/app/core/invoice_fill.py).

export type FillLine = {
    name: string
    description: string
    quantity: string | null
    unit_price: string | null
    unit?: string | null
    /** "person" (a consultant) or "service" */
    kind?: string | null
}

export type FillProposal = {
    label: string
    reference: string | null
    currency: string | null
    payment_terms_days: number | null
    summary: string | null
    lines: FillLine[]
    /** "customer" | "reference" | "currency" | "terms" | "lines.<i>.<name|quantity|unit_price>" */
    review_fields: string[]
    /** Column headings that fit the billing unit, e.g. Consultant / Hours / Rate. */
    columns?: { items_label: string; units_label: string; price_label: string; amount_label: string }
    /** "document": the client's documents named these headings; "auto": worked out from the lines */
    columns_source?: "document" | "auto"
    /** An invoice that already covers this billing period for the same consultant / PO. */
    existing_invoice?: { id: string; number: string } | null
    /** This invoice's own billing period (from its consultants' timesheets). */
    period_start?: string | null
    period_end?: string | null
    /** Where each value came from: "reference" | "currency" | "terms" | "customer" | "lines.<i>.<name|quantity|unit_price>" */
    sources?: Record<string, SourceRef[]>
    /** Other documents disagree: { "lines.0.unit_price": "SOW says 80.00" } */
    source_notes?: Record<string, string>
}

export type FillResult = {
    proposals: FillProposal[]
    split: "consultant" | "po" | "none" | null
    customer_match: "match" | "mismatch" | "unknown"
    documents_named: string | null
    period_start?: string
    period_end?: string
    notes: string[]
    document_ids: string[]
}

/** Saved on the invoice: what was filled, so "Refill" only replaces fields
 *  the user hasn't changed since. */
export type FillSnapshot = {
    /** Set on invoices made by AI billing. */
    ai?: {
        awaiting_approval?: boolean
        created_at?: string
        approved_at?: string
        approved_by?: string
        /** e.g. "INV-0005 for this month was already sent, so this is a separate invoice." */
        note?: string
        /** Timesheets added to this (combined) invoice after it was made. */
        history?: { at: string; added: string[]; replaced: string[] }[]
    }
    document_ids: string[]
    filled_at: string
    proposal_label: string
    /** Billing period, used to warn before invoicing the same month twice. */
    period_start?: string
    period_end?: string
    values: {
        reference: string
        currency: string
        terms: string
        end_date: string
        summary: string
        lines: { name: string; description: string; quantity: string; unit_price: string }[]
    }
}
