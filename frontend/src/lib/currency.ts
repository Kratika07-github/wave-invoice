// Every ISO-4217 currency the browser knows about (≈160), with display names
// and symbols from the built-in Intl APIs — no hard-coded list to maintain.

export type CurrencyInfo = { code: string; name: string; symbol: string }

const FALLBACK = ["INR", "USD", "EUR", "GBP", "AUD", "CAD", "SGD", "AED", "JPY", "CNY", "CHF", "NZD", "ZAR", "SAR", "HKD"]

function symbolFor(code: string): string {
    try {
        const part = new Intl.NumberFormat("en", { style: "currency", currency: code, currencyDisplay: "narrowSymbol" })
            .formatToParts(0)
            .find((p) => p.type === "currency")
        return part?.value ?? code
    } catch {
        return code
    }
}

function buildList(): CurrencyInfo[] {
    let codes: string[] = FALLBACK
    try {
        const supported = (Intl as unknown as { supportedValuesOf?: (k: string) => string[] }).supportedValuesOf
        if (supported) codes = supported("currency")
    } catch {
        // older browser — keep the fallback list
    }
    let names: Intl.DisplayNames | null = null
    try {
        names = new Intl.DisplayNames(["en"], { type: "currency" })
    } catch {
        names = null
    }
    return codes
        .map((code) => ({ code, name: names?.of(code) ?? code, symbol: symbolFor(code) }))
        .sort((a, b) => a.code.localeCompare(b.code))
}

export const CURRENCIES: CurrencyInfo[] = buildList()

export function currencyLabel(code: string): string {
    const c = CURRENCIES.find((x) => x.code === code)
    if (!c) return code
    return c.symbol && c.symbol !== c.code ? `${c.code} (${c.symbol}) - ${c.name}` : `${c.code} - ${c.name}`
}

const formatters = new Map<string, Intl.NumberFormat>()

/** "$1,234.50", "₹1,23,450.00", "€99.00" — falls back to "XYZ 1,234.50". */
export function formatCurrency(amount: string | number | null | undefined, code = "INR"): string {
    const n = typeof amount === "number" ? amount : parseFloat(amount ?? "0")
    if (Number.isNaN(n)) return "—"
    let fmt = formatters.get(code)
    if (!fmt) {
        try {
            fmt = new Intl.NumberFormat(code === "INR" ? "en-IN" : "en-US", {
                style: "currency",
                currency: code,
                currencyDisplay: "narrowSymbol",
                minimumFractionDigits: 2,
                maximumFractionDigits: 2,
            })
        } catch {
            fmt = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
            return `${code} ${fmt.format(n)}`
        }
        formatters.set(code, fmt)
    }
    return fmt.format(n)
}
