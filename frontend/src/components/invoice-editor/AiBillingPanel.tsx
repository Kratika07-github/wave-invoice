import { useState } from "react"
import { Link } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { CircleCheck, LoaderCircle, RefreshCw, Sparkles, TriangleAlert } from "lucide-react"
import { apiGet, apiSend } from "@/lib/api"
import { formatCurrency } from "@/lib/currency"
import { cn } from "@/lib/utils"

// ---------------------------------------------------------------------------
// Shapes of backend/app/api/ai_billing.py
// ---------------------------------------------------------------------------

type Created = {
    invoice_id: string
    number: string
    title: string
    total: string
    currency: string
    review_count: number
    updated?: boolean // timesheets added to a combined invoice still waiting for approval
    added?: string[]
    replaced?: string[]
    note?: string
}
type Item = { doc_id: string; filename: string; customer: string | null; reason: string; code?: string }
type Run = {
    id: string
    trigger: string
    status: "running" | "done" | "failed"
    error: string | null
    created: Created[]
    attention: Item[]
    skipped: Item[]
    started_at: string | null
    finished_at: string | null
}
type Status = { enabled: boolean; running: boolean; timesheets_reading: number; last_run: Run | null }

const FIX_LINK: Record<string, { to: string; label: string }> = {
    no_customer: { to: "/sales/bill-from-timesheets", label: "Pick The Customer" },
    no_rate: { to: "/sales/documents", label: "Open Documents" },
    not_created: { to: "/sales/documents", label: "Open Documents" },
    maybe_billed: { to: "/sales/invoices", label: "Open Invoices" },
}

function when(iso: string | null): string {
    if (!iso) return ""
    const d = new Date(iso)
    return d.toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })
}

export function AiBillingPanel({ businessId }: { businessId: string }) {
    const queryClient = useQueryClient()
    const base = `/api/businesses/${businessId}/ai-billing`
    const [error, setError] = useState<string | null>(null)
    const [showSkipped, setShowSkipped] = useState(false)
    const q = useQuery({
        queryKey: ["ai-billing", businessId],
        queryFn: () => apiGet<Status>(base),
        refetchInterval: (query) => {
            const s = query.state.data
            return s && (s.running || s.timesheets_reading > 0 || s.last_run?.status === "running") ? 2000 : false
        },
    })
    const s = q.data

    const afterChange = (res: Status) => {
        setError(null)
        queryClient.setQueryData(["ai-billing", businessId], res)
        for (const key of ["invoices", "invoice-summary", "dashboard", "invoice-next-number"]) queryClient.invalidateQueries({ queryKey: [key] })
    }
    const toggle = useMutation({
        mutationFn: (enabled: boolean) => apiSend<Status>("POST", `${base}/switch`, { enabled }),
        onSuccess: afterChange,
        onError: (e) => setError((e as Error).message),
    })
    const runNow = useMutation({
        mutationFn: () => apiSend<Status>("POST", `${base}/run`),
        onSuccess: afterChange,
        onError: (e) => setError((e as Error).message),
    })

    if (q.isLoading || !s) return <section className="mb-8 h-40 animate-pulse rounded-xl bg-slate-100" />

    const run = s.last_run
    const busy = s.running || run?.status === "running"

    return (
        <section className="mb-8 rounded-xl border border-blue-100 bg-blue-50/40 p-5">
            <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="max-w-2xl">
                    <h2 className="flex items-center gap-2 text-lg font-semibold text-slate-900">
                        <Sparkles className="size-5 text-blue-700" /> AI Billing
                    </h2>
                    <p className="mt-1 text-sm text-slate-600">
                        When it's on, timesheets uploaded on{" "}
                        <Link to="/sales/bill-from-timesheets" className="font-semibold text-blue-700 hover:underline">
                            Bill From Timesheets
                        </Link>{" "}
                        become draft invoices by themselves, using each customer's MSA / SOW / PO from{" "}
                        <Link to="/sales/documents" className="font-semibold text-blue-700 hover:underline">
                            Documents
                        </Link>
                        . Nothing is sent: every invoice waits for your approval.
                    </p>
                </div>
                <label className="flex cursor-pointer items-center gap-3">
                    <span className="text-sm font-semibold text-slate-800">{s.enabled ? "On" : "Off"}</span>
                    <button
                        type="button"
                        role="switch"
                        aria-checked={s.enabled}
                        aria-label="AI Billing"
                        disabled={toggle.isPending}
                        onClick={() => toggle.mutate(!s.enabled)}
                        className={cn(
                            "relative inline-flex h-7 w-12 shrink-0 items-center rounded-full transition-colors disabled:opacity-60",
                            s.enabled ? "bg-blue-700" : "bg-slate-300"
                        )}
                    >
                        <span className={cn("inline-block size-5 rounded-full bg-white shadow transition-transform", s.enabled ? "translate-x-6" : "translate-x-1")} />
                    </button>
                </label>
            </div>

            {error && <p className="mt-3 text-sm text-red-700">{error}</p>}

            <div className="mt-4 flex flex-wrap items-center gap-3 text-sm text-slate-600">
                {busy ? (
                    <span className="inline-flex items-center gap-1.5 font-medium text-blue-800">
                        <LoaderCircle className="size-4 animate-spin" /> Creating invoices…
                    </span>
                ) : s.timesheets_reading > 0 ? (
                    <span className="inline-flex items-center gap-1.5 font-medium text-blue-800">
                        <LoaderCircle className="size-4 animate-spin" /> Reading {s.timesheets_reading}{" "}
                        {s.timesheets_reading === 1 ? "timesheet" : "timesheets"}…
                    </span>
                ) : run ? (
                    <span>Last Run {when(run.finished_at ?? run.started_at)}</span>
                ) : (
                    <span>{s.enabled ? "No run yet." : "Switch it on to start."}</span>
                )}
                {s.enabled && !busy && (
                    <button
                        type="button"
                        onClick={() => runNow.mutate()}
                        disabled={runNow.isPending}
                        className="inline-flex items-center gap-1 font-semibold text-blue-700 hover:underline disabled:opacity-60"
                    >
                        <RefreshCw className="size-3.5" /> Run Now
                    </button>
                )}
            </div>

            {run && run.status === "failed" && (
                <p className="mt-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">The last run stopped: {run.error}</p>
            )}

            {run && run.status === "done" && (
                <div className="mt-4 flex flex-col gap-4">
                    <div className="rounded-lg border border-slate-200 bg-white">
                        <p className="flex items-center gap-2 border-b border-slate-100 px-4 py-3 font-semibold text-slate-900">
                            <CircleCheck className="size-4 text-green-700" />
                            {(() => {
                                const made = run.created.filter((c) => !c.updated).length
                                const changed = run.created.length - made
                                if (run.created.length === 0) return "No new invoices this time"
                                const parts = []
                                if (made) parts.push(`${made} ${made === 1 ? "invoice" : "invoices"} created`)
                                if (changed) parts.push(`${changed} updated`)
                                return `${parts.join(", ")}, awaiting your approval`
                            })()}
                        </p>
                        {run.created.length > 0 && (
                            <ul className="divide-y divide-slate-100">
                                {run.created.map((c) => (
                                    <li key={c.invoice_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3 text-sm">
                                        <Link to={`/sales/invoices/${c.invoice_id}`} className="w-24 font-semibold text-blue-700 hover:underline">
                                            {c.number}
                                        </Link>
                                        <span className="order-last w-full text-slate-700 sm:order-none sm:w-auto sm:min-w-0 sm:flex-1 sm:truncate">
                                            {c.title}
                                            {c.updated && (
                                                <span className="ml-2 text-xs font-semibold text-blue-800">
                                                    updated
                                                    {c.added?.length ? ` · ${c.added.join(", ")} added` : ""}
                                                    {c.replaced?.length ? ` · ${c.replaced.join(", ")} replaced` : ""}
                                                </span>
                                            )}
                                            {c.note && <span className="block text-xs text-amber-800">{c.note}</span>}
                                        </span>
                                        <span className="ml-auto tabular-nums sm:ml-0">{formatCurrency(c.total, c.currency)}</span>
                                        {c.review_count > 0 && (
                                            <Link
                                                to={`/sales/invoices/${c.invoice_id}/edit`}
                                                className="inline-flex items-center gap-1 font-semibold text-amber-700 hover:underline"
                                            >
                                                <TriangleAlert className="size-3.5" /> {c.review_count} to check
                                            </Link>
                                        )}
                                    </li>
                                ))}
                            </ul>
                        )}
                    </div>

                    {run.attention.length > 0 && (
                        <div className="rounded-lg border border-amber-200 bg-white">
                            <p className="flex items-center gap-2 border-b border-amber-100 px-4 py-3 font-semibold text-amber-900">
                                <TriangleAlert className="size-4" /> {run.attention.length}{" "}
                                {run.attention.length === 1 ? "timesheet needs" : "timesheets need"} your input
                            </p>
                            <ul className="divide-y divide-slate-100">
                                {run.attention.map((a) => (
                                    <li key={`${a.doc_id}-${a.code}`} className="flex flex-col gap-1 px-4 py-3 text-sm sm:flex-row sm:items-start sm:gap-3">
                                        <span className="min-w-0 font-medium text-slate-900 sm:w-64 sm:shrink-0">
                                            <span className="block truncate" title={a.filename}>
                                                {a.filename}
                                            </span>
                                            {a.customer && <span className="block text-xs font-normal text-slate-500">{a.customer}</span>}
                                        </span>
                                        <span className="flex-1 text-slate-700">{a.reason}</span>
                                        {a.code && FIX_LINK[a.code] && (
                                            <Link to={FIX_LINK[a.code].to} className="shrink-0 font-semibold text-blue-700 hover:underline">
                                                {FIX_LINK[a.code].label}
                                            </Link>
                                        )}
                                    </li>
                                ))}
                            </ul>
                        </div>
                    )}

                    {run.skipped.length > 0 && (
                        <div className="text-sm text-slate-600">
                            <button type="button" onClick={() => setShowSkipped((v) => !v)} className="font-semibold text-slate-700 hover:underline">
                                {run.skipped.length} {run.skipped.length === 1 ? "timesheet was" : "timesheets were"} already invoiced{" "}
                                {showSkipped ? "▴" : "▾"}
                            </button>
                            {showSkipped && (
                                <ul className="mt-2 list-disc pl-5">
                                    {run.skipped.map((x) => (
                                        <li key={`${x.doc_id}-${x.reason}`}>
                                            {x.filename}: {x.reason}
                                        </li>
                                    ))}
                                </ul>
                            )}
                        </div>
                    )}
                </div>
            )}
        </section>
    )
}
