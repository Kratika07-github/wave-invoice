import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "react-router-dom"
import { Bot, Eye, LoaderCircle, Lock, RotateCcw, Trash2 } from "lucide-react"
import { apiGet, apiSend } from "@/lib/api"
import { formatDate } from "@/lib/format"
import { formatCurrency } from "@/lib/currency"
import { StatusBadge } from "@/components/StatusBadge"
import { ConfirmDialog, ConfirmNote, InvoiceSummaryCard } from "@/components/ConfirmDialog"

export type ArchivedInvoice = {
    id: string
    invoice_number: string
    status: string
    customer_id: string
    customer_name: string
    issue_date: string
    total: string
    currency: string
    deleted_at: string
    made_by_ai: boolean
    // void: a sent invoice taken back, kept here for the records (no restore / delete)
    void_reason?: string | null
    void_reason_label?: string | null
    void_note?: string | null
    voided_at?: string | null
    voided_by?: string | null
}

export const archivedKey = (businessId?: string) => ["invoices-archived", businessId]

export function useArchivedInvoices(businessId?: string) {
    return useQuery({
        queryKey: archivedKey(businessId),
        queryFn: () => apiGet<ArchivedInvoice[]>(`/api/businesses/${businessId}/invoices/archived`),
        enabled: !!businessId,
    })
}

export type InvoiceFilters = { customerId: string; status: string; from: string; to: string; search: string }

const OPEN = ["sent", "viewed", "partially_paid", "overdue"]

/** Which tab a restored invoice shows up in (besides "Restored"). */
function whereItWent(inv: { status: string; fill_source?: { ai?: { awaiting_approval?: boolean } } | null }): string {
    if (inv.status === "draft") return inv.fill_source?.ai?.awaiting_approval ? "Draft (to approve)" : "Draft"
    if (OPEN.includes(inv.status)) return "Unpaid"
    return "All Invoices"
}

/** One date filled: only that day. Both filled: that range, both ends included (From after To matches nothing). */
export function dateRange(from: string, to: string): [string, string] {
    if (from && !to) return [from, from]
    if (to && !from) return [to, to]
    return [from, to]
}

export function matchesArchived(inv: ArchivedInvoice, f: InvoiceFilters): boolean {
    return matches(inv, f)
}

function matches(inv: ArchivedInvoice, f: InvoiceFilters): boolean {
    const [from, to] = dateRange(f.from, f.to)
    if (f.customerId !== "all" && inv.customer_id !== f.customerId) return false
    if (f.status !== "all" && inv.status !== f.status) return false
    if (from && inv.issue_date < from) return false
    if (to && inv.issue_date > to) return false
    const plain = (s: string) => s.toLowerCase().replace(/[\s,$₹#-]/g, "")
    const q = plain(f.search)
    if (q && ![inv.invoice_number, inv.customer_name, inv.total, String(Number(inv.total))].some((h) => plain(h).includes(q))) {
        return false
    }
    return true
}

/** Deleted drafts (restore them, or delete them for good) and void invoices (kept for the records). */
export function ArchivedInvoices({
    businessId,
    filters,
    onClearFilters,
}: {
    businessId: string
    filters?: InvoiceFilters
    onClearFilters?: () => void
}) {
    const queryClient = useQueryClient()
    const archived = useArchivedInvoices(businessId)
    const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)
    const [busy, setBusy] = useState<string | null>(null)
    const [toPurge, setToPurge] = useState<ArchivedInvoice | null>(null)

    const refresh = () => {
        for (const key of ["invoices", "invoice-summary", "invoices-archived", "dashboard", "ai-pending", "ai-billing"]) {
            queryClient.invalidateQueries({ queryKey: [key] })
        }
    }
    const restore = useMutation({
        mutationFn: (inv: ArchivedInvoice) =>
            apiSend<{ status: string; fill_source?: { ai?: { awaiting_approval?: boolean } } | null }>(
                "POST",
                `/api/businesses/${businessId}/invoices/${inv.id}/restore`
            ),
        onMutate: (inv) => setBusy(inv.id),
        onSuccess: (back, inv) => {
            setMessage({ ok: true, text: `${inv.invoice_number} is back: see the Restored tab, and ${whereItWent(back)}.` })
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
    const all = archived.data ?? []
    const rows = filters ? all.filter((inv) => matches(inv, filters)) : all

    return (
        <div>
            <p className="mb-4 text-sm text-slate-600">
                Deleted drafts and voided invoices. Drafts can be restored or deleted permanently. Voided invoices are kept here for your
                records with their numbers; they can't be restored or deleted. None of these count in totals, reports or reminders.
            </p>
            {message && (
                <p className={message.ok ? "mb-4 text-sm text-green-700" : "mb-4 text-sm text-red-700"} role="status">
                    {message.text}
                </p>
            )}
            {rows.length === 0 ? (
                <div className="py-12 text-center text-slate-600">
                    {all.length === 0 ? (
                        "The archive is empty."
                    ) : (
                        <>
                            No archived invoices match these filters.{" "}
                            {onClearFilters && (
                                <button type="button" onClick={onClearFilters} className="font-medium text-blue-700 hover:underline">
                                    Clear Filters
                                </button>
                            )}
                        </>
                    )}
                </div>
            ) : (
                <div className="overflow-x-auto rounded-2xl border border-slate-200/80 bg-white px-5 shadow-sm">
                    <table className="w-full min-w-[900px] text-sm">
                        <thead>
                            <tr className="border-b border-slate-200 text-left text-xs tracking-wide text-slate-500 uppercase">
                                <th className="py-3 pr-3 font-semibold">Status</th>
                                <th className="py-3 pr-3 font-semibold">Date</th>
                                <th className="py-3 pr-3 font-semibold">Number</th>
                                <th className="py-3 pr-3 font-semibold">Customer</th>
                                <th className="py-3 pr-3 text-right font-semibold">Total</th>
                                <th className="py-3 pr-3 font-semibold">Removed</th>
                                <th className="py-3 text-right font-semibold">Actions</th>
                            </tr>
                        </thead>
                        <tbody>
                            {rows.map((inv) => (
                                <tr key={inv.id} className="border-b border-slate-200 align-top">
                                    <td className="py-3.5 pr-3">
                                        <StatusBadge status={inv.status} />
                                    </td>
                                    <td className="py-3.5 pr-3 whitespace-nowrap text-slate-700">{formatDate(inv.issue_date)}</td>
                                    <td className="py-3.5 pr-3 font-medium whitespace-nowrap text-slate-900">
                                        <span className="inline-flex items-center gap-1.5">
                                            {inv.invoice_number}
                                            {inv.made_by_ai && <Bot className="size-4 text-blue-700" aria-label="Made By AI" />}
                                        </span>
                                    </td>
                                    <td className="max-w-72 py-3.5 pr-3 text-slate-900">
                                        <div className="truncate">{inv.customer_name}</div>
                                        {inv.status === "void" && (inv.void_reason_label || inv.void_note) && (
                                            <div className="mt-0.5 text-xs text-slate-500" title={inv.voided_by ? `Voided by ${inv.voided_by}` : undefined}>
                                                {[inv.void_reason_label, inv.void_note].filter(Boolean).join(": ")}
                                            </div>
                                        )}
                                    </td>
                                    <td className="py-3.5 pr-3 text-right whitespace-nowrap tabular-nums">{formatCurrency(inv.total, inv.currency)}</td>
                                    <td className="py-3.5 pr-3 whitespace-nowrap text-slate-700">
                                        {inv.status === "void" ? "Voided " : "Deleted "}
                                        {formatDate((inv.voided_at ?? inv.deleted_at).slice(0, 10))}
                                    </td>
                                    <td className="py-2 text-right">
                                        {inv.status === "void" ? (
                                            <div className="inline-flex items-center gap-3">
                                                <Link
                                                    to={`/sales/invoices/${inv.id}`}
                                                    className="inline-flex items-center gap-1 rounded-full border whitespace-nowrap border-blue-600 px-3 py-1 font-semibold text-blue-700 hover:bg-blue-50"
                                                >
                                                    <Eye className="size-4" />
                                                    View
                                                </Link>
                                                <span className="inline-flex items-center gap-1 text-xs whitespace-nowrap text-slate-500">
                                                    <Lock className="size-3.5" />
                                                    Kept for records
                                                </span>
                                            </div>
                                        ) : (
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
                                                    setToPurge(inv)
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
                                        )}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}

            <ConfirmDialog
                open={!!toPurge}
                onOpenChange={(o) => !o && setToPurge(null)}
                tone="red"
                icon={<Trash2 />}
                title="Delete Permanently?"
                confirmLabel="Delete Forever"
                onConfirm={() => toPurge && purge.mutate(toPurge)}
            >
                {toPurge && (
                    <InvoiceSummaryCard
                        number={toPurge.invoice_number}
                        customer={toPurge.customer_name}
                        amount={formatCurrency(toPurge.total, toPurge.currency)}
                        sub={`${toPurge.status.charAt(0).toUpperCase()}${toPurge.status.slice(1).replace(/_/g, " ")} · ${formatDate(toPurge.issue_date)}`}
                    />
                )}
                <ConfirmNote tone="red">⚠ This can't be undone. You won't be able to restore it.</ConfirmNote>
            </ConfirmDialog>
        </div>
    )
}
