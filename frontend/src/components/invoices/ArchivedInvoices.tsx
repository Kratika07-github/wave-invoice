import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Bot, LoaderCircle, RotateCcw, Trash2 } from "lucide-react"
import { apiGet, apiSend } from "@/lib/api"
import { formatDate } from "@/lib/format"
import { formatCurrency } from "@/lib/currency"
import { StatusBadge } from "@/components/StatusBadge"

export type ArchivedInvoice = {
    id: string
    invoice_number: string
    status: string
    customer_name: string
    issue_date: string
    total: string
    currency: string
    deleted_at: string
    made_by_ai: boolean
}

export const archivedKey = (businessId?: string) => ["invoices-archived", businessId]

export function useArchivedInvoices(businessId?: string) {
    return useQuery({
        queryKey: archivedKey(businessId),
        queryFn: () => apiGet<ArchivedInvoice[]>(`/api/businesses/${businessId}/invoices/archived`),
        enabled: !!businessId,
    })
}

/** Deleted invoices: restore them, or delete them for good. */
export function ArchivedInvoices({ businessId }: { businessId: string }) {
    const queryClient = useQueryClient()
    const archived = useArchivedInvoices(businessId)
    const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)
    const [busy, setBusy] = useState<string | null>(null)

    const refresh = () => {
        for (const key of ["invoices", "invoice-summary", "invoices-archived", "dashboard", "ai-pending", "ai-billing"]) {
            queryClient.invalidateQueries({ queryKey: [key] })
        }
    }
    const restore = useMutation({
        mutationFn: (inv: ArchivedInvoice) => apiSend("POST", `/api/businesses/${businessId}/invoices/${inv.id}/restore`),
        onMutate: (inv) => setBusy(inv.id),
        onSuccess: (_d, inv) => {
            setMessage({ ok: true, text: `${inv.invoice_number} is back in your invoices.` })
            refresh()
        },
        onError: (e) => setMessage({ ok: false, text: (e as Error).message }),
        onSettled: () => setBusy(null),
    })
    const purge = useMutation({
        mutationFn: (inv: ArchivedInvoice) => apiSend("DELETE", `/api/businesses/${businessId}/invoices/${inv.id}/permanent`),
        onMutate: (inv) => setBusy(inv.id),
        onSuccess: (_d, inv) => {
            setMessage({ ok: true, text: `${inv.invoice_number} was deleted permanently.` })
            refresh()
        },
        onError: (e) => setMessage({ ok: false, text: (e as Error).message }),
        onSettled: () => setBusy(null),
    })

    if (archived.isLoading) return <div className="h-48 animate-pulse rounded-lg bg-slate-100" />
    if (archived.isError) return <p className="text-center text-red-600">Failed to load the archive.</p>
    const rows = archived.data ?? []

    return (
        <div>
            <p className="mb-4 text-sm text-slate-600">
                Deleted invoices stay here until you restore them or delete them permanently. They aren't counted in totals, reports or
                reminders while they're here.
            </p>
            {message && (
                <p className={message.ok ? "mb-4 text-sm text-green-700" : "mb-4 text-sm text-red-700"} role="status">
                    {message.text}
                </p>
            )}
            {rows.length === 0 ? (
                <div className="py-12 text-center text-slate-600">The archive is empty.</div>
            ) : (
                <div className="overflow-x-auto">
                    <table className="w-full min-w-[900px] text-sm">
                        <thead>
                            <tr className="border-b-2 border-slate-200 text-left text-slate-700">
                                <th className="py-3 pr-3 font-semibold">Status</th>
                                <th className="py-3 pr-3 font-semibold">Date</th>
                                <th className="py-3 pr-3 font-semibold">Number</th>
                                <th className="py-3 pr-3 font-semibold">Customer</th>
                                <th className="py-3 pr-3 text-right font-semibold">Total</th>
                                <th className="py-3 pr-3 font-semibold">Deleted</th>
                                <th className="py-3 text-right font-semibold">Actions</th>
                            </tr>
                        </thead>
                        <tbody>
                            {rows.map((inv) => (
                                <tr key={inv.id} className="border-b border-slate-200">
                                    <td className="py-3.5 pr-3">
                                        <StatusBadge status={inv.status} />
                                    </td>
                                    <td className="py-3.5 pr-3 whitespace-nowrap text-slate-700">{formatDate(inv.issue_date)}</td>
                                    <td className="py-3.5 pr-3 font-medium whitespace-nowrap text-slate-900">
                                        <span className="inline-flex items-center gap-1.5">
                                            {inv.invoice_number}
                                            {inv.made_by_ai && <Bot className="size-4 text-blue-700" aria-label="Made by AI" />}
                                        </span>
                                    </td>
                                    <td className="max-w-56 truncate py-3.5 pr-3 text-slate-900">{inv.customer_name}</td>
                                    <td className="py-3.5 pr-3 text-right whitespace-nowrap tabular-nums">{formatCurrency(inv.total, inv.currency)}</td>
                                    <td className="py-3.5 pr-3 whitespace-nowrap text-slate-700">{formatDate(inv.deleted_at.slice(0, 10))}</td>
                                    <td className="py-2 text-right">
                                        <div className="inline-flex items-center gap-2">
                                            <button
                                                type="button"
                                                disabled={busy === inv.id}
                                                onClick={() => {
                                                    setMessage(null)
                                                    restore.mutate(inv)
                                                }}
                                                className="inline-flex items-center gap-1 rounded-full border whitespace-nowrap border-blue-600 px-3 py-1 font-semibold text-blue-700 hover:bg-blue-50 disabled:opacity-50"
                                            >
                                                {busy === inv.id && restore.isPending ? (
                                                    <LoaderCircle className="size-4 animate-spin" />
                                                ) : (
                                                    <RotateCcw className="size-4" />
                                                )}
                                                Restore
                                            </button>
                                            <button
                                                type="button"
                                                disabled={busy === inv.id}
                                                onClick={() => {
                                                    setMessage(null)
                                                    if (
                                                        window.confirm(
                                                            `Delete ${inv.invoice_number} permanently? It can't be restored after this.`
                                                        )
                                                    ) {
                                                        purge.mutate(inv)
                                                    }
                                                }}
                                                className="inline-flex items-center gap-1 rounded-full border whitespace-nowrap border-red-300 px-3 py-1 font-semibold text-red-700 hover:bg-red-50 disabled:opacity-50"
                                            >
                                                {busy === inv.id && purge.isPending ? (
                                                    <LoaderCircle className="size-4 animate-spin" />
                                                ) : (
                                                    <Trash2 className="size-4" />
                                                )}
                                                Delete permanently
                                            </button>
                                        </div>
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
        </div>
    )
}
