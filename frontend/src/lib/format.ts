// Centralized formatting so every page (Invoices, Estimates, Bills, Recurring)
// displays money and dates identically. Change the currency/locale here once,
// it applies everywhere.

export function formatMoney(amount: string | number): string {
    const num = typeof amount === "string" ? parseFloat(amount) : amount
    if (Number.isNaN(num)) return "—"
    return new Intl.NumberFormat("en-IN", {
        style: "currency",
        currency: "INR",
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
    }).format(num)
}

export function formatDate(dateStr: string | null | undefined): string {
    if (!dateStr) return "—"
    const d = new Date(dateStr)
    if (Number.isNaN(d.getTime())) return "—"
    return new Intl.DateTimeFormat("en-IN", {
        day: "numeric",
        month: "short",
        year: "numeric",
    }).format(d)
}

// Calculates a single line item's total — mirrors the backend's
// calculate_line_total (quantity * unit_price, 2 decimal places).
export function calculateLineTotal(quantity: number, unitPrice: number): number {
    return Math.round(quantity * unitPrice * 100) / 100
}

// Mirrors calculate_invoice_totals — subtotal minus discount, floored at 0.
export function calculateTotals(
    lineTotals: number[],
    discountAmount: number
): { subtotal: number; total: number } {
    const subtotal = Math.round(lineTotals.reduce((sum, t) => sum + t, 0) * 100) / 100
    const total = Math.max(0, Math.round((subtotal - discountAmount) * 100) / 100)
    return { subtotal, total }
}