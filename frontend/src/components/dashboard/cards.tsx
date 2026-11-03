import { useState, type ReactNode } from "react"
import { Link } from "react-router-dom"
import { CircleHelp } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { formatDate, formatMoney } from "@/lib/format"
import { cn } from "@/lib/utils"
import {
    CashFlowChart,
    ComparisonBarChart,
    DonutChart,
    DonutLegendSwatch,
    IncomeExpenseChart,
    LegendSwatch,
} from "./charts"
import {
    COMPARE_OPTIONS,
    PERIOD_OPTIONS,
    SAMPLE_EXPENSE_SLICES,
    SAMPLE_NET_INCOME,
    lastTwelveMonths,
    num,
    sampleCashFlow,
    sampleProfitLoss,
    useDashboard,
    type Aging,
    type CashFlowResponse,
    type ExpensesBreakdownResponse,
    type NetIncomeResponse,
    type OverdueItem,
    type OverdueResponse,
    type PayableOwingResponse,
    type ProfitLossResponse,
} from "./data"

// ---------------------------------------------------------------------------
// Shared pieces
// ---------------------------------------------------------------------------

export function SampleBadge() {
    return (
        <span
            className="rounded-md border border-amber-300 px-2 py-0.5 text-sm font-medium text-amber-900"
            style={{
                background:
                    "repeating-linear-gradient(135deg, #fde68a, #fde68a 6px, #fcd34d 6px, #fcd34d 8px)",
            }}
            title="Sample data — this card will show your real numbers once you have some"
        >
            Sample
        </span>
    )
}

function InsightCard({
    title,
    sample,
    action,
    children,
    className,
}: {
    title: string
    sample?: boolean
    action?: ReactNode
    children: ReactNode
    className?: string
}) {
    return (
        <section className={cn("flex flex-col rounded-lg border border-slate-200 bg-white p-5 sm:p-6", className)}>
            <header className="mb-4 flex items-center gap-3">
                <h2 className="text-xl font-medium text-slate-900 sm:text-2xl">{title}</h2>
                {sample && <SampleBadge />}
                {action && <div className="ml-auto">{action}</div>}
            </header>
            {children}
        </section>
    )
}

function OptionSelect({
    value,
    onChange,
    options,
    className,
}: {
    value: string
    onChange: (v: string) => void
    options: { value: string; label: string }[]
    className?: string
}) {
    return (
        <Select value={value} onValueChange={onChange}>
            <SelectTrigger className={cn("h-11! w-full bg-white text-base sm:w-auto sm:min-w-52", className)}>
                <SelectValue />
            </SelectTrigger>
            <SelectContent position="popper">
                {options.map((o) => (
                    <SelectItem key={o.value} value={o.value}>
                        {o.label}
                    </SelectItem>
                ))}
            </SelectContent>
        </Select>
    )
}

function Legend({ items }: { items: { kind: "solid" | "hatch" | "line"; label: string }[] }) {
    return (
        <ul className="flex flex-col gap-1 text-sm text-slate-700">
            {items.map((i) => (
                <li key={i.label} className="flex items-center gap-2">
                    <LegendSwatch kind={i.kind} />
                    {i.label}
                </li>
            ))}
        </ul>
    )
}

function CardSkeleton() {
    return <div className="h-64 animate-pulse rounded-md bg-slate-100" />
}

function CardError() {
    return <p className="py-10 text-center text-sm text-red-600">Couldn't load this insight. Try refreshing.</p>
}

// ---------------------------------------------------------------------------
// Overdue invoices and bills
// ---------------------------------------------------------------------------

function AllClearIllustration() {
    return (
        <svg viewBox="0 0 200 150" className="h-36 w-auto" aria-hidden>
            <circle cx="100" cy="82" r="44" fill="#dbeafe" />
            <circle cx="100" cy="82" r="32" fill="#2563eb" />
            <path d="M85 82 l10 10 l20 -22" fill="none" stroke="#fff" strokeWidth="7" strokeLinecap="round" strokeLinejoin="round" />
            <rect x="34" y="30" width="10" height="5" rx="2" fill="#f59e0b" transform="rotate(-30 39 32)" />
            <rect x="150" y="26" width="12" height="5" rx="2" fill="#8b5cf6" transform="rotate(25 156 28)" />
            <rect x="160" y="100" width="10" height="5" rx="2" fill="#f97316" transform="rotate(-20 165 102)" />
            <rect x="28" y="110" width="12" height="5" rx="2" fill="#10b981" transform="rotate(35 34 112)" />
            <circle cx="58" cy="20" r="4" fill="none" stroke="#1e3a8a" strokeWidth="2" />
            <circle cx="140" cy="132" r="3" fill="#1e3a8a" />
            <circle cx="170" cy="58" r="4" fill="none" stroke="#1e3a8a" strokeWidth="2" />
            <circle cx="40" cy="68" r="2.5" fill="#1e3a8a" />
        </svg>
    )
}

function OverdueList({ title, items, count, total, viewAll }: {
    title: string
    items: OverdueItem[]
    count: number
    total: string
    viewAll: string
}) {
    if (count === 0) return null
    return (
        <div>
            <div className="mb-2 flex items-baseline justify-between">
                <h3 className="font-medium text-slate-800">
                    {title} <span className="text-slate-500">({count})</span>
                </h3>
                <span className="text-sm font-medium tabular-nums text-red-700">{formatMoney(total)} overdue</span>
            </div>
            <ul className="divide-y divide-slate-100 rounded-md border border-slate-200">
                {items.map((item) => (
                    <li key={item.id}>
                        <Link
                            to={item.kind === "invoice" ? `/sales/invoices/${item.id}` : `/purchases/bills/${item.id}`}
                            className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2.5 hover:bg-slate-50"
                        >
                            <div className="min-w-0 basis-full sm:basis-auto sm:flex-1">
                                <div className="truncate text-sm font-medium text-slate-900">{item.contact_name}</div>
                                <div className="text-xs text-slate-500">
                                    {item.number} · due {formatDate(item.due_date)}
                                </div>
                            </div>
                            <span className="rounded-full bg-red-50 px-2 py-0.5 text-xs font-medium text-red-700">
                                {item.days_overdue} {item.days_overdue === 1 ? "day" : "days"} late
                            </span>
                            <span className="ml-auto text-right text-sm tabular-nums text-slate-900 sm:w-28">
                                {formatMoney(item.amount_due)}
                            </span>
                        </Link>
                    </li>
                ))}
            </ul>
            {count > items.length && (
                <Link to={viewAll} className="mt-2 inline-block text-sm text-blue-700 hover:underline">
                    View all {count}
                </Link>
            )}
        </div>
    )
}

export function OverdueCard() {
    const { data, isLoading, isError } = useDashboard<OverdueResponse>("overdue")
    const nothingOverdue = data && data.invoice_count === 0 && data.bill_count === 0

    return (
        <InsightCard title="Overdue invoices and bills">
            {isLoading && <CardSkeleton />}
            {isError && <CardError />}
            {nothingOverdue && (
                <div className="flex flex-1 flex-col items-center justify-center gap-4 py-8 text-center">
                    <AllClearIllustration />
                    <p className="text-slate-700">Nothing's overdue. You're all caught up!</p>
                    <Button asChild variant="outline" className="rounded-full border-blue-600 px-5 text-blue-700 hover:bg-blue-50">
                        <Link to="/sales/invoices">View all invoices</Link>
                    </Button>
                </div>
            )}
            {data && !nothingOverdue && (
                <div className="flex flex-col gap-6">
                    <OverdueList
                        title="Invoices"
                        items={data.invoices}
                        count={data.invoice_count}
                        total={data.invoice_total}
                        viewAll="/sales/invoices"
                    />
                    <OverdueList
                        title="Bills"
                        items={data.bills}
                        count={data.bill_count}
                        total={data.bill_total}
                        viewAll="/purchases/bills"
                    />
                </div>
            )}
        </InsightCard>
    )
}

// ---------------------------------------------------------------------------
// Cash flow
// ---------------------------------------------------------------------------

export function CashFlowCard() {
    const [period, setPeriod] = useState("last_12_months")
    const { data, isLoading, isError } = useDashboard<CashFlowResponse>("cash-flow", { period })
    const sample = !!data && !data.has_data
    const months = data?.months.map((m) => m.month) ?? lastTwelveMonths()
    const points = sample
        ? sampleCashFlow(months)
        : (data?.months ?? []).map((m) => ({
              month: m.month,
              inflow: num(m.inflow),
              outflow: num(m.outflow),
              net: num(m.net),
          }))

    return (
        <InsightCard title="Cash flow" sample={sample}>
            <div className="mb-2 flex flex-wrap items-start justify-between gap-3">
                <Legend
                    items={[
                        { kind: "solid", label: "Inflow" },
                        { kind: "hatch", label: "Outflow" },
                        { kind: "line", label: "Net change" },
                    ]}
                />
                <OptionSelect value={period} onChange={setPeriod} options={PERIOD_OPTIONS} />
            </div>
            {isLoading && <CardSkeleton />}
            {isError && <CardError />}
            {data && <CashFlowChart data={points} />}
        </InsightCard>
    )
}

// ---------------------------------------------------------------------------
// Profit and loss
// ---------------------------------------------------------------------------

export function ProfitLossCard() {
    const [period, setPeriod] = useState("last_12_months")
    const { data, isLoading, isError } = useDashboard<ProfitLossResponse>("profit-loss", { period })
    const sample = !!data && !data.has_data
    const months = data?.months.map((m) => m.month) ?? lastTwelveMonths()
    const points = sample
        ? sampleProfitLoss(months)
        : (data?.months ?? []).map((m) => ({ month: m.month, income: num(m.income), expenses: num(m.expenses) }))

    return (
        <InsightCard title="Profit and loss" sample={sample}>
            <div className="mb-2 flex flex-wrap items-start justify-between gap-3">
                <Legend
                    items={[
                        { kind: "solid", label: "Income" },
                        { kind: "hatch", label: "Expenses" },
                    ]}
                />
                <OptionSelect value={period} onChange={setPeriod} options={PERIOD_OPTIONS} />
            </div>
            {isLoading && <CardSkeleton />}
            {isError && <CardError />}
            {data && <IncomeExpenseChart data={points} />}
        </InsightCard>
    )
}

// ---------------------------------------------------------------------------
// Expenses breakdown
// ---------------------------------------------------------------------------

export function ExpensesBreakdownCard() {
    const [period, setPeriod] = useState("current_fiscal_year")
    const { data, isLoading, isError } = useDashboard<ExpensesBreakdownResponse>("expenses-breakdown", { period })
    const sample = !!data && !data.has_data
    const slices = sample
        ? SAMPLE_EXPENSE_SLICES
        : (data?.slices ?? []).map((s) => ({ label: s.label, amount: num(s.amount), percent: num(s.percent) }))

    return (
        <InsightCard title="Expenses breakdown" sample={sample}>
            <div className="mb-2 flex justify-end">
                <OptionSelect value={period} onChange={setPeriod} options={PERIOD_OPTIONS} />
            </div>
            {isLoading && <CardSkeleton />}
            {isError && <CardError />}
            {data && (
                <>
                    <div className="flex flex-1 flex-col-reverse items-center gap-6 sm:flex-row sm:justify-between">
                        <ul className="flex flex-col gap-2 text-slate-700">
                            {slices.map((s, i) => (
                                <li key={s.label} className="flex items-center gap-2" title={formatMoney(s.amount)}>
                                    <DonutLegendSwatch index={i} label={s.label} />
                                    <span className="tabular-nums">{s.percent}%</span>
                                    <span className="max-w-48 truncate">{s.label}</span>
                                </li>
                            ))}
                        </ul>
                        <DonutChart slices={slices} />
                    </div>
                    {!sample && data.group_by === "vendor" && (
                        <p className="mt-3 text-xs text-slate-500">
                            Grouped by vendor until expense categories are added with Accounting.
                        </p>
                    )}
                </>
            )}
        </InsightCard>
    )
}

// ---------------------------------------------------------------------------
// Net income
// ---------------------------------------------------------------------------

export function NetIncomeCard() {
    const [compareBy, setCompareBy] = useState("fiscal_year")
    const { data, isLoading, isError } = useDashboard<NetIncomeResponse>("net-income", { compare_by: compareBy })
    const sample = !!data && !data.has_data

    const prev = sample
        ? SAMPLE_NET_INCOME.previous
        : { income: num(data?.previous.income ?? 0), expenses: num(data?.previous.expenses ?? 0) }
    const cur = sample
        ? SAMPLE_NET_INCOME.current
        : { income: num(data?.current.income ?? 0), expenses: num(data?.current.expenses ?? 0) }

    const rows = [
        { label: "Income", prev: prev.income, cur: cur.income, highlight: true },
        { label: "Expense", prev: prev.expenses, cur: cur.expenses },
        { label: "Net Income", prev: prev.income - prev.expenses, cur: cur.income - cur.expenses },
    ]

    const range = (p?: { start: string; end: string }) => (p ? `${formatDate(p.start)} – ${formatDate(p.end)}` : "")

    return (
        <InsightCard title="Net income" sample={sample}>
            <div className="mb-3 flex flex-wrap items-center gap-2">
                <span className="text-slate-700">Comparison by</span>
                <OptionSelect value={compareBy} onChange={setCompareBy} options={COMPARE_OPTIONS} className="w-auto min-w-44" />
                <span
                    className="text-slate-500"
                    title="Compares income minus expenses for the current period against the one before it. The financial year starts in April."
                >
                    <CircleHelp className="size-5" />
                </span>
            </div>
            {isLoading && <CardSkeleton />}
            {isError && <CardError />}
            {data && (
                <>
                    <ComparisonBarChart
                        bars={[
                            { label: "Previous", value: prev.income - prev.expenses },
                            { label: "Current", value: cur.income - cur.expenses },
                        ]}
                    />
                    <table className="mt-2 w-full text-sm">
                        <thead>
                            <tr className="border-b border-slate-200 text-right">
                                <th />
                                <th className="py-2 font-semibold text-slate-800" title={sample ? "" : range(data.previous)}>
                                    Previous
                                </th>
                                <th className="py-2 font-semibold text-slate-800" title={sample ? "" : range(data.current)}>
                                    Current
                                </th>
                            </tr>
                        </thead>
                        <tbody>
                            {rows.map((r) => (
                                <tr key={r.label} className={cn("border-b border-slate-200", r.highlight && "bg-blue-50")}>
                                    <td className="px-2 py-3 text-slate-800">{r.label}</td>
                                    <td className={cn("py-3 text-right tabular-nums font-medium", r.prev < 0 ? "text-red-700" : "text-blue-700")}>
                                        {formatMoney(r.prev)}
                                    </td>
                                    <td className={cn("py-3 pr-2 text-right tabular-nums font-medium", r.cur < 0 ? "text-red-700" : "text-blue-700")}>
                                        {formatMoney(r.cur)}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </>
            )}
        </InsightCard>
    )
}

// ---------------------------------------------------------------------------
// Payable and owing
// ---------------------------------------------------------------------------

const AGING_ROWS: { key: keyof Aging; label: string }[] = [
    { key: "coming_due", label: "Coming due" },
    { key: "overdue_1_30", label: "1-30 days overdue" },
    { key: "overdue_31_60", label: "31-60 days overdue" },
    { key: "overdue_61_90", label: "61-90 days overdue" },
    { key: "overdue_over_90", label: "> 90 days overdue" },
]

function AgingTable({ title, aging, link }: { title: string; aging: Aging; link: string }) {
    return (
        <table className="w-full text-sm">
            <thead>
                <tr className="border-b-2 border-slate-200">
                    <th colSpan={2} className="py-2 text-left text-base font-semibold text-slate-800">
                        {title}
                    </th>
                </tr>
            </thead>
            <tbody>
                {AGING_ROWS.map((row, i) => (
                    <tr key={row.key} className="border-b border-slate-200">
                        <td className="py-3 pr-4 whitespace-nowrap">
                            {i === 0 ? (
                                <Link to={link} className="text-base font-medium text-blue-700 hover:underline">
                                    {row.label}
                                </Link>
                            ) : (
                                <span className="text-slate-800">{row.label}</span>
                            )}
                        </td>
                        <td
                            className={cn(
                                "py-3 text-right tabular-nums",
                                i > 0 && num(aging[row.key]) > 0 ? "font-medium text-red-700" : "text-slate-900"
                            )}
                        >
                            {formatMoney(aging[row.key])}
                        </td>
                    </tr>
                ))}
            </tbody>
        </table>
    )
}

export function PayableOwingCard() {
    const { data, isLoading, isError } = useDashboard<PayableOwingResponse>("payable-owing")
    return (
        <InsightCard title="Payable and owing">
            {isLoading && <CardSkeleton />}
            {isError && <CardError />}
            {data && (
                <div className="mt-auto grid gap-8 md:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2">
                    <AgingTable title="Invoices payable to you" aging={data.invoices_payable_to_you} link="/sales/invoices" />
                    <AgingTable title="Bills you owe" aging={data.bills_you_owe} link="/purchases/bills" />
                </div>
            )}
        </InsightCard>
    )
}
