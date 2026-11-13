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
import { ArchiveRestore, FileText, Plus } from "lucide-react"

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
    const shown = all.filter((c) => showArchived || !c.archived_at)

    return (
        <div>
            <div className="flex items-center justify-between mb-6">
                <h1 className="text-3xl font-serif">Customers</h1>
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
                    <Button onClick={() => setDialogOpen(true)}>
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

            {isLoading && <p className="text-slate-500">Loading customers...</p>}
            {isError && <p className="text-red-500">Failed to load customers.</p>}

            {customers && shown.length === 0 && (
                <p className="text-slate-500">
                    {archivedCount > 0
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
                                    <Link
                                        to={`/sales/customers/${customer.id}`}
                                        className={customer.archived_at ? "text-slate-500 hover:underline" : "text-blue-700 hover:underline"}
                                        onClick={(e) => e.stopPropagation()}
                                    >
                                        {customer.name}
                                    </Link>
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
