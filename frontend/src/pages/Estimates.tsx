import { useMemo, useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ChevronDown, Search } from "lucide-react"
import { apiDownload, apiGet, apiSend } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { formatCurrency } from "@/lib/currency"
import { estimateDisplayStatus, type EstimateFull } from "@/lib/estimate-types"
import { formatDate } from "@/lib/format"
import type { CustomerLite } from "@/lib/invoice-types"
import { cn } from "@/lib/utils"
import { StatusBadge } from "@/components/StatusBadge"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuSeparator,
    DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

type Tab = "active" | "draft" | "all"

const STATUS_OPTIONS = [
    { value: "draft", label: "Draft" },
    { value: "sent", label: "Sent" },
    { value: "accepted", label: "Accepted" },
    { value: "declined", label: "Declined" },
    { value: "expired", label: "Expired" },
    { value: "converted", label: "Converted" },
]

// Active = waiting on the customer or accepted but not yet invoiced.
const isActive = (s: string) => s === "sent" || s === "accepted"

export default function Estimates() {
    const { business } = useBusiness()
    const navigate = useNavigate()
    const queryClient = useQueryClient()
    const base = business ? `/api/businesses/${business.id}` : ""

    const [tab, setTab] = useState<Tab>("active")
    const [customerId, setCustomerId] = useState("all")
    const [status, setStatus] = useState("all")
    const [from, setFrom] = useState("")
    const [to, setTo] = useState("")
    const [search, setSearch] = useState("")

    const estimatesQ = useQuery({
        queryKey: ["estimates", business?.id],
        queryFn: () => apiGet<EstimateFull[]>(`${base}/estimates`),
        enabled: !!business,
        staleTime: 0,
    })
    const customersQ = useQuery({
        queryKey: ["customers", business?.id],
        queryFn: () => apiGet<CustomerLite[]>(`${base}/customers`),
        enabled: !!business,
    })

    const customerName = useMemo(() => {
        const map = new Map((customersQ.data ?? []).map((c) => [c.id, c.company || c.name]))
        return (cid: string) => map.get(cid) ?? "—"
    }, [customersQ.data])

    const filtered = useMemo(() => {
        const q = search.trim().toLowerCase()
        return (estimatesQ.data ?? []).filter((e) => {
            if (customerId !== "all" && e.customer_id !== customerId) return false
            if (status !== "all" && estimateDisplayStatus(e) !== status) return false
            if (from && e.issue_date < from) return false
            if (to && e.issue_date > to) return false
            if (q && !e.estimate_number.toLowerCase().includes(q)) return false
            return true
        })
    }, [estimatesQ.data, customerId, status, from, to, search])

    const active = filtered.filter((e) => isActive(estimateDisplayStatus(e)))
    const drafts = filtered.filter((e) => estimateDisplayStatus(e) === "draft")
    const rows = (tab === "active" ? active : tab === "draft" ? drafts : filtered)
        .slice()
        .sort((a, b) => b.issue_date.localeCompare(a.issue_date) || b.estimate_number.localeCompare(a.estimate_number))
    const activeFilters = [customerId !== "all", status !== "all", !!from || !!to, !!search.trim()].filter(Boolean).length

    const refresh = () => {
        for (const key of ["estimates", "invoices", "invoice-summary"]) queryClient.invalidateQueries({ queryKey: [key] })
    }
    const onError = (e: unknown) => alert((e as Error).message)
    const convert = useMutation({
        mutationFn: (eid: string) => apiSend<EstimateFull>("POST", `${base}/estimates/${eid}/convert-to-invoice`),
        onSuccess: (est) => {
            refresh()
            if (est.converted_invoice_id) navigate(`/sales/invoices/${est.converted_invoice_id}`)
        },
        onError,
    })
    const duplicate = useMutation({
        mutationFn: (eid: string) => apiSend<EstimateFull>("POST", `${base}/estimates/${eid}/duplicate`),
        onSuccess: (copy) => {
            refresh()
            navigate(`/sales/estimates/${copy.id}/edit`)
        },
        onError,
    })
    const remove = useMutation({
        mutationFn: (eid: string) => apiSend("DELETE", `${base}/estimates/${eid}`),
        onSuccess: refresh,
        onError,
    })

    function clearFilters() {
        setCustomerId("all")
        setStatus("all")
        setFrom("")
        setTo("")
        setSearch("")
    }

    if (!business) return null
    const hasAny = (estimatesQ.data?.length ?? 0) > 0

    return (
        <div>
            <div className="mb-8 flex flex-wrap items-center justify-between gap-4">
                <h1 className="text-3xl font-bold tracking-tight text-slate-900">Estimates</h1>
                <Link to="/sales/estimates/new" className="rounded-full bg-blue-600 px-6 py-3 font-semibold text-white hover:bg-blue-700">
                    Create Estimate
                </Link>
            </div>

            <div className="mb-3 flex items-center gap-2 text-sm text-slate-700">
                <span className="flex size-7 items-center justify-center rounded-full border border-blue-300 bg-blue-50 text-xs font-semibold text-blue-800">
                    {activeFilters}
                </span>
                active filters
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
                    options={(customersQ.data ?? []).map((c) => ({ value: c.id, label: c.company || c.name }))}
                />
                <FilterSelect value={status} onChange={setStatus} allLabel="All Statuses" options={STATUS_OPTIONS} />
                <div className="flex h-11 overflow-hidden rounded-lg border border-slate-300 bg-white">
                    <Input type="date" aria-label="From" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} className="h-full rounded-none border-0" />
                    <div className="w-px bg-slate-300" />
                    <Input type="date" aria-label="To" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} className="h-full rounded-none border-0" />
                </div>
                <div className="flex h-11 overflow-hidden rounded-lg border border-slate-300 bg-white">
                    <input
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                        placeholder="Enter Estimate #"
                        aria-label="Search By Estimate Number"
                        className="min-w-0 flex-1 px-3 text-base outline-none placeholder:text-slate-400 placeholder:italic"
                    />
                    <span className="flex w-11 items-center justify-center bg-slate-100 text-slate-600">
                        <Search className="size-4" />
                    </span>
                </div>
            </div>

            <div className="relative my-8 flex justify-center">
                <div className="absolute inset-x-0 top-1/2 h-px bg-slate-200" />
                <div role="tablist" className="relative flex rounded-xl bg-blue-50 p-1">
                    <TabButton active={tab === "active"} onClick={() => setTab("active")} label="Active" count={active.length} />
                    <TabButton active={tab === "draft"} onClick={() => setTab("draft")} label="Draft" count={drafts.length} />
                    <TabButton active={tab === "all"} onClick={() => setTab("all")} label="All" />
                </div>
            </div>

            {estimatesQ.isLoading && <div className="h-48 animate-pulse rounded-lg bg-slate-100" />}
            {estimatesQ.isError && <p className="text-center text-red-600">Failed to load estimates.</p>}

            {estimatesQ.data && !hasAny && (
                <div className="flex flex-col items-center py-12 text-center">
                    <h2 className="mb-2 text-xl font-semibold text-slate-900">Win more work with estimates.</h2>
                    <p className="mb-6 text-slate-700">Send a quote, get it accepted, then turn it into an invoice in one click.</p>
                    <Link to="/sales/estimates/new" className="rounded-full border-2 border-blue-600 px-6 py-2.5 font-semibold text-blue-700 hover:bg-blue-50">
                        Create Your First Estimate
                    </Link>
                </div>
            )}
            {hasAny && rows.length === 0 && (
                <p className="py-12 text-center text-slate-600">
                    {activeFilters > 0 ? "No estimates match these filters." : tab === "active" ? "No active estimates." : "No draft estimates."}
                </p>
            )}

            {rows.length > 0 && (
                <div className="overflow-x-auto rounded-2xl border border-slate-200/80 bg-white px-5 shadow-sm">
                    <table className="w-full min-w-[720px] text-sm">
                        <thead>
                            <tr className="border-b border-slate-200 text-left text-xs tracking-wide text-slate-500 uppercase">
                                <th className="py-3 pr-3 font-semibold">Status</th>
                                <th className="py-3 pr-3 font-semibold">Date</th>
                                <th className="py-3 pr-3 font-semibold">Number</th>
                                <th className="py-3 pr-3 font-semibold">Customer</th>
                                <th className="py-3 pr-3 font-semibold">Valid Until</th>
                                <th className="py-3 pr-3 text-right font-semibold">Amount</th>
                                <th className="py-3 text-right font-semibold">Actions</th>
                            </tr>
                        </thead>
                        <tbody>
                            {rows.map((e) => {
                                const shown = estimateDisplayStatus(e)
                                const converted = shown === "converted"
                                return (
                                    <tr
                                        key={e.id}
                                        onClick={() => navigate(`/sales/estimates/${e.id}`)}
                                        className="cursor-pointer border-b border-slate-200 hover:bg-slate-50"
                                    >
                                        <td className="py-3.5 pr-3">
                                            <StatusBadge status={shown} />
                                        </td>
                                        <td className="py-3.5 pr-3 text-slate-700">{formatDate(e.issue_date)}</td>
                                        <td className="py-3.5 pr-3 font-medium text-slate-900">{e.estimate_number}</td>
                                        <td className="max-w-56 truncate py-3.5 pr-3">{customerName(e.customer_id)}</td>
                                        <td className={cn("py-3.5 pr-3", shown === "expired" ? "text-red-700" : "text-slate-700")}>
                                            {e.expiry_date ? formatDate(e.expiry_date) : "—"}
                                        </td>
                                        <td className="py-3.5 pr-3 text-right font-medium tabular-nums">{formatCurrency(e.total, e.currency)}</td>
                                        <td className="py-2 text-right" onClick={(ev) => ev.stopPropagation()}>
                                            <div className="inline-flex overflow-hidden rounded-full border border-blue-600 text-sm font-medium text-blue-700">
                                                <button
                                                    type="button"
                                                    onClick={() =>
                                                        converted ? navigate(`/sales/invoices/${e.converted_invoice_id}`) : convert.mutate(e.id)
                                                    }
                                                    className="px-4 py-1.5 whitespace-nowrap hover:bg-blue-50"
                                                >
                                                    {converted ? "View Invoice" : "Convert To Invoice"}
                                                </button>
                                                <DropdownMenu>
                                                    <DropdownMenuTrigger asChild>
                                                        <button type="button" aria-label="More Actions" className="border-l border-blue-600 px-2 hover:bg-blue-50">
                                                            <ChevronDown className="size-4" />
                                                        </button>
                                                    </DropdownMenuTrigger>
                                                    <DropdownMenuContent align="end" className="w-48">
                                                        <DropdownMenuItem onSelect={() => navigate(`/sales/estimates/${e.id}`)}>View</DropdownMenuItem>
                                                        {!converted && (
                                                            <DropdownMenuItem onSelect={() => navigate(`/sales/estimates/${e.id}/edit`)}>Edit</DropdownMenuItem>
                                                        )}
                                                        <DropdownMenuItem
                                                            onSelect={() =>
                                                                apiDownload(`${base}/estimates/${e.id}/pdf`, undefined, `${e.estimate_number}.pdf`).catch(onError)
                                                            }
                                                        >
                                                            Download PDF
                                                        </DropdownMenuItem>
                                                        <DropdownMenuItem onSelect={() => duplicate.mutate(e.id)}>Duplicate</DropdownMenuItem>
                                                        {!converted && (
                                                            <>
                                                                <DropdownMenuSeparator />
                                                                <DropdownMenuItem
                                                                    className="text-red-600 focus:text-red-700"
                                                                    onSelect={() =>
                                                                        window.confirm(`Delete estimate ${e.estimate_number}?`) && remove.mutate(e.id)
                                                                    }
                                                                >
                                                                    Delete
                                                                </DropdownMenuItem>
                                                            </>
                                                        )}
                                                    </DropdownMenuContent>
                                                </DropdownMenu>
                                            </div>
                                        </td>
                                    </tr>
                                )
                            })}
                        </tbody>
                    </table>
                </div>
            )}
        </div>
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
            <SelectTrigger className={cn("h-11! w-full border-slate-300 bg-white text-base", value === "all" && "text-slate-400 italic")}>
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

function TabButton({ active, onClick, label, count }: { active: boolean; onClick: () => void; label: string; count?: number }) {
    return (
        <button
            type="button"
            role="tab"
            aria-selected={active}
            onClick={onClick}
            className={cn(
                "flex items-center gap-2 rounded-lg px-5 py-2 text-base transition-colors",
                active ? "bg-white font-semibold text-blue-950 shadow-sm" : "text-blue-900 hover:bg-blue-100"
            )}
        >
            {label}
            {count !== undefined && (
                <span className="flex min-w-6 items-center justify-center rounded-full border border-blue-900 px-1.5 text-xs font-semibold">{count}</span>
            )}
        </button>
    )
}
