import { API_URL } from "@/lib/config"
import type { Business } from "@/lib/business-context"
import { formatCurrency } from "@/lib/currency"
import { formatDate } from "@/lib/format"
import { DEFAULT_COLUMNS, rateLabel, type ColumnSettings, type CustomerLite, type InvoiceFull, qtyWithUnit, unitWords } from "@/lib/invoice-types"
import type { EstimateFull } from "@/lib/estimate-types"

// One renderer for invoices and estimates — used by the detail pages and the
// editor's Preview, so a document looks the same everywhere (and like its PDF).

export type DocLine = {
    key: string
    name: string | null
    description: string
    quantity: number
    unit_price: number
    unit?: string | null
    amount: number
    taxLabels: string[]
}

export type DocViewModel = {
    kind: "invoice" | "estimate"
    title: string
    summary: string | null
    number: string
    reference: string | null
    issueDate: string
    endDate: string | null
    termsLabel: string | null
    currency: string
    exchangeRate: number
    columns: ColumnSettings
    lines: DocLine[]
    subtotal: number
    discountLabel: string | null
    discountAmount: number
    taxes: { key: string; label: string; amount: number }[]
    total: number
    amountPaid: number
    amountDue: number
    notes: string | null
    footer: string | null
    customer: CustomerLite | null
}

const n = (v: string | number | null | undefined) => (typeof v === "number" ? v : parseFloat(v ?? "0") || 0)

function lineFrom(li: InvoiceFull["line_items"][number]): DocLine {
    return {
        key: li.id,
        name: li.name,
        description: li.description,
        quantity: n(li.quantity),
        unit_price: n(li.unit_price),
        unit: li.unit ?? null,
        amount: n(li.line_total),
        taxLabels: li.taxes.map((t) => `${t.abbreviation} ${rateLabel(t.rate)}`),
    }
}

function discountLabel(type: string | null, value: string | number): string | null {
    if (!type) return null
    return type === "percent" ? `Discount (${n(value)}%)` : "Discount"
}

export function viewFromInvoice(inv: InvoiceFull, customer: CustomerLite | null, termsLabel: string | null): DocViewModel {
    return {
        kind: "invoice",
        title: inv.title || "Invoice",
        summary: inv.summary,
        number: inv.invoice_number,
        reference: inv.po_number,
        issueDate: inv.issue_date,
        endDate: inv.due_date,
        termsLabel,
        currency: inv.currency,
        exchangeRate: n(inv.exchange_rate),
        columns: { ...DEFAULT_COLUMNS, ...(inv.column_settings ?? {}) },
        lines: inv.line_items.map(lineFrom),
        subtotal: n(inv.subtotal),
        discountLabel: discountLabel(inv.discount_type, inv.discount_value),
        discountAmount: n(inv.discount_amount),
        taxes: inv.tax_breakdown.map((t) => ({
            key: `${t.sales_tax_id}-${t.rate}`,
            label: `${t.abbreviation} ${rateLabel(t.rate)}${t.tax_number ? ` (${t.tax_number})` : ""}`,
            amount: n(t.amount),
        })),
        total: n(inv.total),
        amountPaid: n(inv.amount_paid),
        amountDue: n(inv.amount_due),
        notes: inv.notes,
        footer: inv.footer,
        customer,
    }
}

export function viewFromEstimate(est: EstimateFull, customer: CustomerLite | null, termsLabel: string | null): DocViewModel {
    return {
        kind: "estimate",
        title: est.title || "Estimate",
        summary: est.summary,
        number: est.estimate_number,
        reference: est.customer_ref,
        issueDate: est.issue_date,
        endDate: est.expiry_date,
        termsLabel,
        currency: est.currency,
        exchangeRate: n(est.exchange_rate),
        columns: { ...DEFAULT_COLUMNS, ...(est.column_settings ?? {}) },
        lines: est.line_items.map(lineFrom),
        subtotal: n(est.subtotal),
        discountLabel: discountLabel(est.discount_type, est.discount_value),
        discountAmount: n(est.discount_amount),
        taxes: est.tax_breakdown.map((t) => ({
            key: `${t.sales_tax_id}-${t.rate}`,
            label: `${t.abbreviation} ${rateLabel(t.rate)}${t.tax_number ? ` (${t.tax_number})` : ""}`,
            amount: n(t.amount),
        })),
        total: n(est.total),
        amountPaid: 0,
        amountDue: n(est.total),
        notes: est.notes,
        footer: est.footer,
        customer,
    }
}

export function DocumentView({ doc, business, logoVersion }: { doc: DocViewModel; business: Business; logoVersion: number }) {
    const cur = doc.currency
    const cols = doc.columns
    const isInvoice = doc.kind === "invoice"
    const c = doc.customer

    return (
        <article className="rounded-xl bg-white p-6 shadow-[0_2px_24px_rgba(15,23,42,0.10)] sm:p-10">
            <header className="mb-8 flex flex-col justify-between gap-6 sm:flex-row">
                <div>
                    {business.has_logo && (
                        <img
                            src={`${API_URL}/api/businesses/${business.id}/logo?v=${logoVersion}`}
                            alt={`${business.name} logo`}
                            className="max-h-24 max-w-60 object-contain"
                        />
                    )}
                </div>
                <div className="text-sm leading-6 text-slate-700 sm:text-right">
                    <h2 className="text-3xl font-semibold text-slate-900">{doc.title}</h2>
                    {doc.summary && <p className="text-slate-500">{doc.summary}</p>}
                    <p className="mt-3 font-semibold text-slate-900">{business.name}</p>
                    {business.address && <p className="whitespace-pre-line">{business.address}</p>}
                    {business.phone && <p>{business.phone}</p>}
                    {business.email && <p>{business.email}</p>}
                    {business.gstin && <p>GSTIN: {business.gstin}</p>}
                </div>
            </header>

            <div className="mb-8 flex flex-col justify-between gap-6 border-t border-slate-200 pt-6 sm:flex-row">
                <div className="text-sm leading-6 text-slate-700">
                    <p className="text-xs font-semibold tracking-wide text-slate-500 uppercase">Bill to</p>
                    {c ? (
                        <>
                            <p className="font-semibold text-slate-900">{c.company || c.name}</p>
                            {c.company && c.company !== c.name && <p>{c.name}</p>}
                            {c.billing_address && <p className="whitespace-pre-line">{c.billing_address}</p>}
                            {c.phone && <p>{c.phone}</p>}
                            {c.email && <p>{c.email}</p>}
                        </>
                    ) : (
                        <p className="text-slate-400 italic">No customer selected</p>
                    )}
                </div>
                <dl className="grid grid-cols-[auto_auto] gap-x-6 gap-y-1 self-start text-sm">
                    <dt className="text-right font-semibold">{isInvoice ? "Invoice Number:" : "Estimate Number:"}</dt>
                    <dd>{doc.number}</dd>
                    {doc.reference && (
                        <>
                            <dt className="text-right font-semibold">{isInvoice ? "P.O./S.O. Number:" : "Customer Ref:"}</dt>
                            <dd>{doc.reference}</dd>
                        </>
                    )}
                    <dt className="text-right font-semibold">{isInvoice ? "Invoice Date:" : "Date:"}</dt>
                    <dd>{formatDate(doc.issueDate)}</dd>
                    {doc.endDate && (
                        <>
                            <dt className="text-right font-semibold">{isInvoice ? "Payment Due:" : "Valid Until:"}</dt>
                            <dd>
                                {formatDate(doc.endDate)}
                                {doc.termsLabel && <span className="text-slate-500"> ({doc.termsLabel})</span>}
                            </dd>
                        </>
                    )}
                    <dt className="mt-1 bg-slate-100 py-1 pl-2 text-right font-semibold">
                        {isInvoice ? `Amount Due (${cur}):` : `Grand Total (${cur}):`}
                    </dt>
                    <dd className="mt-1 bg-slate-100 py-1 pr-2 font-semibold">{formatCurrency(isInvoice ? doc.amountDue : doc.total, cur)}</dd>
                </dl>
            </div>

            <div className="overflow-x-auto">
                <table className="w-full min-w-[520px] text-sm">
                    <thead>
                        <tr className="bg-slate-800 text-left text-white">
                            <th className="rounded-tl-md px-3 py-2.5 font-semibold">{cols.items_label}</th>
                            {!cols.hide_units && <th className="px-3 py-2.5 text-right font-semibold">{cols.units_label}</th>}
                            {!cols.hide_price && <th className="px-3 py-2.5 text-right font-semibold">{cols.price_label}</th>}
                            {!cols.hide_amount && <th className="rounded-tr-md px-3 py-2.5 text-right font-semibold">{cols.amount_label}</th>}
                        </tr>
                    </thead>
                    <tbody>
                        {doc.lines.length === 0 && (
                            <tr>
                                <td colSpan={4} className="px-3 py-6 text-center text-slate-400 italic">
                                    No items yet
                                </td>
                            </tr>
                        )}
                        {doc.lines.map((li) => (
                            <tr key={li.key} className="border-b border-slate-200 align-top">
                                <td className="px-3 py-3">
                                    {li.name && !cols.hide_item_name && <p className="font-semibold text-slate-900">{li.name}</p>}
                                    {li.description && !cols.hide_item_description && (
                                        <p className="whitespace-pre-line text-slate-600">{li.description}</p>
                                    )}
                                    {li.taxLabels.length > 0 && <p className="mt-0.5 text-xs text-slate-500">{li.taxLabels.join(", ")}</p>}
                                </td>
                                {!cols.hide_units && <td className="px-3 py-3 text-right tabular-nums">{qtyWithUnit(li.quantity, li.unit)}</td>}
                                {!cols.hide_price && (
                                    <td className="px-3 py-3 text-right tabular-nums">
                                        {formatCurrency(li.unit_price, cur)}
                                        {unitWords(li.unit) ? `/${unitWords(li.unit)!.one}` : ""}
                                    </td>
                                )}
                                {!cols.hide_amount && <td className="px-3 py-3 text-right tabular-nums">{formatCurrency(li.amount, cur)}</td>}
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>

            <div className="mt-6 flex flex-col items-end gap-1.5 text-sm">
                <Row label="Subtotal" value={formatCurrency(doc.subtotal, cur)} />
                {doc.discountAmount > 0 && doc.discountLabel && (
                    <Row label={doc.discountLabel} value={`-${formatCurrency(doc.discountAmount, cur)}`} />
                )}
                {doc.taxes.map((t) => (
                    <Row key={t.key} label={t.label} value={formatCurrency(t.amount, cur)} />
                ))}
                <Row label={`Total (${cur})`} value={formatCurrency(doc.total, cur)} strong />
                {isInvoice && doc.amountPaid > 0 && <Row label="Amount paid" value={`-${formatCurrency(doc.amountPaid, cur)}`} />}
                {isInvoice && <Row label={`Amount Due (${cur})`} value={formatCurrency(doc.amountDue, cur)} strong />}
                {cur !== business.currency && doc.exchangeRate > 0 && (
                    <p className="mt-1 text-xs text-slate-500">
                        1 {cur} = {doc.exchangeRate} {business.currency} · ≈ {formatCurrency(doc.total * doc.exchangeRate, business.currency)}
                    </p>
                )}
            </div>

            {doc.notes && (
                <div className="mt-8 text-sm">
                    <p className="mb-1 font-semibold text-slate-900">Notes / Terms</p>
                    <p className="whitespace-pre-line text-slate-700">{doc.notes}</p>
                </div>
            )}
            {doc.footer && <p className="mt-10 text-center text-xs whitespace-pre-line text-slate-500">{doc.footer}</p>}
        </article>
    )
}

function Row({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
    return (
        <div className={strong ? "flex gap-8 border-t border-slate-300 pt-1.5 text-base font-semibold" : "flex gap-8"}>
            <span className={strong ? "text-slate-900" : "text-slate-600"}>{label}:</span>
            <span className="w-36 text-right tabular-nums">{value}</span>
        </div>
    )
}
