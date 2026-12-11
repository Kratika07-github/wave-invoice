import { useEffect, useMemo, useState } from "react"
import { Link, useNavigate, useSearchParams } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Archive, ChevronDown, Clock, IndianRupee, Plus, RefreshCw, Search, TriangleAlert, Wallet } from "lucide-react"
import { api, apiDownload, apiGet } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { formatDate } from "@/lib/format"
import { formatCurrency } from "@/lib/currency"
import type { FillSnapshot } from "@/lib/invoice-fill"
import { isAwaitingApproval } from "@/components/invoices/AiApproval"
import { ArchivedInvoices, archivedKey, dateRange, matchesArchived, useArchivedInvoices } from "@/components/invoices/ArchivedInvoices"
import { PaymentRemindersButton, PaymentRemindersDialog } from "@/components/invoices/PaymentReminders"
import { cn } from "@/lib/utils"
import { AiBanner, Avatar, PageHeader, StatCard } from "@/components/page-kit"
import { StatusBadge } from "@/components/StatusBadge"
import { ConfirmDialog, ConfirmNote, InvoiceSummaryCard } from "@/components/ConfirmDialog"
import { VoidInvoiceDialog, canVoid } from "@/components/invoices/VoidInvoiceDialog"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuSeparator,
    DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

// ---------------------------------------------------------------------------
// Types & helpers
// ---------------------------------------------------------------------------

type Invoice = {
    id: string
    customer_id: string
    invoice_number: string
    status: string
    issue_date: string
    due_date: string
    total: string
    amount_paid: string
    amount_due: string
    currency?: string
    fill_source?: FillSnapshot | null
    po_number?: string | null
    restored_at?: string | null
    line_items?: { name?: string | null; taxes?: { name?: string; abbreviation?: string }[] }[]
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

type Tab = "unpaid" | "draft" | "all" | "ai" | "restored" | "archive"

const OPEN_STATUSES = ["sent", "viewed", "partially_paid", "overdue"]

const STATUS_OPTIONS = [
    { value: "draft", label: "Draft" },
    { value: "sent", label: "Sent" },
    { value: "viewed", label: "Viewed" },
    { value: "partially_paid", label: "Partially Paid" },
    { value: "overdue", label: "Overdue" },
    { value: "paid", label: "Paid" },
    { value: "void", label: "Void" },
]

function todayISO(): string {
    const d = new Date()
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`
}

/** The stored status only turns "overdue" when the reminders job runs, so
 *  derive it from the due date here — same rule the dashboard uses. */
function displayStatus(inv: Invoice, today: string): string {
    if (OPEN_STATUSES.includes(inv.status) && parseFloat(inv.amount_due) > 0 && inv.due_date < today) {
        return "overdue"
    }
    return inv.status
}

function isUnpaid(inv: Invoice): boolean {
    return OPEN_STATUSES.includes(inv.status) && parseFloat(inv.amount_due) > 0
}

/** Search box: invoice number, customer, PO number, consultant (line) names or amount. */
function matchesSearch(inv: Invoice, q: string, customer: string): boolean {
    const plain = (s: string) => s.toLowerCase().replace(/[\s,$₹#-]/g, "")
    const needle = plain(q)
    if (!needle) return true
    const hay = [
        inv.invoice_number,
        customer,
        inv.po_number ?? "",
        ...(inv.line_items ?? []).map((l) => l.name ?? ""),
        inv.total,
        String(Number(inv.total)),
    ]
    return hay.some((h) => plain(String(h)).includes(needle))
}

function tabName(tab: Tab): string {
    return { unpaid: "Unpaid", draft: "Draft", all: "All Invoices", ai: "the AI list", restored: "Restored", archive: "Archive" }[tab]
}

function daysBetween(fromISO: string, toISO: string): number {
    const a = new Date(fromISO + "T00:00:00").getTime()
    const b = new Date(toISO + "T00:00:00").getTime()
    return Math.round((b - a) / 86_400_000)
}

function relativeDue(dueISO: string, today: string): { text: string; late: boolean } {
    const diff = daysBetween(today, dueISO)
    if (diff === 0) return { text: "Today", late: false }
    if (diff === 1) return { text: "Tomorrow", late: false }
    if (diff > 1) return { text: `In ${diff} days`, late: false }
    if (diff === -1) return { text: "Yesterday", late: true }
    return { text: `${-diff} days ago`, late: true }
}

function timeAgo(ms: number): string {
    const s = Math.max(0, Math.round((Date.now() - ms) / 1000))
    if (s < 60) return "just now"
    const m = Math.round(s / 60)
    return m === 1 ? "1 minute ago" : m < 60 ? `${m} minutes ago` : `${Math.round(m / 60)} hours ago`
}

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------

export default function Invoices() {
    const { business } = useBusiness()
    const queryClient = useQueryClient()
    const navigate = useNavigate()
    const today = todayISO()
    const [params, setParams] = useSearchParams()
    const [remindersOpen, setRemindersOpenRaw] = useState(params.get("reminders") === "1")
    const setRemindersOpen = (o: boolean) => {
        setRemindersOpenRaw(o)
        if (!o && params.get("reminders")) {
            params.delete("reminders")
            setParams(params, { replace: true })
        }
    }

    // Links from the search box: ?tab=ai, ?tab=archive&q=INV-0005, ?status=overdue&customer=<id>
    const TABS: Tab[] = ["unpaid", "draft", "all", "ai", "restored", "archive"]
    const tabOf = (t: string | null): Tab | null => (t && (TABS as string[]).includes(t) ? (t as Tab) : null)
    const statusOf = (v: string | null) => (v && STATUS_OPTIONS.some((o) => o.value === v) ? v : null)
    const [selTab, setTab] = useState<Tab>(() => tabOf(params.get("tab")) ?? "unpaid")
    const [customerId, setCustomerId] = useState(() => params.get("customer") || "all")
    const [status, setStatus] = useState(() => statusOf(params.get("status")) ?? "all")
    const dateOf = (v: string | null) => (v && /^\d{4}-\d{2}-\d{2}$/.test(v) ? v : null)
    const [from, setFrom] = useState(() => dateOf(params.get("from")) ?? "")
    const [to, setTo] = useState(() => dateOf(params.get("to")) ?? "")
    const [search, setSearch] = useState(() => params.get("q") ?? "")
    // ?currency=USD / ?tax=GST: from the search box ("usd invoices", "gst wale invoices"), shown as chips
    const [currency, setCurrency] = useState(() => (params.get("currency") ?? "").toUpperCase())
    const [taxName, setTaxName] = useState(() => params.get("tax") ?? "")
    // a search-box link while already on this page: follow it
    const linkKey = params.toString()
    useEffect(() => {
        const t = tabOf(params.get("tab"))
        if (t) {
            setTab(t)
            setPickedFor(null)
        }
        const q = params.get("q")
        if (q !== null) setSearch(q)
        const st = statusOf(params.get("status"))
        if (st) setStatus(st)
        const c = params.get("customer")
        if (c) setCustomerId(c)
        const cur = params.get("currency")
        if (cur) setCurrency(cur.toUpperCase())
        const tx = params.get("tax")
        if (tx) setTaxName(tx)
        const f = dateOf(params.get("from"))
        const t2 = dateOf(params.get("to"))
        if (f || t2) {
            setFrom(f ?? "")
            setTo(t2 ?? "")
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [linkKey])
    // A tab you click yourself stays open until a filter box changes; then the
    // page goes back to opening the tab that has matches.
    const filterKey = JSON.stringify([customerId, status, from, to, search, currency, taxName])
    const [pickedFor, setPickedFor] = useState<string | null>(null)
    const tabPicked = pickedFor === filterKey
    const pickTab = (t: Tab) => {
        setTab(t)
        setPickedFor(filterKey)
    }
    const [toArchive, setToArchive] = useState<Invoice | null>(null)
    const [toVoid, setToVoid] = useState<Invoice | null>(null)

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
        staleTime: 0, // always refetch when you come back after recording a payment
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
        staleTime: 0,
    })

    const customerName = useMemo(() => {
        const map = new Map<string, string>()
        for (const c of customersQuery.data ?? []) map.set(c.id, c.company || c.name)
        return (id: string) => map.get(id) ?? "—"
    }, [customersQuery.data])

    const activeFilters = [customerId !== "all", status !== "all", !!from || !!to, !!search.trim(), !!currency, !!taxName].filter(Boolean).length

    // Filters apply as soon as a box changes. The search box matches the
    // invoice number, customer, PO number, consultant (line) names and amount.
    const filtered = useMemo(() => {
        const q = search.trim().toLowerCase()
        const [lo, hi] = dateRange(from, to)
        return (invoicesQuery.data ?? []).filter((inv) => {
            if (customerId !== "all" && inv.customer_id !== customerId) return false
            if (status !== "all" && displayStatus(inv, today) !== status) return false
            if (lo && inv.issue_date < lo) return false
            if (hi && inv.issue_date > hi) return false
            if (q && !matchesSearch(inv, q, customerName(inv.customer_id))) return false
            if (currency && (inv.currency ?? "").toUpperCase() !== currency) return false
            if (taxName) {
                const t = taxName.toLowerCase()
                const has = (inv.line_items ?? []).some((l) =>
                    (l.taxes ?? []).some((x) => (x.abbreviation ?? "").toLowerCase() === t || (x.name ?? "").toLowerCase().includes(t)))
                if (!has) return false
            }
            return true
        })
    }, [invoicesQuery.data, customerId, status, from, to, search, today, customerName, currency, taxName])

    // AI-made invoices waiting for approval are drafts: they show in Draft and
    // All invoices (marked "To Approve"), and on their own under the AI line.
    const aiWaiting = filtered.filter(isAwaitingApproval)
    const aiCount = (invoicesQuery.data ?? []).filter(isAwaitingApproval).length
    const unpaid = filtered.filter((i) => !isAwaitingApproval(i) && isUnpaid(i)).sort((a, b) => a.due_date.localeCompare(b.due_date))
    const drafts = filtered.filter((i) => i.status === "draft")
    // Brought back from the Archive; they are in their usual tab too.
    const restored = filtered
        .filter((i) => !!i.restored_at)
        .sort((a, b) => (b.restored_at ?? "").localeCompare(a.restored_at ?? ""))
    // Open the tab where the invoices are, instead of an empty one: stay on the
    // current tab while it has rows, otherwise Unpaid, then Draft, then All.
    // Worked out while drawing, so the empty tab never flashes first.
    const tabCounts: Record<string, number> = { unpaid: unpaid.length, draft: drafts.length, all: filtered.length, restored: restored.length }
    const autoTab: Tab | null =
        tabPicked || selTab === "archive" || selTab === "ai" || !invoicesQuery.data || filtered.length === 0 || (tabCounts[selTab] ?? 0) > 0
            ? null
            : unpaid.length > 0
              ? "unpaid"
              : drafts.length > 0
                ? "draft"
                : "all"
    const tab: Tab = autoTab ?? selTab
    useEffect(() => {
        if (autoTab && autoTab !== selTab) setTab(autoTab) // remember it, so it stays put
    }, [autoTab, selTab])
    const byNewest = (a: Invoice, b: Invoice) =>
        b.issue_date.localeCompare(a.issue_date) || b.invoice_number.localeCompare(a.invoice_number)
    const rows =
        tab === "ai"
            ? [...aiWaiting].sort(byNewest)
            : tab === "unpaid"
              ? unpaid
              : tab === "draft"
                ? [...drafts].sort(byNewest)
                : tab === "restored"
                  ? restored
                  : [...filtered].sort(byNewest)
    const tabTotals: [Tab, string, number][] = [
        ["unpaid", "Unpaid", unpaid.length],
        ["draft", "Draft", drafts.length],
        ["all", "All Invoices", filtered.length],
        ["restored", "Restored", restored.length],
    ]

    const archivedQuery = useArchivedInvoices(business?.id)
    // With filters on, the Archive count shows matches too, like the other tabs.
    const archivedCount = (archivedQuery.data ?? []).filter((a) => matchesArchived(a, { customerId, status, from, to, search })).length
    const refresh = () => {
        queryClient.invalidateQueries({ queryKey: ["invoices", business?.id] })
        queryClient.invalidateQueries({ queryKey: ["invoice-summary", business?.id] })
        queryClient.invalidateQueries({ queryKey: archivedKey(business?.id) })
    }

    const duplicate = useMutation({
        mutationFn: async (invoiceId: string) => {
            const { data, error } = await api.POST("/api/businesses/{business_id}/invoices/{invoice_id}/duplicate", {
                params: { path: { business_id: business!.id, invoice_id: invoiceId } },
            })
            if (error || !data) throw new Error("Failed to duplicate invoice")
            return data as unknown as Invoice
        },
        onSuccess: (copy) => {
            refresh()
            navigate(`/sales/invoices/${copy.id}`)
        },
        onError: () => alert("Couldn't duplicate this invoice."),
    })

    const remove = useMutation({
        mutationFn: async (invoiceId: string) => {
            const { error } = await api.DELETE("/api/businesses/{business_id}/invoices/{invoice_id}", {
                params: { path: { business_id: business!.id, invoice_id: invoiceId } },
            })
            if (error) throw new Error("Failed to delete invoice")
        },
        onSuccess: refresh,
        onError: () => alert("Couldn't delete this invoice. Only drafts can be deleted: a sent invoice is voided instead."),
    })

    async function downloadPdf(inv: Invoice) {
        try {
            await apiDownload(`/api/businesses/${business!.id}/invoices/${inv.id}/pdf`, undefined, `${inv.invoice_number}.pdf`)
        } catch {
            alert("Couldn't download the PDF.")
        }
    }

    function clearFilters() {
        setCustomerId("all")
        setStatus("all")
        setFrom("")
        setTo("")
        setSearch("")
        setCurrency("")
        setTaxName("")
    }

    if (!business) return null

    const hasAnyInvoices = (invoicesQuery.data?.length ?? 0) > 0

    return (
        <div>
            <PageHeader
                title="Invoices"
                subtitle={
                    invoicesQuery.data
                        ? `${invoicesQuery.data.length} ${invoicesQuery.data.length === 1 ? "invoice" : "invoices"}` +
                          (summaryQuery.data ? ` · ${summaryQuery.data.overdue_count} overdue` : "")
                        : undefined
                }
                actions={
                    <>
                        <PaymentRemindersButton base={`/api/businesses/${business.id}`} onClick={() => setRemindersOpen(true)} />
                        <Link
                            to="/sales/invoices/new"
                            className="flex h-11 items-center gap-1.5 rounded-xl bg-blue-600 px-5 text-sm font-semibold text-white transition-colors hover:bg-blue-700"
                        >
                            <Plus className="size-4" />
                            Create invoice
                        </Link>
                    </>
                }
            />
            <PaymentRemindersDialog open={remindersOpen} onOpenChange={setRemindersOpen} base={`/api/businesses/${business.id}`} />

            <SummaryStrip
                summary={summaryQuery.data}
                loading={summaryQuery.isLoading}
                updatedAt={Math.max(summaryQuery.dataUpdatedAt, invoicesQuery.dataUpdatedAt)}
                onRefresh={refresh}
                refreshing={summaryQuery.isFetching || invoicesQuery.isFetching}
            />

            {/* Filters */}
            <div className="mt-10 mb-3 flex items-center gap-2 text-sm text-slate-700">
                <span className="flex size-7 items-center justify-center rounded-full border border-blue-300 bg-blue-50 text-xs font-semibold text-blue-800">
                    {activeFilters}
                </span>
                active filters
                {currency && (
                    <button type="button" onClick={() => setCurrency("")} className="ml-2 rounded-full bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-800">
                        Currency: {currency} ✕
                    </button>
                )}
                {taxName && (
                    <button type="button" onClick={() => setTaxName("")} className="ml-2 rounded-full bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-800">
                        Tax: {taxName} ✕
                    </button>
                )}
                {activeFilters > 0 && (
                    <button type="button" onClick={clearFilters} className="ml-2 font-medium text-blue-700 hover:underline">
                        Clear Filters
                    </button>
                )}
            </div>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-[2fr_1fr_1.4fr_1.1fr]">
                <FilterSelect
                    value={customerId}
                    onChange={setCustomerId}
                    allLabel="All Customers"
                    options={(customersQuery.data ?? []).map((c) => ({ value: c.id, label: c.company || c.name }))}
                />
                <FilterSelect
                    value={status}
                    onChange={(v) => {
                        setStatus(v)
                        // Open the tab that holds this status: Draft -> Draft, Sent/Overdue/... -> Unpaid,
                        // Paid -> All Invoices, Void -> Archive (void invoices are kept there).
                        if (v === "void") setTab("archive")
                        else if (v !== "all" && tab !== "archive") setTab(v === "draft" ? "draft" : OPEN_STATUSES.includes(v) ? "unpaid" : "all")
                    }}
                    allLabel="All Statuses"
                    options={STATUS_OPTIONS}
                />
                <div className="flex h-11 overflow-hidden rounded-lg border border-slate-300 bg-white">
                    <DateField value={from} onChange={setFrom} placeholder="From" max={to || undefined} />
                    <div className="w-px bg-slate-300" />
                    <DateField value={to} onChange={setTo} placeholder="To" min={from || undefined} />
                </div>
                <div className="flex h-11 overflow-hidden rounded-lg border border-slate-300 bg-white focus-within:ring-2 focus-within:ring-blue-200">
                    <input
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                        placeholder="Search Invoices"
                        title="Search by invoice #, customer, consultant, PO number or amount"
                        aria-label="Search Invoices"
                        className="min-w-0 flex-1 px-3 text-base outline-none placeholder:text-slate-400 placeholder:italic"
                    />
                    <span className="flex w-11 items-center justify-center bg-slate-100 text-slate-600">
                        <Search className="size-4" />
                    </span>
                </div>
            </div>

            {/* Tabs */}
            <div className="my-7 flex">
                <div role="tablist" aria-label="Invoice views" className="flex max-w-full overflow-x-auto rounded-xl bg-slate-200/60 p-1">
                    {tabTotals.map(([key, label, count]) => (
                        <TabButton key={key} active={tab === key} onClick={() => pickTab(key)} label={label} count={count} />
                    ))}
                    <TabButton
                        active={tab === "archive"}
                        onClick={() => pickTab("archive")}
                        label="Archive"
                        count={archivedCount > 0 || activeFilters > 0 ? archivedCount : undefined}
                    />
                </div>
            </div>

            {(aiCount > 0 || tab === "ai") && (
                <AiBanner
                    onClick={() => (tab === "ai" ? (setTab("unpaid"), setPickedFor(null)) : pickTab("ai"))}
                    pressed={tab === "ai"}
                    className="-mt-4 mb-6"
                    action={tab === "ai" ? "Back to invoices" : "Review now →"}
                >
                    <strong>
                        {aiCount} {aiCount === 1 ? "invoice" : "invoices"} made by AI
                    </strong>{" "}
                    {aiCount === 1 ? "waits" : "wait"} for your approval
                </AiBanner>
            )}

            {tab === "archive" && business && (
                <ArchivedInvoices
                    businessId={business.id}
                    filters={{ customerId, status, from, to, search }}
                    onClearFilters={clearFilters}
                />
            )}

            {tab !== "archive" && invoicesQuery.isLoading && <div className="h-48 animate-pulse rounded-lg bg-slate-100" />}
            {tab !== "archive" && invoicesQuery.isError && <p className="text-center text-red-600">Failed to load invoices.</p>}

            {tab !== "archive" && invoicesQuery.data && !hasAnyInvoices && (
                <div className="flex flex-col items-center py-12 text-center">
                    <h2 className="mb-2 text-xl font-semibold text-slate-900">Get paid fast.</h2>
                    <p className="mb-6 text-slate-700">Send professional invoices and keep track of who owes you, all in one place.</p>
                    <Link
                        to="/sales/invoices/new"
                        className="rounded-full border-2 border-blue-600 px-6 py-2.5 font-semibold text-blue-700 hover:bg-blue-50"
                    >
                        Create Your First Invoice
                    </Link>
                </div>
            )}

            {tab !== "archive" && hasAnyInvoices && rows.length === 0 && (
                <div className="py-12 text-center text-slate-600">
                    {activeFilters > 0 ? (
                        <>
                            No invoices {tab === "all" ? "" : `on ${tabName(tab)} `}match these filters.{" "}
                            {tab !== "all" && filtered.length > 0 ? (
                                <button type="button" onClick={() => pickTab("all")} className="font-medium text-blue-700 hover:underline">
                                    Show {filtered.length} {filtered.length === 1 ? "match" : "matches"} in All invoices
                                </button>
                            ) : (
                                <button type="button" onClick={clearFilters} className="font-medium text-blue-700 hover:underline">
                                    Clear Filters
                                </button>
                            )}
                        </>
                    ) : tab === "restored" ? (
                        "Nothing restored yet. Invoices you restore from the Archive show here (and in their usual tab)."
                    ) : tab === "unpaid" ? (
                        "Nothing unpaid. Every sent invoice has been paid."
                    ) : tab === "ai" ? (
                        "No AI invoices are waiting for approval."
                    ) : tab === "all" ? (
                        "No invoices yet."
                    ) : (
                        "No draft invoices."
                    )}
                </div>
            )}

            {tab !== "archive" && rows.length > 0 && (
                <div className="overflow-x-auto rounded-2xl border border-slate-200/80 bg-white px-5 shadow-sm">
                    <table className="w-full min-w-[760px] text-sm">
                        <thead>
                            <tr className="border-b border-slate-200 text-left text-xs tracking-wide text-slate-500 uppercase">
                                <th className="py-3 pr-3 font-semibold">Status</th>
                                {tab === "unpaid" && <th className="py-3 pr-3 font-semibold">Due</th>}
                                <th className="py-3 pr-3 font-semibold">Date</th>
                                <th className="py-3 pr-3 font-semibold">Number</th>
                                <th className="py-3 pr-3 font-semibold">Customer</th>
                                {tab !== "unpaid" && <th className="py-3 pr-3 text-right font-semibold">Total</th>}
                                {tab !== "draft" && tab !== "ai" && <th className="py-3 pr-3 text-right font-semibold">Amount Due</th>}
                                {tab === "restored" && <th className="py-3 pr-3 font-semibold">Restored</th>}
                                <th className="py-3 text-right font-semibold">Actions</th>
                            </tr>
                        </thead>
                        <tbody>
                            {rows.map((inv) => {
                                const shown = displayStatus(inv, today)
                                const due = relativeDue(inv.due_date, today)
                                return (
                                    <tr
                                        key={inv.id}
                                        onClick={() => navigate(`/sales/invoices/${inv.id}`)}
                                        className="cursor-pointer border-b border-slate-200 hover:bg-slate-50"
                                    >
                                        <td className="py-3.5 pr-3">
                                            {isAwaitingApproval(inv) ? (
                                                <span className="inline-flex items-center rounded-full bg-blue-100 px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap text-blue-800">
                                                    To Approve
                                                </span>
                                            ) : (
                                                <StatusBadge status={shown} />
                                            )}
                                        </td>
                                        {tab === "unpaid" && (
                                            <td className={cn("py-3.5 pr-3", due.late ? "font-medium text-red-700" : "text-slate-700")}>
                                                {due.text}
                                            </td>
                                        )}
                                        <td className="py-3.5 pr-3 text-slate-700">{formatDate(inv.issue_date)}</td>
                                        <td className="py-3.5 pr-3 font-semibold text-slate-900">
                                            {inv.invoice_number}
                                        </td>
                                        <td className="max-w-60 py-3 pr-3 text-slate-900">
                                            <span className="flex items-center gap-2.5">
                                                <Avatar name={customerName(inv.customer_id)} className="size-8 text-[11px]" />
                                                <span className="truncate font-medium">{customerName(inv.customer_id)}</span>
                                            </span>
                                        </td>
                                        {tab !== "unpaid" && (
                                            <td className="py-3.5 pr-3 text-right tabular-nums">{formatCurrency(inv.total, inv.currency ?? "INR")}</td>
                                        )}
                                        {tab !== "draft" && tab !== "ai" && (
                                            <td className="py-3.5 pr-3 text-right font-medium tabular-nums">{formatCurrency(inv.amount_due, inv.currency ?? "INR")}</td>
                                        )}
                                        {tab === "restored" && (
                                            <td className="py-3.5 pr-3 whitespace-nowrap text-slate-700">
                                                {inv.restored_at ? formatDate(inv.restored_at) : ""}
                                            </td>
                                        )}
                                        <td className="py-2 text-right" onClick={(e) => e.stopPropagation()}>
                                            <RowActions
                                                invoice={inv}
                                                onView={() => navigate(`/sales/invoices/${inv.id}`)}
                                                onRecordPayment={() => navigate(`/sales/invoices/${inv.id}?pay=1`)}
                                                onPdf={() => downloadPdf(inv)}
                                                onDuplicate={() => duplicate.mutate(inv.id)}
                                                onDelete={() => setTimeout(() => setToArchive(inv), 0)}
                                                onVoid={() => setTimeout(() => setToVoid(inv), 0)}
                                            />
                                        </td>
                                    </tr>
                                )
                            })}
                        </tbody>
                    </table>
                </div>
            )}

            <ConfirmDialog
                open={!!toArchive}
                onOpenChange={(o) => !o && setToArchive(null)}
                icon={<Archive />}
                title="Move To Archive?"
                cancelLabel="Keep Invoice"
                confirmLabel="Move To Archive"
                onConfirm={() => toArchive && remove.mutate(toArchive.id)}
            >
                {toArchive && (
                    <InvoiceSummaryCard
                        number={toArchive.invoice_number}
                        customer={customerName(toArchive.customer_id)}
                        amount={formatCurrency(toArchive.total, toArchive.currency ?? "INR")}
                        sub={`${statusText(displayStatus(toArchive, today))} · ${formatDate(toArchive.issue_date)}`}
                    />
                )}
                <ConfirmNote>
                    It won't count in totals or reminders. Restore it anytime from <b>Archive</b>.
                </ConfirmNote>
            </ConfirmDialog>

            <VoidInvoiceDialog
                base={`/api/businesses/${business.id}`}
                target={
                    toVoid && {
                        id: toVoid.id,
                        invoice_number: toVoid.invoice_number,
                        customer: customerName(toVoid.customer_id),
                        amount: formatCurrency(toVoid.total, toVoid.currency ?? "INR"),
                        sub: `${statusText(displayStatus(toVoid, today))} · ${formatDate(toVoid.issue_date)}`,
                    }
                }
                onOpenChange={(o) => !o && setToVoid(null)}
                onVoided={refresh}
            />
        </div>
    )
}

function statusText(s: string): string {
    const t = s.replace(/_/g, " ")
    return t.charAt(0).toUpperCase() + t.slice(1)
}

// ---------------------------------------------------------------------------
// Pieces
// ---------------------------------------------------------------------------

function SummaryStrip({
    summary,
    loading,
    updatedAt,
    onRefresh,
    refreshing,
}: {
    summary?: Summary
    loading: boolean
    updatedAt: number
    onRefresh: () => void
    refreshing: boolean
}) {
    const money = (v?: string) => {
        if (loading || !summary) return <span className="text-slate-300">—</span>
        return (
            <>
                {formatCurrency(v ?? "0", summary.currency)}
                <span className="ml-1 text-sm font-normal text-slate-600">{summary.currency}</span>
            </>
        )
    }
    const count = (n: number) => `${n} invoice${n === 1 ? "" : "s"}`
    return (
        <section>
            <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
                <StatCard icon={<TriangleAlert />} tone="red" label="Overdue" value={money(summary?.overdue)} hint={summary ? count(summary.overdue_count) : undefined} />
                <StatCard
                    icon={<IndianRupee />}
                    tone="blue"
                    label="Due in the next 30 days"
                    value={money(summary?.due_next_30_days)}
                    hint={summary ? count(summary.due_next_30_days_count) : undefined}
                />
                <StatCard
                    icon={<Clock />}
                    tone="amber"
                    label="Average time to get paid"
                    value={
                        loading || !summary ? (
                            <span className="text-slate-300">—</span>
                        ) : (
                            <>
                                {summary.average_days_to_pay ?? 0}
                                <span className="ml-1 text-sm font-normal text-slate-600">days</span>
                            </>
                        )
                    }
                    hint="Invoices paid in the last 12 months"
                />
                <StatCard
                    icon={<Wallet />}
                    tone="slate"
                    label="Upcoming payout"
                    title="Payouts appear here once online payments are turned on."
                    value={<span className="cursor-help border-b-2 border-dotted border-slate-400">None</span>}
                    hint="Online payments coming soon"
                />
            </div>
            <div className="mt-4 flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
                <div className="flex items-center gap-2 text-sm text-slate-600">
                    Last updated {updatedAt ? timeAgo(updatedAt) : "—"}.
                    <button type="button" onClick={onRefresh} aria-label="Refresh" className="text-blue-700 hover:text-blue-800">
                        <RefreshCw className={cn("size-4", refreshing && "animate-spin")} />
                    </button>
                </div>
                <div className="flex flex-wrap items-center gap-3 rounded-full bg-blue-50 px-4 py-2 text-sm text-slate-700">
                    <span className="flex gap-1">
                        {["UPI", "Cards", "Netbanking"].map((m) => (
                            <span key={m} className="rounded border border-slate-300 bg-white px-1.5 py-0.5 text-[11px] font-semibold text-slate-700">
                                {m}
                            </span>
                        ))}
                    </span>
                    Invoices get paid faster with online payments.
                    <span className="font-semibold text-blue-700" title="Online payments are coming soon">
                        Turn On Payments <span className="text-xs font-normal text-slate-500">(coming soon)</span>
                    </span>
                </div>
            </div>
        </section>
    )
}

function FilterSelect({
    value,
    onChange,
    allLabel,
    options,
}: {
    value: string
    onChange: (v: string) => void
    allLabel: string
    options: { value: string; label: string }[]
}) {
    return (
        <Select value={value} onValueChange={onChange}>
            <SelectTrigger
                className={cn("h-11! w-full border-slate-300 bg-white text-base", value === "all" && "text-slate-400 italic")}
            >
                <SelectValue />
            </SelectTrigger>
            <SelectContent position="popper">
                <SelectItem value="all">{allLabel}</SelectItem>
                {options.map((o) => (
                    <SelectItem key={o.value} value={o.value}>
                        {o.label}
                    </SelectItem>
                ))}
            </SelectContent>
        </Select>
    )
}

function DateField({
    value,
    onChange,
    placeholder,
    min,
    max,
}: {
    value: string
    onChange: (v: string) => void
    placeholder: string
    min?: string
    max?: string
}) {
    return (
        <label className="relative flex min-w-0 flex-1 items-center">
            {!value && (
                <span className="pointer-events-none absolute left-3 text-base text-slate-400 italic">{placeholder}</span>
            )}
            <Input
                type="date"
                value={value}
                min={min}
                max={max}
                aria-label={placeholder}
                onChange={(e) => onChange(e.target.value)}
                className={cn("h-full rounded-none border-0 bg-transparent px-3 shadow-none focus-visible:ring-0", !value && "text-transparent")}
            />
        </label>
    )
}

function TabButton({ active, onClick, label, count }: { active: boolean; onClick: () => void; label: string; count?: number }) {
    return (
        <button
            type="button"
            role="tab"
            aria-selected={active}
            onClick={onClick}
            className={cn(
                "flex shrink-0 items-center gap-2 rounded-lg px-3 py-2 text-sm whitespace-nowrap transition-colors sm:px-4",
                active ? "bg-white font-semibold text-slate-900 shadow-sm" : "font-medium text-slate-600 hover:bg-white/60 hover:text-slate-900"
            )}
        >
            {label}
            {count !== undefined && (
                <span
                    className={cn(
                        "flex min-w-6 items-center justify-center rounded-full px-1.5 text-xs font-semibold",
                        active ? "bg-blue-100 text-blue-800" : "bg-slate-300/60 text-slate-700"
                    )}
                >
                    {count}
                </span>
            )}
        </button>
    )
}

function RowActions({
    invoice,
    onView,
    onRecordPayment,
    onPdf,
    onDuplicate,
    onDelete,
    onVoid,
}: {
    invoice: Invoice
    onView: () => void
    onRecordPayment: () => void
    onPdf: () => void
    onDuplicate: () => void
    onDelete: () => void
    onVoid: () => void
}) {
    const unpaid = isUnpaid(invoice)
    const isDraft = invoice.status === "draft"
    // Only a draft is deleted; a sent invoice with nothing paid is voided (kept for the records).
    const canDelete = isDraft
    const voidable = canVoid(invoice)
    const primary = unpaid
        ? { label: "Record A Payment", run: onRecordPayment }
        : { label: isDraft ? "Review" : "View", run: onView }

    return (
        <div className="inline-flex overflow-hidden rounded-full border border-blue-600 text-sm font-medium text-blue-700">
            <button type="button" onClick={primary.run} className="px-4 py-1.5 whitespace-nowrap hover:bg-blue-50">
                {primary.label}
            </button>
            <DropdownMenu>
                <DropdownMenuTrigger asChild>
                    <button type="button" aria-label="More Actions" className="border-l border-blue-600 px-2 hover:bg-blue-50">
                        <ChevronDown className="size-4" />
                    </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-48">
                    <DropdownMenuItem onSelect={onView}>View</DropdownMenuItem>
                    {unpaid && <DropdownMenuItem onSelect={onRecordPayment}>Record A Payment</DropdownMenuItem>}
                    <DropdownMenuItem onSelect={onPdf}>Download PDF</DropdownMenuItem>
                    <DropdownMenuItem onSelect={onDuplicate}>Duplicate</DropdownMenuItem>
                    {canDelete && (
                        <>
                            <DropdownMenuSeparator />
                            <DropdownMenuItem onSelect={onDelete} className="text-red-600 focus:text-red-700">
                                Delete
                            </DropdownMenuItem>
                        </>
                    )}
                    {voidable && (
                        <>
                            <DropdownMenuSeparator />
                            <DropdownMenuItem onSelect={onVoid} className="text-red-600 focus:text-red-700">
                                Void Invoice
                            </DropdownMenuItem>
                        </>
                    )}
                </DropdownMenuContent>
            </DropdownMenu>
        </div>
    )
}
