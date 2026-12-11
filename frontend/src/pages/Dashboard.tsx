import { useMemo, type ElementType, type ReactNode } from "react"
import { Link } from "react-router-dom"
import { useQuery } from "@tanstack/react-query"
import { Bot, CalendarDays, CircleAlert, Clock, IndianRupee, Plus, TrendingUp, TriangleAlert } from "lucide-react"
import { api, apiGet } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { formatCurrency } from "@/lib/currency"
import { cn } from "@/lib/utils"
import { isAwaitingApproval } from "@/components/invoices/AiApproval"
import type { FillSnapshot } from "@/lib/invoice-fill"
import { formatCompact, monthLabel } from "@/components/dashboard/charts"
import {
    num,
    useDashboard,
    type CashFlowResponse,
    type NetIncomeResponse,
    type OverdueResponse,
    type PayableOwingResponse,
} from "@/components/dashboard/data"

// Dashboard (overview): numbers on top, the money chart and invoice status,
// then what needs attention, top customers, this week's dues and this month's
// profit. Everything comes from the existing APIs; nothing is sample data.

type Invoice = {
    id: string
    customer_id: string
    invoice_number: string
    status: string
    issue_date: string
    due_date: string
    total: string
    amount_due: string
    currency: string
    exchange_rate: string
    fill_source?: FillSnapshot | null
}
type Customer = { id: string; name: string; company?: string | null }
type Summary = {
    overdue: string
    overdue_count: number
    due_next_30_days: string
    due_next_30_days_count: number
    average_days_to_pay: number | null
    currency: string
}

const OPEN = ["sent", "viewed", "partially_paid", "overdue"]

const STATUS_SLICES: { key: string; label: string; color: string }[] = [
    { key: "paid", label: "Paid", color: "#12B76A" },
    { key: "open", label: "Sent / viewed", color: "#2563EB" },
    { key: "partially_paid", label: "Partly paid", color: "#F79009" },
    { key: "overdue", label: "Overdue", color: "#F04438" },
    { key: "draft", label: "Draft", color: "#98A2B3" },
]

function greeting(date = new Date()): string {
    const h = date.getHours()
    if (h < 12) return "Good morning"
    if (h < 17) return "Good afternoon"
    return "Good evening"
}

function isoDay(d: Date): string {
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`
}

const base = (inv: Invoice, field: "total" | "amount_due") => num(inv[field]) * (num(inv.exchange_rate) || 1)

export default function Dashboard() {
    const { business, loading, error } = useBusiness()

    const invoicesQuery = useQuery({
        queryKey: ["invoices", business?.id],
        queryFn: async () => {
            const { data, error } = await api.GET("/api/businesses/{business_id}/invoices", {
                params: { path: { business_id: business!.id } },
            })
            if (error) throw new Error("Failed to load invoices")
            return data as unknown as Invoice[]
        },
        enabled: !!business,
    })
    const customersQuery = useQuery({
        queryKey: ["customers", business?.id],
        queryFn: async () => {
            const { data, error } = await api.GET("/api/businesses/{business_id}/customers", {
                params: { path: { business_id: business!.id } },
            })
            if (error) throw new Error("Failed to load customers")
            return data as unknown as Customer[]
        },
        enabled: !!business,
    })
    const summaryQuery = useQuery({
        queryKey: ["invoice-summary", business?.id],
        queryFn: () => apiGet<Summary>(`/api/businesses/${business!.id}/invoices/summary`),
        enabled: !!business,
    })
    const overdue = useDashboard<OverdueResponse>("overdue")
    const cash = useDashboard<CashFlowResponse>("cash-flow", { period: "last_12_months" })
    const owing = useDashboard<PayableOwingResponse>("payable-owing")
    const net = useDashboard<NetIncomeResponse>("net-income", { compare_by: "month" })

    const invoices = useMemo(() => (invoicesQuery.data ?? []).filter((i) => i.status !== "void" && i.status !== "cancelled"), [invoicesQuery.data])
    const customerName = useMemo(() => {
        const map = new Map<string, string>()
        for (const c of customersQuery.data ?? []) map.set(c.id, c.company || c.name)
        return (id: string) => map.get(id) ?? "—"
    }, [customersQuery.data])

    if (loading) return null
    if (!business) return <p className="text-slate-600">{error ?? "No business found for this account."}</p>

    const cur = summaryQuery.data?.currency ?? business.currency ?? "INR"
    const money = (v: number) => formatCurrency(v, cur)

    // ---- numbers on top
    const receivable = owing.data ? Object.values(owing.data.invoices_payable_to_you).reduce<number>((s, v) => s + num(v), 0) : null
    const openCount = invoices.filter((i) => OPEN.includes(i.status)).length
    const months = cash.data?.months ?? []
    const lastMonth = months[months.length - 1]
    const inflowSeries = months.map((m) => num(m.inflow))

    // ---- invoice status
    const counts: Record<string, number> = { paid: 0, open: 0, partially_paid: 0, overdue: 0, draft: 0 }
    for (const i of invoices) {
        if (i.status === "sent" || i.status === "viewed") counts.open += 1
        else if (i.status in counts) counts[i.status] += 1
    }

    // ---- top customers (last 12 months, sent or paid invoices)
    const yearAgo = isoDay(new Date(Date.now() - 365 * 86400000))
    const byCustomer = new Map<string, number>()
    for (const i of invoices) {
        if (i.status === "draft" || i.issue_date < yearAgo) continue
        byCustomer.set(i.customer_id, (byCustomer.get(i.customer_id) ?? 0) + base(i, "total"))
    }
    const tops = [...byCustomer.entries()].sort((a, b) => b[1] - a[1]).slice(0, 5)
    const topMax = tops[0]?.[1] ?? 0

    // ---- due in the next 7 days
    const today = new Date()
    today.setHours(0, 0, 0, 0)
    const week = Array.from({ length: 7 }, (_, k) => {
        const d = new Date(today)
        d.setDate(today.getDate() + k)
        return d
    })
    const weekEnd = isoDay(week[6])
    const dueSoon = invoices
        .filter((i) => OPEN.includes(i.status) && i.due_date >= isoDay(today) && i.due_date <= weekEnd)
        .sort((a, b) => a.due_date.localeCompare(b.due_date))
    const dueDays = new Set(dueSoon.map((i) => i.due_date))

    // ---- needs attention
    const aiDrafts = invoices.filter((i) => isAwaitingApproval(i)).length
    const otherDrafts = counts.draft - aiDrafts

    return (
        <div className="flex flex-col gap-6 pb-12">
            <header className="flex flex-wrap items-end justify-between gap-4">
                <div>
                    <p className="text-sm font-medium text-slate-500">
                        {business.name} · {today.toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" })}
                    </p>
                    <h1 className="mt-1 text-3xl font-bold tracking-tight text-slate-900 sm:text-4xl">{greeting()}</h1>
                </div>
                <div className="flex flex-wrap gap-2">
                    <QuickLink to="/sales/customers">Add customer</QuickLink>
                    <QuickLink to="/sales/bill-from-timesheets">Bill from timesheets</QuickLink>
                    <Link
                        to="/sales/invoices/new"
                        className="flex h-11 items-center gap-2 rounded-xl bg-blue-600 px-5 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-blue-700"
                    >
                        <Plus className="size-4" strokeWidth={2.5} />
                        New invoice
                    </Link>
                </div>
            </header>

            {invoicesQuery.isSuccess && customersQuery.isSuccess && (invoicesQuery.data ?? []).length === 0 && (
                <GetStarted
                    hasCustomer={(customersQuery.data ?? []).length > 0}
                    canInvite={business.my_role === "owner" || business.my_role === "admin"}
                    readOnly={business.my_role === "viewer"}
                />
            )}

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
                <Kpi
                    icon={IndianRupee}
                    tint="bg-blue-50 text-blue-700"
                    label="Owed to you"
                    value={receivable === null ? null : money(receivable)}
                    hint={`${openCount} open ${openCount === 1 ? "invoice" : "invoices"}`}
                    to="/sales/invoices"
                />
                <Kpi
                    icon={TriangleAlert}
                    tint="bg-red-50 text-red-700"
                    label="Overdue"
                    value={summaryQuery.data ? money(num(summaryQuery.data.overdue)) : null}
                    hint={summaryQuery.data ? `${summaryQuery.data.overdue_count} ${summaryQuery.data.overdue_count === 1 ? "invoice" : "invoices"} past due` : ""}
                    valueClass={summaryQuery.data && num(summaryQuery.data.overdue) > 0 ? "text-red-700" : undefined}
                    to="/sales/invoices"
                />
                <Kpi
                    icon={TrendingUp}
                    tint="bg-emerald-50 text-emerald-700"
                    label="Cash in this month"
                    value={lastMonth ? money(num(lastMonth.inflow)) : cash.data ? money(0) : null}
                    hint="payments received"
                    spark={inflowSeries}
                    sparkColor="#067647"
                />
                <Kpi
                    icon={Clock}
                    tint="bg-amber-50 text-amber-700"
                    label="Avg. time to get paid"
                    value={summaryQuery.data ? (summaryQuery.data.average_days_to_pay === null ? "—" : `${summaryQuery.data.average_days_to_pay} days`) : null}
                    hint="invoices paid in the last 12 months"
                />
            </div>

            <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
                <Panel title="Cash in vs cash out" className="xl:col-span-2" action={<span className="text-xs font-medium text-slate-500">Last 12 months</span>}>
                    {cash.isLoading ? (
                        <Skeleton className="h-60" />
                    ) : cash.data && cash.data.has_data ? (
                        <CashChart months={months.map((m) => ({ month: m.month, inflow: num(m.inflow), outflow: num(m.outflow) }))} />
                    ) : (
                        <Empty>No payments or bills in the last 12 months yet.</Empty>
                    )}
                </Panel>
                <Panel title="Invoices by status">
                    {invoicesQuery.isLoading ? (
                        <Skeleton className="h-48" />
                    ) : invoices.length === 0 ? (
                        <Empty>No invoices yet.</Empty>
                    ) : (
                        <StatusDonut counts={counts} total={invoices.length} />
                    )}
                </Panel>
            </div>

            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 xl:grid-cols-3">
                <Panel title="Needs your attention">
                    <div className="flex flex-col gap-2.5">
                        {(overdue.data?.invoices ?? []).slice(0, 3).map((o) => (
                            <Link
                                key={o.id}
                                to={`/sales/invoices/${o.id}`}
                                className="flex items-center justify-between gap-3 rounded-xl bg-red-50 px-3.5 py-3 text-sm text-red-900 transition-colors hover:bg-red-100"
                            >
                                <span className="min-w-0 truncate">
                                    <span className="font-semibold">{o.contact_name}</span> · #{o.number} · {o.days_overdue} {o.days_overdue === 1 ? "day" : "days"} late
                                </span>
                                <span className="shrink-0 font-semibold tabular-nums">{money(num(o.amount_due))}</span>
                            </Link>
                        ))}
                        {aiDrafts > 0 && (
                            <AttentionLink to="/sales/invoices" icon={Bot} className="bg-violet-50 text-violet-900 hover:bg-violet-100">
                                {aiDrafts} {aiDrafts === 1 ? "invoice" : "invoices"} made by AI {aiDrafts === 1 ? "waits" : "wait"} for your approval
                            </AttentionLink>
                        )}
                        {otherDrafts > 0 && (
                            <AttentionLink to="/sales/invoices" icon={CircleAlert} className="bg-amber-50 text-amber-900 hover:bg-amber-100">
                                {otherDrafts} draft {otherDrafts === 1 ? "invoice is" : "invoices are"} not sent yet
                            </AttentionLink>
                        )}
                        {overdue.data && overdue.data.invoice_count === 0 && aiDrafts === 0 && otherDrafts === 0 && (
                            <Empty>Nothing needs you right now. You're all caught up.</Empty>
                        )}
                    </div>
                </Panel>

                <Panel title="Top customers" action={<span className="text-xs font-medium text-slate-500">Last 12 months</span>}>
                    {tops.length === 0 ? (
                        <Empty>Send your first invoice to see your top customers.</Empty>
                    ) : (
                        <div className="flex flex-col gap-4">
                            {tops.map(([id, total]) => (
                                <Link key={id} to={`/sales/customers/${id}`} className="group block">
                                    <div className="flex justify-between gap-3 text-sm">
                                        <span className="truncate font-medium text-slate-800 group-hover:text-blue-700">{customerName(id)}</span>
                                        <span className="shrink-0 font-semibold tabular-nums text-slate-900">{formatCompact(total)}</span>
                                    </div>
                                    <div className="mt-1.5 h-2 rounded-full bg-slate-100">
                                        <div className="h-2 rounded-full bg-blue-600" style={{ width: `${topMax ? Math.max(4, (total / topMax) * 100) : 0}%` }} />
                                    </div>
                                </Link>
                            ))}
                        </div>
                    )}
                </Panel>

                <Panel title="Due this week" action={<CalendarDays className="size-4 text-slate-400" />}>
                    <div className="grid grid-cols-7 gap-1.5">
                        {week.map((d, k) => {
                            const has = dueDays.has(isoDay(d))
                            return (
                                <div
                                    key={k}
                                    className={cn("rounded-xl py-2 text-center", k === 0 ? "bg-slate-900 text-white" : "bg-slate-50 text-slate-800")}
                                >
                                    <div className="text-[11px] font-semibold opacity-80">{d.toLocaleDateString("en-US", { weekday: "short" })}</div>
                                    <div className="text-base font-bold">{d.getDate()}</div>
                                    <div className={cn("mx-auto mt-1 size-1.5 rounded-full", has ? "bg-blue-500" : "bg-transparent")} />
                                </div>
                            )
                        })}
                    </div>
                    <div className="mt-4 flex flex-col gap-2.5">
                        {dueSoon.length === 0 ? (
                            <p className="text-sm text-slate-500">No invoices due in the next 7 days.</p>
                        ) : (
                            dueSoon.slice(0, 4).map((i) => (
                                <Link key={i.id} to={`/sales/invoices/${i.id}`} className="flex justify-between gap-3 text-sm hover:text-blue-700">
                                    <span className="truncate">
                                        <span className="font-semibold">{customerName(i.customer_id)}</span> · #{i.invoice_number}
                                    </span>
                                    <span className="shrink-0 font-semibold tabular-nums">{formatCurrency(i.amount_due, i.currency)}</span>
                                </Link>
                            ))
                        )}
                    </div>
                </Panel>
            </div>

            <ProfitBand data={net.data} money={money} />
        </div>
    )
}

// ---------------------------------------------------------------------------

function QuickLink({ to, children }: { to: string; children: ReactNode }) {
    return (
        <Link
            to={to}
            className="flex h-11 items-center rounded-xl border border-slate-200 bg-white px-4 text-sm font-semibold text-slate-800 shadow-sm transition-colors hover:border-slate-300 hover:bg-slate-50"
        >
            {children}
        </Link>
    )
}

function Panel({ title, action, className, children }: { title: string; action?: ReactNode; className?: string; children: ReactNode }) {
    return (
        <section className={cn("rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm sm:p-6", className)}>
            <div className="mb-4 flex items-center justify-between gap-3">
                <h2 className="text-base font-semibold text-slate-900">{title}</h2>
                {action}
            </div>
            {children}
        </section>
    )
}

function Skeleton({ className }: { className?: string }) {
    return <div className={cn("animate-pulse rounded-xl bg-slate-100", className)} />
}

function Empty({ children }: { children: ReactNode }) {
    return <p className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-sm text-slate-500">{children}</p>
}

function AttentionLink({ to, icon: Icon, className, children }: { to: string; icon: ElementType; className: string; children: ReactNode }) {
    return (
        <Link to={to} className={cn("flex items-center gap-2.5 rounded-xl px-3.5 py-3 text-sm font-medium transition-colors", className)}>
            <Icon className="size-4 shrink-0" />
            <span>{children}</span>
        </Link>
    )
}

function Kpi({
    icon: Icon,
    tint,
    label,
    value,
    hint,
    valueClass,
    spark,
    sparkColor,
    to,
}: {
    icon: ElementType
    tint: string
    label: string
    value: string | null
    hint: string
    valueClass?: string
    spark?: number[]
    sparkColor?: string
    to?: string
}) {
    const body = (
        <>
            <div className="flex items-center gap-2.5">
                <span className={cn("flex size-9 items-center justify-center rounded-xl", tint)}>
                    <Icon className="size-[18px]" />
                </span>
                <span className="text-sm font-medium text-slate-600">{label}</span>
            </div>
            <div className="mt-4 flex items-end justify-between gap-3">
                <div className="min-w-0">
                    {value === null ? (
                        <Skeleton className="h-8 w-32" />
                    ) : (
                        <div className={cn("truncate text-2xl font-bold tracking-tight tabular-nums text-slate-900", valueClass)}>{value}</div>
                    )}
                    <div className="mt-1 text-xs font-medium text-slate-500">{hint}</div>
                </div>
                {spark && spark.some((v) => v > 0) && <Sparkline values={spark} color={sparkColor ?? "#2563EB"} />}
            </div>
        </>
    )
    const cls = "block rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm"
    return to ? (
        <Link to={to} className={cn(cls, "transition-shadow hover:shadow-md")}>
            {body}
        </Link>
    ) : (
        <div className={cls}>{body}</div>
    )
}

function Sparkline({ values, color }: { values: number[]; color: string }) {
    const w = 96
    const h = 36
    const max = Math.max(...values, 1)
    const step = values.length > 1 ? w / (values.length - 1) : w
    const pts = values.map((v, i) => `${(i * step).toFixed(1)},${(h - 3 - (v / max) * (h - 6)).toFixed(1)}`).join(" ")
    return (
        <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden className="shrink-0">
            <polyline points={pts} fill="none" stroke={color} strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
    )
}

function CashChart({ months }: { months: { month: string; inflow: number; outflow: number }[] }) {
    const W = 640
    const H = 240
    const top = 12
    const bottom = 30
    const left = 56
    const plotH = H - top - bottom
    const plotW = W - left - 8
    const max = Math.max(...months.map((m) => Math.max(m.inflow, m.outflow)), 1)
    const step = months.length > 1 ? plotW / (months.length - 1) : plotW
    const x = (i: number) => left + i * step
    const y = (v: number) => top + plotH - (v / max) * plotH
    const line = (key: "inflow" | "outflow") => months.map((m, i) => `${i === 0 ? "M" : "L"}${x(i).toFixed(1)} ${y(m[key]).toFixed(1)}`).join(" ")
    const area = `${line("inflow")} L${x(months.length - 1).toFixed(1)} ${top + plotH} L${left} ${top + plotH} Z`
    const ticks = [0, 0.5, 1].map((f) => f * max)
    return (
        <div>
            <div className="mb-2 flex flex-wrap gap-4 text-xs font-medium text-slate-600">
                <span className="flex items-center gap-1.5">
                    <span className="size-2.5 rounded-sm bg-blue-600" /> Cash in
                </span>
                <span className="flex items-center gap-1.5">
                    <span className="w-3.5 border-t-2 border-dashed border-amber-500" /> Cash out
                </span>
            </div>
            <svg viewBox={`0 0 ${W} ${H}`} className="h-60 w-full" role="img" aria-label="Cash in and cash out over the last 12 months" preserveAspectRatio="none">
                {ticks.map((t) => (
                    <g key={t}>
                        <line x1={left} x2={W - 8} y1={y(t)} y2={y(t)} stroke="#EEF1F5" />
                        <text x={left - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="#64748B">
                            {formatCompact(t)}
                        </text>
                    </g>
                ))}
                <path d={area} fill="#2563EB" fillOpacity="0.12" />
                <path d={line("inflow")} fill="none" stroke="#2563EB" strokeWidth="3" strokeLinejoin="round" />
                <path d={line("outflow")} fill="none" stroke="#F59E0B" strokeWidth="2" strokeDasharray="6 5" />
                {months.map((m, i) => (
                    <g key={m.month}>
                        <circle cx={x(i)} cy={y(m.inflow)} r="3.5" fill="#fff" stroke="#2563EB" strokeWidth="2">
                            <title>{`${monthLabel(m.month)}: in ${formatCompact(m.inflow)}, out ${formatCompact(m.outflow)}`}</title>
                        </circle>
                        <text x={x(i)} y={H - 8} textAnchor="middle" fontSize="11" fill="#64748B">
                            {monthLabel(m.month).split(" ")[0]}
                        </text>
                    </g>
                ))}
            </svg>
        </div>
    )
}

function StatusDonut({ counts, total }: { counts: Record<string, number>; total: number }) {
    const r = 60
    const c = 2 * Math.PI * r
    let offset = 0
    const segs = STATUS_SLICES.filter((s) => counts[s.key] > 0).map((s) => {
        const len = (counts[s.key] / total) * c
        const seg = { ...s, len, offset }
        offset += len
        return seg
    })
    return (
        <div className="flex flex-wrap items-center gap-6">
            <div className="relative size-[150px] shrink-0">
                <svg width="150" height="150" viewBox="0 0 150 150" role="img" aria-label={segs.map((s) => `${s.label}: ${counts[s.key]}`).join(", ")}>
                    <circle cx="75" cy="75" r={r} fill="none" stroke="#F2F4F7" strokeWidth="20" />
                    <g transform="rotate(-90 75 75)" fill="none" strokeWidth="20">
                        {segs.map((s) => (
                            <circle key={s.key} cx="75" cy="75" r={r} stroke={s.color} strokeDasharray={`${s.len} ${c}`} strokeDashoffset={-s.offset} />
                        ))}
                    </g>
                </svg>
                <div className="absolute inset-0 flex flex-col items-center justify-center">
                    <span className="text-2xl font-bold text-slate-900">{total}</span>
                    <span className="text-xs text-slate-500">invoices</span>
                </div>
            </div>
            <div className="flex min-w-[8rem] flex-1 flex-col gap-2.5 text-sm">
                {STATUS_SLICES.map((s) => (
                    <div key={s.key} className="flex items-center gap-2">
                        <span className="size-2.5 rounded-full" style={{ background: s.color }} />
                        <span className="flex-1 text-slate-600">{s.label}</span>
                        <span className="font-semibold tabular-nums text-slate-900">{counts[s.key]}</span>
                    </div>
                ))}
            </div>
        </div>
    )
}

function ProfitBand({ data, money }: { data?: NetIncomeResponse; money: (v: number) => string }) {
    if (!data) return null
    const cur = data.current
    const prev = data.previous
    const netNow = num(cur.net_income)
    const netPrev = num(prev.net_income)
    const change = netPrev !== 0 ? ((netNow - netPrev) / Math.abs(netPrev)) * 100 : null
    return (
        <section className="grid grid-cols-1 gap-6 rounded-2xl bg-slate-900 p-6 text-white sm:grid-cols-2 lg:grid-cols-4">
            <div>
                <div className="text-sm text-slate-300">Profit this month</div>
                <div className={cn("mt-1 text-3xl font-bold tracking-tight tabular-nums", netNow < 0 && "text-red-300")}>{money(netNow)}</div>
                {change !== null && (
                    <div className={cn("mt-1 text-sm font-medium", change >= 0 ? "text-emerald-300" : "text-red-300")}>
                        {change >= 0 ? "▲" : "▼"} {Math.abs(change).toFixed(0)}% vs last month
                    </div>
                )}
            </div>
            <BandStat label="Income" value={money(num(cur.income))} />
            <BandStat label="Expenses" value={money(num(cur.expenses))} />
            <BandStat label="Last month's profit" value={money(netPrev)} />
        </section>
    )
}

function BandStat({ label, value }: { label: string; value: string }) {
    return (
        <div className="sm:border-l sm:border-white/10 sm:pl-6">
            <div className="text-sm text-slate-300">{label}</div>
            <div className="mt-1 text-xl font-semibold tabular-nums">{value}</div>
        </div>
    )
}


/** A new business (no invoices yet): the first few steps, ticked as they're done. */
function GetStarted({ hasCustomer, canInvite, readOnly }: { hasCustomer: boolean; canInvite: boolean; readOnly: boolean }) {
    if (readOnly) return null
    const steps = [
        { done: true, title: "Create your business", text: "Done · edit it any time from an invoice.", to: null },
        { done: hasCustomer, title: "Add your first customer", text: "Who you bill: name, email, payment terms.", to: "/sales/customers" },
        { done: false, title: "Create your first invoice", text: "Or let AI billing draft it from a timesheet.", to: "/sales/invoices/new" },
        ...(canInvite ? [{ done: false, title: "Invite your team", text: "An accountant or a colleague, with the right role.", to: "/settings/team" }] : []),
    ]
    const left = steps.filter((x) => !x.done).length
    return (
        <section className="rounded-2xl border border-blue-200 bg-gradient-to-br from-blue-50 to-white p-5 shadow-sm sm:p-6">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="text-lg font-bold text-slate-900">Get started</h2>
                <span className="text-sm text-slate-500">{left} {left === 1 ? "step" : "steps"} left</span>
            </div>
            <ol className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                {steps.map((st, i) => {
                    const inner = (
                        <>
                            <span
                                className={cn(
                                    "flex size-7 shrink-0 items-center justify-center rounded-full text-xs font-bold",
                                    st.done ? "bg-green-600 text-white" : "border-2 border-blue-300 text-blue-700"
                                )}
                            >
                                {st.done ? "✓" : i + 1}
                            </span>
                            <span className="min-w-0">
                                <span className="block text-sm font-semibold text-slate-900">{st.title}</span>
                                <span className="block text-xs text-slate-500">{st.text}</span>
                            </span>
                        </>
                    )
                    return (
                        <li key={st.title}>
                            {st.to && !st.done ? (
                                <Link to={st.to} className="flex h-full items-start gap-3 rounded-xl border border-slate-200 bg-white p-3.5 transition-colors hover:border-blue-300 hover:bg-blue-50/50">
                                    {inner}
                                </Link>
                            ) : (
                                <div className="flex h-full items-start gap-3 rounded-xl border border-slate-200 bg-white/70 p-3.5">{inner}</div>
                            )}
                        </li>
                    )
                })}
            </ol>
        </section>
    )
}
