// Live totals for the invoice editor. Mirrors backend/app/core/invoice_calc.py
// (calculate_totals) exactly — the server recalculates on save, this is only
// so the numbers update as you type.

export type MathLine = { quantity: number; unitPrice: number; taxRates: { key: string; rate: number }[] }

export type MathResult = {
    lines: { amount: number; taxes: { key: string; amount: number }[] }[]
    subtotal: number
    discount: number
    taxTotal: number
    total: number
    taxByKey: Map<string, number>
}

// Round half up to 2 decimals like the server's Decimal maths. toPrecision(15) drops the
// float noise first (1234.565 * 178 * 100 is 21975256.99999… in floating point, really …57).
const r2 = (n: number) => Math.sign(n) * (Math.round(Number((Math.abs(n) * 100).toPrecision(15))) / 100)

export function discountFrom(subtotal: number, type: "amount" | "percent" | null, value: number): number {
    if (!type || !(value > 0) || subtotal <= 0) return 0
    if (type === "percent") return r2((subtotal * Math.min(value, 100)) / 100)
    return r2(Math.min(value, subtotal))
}

export function calculate(lines: MathLine[], discountType: "amount" | "percent" | null, discountValue: number): MathResult {
    const amounts = lines.map((l) => r2((l.quantity || 0) * (l.unitPrice || 0)))
    const subtotal = r2(amounts.reduce((s, a) => s + a, 0))
    const discount = discountFrom(subtotal, discountType, discountValue)

    const shares = amounts.map(() => 0)
    if (discount > 0) {
        const positive = amounts.map((a, i) => (a > 0 ? i : -1)).filter((i) => i >= 0)
        let allocated = 0
        positive.forEach((i, n) => {
            if (n === positive.length - 1) shares[i] = r2(discount - allocated)
            else {
                shares[i] = r2((discount * amounts[i]) / subtotal)
                allocated = r2(allocated + shares[i])
            }
        })
    }

    const taxByKey = new Map<string, number>()
    let taxTotal = 0
    const resultLines = lines.map((l, i) => {
        const taxable = amounts[i] - shares[i]
        const taxes = l.taxRates.map((t) => ({ key: t.key, amount: r2((taxable * t.rate) / 100) }))
        for (const t of taxes) {
            taxByKey.set(t.key, r2((taxByKey.get(t.key) ?? 0) + t.amount))
            taxTotal += t.amount
        }
        return { amount: amounts[i], taxes }
    })
    taxTotal = r2(taxTotal)
    return { lines: resultLines, subtotal, discount, taxTotal, total: r2(subtotal - discount + taxTotal), taxByKey }
}

export const PAYMENT_TERMS: { value: string; label: string; days: number | null }[] = [
    { value: "on_receipt", label: "On Receipt", days: 0 },
    { value: "net_15", label: "Within 15 days", days: 15 },
    { value: "net_30", label: "Within 30 days", days: 30 },
    { value: "net_45", label: "Within 45 days", days: 45 },
    { value: "net_60", label: "Within 60 days", days: 60 },
    { value: "net_90", label: "Within 90 days", days: 90 },
    { value: "custom", label: "Custom", days: null },
]

// "Valid until" choices for estimates (Wave defaults to 30 days).
export const VALIDITY_TERMS: { value: string; label: string; days: number | null }[] = [
    { value: "net_15", label: "Within 15 days", days: 15 },
    { value: "net_30", label: "Within 30 days", days: 30 },
    { value: "net_45", label: "Within 45 days", days: 45 },
    { value: "net_60", label: "Within 60 days", days: 60 },
    { value: "net_90", label: "Within 90 days", days: 90 },
    { value: "custom", label: "Custom", days: null },
]

export function addDays(iso: string, days: number): string {
    const d = new Date(iso + "T00:00:00")
    d.setDate(d.getDate() + days)
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`
}

export function termsFor(issue: string, due: string, terms = PAYMENT_TERMS): string {
    const diff = Math.round((new Date(due + "T00:00:00").getTime() - new Date(issue + "T00:00:00").getTime()) / 86_400_000)
    return terms.find((t) => t.days === diff)?.value ?? "custom"
}
