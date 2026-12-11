import { useEffect, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Link, useNavigate, useSearchParams } from "react-router-dom"
import { api, apiGet } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { Button } from "@/components/ui/button"
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from "@/components/ui/table"
import { NewCustomerDialog } from "@/components/customers/NewCustomerDialog"
import { useRestoreCustomer } from "@/components/customers/ArchiveCustomer"
import type { CustomerLite } from "@/lib/invoice-types"
import { ArchiveRestore, FileText, IndianRupee, Plus, Search, TriangleAlert, Users } from "lucide-react"
import { formatCurrency } from "@/lib/currency"
import { Avatar, StatCard } from "@/components/page-kit"

type OpenInvoice = { customer_id: string; status: string; amount_due: string; due_date: string; currency?: string | null }
const OPEN = ["sent", "viewed", "partially_paid", "overdue"]

export default function Customers() {
    const { business } = useBusiness()
    const [params, setParams] = useSearchParams()
    const [dialogOpen, setDialogOpenRaw] = useState(params.get("new") === "1") // ?new=1: from the search box
    const setDialogOpen = (o: boolean) => {
        setDialogOpenRaw(o)
        if (!o && params.get("new")) setParams({}, { replace: true })
    }
    const [showArchived, setShowArchived] = useState(params.get("archived") === "1") // ?archived=1: from the search box
    const newLink = params.get("new")
    useEffect(() => {
        if (newLink === "1") setDialogOpenRaw(true) // a link while already on this page (chat / search)
    }, [newLink])
    const archivedLink = params.get("archived")
    useEffect(() => {
        if (archivedLink === "1") setShowArchived(true)
    }, [archivedLink])
    const navigate = useNavigate()
    const restore = useRestoreCustomer(business?.id ?? "")

    const [search, setSearch] = useState("")
    // Same list (and cache) as the Invoices page: only read here, for "Owes you".
    const invoicesQ = useQuery({
        queryKey: ["invoices", business?.id],
        queryFn: async () => {
            const { data, error } = await api.GET("/api/businesses/{business_id}/invoices", {
                params: { path: { business_id: business!.id } },
            })
            if (error) throw new Error("Failed to load invoices")
            return data as unknown as OpenInvoice[]
        },
        enabled: !!business,
    })

    const countsQ = useQuery({
        queryKey: ["customer-document-counts", business?.id],
        queryFn: () => apiGet<Record<string, number>>(`/api/businesses/${business!.id}/customer-document-counts`),
        enabled: !!business,
    })

    const {
        data: customers,
        isLoading,
        isError,
    } = useQuery({
        queryKey: ["customers", business?.id],
        queryFn: async () => {
            const { data, error } = await api.GET(
                "/api/businesses/{business_id}/customers",
                { params: { path: { business_id: business!.id } } }
            )
            if (error) throw new Error("Failed to load customers")
            return data
        },
        enabled: !!business,
    })

    if (!business) return null
    const all: CustomerLite[] = customers ?? []
    const archivedCount = all.filter((c) => c.archived_at).length
    const term = search.trim().toLowerCase()
    const shown = all
        .filter((c) => showArchived || !c.archived_at)
        .filter((c) => !term || [c.name, c.company, c.email, c.phone].some((v) => (v ?? "").toLowerCase().includes(term)))
    // What each customer still owes (open invoices), per currency, and whether any of it is late.
    const today = new Date().toISOString().slice(0, 10)
    const owed = new Map<string, { byCur: Map<string, number>; late: boolean; open: number }>()
    for (const inv of invoicesQ.data ?? []) {
        if (!OPEN.includes(inv.status) || Number(inv.amount_due) <= 0) continue
        const o = owed.get(inv.customer_id) ?? { byCur: new Map(), late: false, open: 0 }
        const cur = inv.currency ?? business.currency
        o.byCur.set(cur, (o.byCur.get(cur) ?? 0) + Number(inv.amount_due))
        o.late ||= inv.status === "overdue" || inv.due_date < today
        o.open += 1
        owed.set(inv.customer_id, o)
    }
    const owedText = (id: string) => {
        const o = owed.get(id)
        if (!o) return null
        return [...o.byCur].map(([cur, v]) => formatCurrency(String(v.toFixed(2)), cur)).join(" + ")
    }
    const active = all.filter((c) => !c.archived_at)
    const owingCount = active.filter((c) => owed.has(c.id)).length
    const lateCount = active.filter((c) => owed.get(c.id)?.late).length

    return (
        <div>
            <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
                <div>
                    <h1 className="text-3xl font-bold tracking-tight text-slate-900">Customers</h1>
                    {customers && (
                        <p className="mt-1.5 text-sm text-slate-500">
                            {active.length} {active.length === 1 ? "customer" : "customers"}
                            {invoicesQ.data ? ` · ${owingCount} owe you money` : ""}
                        </p>
                    )}
                </div>
                <div className="flex flex-wrap items-center gap-4">
                    {customers && showArchived && archivedCount === 0 && <span className="text-sm text-slate-500">No archived customers</span>}
                    {archivedCount > 0 && (
                        <label className="flex cursor-pointer items-center gap-2 text-sm text-slate-700">
                            <input
                                type="checkbox"
                                className="size-4"
                                checked={showArchived}
                                onChange={(e) => setShowArchived(e.target.checked)}
                            />
                            Show archived ({archivedCount})
                        </label>
                    )}
                    <Button onClick={() => setDialogOpen(true)} className="h-11 rounded-xl px-5">
                        <Plus className="w-4 h-4 mr-1" />
                        New Customer
                    </Button>
                </div>
                <NewCustomerDialog
                    open={dialogOpen}
                    onOpenChange={setDialogOpen}
                    businessId={business.id}
                    onCreated={(id) => navigate(`/sales/customers/${id}`)}
                    onOpenExisting={(id) => navigate(`/sales/customers/${id}`)}
                />
            </div>

            {customers && active.length > 0 && (
                <div className="mb-5 grid grid-cols-1 gap-3.5 sm:grid-cols-3">
                    <StatCard icon={<Users />} tone="blue" label="Customers" value={active.length} hint={archivedCount ? `${archivedCount} archived` : "in your list"} />
                    <StatCard icon={<IndianRupee />} tone="green" label="Owe you money" value={invoicesQ.data ? owingCount : "—"} hint="with open invoices" />
                    <StatCard icon={<TriangleAlert />} tone={lateCount ? "red" : "slate"} label="Paying late" value={invoicesQ.data ? lateCount : "—"} hint="have an overdue invoice" />
                </div>
            )}

            {customers && all.length > 0 && (
                <label className="mb-4 flex h-11 max-w-sm items-center gap-2 rounded-xl border border-slate-300 bg-white px-3 focus-within:ring-2 focus-within:ring-blue-200">
                    <Search className="size-4 text-slate-400" />
                    <input
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                        placeholder="Search name, company, email…"
                        aria-label="Search customers"
                        className="min-w-0 flex-1 text-sm outline-none placeholder:text-slate-400"
                    />
                </label>
            )}

            {isLoading && <p className="text-slate-500">Loading customers...</p>}
            {isError && <p className="text-red-500">Failed to load customers.</p>}

            {customers && shown.length === 0 && (
                <p className="text-slate-500">
                    {term ? "No customer matches that search." : archivedCount > 0
                        ? "No customers in your list. Archived ones are hidden: tick “Show archived” to see them."
                        : "No customers yet. Add your first one to get started."}
                </p>
            )}

            {customers && shown.length > 0 && (
                <Table>
                    <TableHeader>
                        <TableRow>
                            <TableHead>Name</TableHead>
                            <TableHead>Company</TableHead>
                            <TableHead>Email</TableHead>
                            <TableHead>Phone</TableHead>
                            <TableHead className="text-right">Owes you</TableHead>
                            <TableHead>Documents</TableHead>
                            {showArchived && <TableHead />}
                        </TableRow>
                    </TableHeader>
                    <TableBody>
                        {shown.map((customer) => (
                            <TableRow
                                key={customer.id}
                                className={customer.archived_at ? "cursor-pointer bg-slate-50 text-slate-400" : "cursor-pointer"}
                                onClick={() => navigate(`/sales/customers/${customer.id}`)}
                            >
                                <TableCell className="font-medium">
                                    <span className="flex items-center gap-2.5">
                                        <Avatar name={customer.company || customer.name} className={customer.archived_at ? "size-8 text-[11px] opacity-50" : "size-8 text-[11px]"} />
                                        <Link
                                            to={`/sales/customers/${customer.id}`}
                                            className={customer.archived_at ? "text-slate-500 hover:underline" : "text-slate-900 hover:text-blue-700 hover:underline"}
                                            onClick={(e) => e.stopPropagation()}
                                        >
                                            {customer.name}
                                        </Link>
                                    </span>
                                </TableCell>
                                <TableCell>
                                    <span className="flex flex-wrap items-center gap-2">
                                        {customer.company ?? "—"}
                                        {customer.archived_at && (
                                            <span className="rounded-full bg-slate-200 px-2 py-0.5 text-xs font-semibold text-slate-600">Archived</span>
                                        )}
                                    </span>
                                </TableCell>
                                <TableCell>{customer.email ?? "—"}</TableCell>
                                <TableCell>{customer.phone ?? "—"}</TableCell>
                                <TableCell className="text-right whitespace-nowrap tabular-nums">
                                    {owedText(customer.id) ? (
                                        <span className={owed.get(customer.id)?.late ? "font-semibold text-red-700" : "font-semibold text-slate-900"}>
                                            {owedText(customer.id)}
                                            {owed.get(customer.id)?.late && (
                                                <span className="ml-2 rounded-full bg-red-100 px-2 py-0.5 text-[11px] font-semibold text-red-700">Overdue</span>
                                            )}
                                        </span>
                                    ) : (
                                        <span className="text-slate-400">—</span>
                                    )}
                                </TableCell>
                                <TableCell>
                                    <DocCount
                                        count={countsQ.data?.[customer.id] ?? 0}
                                        to={`/sales/customers/${customer.id}?tab=documents`}
                                    />
                                </TableCell>
                                {showArchived && (
                                    <TableCell className="text-right">
                                        {customer.archived_at && (
                                            <button
                                                type="button"
                                                disabled={restore.isPending}
                                                onClick={(e: { stopPropagation: () => void }) => {
                                                    e.stopPropagation()
                                                    restore.mutate(customer.id)
                                                }}
                                                className="inline-flex items-center gap-1 font-semibold text-blue-700 hover:underline disabled:opacity-50"
                                            >
                                                <ArchiveRestore className="size-4" /> Restore
                                            </button>
                                        )}
                                    </TableCell>
                                )}
                            </TableRow>
                        ))}
                    </TableBody>
                </Table>
            )}
        </div>
    )
}

function DocCount({ count, to }: { count: number; to: string }) {
    if (!count) return <span className="text-slate-400">—</span>
    return (
        <Link
            to={to}
            onClick={(e) => e.stopPropagation()}
            className="inline-flex items-center gap-1.5 text-slate-700 hover:text-blue-700 hover:underline"
        >
            <FileText className="size-4" />
            {count} {count === 1 ? "file" : "files"}
        </Link>
    )
}
