import type { ReactNode } from "react"
import { TriangleAlert } from "lucide-react"
import { formatCurrency } from "@/lib/currency"
import { DOC_TYPES, type Extraction } from "@/lib/customer-documents"
import { formatDate } from "@/lib/format"
import { cn } from "@/lib/utils"

type Row = Record<string, string | number | boolean | undefined>

const UNIT: Record<string, string> = { hour: "/hr", day: "/day", week: "/week", month: "/month", fixed: " fixed" }
const FREQ: Record<string, string> = {
    weekly: "Weekly",
    biweekly: "Every 2 weeks",
    semi_monthly: "Twice a month",
    monthly: "Monthly",
    milestone: "Per milestone",
    other: "Other",
}
const SPLIT: Record<string, string> = {
    consultant: "One invoice per consultant",
    po: "One invoice per PO",
    none: "One combined invoice",
}

/** The values AI pulled out of one document. Only low-confidence values are
 *  marked ("Review it once"); where each value came from is not shown. */
export function ExtractionView({ extraction }: { extraction: Extraction }) {
    const v = (extraction.values ?? {}) as Record<string, unknown>
    const review = new Set(extraction.review_fields)
    const currency = typeof v.currency === "string" ? v.currency : "USD"
    const bill = (v.bill_to ?? {}) as Row
    const inv = (v.invoicing ?? {}) as Row
    const tax = (v.tax ?? {}) as Row
    const resources = (v.resources ?? []) as Row[]
    const timesheets = (v.timesheets ?? []) as Row[]

    const money = (n: unknown) => (n === undefined ? undefined : formatCurrency(String(n), currency))
    const date = (d: unknown) => (typeof d === "string" ? formatDate(d) : undefined)

    const facts: [string, string, ReactNode][] = [
        ["document_type", "Document type", DOC_TYPES.find((t) => t.value === v.document_type)?.label],
        ["bill_to.name", "Bill to", bill.name],
        ["bill_to.address", "Bill-to address", bill.address],
        ["bill_to.email", "Bill-to email", bill.email],
        ["bill_to.tax_id", "Tax ID", bill.tax_id],
        ["vendor.name", "Vendor", (v.vendor as Row | undefined)?.name],
        ["agreement_date", "Agreement date", date(v.agreement_date)],
        ["valid_from", "Valid from", date(v.valid_from)],
        ["valid_to", "Valid to", date(v.valid_to)],
        ["po_number", "PO number", v.po_number as string],
        ["currency", "Currency", v.currency as string],
        ["payment_terms_days", "Payment terms", v.payment_terms_days !== undefined ? `Net ${v.payment_terms_days} days` : undefined],
        ["invoicing.frequency", "Invoicing", inv.frequency ? FREQ[String(inv.frequency)] ?? String(inv.frequency) : undefined],
        ["invoicing.separate_invoice_per", "Invoice split", inv.separate_invoice_per ? SPLIT[String(inv.separate_invoice_per)] : undefined],
        ["invoicing.send_to_email", "Send invoices to", inv.send_to_email],
        ["invoicing.requirements", "Invoice requirements", inv.requirements],
        ["tax.rate_percent", "Tax rate", tax.rate_percent !== undefined ? `${tax.rate_percent}%` : undefined],
        ["tax.note", "Tax note", tax.note],
    ]
    const shown = facts.filter(([, , value]) => value !== undefined && value !== null && value !== "")

    if (shown.length === 0 && resources.length === 0 && timesheets.length === 0) {
        return <p className="py-8 text-center text-sm text-slate-500">No billing details were found in this document.</p>
    }

    return (
        <div className="flex flex-col gap-6 text-sm">
            {shown.length > 0 && (
                <dl className="divide-y divide-slate-100 rounded-lg border border-slate-200">
                    {shown.map(([path, label, value]) => (
                        <div key={path} className="grid gap-1 px-4 py-2.5 sm:grid-cols-3">
                            <dt className="text-slate-500">{label}</dt>
                            <dd className="sm:col-span-2">
                                <Value flagged={review.has(path)}>{value}</Value>
                            </dd>
                        </div>
                    ))}
                </dl>
            )}

            {resources.length > 0 && (
                <Section title={resources.length === 1 ? "Consultant" : `Consultants (${resources.length})`}>
                    <table className="w-full min-w-[560px]">
                        <thead>
                            <tr className="border-b border-slate-200 text-left text-slate-600">
                                <th className="py-2 pr-3 font-medium">Name</th>
                                <th className="py-2 pr-3 font-medium">Role</th>
                                <th className="py-2 pr-3 font-medium">Rate</th>
                                <th className="py-2 pr-3 font-medium">Overtime</th>
                                <th className="py-2 pr-3 font-medium">Period</th>
                                <th className="py-2 font-medium">PO / client</th>
                            </tr>
                        </thead>
                        <tbody>
                            {resources.map((r, i) => {
                                const f = (k: string) => review.has(`resources.${i}.${k}`)
                                return (
                                    <tr key={i} className="border-b border-slate-100 align-top">
                                        <td className="py-2 pr-3 font-medium text-slate-900">
                                            <Value flagged={f("name")}>{r.name}</Value>
                                        </td>
                                        <td className="py-2 pr-3">
                                            <Value flagged={f("role")}>{r.role}</Value>
                                        </td>
                                        <td className="py-2 pr-3 whitespace-nowrap">
                                            <Value flagged={f("rate") || f("rate_unit")}>
                                                {r.rate !== undefined ? `${money(r.rate)}${UNIT[String(r.rate_unit)] ?? ""}` : undefined}
                                            </Value>
                                        </td>
                                        <td className="py-2 pr-3 whitespace-nowrap">
                                            <Value flagged={f("overtime_rate")}>
                                                {r.overtime_rate !== undefined
                                                    ? `${money(r.overtime_rate)}${UNIT[String(r.overtime_rate_unit ?? r.rate_unit)] ?? ""}`
                                                    : undefined}
                                            </Value>
                                        </td>
                                        <td className="py-2 pr-3 whitespace-nowrap">
                                            <Value flagged={f("start_date") || f("end_date")}>
                                                {r.start_date || r.end_date ? `${date(r.start_date) ?? "…"} – ${date(r.end_date) ?? "…"}` : undefined}
                                            </Value>
                                        </td>
                                        <td className="py-2">
                                            <Value flagged={f("po_number") || f("end_client")}>
                                                {[r.po_number, r.end_client].filter(Boolean).join(" · ") || undefined}
                                            </Value>
                                        </td>
                                    </tr>
                                )
                            })}
                        </tbody>
                    </table>
                </Section>
            )}

            {timesheets.length > 0 && (
                <Section title="Timesheet">
                    <table className="w-full min-w-[560px]">
                        <thead>
                            <tr className="border-b border-slate-200 text-left text-slate-600">
                                <th className="py-2 pr-3 font-medium">Name</th>
                                <th className="py-2 pr-3 font-medium">Period</th>
                                <th className="py-2 pr-3 text-right font-medium">Hours</th>
                                <th className="py-2 pr-3 text-right font-medium">Overtime</th>
                                <th className="py-2 pr-3 text-right font-medium">Days / leave</th>
                                <th className="py-2 font-medium">Approved</th>
                            </tr>
                        </thead>
                        <tbody>
                            {timesheets.map((t, i) => {
                                const f = (k: string) => review.has(`timesheets.${i}.${k}`)
                                return (
                                    <tr key={i} className="border-b border-slate-100 align-top">
                                        <td className="py-2 pr-3 font-medium text-slate-900">
                                            <Value flagged={f("name")}>{t.name}</Value>
                                        </td>
                                        <td className="py-2 pr-3 whitespace-nowrap">
                                            <Value flagged={f("period_start") || f("period_end")}>
                                                {t.period_start || t.period_end
                                                    ? `${date(t.period_start) ?? "…"} – ${date(t.period_end) ?? "…"}`
                                                    : undefined}
                                            </Value>
                                        </td>
                                        <td className="py-2 pr-3 text-right">
                                            <Value flagged={f("regular_hours")}>{t.regular_hours}</Value>
                                        </td>
                                        <td className="py-2 pr-3 text-right">
                                            <Value flagged={f("overtime_hours")}>{t.overtime_hours}</Value>
                                        </td>
                                        <td className="py-2 pr-3 text-right">
                                            <Value flagged={f("days_worked") || f("leave_days")}>
                                                {t.days_worked !== undefined || t.leave_days !== undefined
                                                    ? `${t.days_worked ?? "—"} / ${t.leave_days ?? 0}`
                                                    : undefined}
                                            </Value>
                                        </td>
                                        <td className="py-2">
                                            <Value flagged={f("approved") || f("approved_by")}>
                                                {t.approved === undefined && !t.approved_by
                                                    ? undefined
                                                    : [t.approved === false ? "No" : "Yes", t.approved_by].filter(Boolean).join(" · ")}
                                            </Value>
                                        </td>
                                    </tr>
                                )
                            })}
                        </tbody>
                    </table>
                </Section>
            )}
        </div>
    )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
    return (
        <div>
            <h3 className="mb-2 font-semibold text-slate-900">{title}</h3>
            <div className="relative overflow-x-auto">{children}</div>
        </div>
    )
}

/** A value, plus the "Review it once" hint when its confidence is low. */
export function Value({ flagged, children }: { flagged: boolean; children: ReactNode }) {
    const empty = children === undefined || children === null || children === ""
    return (
        <span className={cn("inline-flex flex-col", flagged && "text-amber-900")}>
            <span className="whitespace-pre-line">{empty ? <span className="text-slate-400">—</span> : String(children)}</span>
            {flagged && (
                <span className="mt-0.5 inline-flex items-center gap-1 text-xs font-medium text-amber-700">
                    <TriangleAlert className="size-3.5" />
                    Review it once
                </span>
            )}
        </span>
    )
}
