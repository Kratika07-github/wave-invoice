import { useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Bot, Check, FileText, LoaderCircle, Pencil, TriangleAlert, X } from "lucide-react"
import { apiDownload, apiGet, apiSend } from "@/lib/api"
import { formatDate } from "@/lib/format"
import type { FillSnapshot } from "@/lib/invoice-fill"

// Shapes of backend/app/api/ai_billing.py (approval part)
type Source = { id: string; filename: string; doc_type: string; customer_id: string | null }

const INVALIDATE = ["invoices", "invoice-summary", "invoice-full", "ai-pending", "dashboard", "ai-billing", "invoices-archived"]

/** Only a draft can wait for approval (a cancelled AI draft is just cancelled). */
export function isAwaitingApproval(inv: { status: string; fill_source?: FillSnapshot | null }): boolean {
    return inv.status === "draft" && !!inv.fill_source?.ai?.awaiting_approval
}

/** Panel on an invoice made by AI billing: where it came from, approve / edit / reject. */
export function AiApprovalPanel({
    businessId,
    invoiceId,
    status,
    fill,
    reviewCount,
    onApproved,
}: {
    businessId: string
    invoiceId: string
    status: string
    fill: FillSnapshot | null | undefined
    reviewCount: number
    /** After approving: e.g. open "Send By Email" so it can go to the customer. */
    onApproved?: () => void
}) {
    const queryClient = useQueryClient()
    const navigate = useNavigate()
    const [error, setError] = useState<string | null>(null)
    const ai = fill?.ai
    const sourcesQ = useQuery({
        queryKey: ["ai-sources", invoiceId],
        queryFn: () => apiGet<Source[]>(`/api/businesses/${businessId}/ai-billing/invoices/${invoiceId}/sources`),
        enabled: !!ai,
    })
    const refresh = () => {
        for (const key of INVALIDATE) queryClient.invalidateQueries({ queryKey: [key] })
    }
    const approve = useMutation({
        // `seen`: the version on screen. If AI billing changed the invoice since, the
        // server refuses and the new version is loaded to check first.
        mutationFn: () =>
            apiSend("POST", `/api/businesses/${businessId}/ai-billing/approve`, {
                invoice_ids: [invoiceId],
                seen: fill?.filled_at ? { [invoiceId]: fill.filled_at } : undefined,
            }),
        onSuccess: () => {
            refresh()
            onApproved?.()
        },
        onError: (e) => {
            setError((e as Error).message)
            refresh()
        },
    })
    const reject = useMutation({
        mutationFn: () => apiSend("POST", `/api/businesses/${businessId}/ai-billing/reject`, { invoice_id: invoiceId }),
        onSuccess: () => {
            refresh()
            navigate("/sales/invoices")
        },
        onError: (e) => setError((e as Error).message),
    })
    if (!ai) return null

    const sources = sourcesQ.data ?? []
    const sourceChips = sources.length > 0 && (
        <span className="flex flex-wrap gap-1.5">
            {sources.map((s) => (
                <button
                    key={s.id}
                    type="button"
                    title="Download"
                    onClick={() => apiDownload(`/api/businesses/${businessId}/document-inbox/${s.id}/file`, undefined, s.filename).catch(() => undefined)}
                    className="inline-flex max-w-64 items-center gap-1 rounded-full border border-slate-300 bg-white px-2.5 py-0.5 text-xs text-slate-700 hover:border-blue-400 hover:text-blue-800"
                >
                    <FileText className="size-3 shrink-0" />
                    <span className="truncate">{s.filename}</span>
                </button>
            ))}
        </span>
    )

    if (!isAwaitingApproval({ status, fill_source: fill })) {
        return (
            <div className="mb-6 flex flex-wrap items-center gap-2 text-sm text-slate-600">
                <Bot className="size-4 text-slate-500" />
                Made by AI billing{ai.approved_at ? `, approved${ai.approved_by ? ` by ${ai.approved_by}` : ""} on ${formatDate(ai.approved_at.slice(0, 10))}` : ""}.
                {sourceChips}
            </div>
        )
    }

    return (
        <section className="mb-6 rounded-xl border border-blue-200 bg-blue-50 px-5 py-4">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                <div className="flex items-start gap-3">
                    <Bot className="mt-0.5 size-5 shrink-0 text-blue-700" />
                    <div className="flex flex-col gap-1.5">
                        <p className="font-semibold text-blue-950">Made by AI billing · awaiting your approval</p>
                        <p className="text-sm text-blue-900">Check it below. Approving it marks it as Sent.</p>
                        {(ai.history ?? []).map((h, i) => (
                            <p key={i} className="text-sm text-blue-900">
                                Updated by AI on {formatDate(h.at.slice(0, 10))}:{" "}
                                {[
                                    h.added.length ? `${h.added.join(", ")} added` : "",
                                    h.replaced.length ? `${h.replaced.join(", ")}'s newer timesheet used` : "",
                                ]
                                    .filter(Boolean)
                                    .join("; ") || "timesheets read again"}
                                .
                            </p>
                        ))}
                        {ai.note && (
                            <p className="inline-flex items-start gap-1 text-sm font-medium text-amber-800">
                                <TriangleAlert className="mt-0.5 size-3.5 shrink-0" /> {ai.note}
                            </p>
                        )}
                        {reviewCount > 0 && (
                            <p className="inline-flex items-center gap-1 text-sm font-medium text-amber-800">
                                <TriangleAlert className="size-3.5" /> {reviewCount} {reviewCount === 1 ? "detail needs" : "details need"} a check: open Edit to see{" "}
                                {reviewCount === 1 ? "it" : "them"}.
                            </p>
                        )}
                        {sources.length > 0 && <span className="text-xs font-semibold text-slate-500 uppercase">Made from</span>}
                        {sourceChips}
                    </div>
                </div>
                <div className="flex flex-wrap gap-2 sm:justify-end">
                    <button
                        type="button"
                        disabled={approve.isPending || reject.isPending}
                        onClick={() => {
                            const check =
                                reviewCount > 0
                                    ? `${reviewCount} ${reviewCount === 1 ? "detail is" : "details are"} still marked "Review it once". `
                                    : ""
                            if (!window.confirm(`${check}Approve this invoice? It will be marked as Sent, then you can email it to the customer.`)) return
                            approve.mutate()
                        }}
                        className="inline-flex items-center gap-1.5 rounded-full bg-blue-700 px-4 py-1.5 font-semibold text-white hover:bg-blue-800 disabled:bg-slate-300"
                    >
                        {approve.isPending ? <LoaderCircle className="size-4 animate-spin" /> : <Check className="size-4" />} Approve & send
                    </button>
                    <Link
                        to={`/sales/invoices/${invoiceId}/edit`}
                        className="inline-flex items-center gap-1.5 rounded-full border-2 border-blue-600 px-4 py-1 font-semibold text-blue-700 hover:bg-white"
                    >
                        <Pencil className="size-4" /> Edit
                    </Link>
                    <button
                        type="button"
                        disabled={approve.isPending || reject.isPending}
                        onClick={() => {
                            if (window.confirm("Reject this invoice? It moves to the Archive, where you can restore it or delete it permanently. AI billing won't make it again.")) reject.mutate()
                        }}
                        className="inline-flex items-center gap-1.5 rounded-full border-2 border-red-300 px-4 py-1 font-semibold text-red-700 hover:bg-red-50"
                    >
                        <X className="size-4" /> Reject
                    </button>
                </div>
            </div>
            {error && <p className="mt-2 text-sm text-red-700">{error}</p>}
        </section>
    )
}
