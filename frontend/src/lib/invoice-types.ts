import type { FillSnapshot } from "./invoice-fill"

// Shapes of the invoice API (backend/app/schemas/invoice.py). Money and
// rates arrive as decimal strings.

export type ColumnSettings = {
    items_label: string
    units_label: string
    price_label: string
    amount_label: string
    hide_item_name: boolean
    hide_item_description: boolean
    hide_units: boolean
    hide_price: boolean
    hide_amount: boolean
}

export const DEFAULT_COLUMNS: ColumnSettings = {
    items_label: "Items",
    units_label: "Quantity",
    price_label: "Price",
    amount_label: "Amount",
    hide_item_name: false,
    hide_item_description: false,
    hide_units: false,
    hide_price: false,
    hide_amount: false,
}

// Invoices (staffing): Consultant / Hours / Rate. Estimates keep DEFAULT_COLUMNS.
export const STAFFING_COLUMNS: ColumnSettings = {
    ...DEFAULT_COLUMNS,
    items_label: "Consultant",
    units_label: "Hours",
    price_label: "Rate",
}

// The "Hours" heading is a dropdown: picking a unit renames both headings.
export const BILLING_UNITS: { value: string; units_label: string; price_label: string }[] = [
    { value: "hour", units_label: "Hours", price_label: "Rate" },
    { value: "day", units_label: "Days", price_label: "Daily rate" },
    { value: "week", units_label: "Weeks", price_label: "Weekly rate" },
    { value: "month", units_label: "Months", price_label: "Monthly rate" },
    { value: "fixed", units_label: "Qty", price_label: "Rate" },
]

// Per-line billing unit. "" = not set (older invoices, estimates).
export const LINE_UNITS: { value: string; one: string; many: string }[] = [
    { value: "hour", one: "hr", many: "hrs" },
    { value: "day", one: "day", many: "days" },
    { value: "week", one: "week", many: "weeks" },
    { value: "month", one: "month", many: "months" },
    { value: "fixed", one: "fixed", many: "fixed" },
]

export function unitWords(unit: string | null | undefined): { one: string; many: string } | null {
    return LINE_UNITS.find((u) => u.value === unit && u.value !== "fixed") ?? null
}

/** "176 hrs", "1 month", or just "1" when the line has no unit. */
export function qtyWithUnit(qty: number | string, unit: string | null | undefined): string {
    const n = typeof qty === "number" ? qty : parseFloat(qty) || 0
    const w = unitWords(unit)
    return w ? `${n} ${n === 1 ? w.one : w.many}` : String(n)
}

/** Headings that fit the lines: all hourly -> Hours / Rate, all monthly ->
 *  Months / Monthly rate, a mix -> Qty / Rate. Null when no line has a unit. */
export function headingsForUnits(units: string[]): { units_label: string; price_label: string } | null {
    const set = new Set(units.filter(Boolean))
    if (set.size === 0) return null
    if (set.size === 1) {
        const u = BILLING_UNITS.find((b) => b.value === [...set][0])
        if (u) return { units_label: u.units_label, price_label: u.price_label }
    }
    return { units_label: "Qty", price_label: "Rate" }
}

/** Headings that fit the lines (mirrors column_labels in backend/app/core/invoice_fill.py):
 *  no units -> Items · Quantity · Price; people -> Consultant; services -> Service;
 *  both -> Description; one unit -> Hours / Rate, Months / Monthly rate…; a mix -> Qty / Rate. */
export function autoHeadings(lines: { unit: string; kind?: string }[]): {
    items_label: string
    units_label: string
    price_label: string
    amount_label: string
} {
    const units = new Set(lines.map((l) => l.unit || ""))
    if (lines.length === 0 || (units.size === 1 && units.has(""))) {
        return { items_label: "Items", units_label: "Quantity", price_label: "Price", amount_label: "Amount" }
    }
    const kinds = new Set(lines.map((l) => l.kind || ""))
    const items = kinds.size === 1 && kinds.has("person") ? "Consultant" : kinds.has("person") ? "Description" : "Service"
    const only = units.size === 1 ? [...units][0] : null
    const pair: Record<string, [string, string]> = {
        hour: ["Hours", "Rate"],
        day: ["Days", "Daily rate"],
        week: ["Weeks", "Weekly rate"],
        month: ["Months", "Monthly rate"],
        fixed: ["Qty", "Price"],
    }
    const [u, p] = (only && pair[only]) || ["Qty", "Rate"]
    return { items_label: items, units_label: u, price_label: p, amount_label: "Amount" }
}

export type LineTax = { sales_tax_id: string | null; name: string; abbreviation: string; rate: string; amount: string }

export type InvoiceLine = {
    id: string
    product_service_id: string | null
    name: string | null
    description: string
    quantity: string
    unit_price: string
    unit?: string | null
    line_total: string
    taxes: LineTax[]
}

export type TaxBreakdown = {
    sales_tax_id: string | null
    name: string
    abbreviation: string
    rate: string
    tax_number: string | null
    amount: string
}

export type InvoiceFull = {
    id: string
    business_id: string
    customer_id: string
    invoice_number: string
    status: string
    // set when voided (then it's in the Archive, read-only)
    void_reason?: string | null
    void_reason_label?: string | null
    void_note?: string | null
    voided_at?: string | null
    voided_by?: string | null
    issue_date: string
    due_date: string
    title: string | null
    summary: string | null
    po_number: string | null
    payment_terms: string | null
    currency: string
    exchange_rate: string
    subtotal: string
    discount_type: "amount" | "percent" | null
    discount_value: string
    discount_amount: string
    tax_total: string
    tax_breakdown: TaxBreakdown[]
    total: string
    amount_paid: string
    amount_due: string
    notes: string | null
    footer: string | null
    tags: string[]
    column_settings: ColumnSettings | null
    review_fields?: string[]
    fill_source?: FillSnapshot | null
    line_items: InvoiceLine[]
}

export type SalesTax = {
    id: string
    name: string
    abbreviation: string
    description: string | null
    tax_number: string | null
    show_tax_number: boolean
    rate: string
    archived: boolean
}

export type Attachment = {
    id: string
    invoice_id: string
    original_filename: string
    content_type: string | null
    size_bytes: number
    uploaded_at: string
}

export type CustomerLite = {
    id: string
    name: string
    company?: string | null
    email?: string | null
    phone?: string | null
    billing_address?: string | null
    /** Headings saved for this customer's invoices (Edit columns). */
    invoice_columns?: Partial<ColumnSettings> | null
    /** Set when archived: hidden from lists and pickers, kept for the records. */
    archived_at?: string | null
}

export type ProductLite = { id: string; name: string; description?: string | null; default_price: string }

export function rateLabel(rate: string | number): string {
    const n = typeof rate === "number" ? rate : parseFloat(rate)
    return `${Number.isInteger(n) ? n : parseFloat(n.toFixed(4))}%`
}
