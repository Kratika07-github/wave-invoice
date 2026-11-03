import { useState } from "react"
import { Link } from "react-router-dom"
import { useQuery } from "@tanstack/react-query"
import { Download, Mail, Printer } from "lucide-react"
import { api, apiDownload, apiGet } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { formatDate, formatMoney } from "@/lib/format"
import { cn } from "@/lib/utils"
import { EntityPicker } from "@/components/EntityPicker"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"

// ---------------------------------------------------------------------------
// Types (backend/app/schemas/statement.py). Money arrives as decimal strings.
// ---------------------------------------------------------------------------

type StatementType = "outstanding" | "activity"

type Party = { name: string; company?: string | null; email?: string | null; phone?: string | null; address?: string | null }

type Statement = {
    type: StatementType
    statement_date: string
    start: string | null
    end: string | null
    business: Party
    customer: Party
    customer_id: string
    amount_due: string
    outstanding_lines: {
        invoice_id: string
        invoice_number: string
        issue_date: string
        due_date: string
        total: string
        amount_paid: string
        amount_due: string
        days_overdue: number
    }[]
    outstanding_summary: { total_invoiced: string; total_paid: string; total_due: string; overdue: string; not_yet_due: string } | null
    activity_lines: {
        date: string
        kind: "invoice" | "payment"
        invoice_id: string
        description: string
        due_date: string | null
        amount: string
        balance: string
    }[]
    activity_summary: { opening_balance: string; invoiced: string; paid: string; closing_balance: string } | null
}

type Request = { customerId: string; type: StatementType; start: string; end: string }

const toISO = (d: Date) =>
    `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`

function defaultRange() {
    const now = new Date()
    // Last three full months plus this month so far, a common statement window.
    return { start: toISO(new Date(now.getFullYear(), now.getMonth() - 3, 1)), end: toISO(now) }
}

const TYPE_OPTIONS: { value: StatementType; label: string }[] = [
    { value: "outstanding", label: "Outstanding invoices" },
    { value: "activity", label: "Account activity" },
]

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------

export default function CustomerStatements() {
    const { business } = useBusiness()
    const [customerId, setCustomerId] = useState<string | undefined>()
    const [type, setType] = useState<StatementType>("outstanding")
    const [range, setRange] = useState(defaultRange)
    const [request, setRequest] = useState<Request | null>(null)
    const [downloading, setDownloading] = useState(false)

    const { data: customers } = useQuery({
        queryKey: ["customers", business?.id],
        queryFn: async () => {
            const { data, error } = await api.GET("/api/businesses/{business_id}/customers", {
                params: { path: { business_id: business!.id } },
            })
            if (error) throw new Error("Failed to load customers")
            return data
        },
        enabled: !!business,
    })

    const query: Record<string, string> | undefined = request
        ? request.type === "activity"
            ? { type: "activity", start: request.start, end: request.end }
            : { type: "outstanding" }
        : undefined

    const statement = useQuery({
        queryKey: ["customer-statement", business?.id, request],
        queryFn: () => apiGet<Statement>(`/api/businesses/${business!.id}/customers/${request!.customerId}/statement`, query),
        enabled: !!business && !!request,
    })

    const rangeInvalid = type === "activity" && (!range.start || !range.end || range.start > range.end)

    function createStatement(e: React.FormEvent) {
        e.preventDefault()
        if (!customerId || rangeInvalid) return
        setRequest({ customerId, type, start: range.start, end: range.end })
    }

    async function downloadPdf() {
        if (!business || !request || !statement.data) return
        setDownloading(true)
        try {
            const who = statement.data.customer.company || statement.data.customer.name
            await apiDownload(
                `/api/businesses/${business.id}/customers/${request.customerId}/statement/pdf`,
                query,
                `Statement - ${who} - ${statement.data.statement_date}.pdf`
            )
        } catch {
            alert("Couldn't download the PDF. Please try again.")
        } finally {
            setDownloading(false)
        }
    }

    if (!business) return null

    return (
        <div className="mx-auto max-w-5xl">
            <h1 className="mb-8 text-3xl font-semibold text-slate-900 print:hidden sm:text-4xl">Customer Statements</h1>

            <form
                onSubmit={createStatement}
                className="mb-10 flex flex-col gap-4 rounded-xl bg-slate-100 p-5 print:hidden sm:p-7 lg:flex-row lg:items-end"
            >
                <div className="flex flex-1 flex-col gap-4 sm:flex-row sm:flex-wrap">
                    <div className="flex min-w-56 flex-1 flex-col gap-2">
                        <Label className="text-slate-700">Customer</Label>
                        <div className="[&_[data-slot=select-trigger]]:h-11 [&_[data-slot=select-trigger]]:bg-white">
                            <EntityPicker
                                entities={customers ?? []}
                                value={customerId}
                                onChange={setCustomerId}
                                placeholder="Select a customer"
                            />
                        </div>
                    </div>
                    <div className="flex min-w-56 flex-1 flex-col gap-2">
                        <Label className="text-slate-700">Type</Label>
                        <Select value={type} onValueChange={(v) => setType(v as StatementType)}>
                            <SelectTrigger className="h-11! w-full bg-white">
                                <SelectValue />
                            </SelectTrigger>
                            <SelectContent position="popper">
                                {TYPE_OPTIONS.map((o) => (
                                    <SelectItem key={o.value} value={o.value}>
                                        {o.label}
                                    </SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                    </div>
                    {type === "activity" && (
                        <div className="flex basis-full flex-col gap-4 sm:flex-row">
                            <div className="flex flex-1 flex-col gap-2">
                                <Label htmlFor="st-from" className="text-slate-700">From</Label>
                                <Input
                                    id="st-from"
                                    type="date"
                                    value={range.start}
                                    max={range.end || undefined}
                                    onChange={(e) => setRange((r) => ({ ...r, start: e.target.value }))}
                                    className="h-11 bg-white"
                                />
                            </div>
                            <div className="flex flex-1 flex-col gap-2">
                                <Label htmlFor="st-to" className="text-slate-700">To</Label>
                                <Input
                                    id="st-to"
                                    type="date"
                                    value={range.end}
                                    min={range.start || undefined}
                                    onChange={(e) => setRange((r) => ({ ...r, end: e.target.value }))}
                                    className="h-11 bg-white"
                                />
                            </div>
                        </div>
                    )}
                </div>
                <button
                    type="submit"
                    disabled={!customerId || rangeInvalid}
                    className="h-12 rounded-full bg-blue-600 px-7 text-base font-semibold text-white transition-colors hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
                >
                    Create statement
                </button>
            </form>

            {!request && <EmptyState hasCustomers={(customers?.length ?? 0) > 0} />}
            {request && statement.isLoading && <div className="h-96 animate-pulse rounded-xl bg-slate-100" />}
            {request && statement.isError && (
                <p className="text-center text-red-600">Couldn't create this statement. Please try again.</p>
            )}
            {statement.data && (
                <>
                    <div className="mb-4 flex flex-wrap items-center justify-end gap-2 print:hidden">
                        <Button variant="outline" onClick={() => window.print()}>
                            <Printer /> Print
                        </Button>
                        <Button variant="outline" onClick={downloadPdf} disabled={downloading}>
                            <Download /> {downloading ? "Preparing..." : "Download PDF"}
                        </Button>
                        <EmailButton statement={statement.data} />
                    </div>
                    <StatementDocument st={statement.data} />
                </>
            )}
        </div>
    )
}

// ---------------------------------------------------------------------------
// Pieces
// ---------------------------------------------------------------------------

function EmptyState({ hasCustomers }: { hasCustomers: boolean }) {
    return (
        <div className="flex flex-col items-center px-4 py-10 text-center print:hidden">
            <svg viewBox="0 0 200 170" className="mb-6 h-40 w-auto" aria-hidden>
                <rect x="48" y="14" width="88" height="124" rx="6" fill="#3b82f6" transform="rotate(-4 92 76)" />
                <circle cx="72" cy="40" r="10" fill="#e9b5f5" />
                <rect x="92" y="36" width="28" height="5" rx="2.5" fill="#fff" />
                {[66, 80, 94].map((y) => (
                    <g key={y}>
                        <rect x="62" y={y} width="10" height="3.5" rx="1.75" fill="#fff" />
                        <rect x="78" y={y} width="44" height="3.5" rx="1.75" fill="#fff" />
                    </g>
                ))}
                <text x="70" y="124" fill="#fff" fontSize="18" fontWeight="700">₹</text>
                <path d="M118 118 L170 76" stroke="#1e3a8a" strokeWidth="5" strokeLinecap="round" />
                <path d="M114 122 l6 -1 l-3 -5 z" fill="#1e3a8a" />
                <path d="M128 112 q14 30 22 46 M150 96 q12 30 30 54" fill="none" stroke="#1e3a8a" strokeWidth="2.5" strokeLinecap="round" />
            </svg>
            <h2 className="mb-2 text-2xl font-semibold text-slate-900">Keep customers informed</h2>
            <p className="max-w-xl text-slate-600">
                Remind customers about invoices they still owe, or send them a summary of their account activity
                over a period. Pick a customer and a statement type above, then select Create statement.
            </p>
            {!hasCustomers && (
                <Link to="/sales/customers" className="mt-4 text-sm font-medium text-blue-700 hover:underline">
                    Add your first customer
                </Link>
            )}
        </div>
    )
}

function EmailButton({ statement }: { statement: Statement }) {
    const to = statement.customer.email ?? ""
    const who = statement.customer.company || statement.customer.name
    const subject =
        statement.type === "activity"
            ? `Statement of account from ${statement.business.name} (${formatDate(statement.start)} – ${formatDate(statement.end)})`
            : `Outstanding invoices from ${statement.business.name}`
    const body = [
        `Hi ${statement.customer.name},`,
        "",
        statement.type === "activity"
            ? `Please find your statement of account for ${formatDate(statement.start)} to ${formatDate(statement.end)} attached.`
            : "Here's a summary of your outstanding invoices with us:",
        "",
        ...(statement.type === "outstanding"
            ? statement.outstanding_lines.map(
                  (l) => `• ${l.invoice_number} — due ${formatDate(l.due_date)} — ${formatMoney(l.amount_due)} outstanding`
              )
            : []),
        "",
        `Total amount due: ${formatMoney(statement.amount_due)}`,
        "",
        "Thank you,",
        statement.business.name,
    ].join("\n")
    const href = `mailto:${encodeURIComponent(to)}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`
    return (
        <Button asChild>
            <a href={href} title={to ? `Opens your email app addressed to ${to}` : `No email saved for ${who}`}>
                <Mail /> Email customer
            </a>
        </Button>
    )
}

function PartyBlock({ party, heading }: { party: Party; heading?: string }) {
    return (
        <div className="text-sm leading-6 text-slate-700">
            {heading && <div className="text-xs font-semibold tracking-wide text-slate-500 uppercase">{heading}</div>}
            <div className="font-semibold text-slate-900">{party.company || party.name}</div>
            {party.company && party.company !== party.name && <div>{party.name}</div>}
            {party.address && <div className="whitespace-pre-line">{party.address}</div>}
            {party.email && <div>{party.email}</div>}
            {party.phone && <div>{party.phone}</div>}
        </div>
    )
}

function SummaryRow({ label, value, strong }: { label: string; value: string | number; strong?: boolean }) {
    return (
        <div className={cn("flex justify-between gap-6 py-1.5", strong && "mt-1 border-t border-slate-900 pt-2.5 font-semibold text-slate-900")}>
            <span className={strong ? "" : "text-slate-500"}>{label}</span>
            <span className="tabular-nums">{typeof value === "number" ? formatMoney(value) : value}</span>
        </div>
    )
}

function StatementDocument({ st }: { st: Statement }) {
    const isActivity = st.type === "activity"
    return (
        <article className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm print:border-0 print:p-0 print:shadow-none sm:p-10">
            <header className="mb-10 flex flex-col justify-between gap-6 sm:flex-row">
                <PartyBlock party={st.business} />
                <div className="sm:text-right">
                    <h2 className="text-2xl font-bold text-slate-900 sm:text-3xl">
                        {isActivity ? "Statement of Account" : "Outstanding Invoices"}
                    </h2>
                    <p className="mt-1 text-sm text-slate-600">
                        {isActivity ? `${formatDate(st.start)} to ${formatDate(st.end)}` : `As of ${formatDate(st.statement_date)}`}
                    </p>
                </div>
            </header>

            <div className="mb-10 flex flex-col justify-between gap-6 sm:flex-row">
                <PartyBlock party={st.customer} heading="Bill to" />
                <div className="w-full rounded-lg bg-slate-50 p-4 text-sm sm:w-80">
                    <SummaryRow label="Statement date" value={formatDate(st.statement_date)} />
                    {isActivity && st.activity_summary ? (
                        <>
                            <SummaryRow label={`Opening balance on ${formatDate(st.start)}`} value={parseFloat(st.activity_summary.opening_balance)} />
                            <SummaryRow label="Invoiced" value={parseFloat(st.activity_summary.invoiced)} />
                            <SummaryRow label="Payments" value={-parseFloat(st.activity_summary.paid)} />
                            <SummaryRow label={`Balance due on ${formatDate(st.end)}`} value={parseFloat(st.activity_summary.closing_balance)} strong />
                        </>
                    ) : st.outstanding_summary ? (
                        <>
                            <SummaryRow label="Overdue" value={parseFloat(st.outstanding_summary.overdue)} />
                            <SummaryRow label="Not yet due" value={parseFloat(st.outstanding_summary.not_yet_due)} />
                            <SummaryRow label="Amount due" value={parseFloat(st.outstanding_summary.total_due)} strong />
                        </>
                    ) : null}
                </div>
            </div>

            <div className="-mx-6 overflow-x-auto px-6 sm:mx-0 sm:px-0">
                {isActivity ? <ActivityTable st={st} /> : <OutstandingTable st={st} />}
            </div>
        </article>
    )
}

const th = "bg-slate-800 px-3 py-2.5 text-left text-xs font-semibold tracking-wide text-white uppercase print:bg-slate-800"
const td = "border-b border-slate-200 px-3 py-3 align-top"

function OutstandingTable({ st }: { st: Statement }) {
    if (st.outstanding_lines.length === 0) {
        return (
            <p className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-slate-600">
                No outstanding invoices — this customer is fully paid up.
            </p>
        )
    }
    return (
        <table className="w-full min-w-[640px] text-sm">
            <thead>
                <tr>
                    <th className={cn(th, "rounded-tl-md")}>Invoice #</th>
                    <th className={th}>Invoice date</th>
                    <th className={th}>Due date</th>
                    <th className={cn(th, "text-right")}>Total</th>
                    <th className={cn(th, "text-right")}>Paid</th>
                    <th className={cn(th, "rounded-tr-md text-right")}>Due</th>
                </tr>
            </thead>
            <tbody>
                {st.outstanding_lines.map((l) => (
                    <tr key={l.invoice_id}>
                        <td className={td}>
                            <Link to={`/sales/invoices/${l.invoice_id}`} className="font-medium text-blue-700 hover:underline print:text-slate-900">
                                {l.invoice_number}
                            </Link>
                        </td>
                        <td className={td}>{formatDate(l.issue_date)}</td>
                        <td className={td}>
                            {formatDate(l.due_date)}
                            {l.days_overdue > 0 && (
                                <div className="text-xs font-medium text-red-700">{l.days_overdue} days overdue</div>
                            )}
                        </td>
                        <td className={cn(td, "text-right tabular-nums")}>{formatMoney(l.total)}</td>
                        <td className={cn(td, "text-right tabular-nums")}>{formatMoney(l.amount_paid)}</td>
                        <td className={cn(td, "text-right font-medium tabular-nums")}>{formatMoney(l.amount_due)}</td>
                    </tr>
                ))}
            </tbody>
            <tfoot>
                <tr className="font-semibold text-slate-900">
                    <td colSpan={5} className="px-3 pt-4 text-right">Amount due</td>
                    <td className="px-3 pt-4 text-right tabular-nums">{formatMoney(st.amount_due)}</td>
                </tr>
            </tfoot>
        </table>
    )
}

function ActivityTable({ st }: { st: Statement }) {
    const s = st.activity_summary!
    return (
        <table className="w-full min-w-[600px] text-sm">
            <thead>
                <tr>
                    <th className={cn(th, "rounded-tl-md")}>Date</th>
                    <th className={th}>Details</th>
                    <th className={cn(th, "text-right")}>Amount</th>
                    <th className={cn(th, "rounded-tr-md text-right")}>Balance</th>
                </tr>
            </thead>
            <tbody>
                <tr className="bg-slate-50">
                    <td className={td}>{formatDate(st.start)}</td>
                    <td className={cn(td, "font-medium")}>Opening balance</td>
                    <td className={td} />
                    <td className={cn(td, "text-right tabular-nums")}>{formatMoney(s.opening_balance)}</td>
                </tr>
                {st.activity_lines.length === 0 && (
                    <tr>
                        <td colSpan={4} className={cn(td, "py-8 text-center text-slate-500")}>
                            No invoices or payments in this period.
                        </td>
                    </tr>
                )}
                {st.activity_lines.map((l, i) => (
                    <tr key={`${l.kind}-${l.invoice_id}-${i}`}>
                        <td className={td}>{formatDate(l.date)}</td>
                        <td className={td}>
                            <Link to={`/sales/invoices/${l.invoice_id}`} className="text-slate-900 hover:text-blue-700 hover:underline">
                                {l.description}
                            </Link>
                            {l.due_date && <div className="text-xs text-slate-500">Due {formatDate(l.due_date)}</div>}
                        </td>
                        <td className={cn(td, "text-right tabular-nums", l.kind === "payment" && "text-green-700")}>
                            {formatMoney(l.amount)}
                        </td>
                        <td className={cn(td, "text-right tabular-nums")}>{formatMoney(l.balance)}</td>
                    </tr>
                ))}
            </tbody>
            <tfoot>
                <tr className="font-semibold text-slate-900">
                    <td colSpan={3} className="px-3 pt-4 text-right">Balance due</td>
                    <td className="px-3 pt-4 text-right tabular-nums">{formatMoney(s.closing_balance)}</td>
                </tr>
            </tfoot>
        </table>
    )
}
