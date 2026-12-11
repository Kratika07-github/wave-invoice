import { useEffect, useMemo, useRef, useState, type DragEvent, type ReactNode } from "react"
import { Link } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Bot, CircleAlert, CircleCheck, FileSpreadsheet, LoaderCircle, Sparkles, TriangleAlert, Upload, X } from "lucide-react"
import { apiGet, apiSend, apiUploadMany } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { ACCEPTED_FILES } from "@/lib/customer-documents"
import { formatCurrency } from "@/lib/currency"
import { formatDate } from "@/lib/format"
import type { CustomerLite } from "@/lib/invoice-types"
import { cn } from "@/lib/utils"
import { EmailIntakeCard } from "@/components/documents/EmailIntakeCard"

// ---------------------------------------------------------------------------
// Shapes of backend/app/api/billing_runs.py
// ---------------------------------------------------------------------------

type RunDoc = {
    id: string
    original_filename: string
    status: string
    error: string | null
    customer_id: string | null
    customer_name: string | null
    suggested_customer_ids: string[]
    source?: string | null
    email_from?: string | null
}

type PlanLine = { name: string; description: string; quantity: string | null; unit_price: string | null }
type PlanInvoice = {
    label: string
    reference: string | null
    currency: string
    summary: string | null
    lines: PlanLine[]
    review_fields: string[]
    total: string
    existing_invoice: { id: string; number: string } | null
}
type PlanGroup = {
    customer_id: string
    customer_name: string
    split: string | null
    period_start: string | null
    period_end: string | null
    notes: string[]
    invoices: PlanInvoice[]
}
type Plan = {
    issue_date: string
    home_currency: string
    groups: PlanGroup[]
    unmatched: RunDoc[]
    rates: Record<string, { rate: string | null; rate_date: string | null; error: string | null }>
}
type CreateResult = {
    created: { id: string; number: string; title: string; total: string; currency: string; review_count: number }[]
    failed: { title: string; reason: string }[]
}

const BUSY = ["processing", "extracting"]
const SPLIT_TEXT: Record<string, string> = {
    consultant: "one invoice per consultant",
    po: "one invoice per PO",
    none: "one combined invoice",
}

function today(): string {
    const d = new Date()
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`
}

const keyOf = (customerId: string, label: string) => `${customerId}|${label}`

// The timesheets of the current run survive a page refresh (per browser).
function loadRun(storeKey: string): string[] {
    try {
        return JSON.parse(localStorage.getItem(storeKey) ?? "[]")
    } catch {
        return []
    }
}
function saveRun(storeKey: string, ids: string[]) {
    try {
        localStorage.setItem(storeKey, JSON.stringify(ids))
    } catch {
        // storage unavailable: the run just won't survive a refresh
    }
}

export default function BillFromTimesheets() {
    const { business } = useBusiness()
    const queryClient = useQueryClient()
    const inputRef = useRef<HTMLInputElement>(null)
    const storeKey = `bill-run:${business?.id ?? ""}`
    const [runIds, setRunIds] = useState<string[]>([])
    const [issueDate, setIssueDate] = useState(today())
    const [dragging, setDragging] = useState(false)
    const [rejected, setRejected] = useState<{ filename: string; reason: string }[]>([])
    const [selected, setSelected] = useState<Set<string> | null>(null)
    const [rates, setRates] = useState<Record<string, string>>({})
    const [result, setResult] = useState<CreateResult | null>(null)

    useEffect(() => {
        if (business) setRunIds(loadRun(storeKey))
    }, [business, storeKey])

    const base = business ? `/api/businesses/${business.id}/billing-run` : ""

    // With AI billing on, this page only reads timesheets: the AI makes the
    // invoices and they wait for approval on the Invoices page.
    const aiQ = useQuery({
        queryKey: ["ai-billing", business?.id],
        queryFn: () => apiGet<{ enabled: boolean }>(`/api/businesses/${business!.id}/ai-billing`),
        enabled: !!business,
    })
    const aiOn = aiQ.data?.enabled === true
    const aiKnown = aiQ.isSuccess || aiQ.isError
    // Invoices are made only by AI billing now: this page just reads timesheets.
    // (true brings back the old "Check The Invoices" step.)
    const SHOW_MANUAL_STEP = false as boolean
    const docsQ = useQuery({
        queryKey: ["billing-run-docs", business?.id, runIds.join(",")],
        queryFn: () => apiGet<RunDoc[]>(`${base}/documents`, { ids: runIds.join(",") }),
        enabled: !!business,
        // Every minute too: timesheets also arrive by email.
        refetchInterval: (q) => (q.state.data?.some((d) => BUSY.includes(d.status)) ? 2000 : 60000),
    })
    const docs = useMemo(() => docsQ.data ?? [], [docsQ.data])
    const busy = docs.some((d) => BUSY.includes(d.status))
    const customersQ = useQuery({
        queryKey: ["customers", business?.id],
        queryFn: () => apiGet<CustomerLite[]>(`/api/businesses/${business!.id}/customers`),
        enabled: !!business,
    })
    const customers = (customersQ.data ?? []).filter((c) => !c.archived_at) // archived: kept for records, not billed

    // Preview once every timesheet has been read; redone whenever a timesheet
    // changes (new upload, customer picked) or the invoice date changes.
    const signature = docs.map((d) => `${d.id}:${d.status}:${d.customer_id ?? ""}`).join(",")
    const planQ = useQuery({
        queryKey: ["billing-run-plan", business?.id, signature, issueDate],
        queryFn: () => apiSend<Plan>("POST", `${base}/preview`, { document_ids: docs.map((d) => d.id), issue_date: issueDate }),
        enabled: SHOW_MANUAL_STEP && !!business && aiKnown && !aiOn && docs.length > 0 && !busy && !result,
    })
    const plan = planQ.data

    // Default selection: everything that can be created.
    useEffect(() => {
        if (!plan) return
        setSelected(
            new Set(
                plan.groups.flatMap((g) =>
                    g.invoices.filter((i) => !i.existing_invoice && i.lines.length > 0).map((i) => keyOf(g.customer_id, i.label))
                )
            )
        )
        setRates((r) => {
            const next = { ...r }
            for (const [code, info] of Object.entries(plan.rates)) if (!next[code] && info.rate) next[code] = info.rate
            return next
        })
    }, [plan])

    const upload = useMutation({
        mutationFn: (files: File[]) =>
            apiUploadMany<{ uploaded: RunDoc[]; rejected: { filename: string; reason: string }[] }>(`${base}/documents`, files),
        onMutate: () => setRejected([]),
        onSuccess: (res) => {
            setRejected(res.rejected)
            setResult(null)
            const ids = [...new Set([...runIds, ...res.uploaded.map((d) => d.id)])]
            setRunIds(ids)
            saveRun(storeKey, ids)
        },
        onError: (e) => alert((e as Error).message),
    })
    const assign = useMutation({
        mutationFn: ({ id, customer_id }: { id: string; customer_id: string }) => apiSend("PATCH", `${base}/documents/${id}`, { customer_id }),
        onSuccess: () => queryClient.invalidateQueries({ queryKey: ["billing-run-docs"] }),
        onError: (e) => alert((e as Error).message),
    })
    const remove = useMutation({
        mutationFn: (id: string) => apiSend("DELETE", `${base}/documents/${id}`),
        onSuccess: (_, id) => {
            const ids = runIds.filter((x) => x !== id)
            setRunIds(ids)
            saveRun(storeKey, ids)
            queryClient.invalidateQueries({ queryKey: ["billing-run-docs"] })
        },
        onError: (e) => alert((e as Error).message),
    })
    const create = useMutation({
        mutationFn: () => {
            const picks = [...(selected ?? [])].map((k) => {
                const i = k.indexOf("|")
                return { customer_id: k.slice(0, i), label: k.slice(i + 1) }
            })
            return apiSend<CreateResult>("POST", `${base}/create`, {
                document_ids: docs.map((d) => d.id),
                issue_date: issueDate,
                selections: picks,
                rates: Object.fromEntries(Object.entries(rates).filter(([, v]) => parseFloat(v) > 0)),
            })
        },
        onSuccess: (res) => {
            setResult(res)
            for (const key of ["invoices", "invoice-summary", "dashboard", "invoice-next-number"]) {
                queryClient.invalidateQueries({ queryKey: [key] })
            }
        },
        onError: (e) => alert((e as Error).message),
    })

    if (!business) return null

    function pick(list: FileList | null) {
        const files = Array.from(list ?? [])
        if (files.length) upload.mutate(files)
        if (inputRef.current) inputRef.current.value = ""
    }
    function onDrop(e: DragEvent) {
        e.preventDefault()
        setDragging(false)
        pick(e.dataTransfer.files)
    }
    function startOver() {
        setRunIds([])
        saveRun(storeKey, [])
        setResult(null)
        setSelected(null)
        setRates({})
    }

    const chosen = selected ?? new Set<string>()
    const foreignChosen = plan
        ? [...new Set(plan.groups.flatMap((g) => g.invoices.filter((i) => chosen.has(keyOf(g.customer_id, i.label))).map((i) => i.currency)))].filter(
              (c) => c !== plan.home_currency
          )
        : []
    const missingRate = foreignChosen.some((c) => !(parseFloat(rates[c] ?? "") > 0))

    return (
        <div className="mx-auto max-w-5xl pb-24">
            <div className="flex flex-wrap items-center gap-3">
                <h1 className="text-3xl font-bold tracking-tight text-slate-900">Bill From Timesheets</h1>
                <span className="inline-flex h-6.5 items-center gap-1 rounded-full bg-violet-100 px-2.5 text-xs font-bold text-violet-700">
                    <Sparkles className="size-3.5" /> AI billing
                </span>
            </div>
            <p className="mt-2 max-w-3xl text-sm text-slate-500">
                Drop this month's timesheets for all your customers. Each one is read and matched to its customer through the consultant's PO /
                SOW. With AI billing on, the invoices are made automatically and wait for your approval on the Invoices page.
            </p>
            <ol className="mt-5 grid gap-3 sm:grid-cols-3">
                {[
                    ["Timesheets in", "Upload here or email them to your billing mailbox"],
                    ["Matched & drafted", "Hours × the rate from the PO / rate card"],
                    ["You approve", "Drafts wait on Invoices, nothing is sent on its own"],
                ].map(([t, d], i) => (
                    <li key={t} className="flex items-start gap-3 rounded-2xl border border-violet-100 bg-gradient-to-br from-violet-50 to-white p-4">
                        <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-violet-600 text-xs font-bold text-white">{i + 1}</span>
                        <span>
                            <strong className="block text-sm text-slate-900">{t}</strong>
                            <span className="text-xs text-slate-600">{d}</span>
                        </span>
                    </li>
                ))}
            </ol>

            <EmailIntakeCard businessId={business.id} />

            {result ? (
                <ResultView result={result} onStartOver={startOver} />
            ) : (
                <>
                    {/* 1. Timesheets */}
                    <Step n={1} title="Add Timesheets">
                        <div
                            onDragOver={(e) => {
                                e.preventDefault()
                                setDragging(true)
                            }}
                            onDragLeave={() => setDragging(false)}
                            onDrop={onDrop}
                            className={cn(
                                "flex flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed px-6 py-9 text-center transition-colors",
                                dragging ? "border-violet-500 bg-violet-50" : "border-violet-200 bg-white hover:border-violet-300"
                            )}
                        >
                            {upload.isPending ? (
                                <LoaderCircle className="size-7 animate-spin text-blue-600" />
                            ) : (
                                <span className="flex size-12 items-center justify-center rounded-2xl bg-violet-50 text-violet-600">
                                    <Upload className="size-6" strokeWidth={1.75} />
                                </span>
                            )}
                            <p className="font-medium text-slate-800">
                                Drag timesheets here or{" "}
                                <button type="button" onClick={() => inputRef.current?.click()} className="font-semibold text-blue-700 hover:underline">
                                    browse
                                </button>
                            </p>
                            <p className="text-xs text-slate-500">Excel, PDF, Word, CSV or a photo · one per consultant or one sheet for many · up to 50 at once</p>
                            <input ref={inputRef} type="file" multiple accept={ACCEPTED_FILES} className="hidden" onChange={(e) => pick(e.target.files)} />
                        </div>
                        {rejected.length > 0 && (
                            <p className="mt-2 text-sm text-red-700">Not uploaded: {rejected.map((r) => `${r.filename} (${r.reason})`).join("; ")}</p>
                        )}

                        {docs.length > 0 && (
                            <ul className="mt-4 divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white">
                                {docs.map((d) => (
                                    <li key={d.id} className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm">
                                        <FileSpreadsheet className="size-4 shrink-0 text-green-700" />
                                        <span className="min-w-0 flex-1">
                                            <span className="block truncate font-medium text-slate-900" title={d.original_filename}>
                                                {d.original_filename}
                                            </span>
                                            {d.source === "email" && (
                                                <span className="block truncate text-xs text-slate-500">From Email{d.email_from ? ` · ${d.email_from}` : ""}</span>
                                            )}
                                        </span>
                                        <DocState doc={d} customers={customers} onAssign={(cid) => assign.mutate({ id: d.id, customer_id: cid })} />
                                        <button
                                            type="button"
                                            aria-label={`Delete ${d.original_filename}`}
                                            title="Delete Timesheet"
                                            disabled={remove.isPending}
                                            onClick={() => {
                                                if (window.confirm(`Delete ${d.original_filename}? Invoices already made from it stay as they are.`)) remove.mutate(d.id)
                                            }}
                                            className="text-slate-400 hover:text-red-600 disabled:opacity-50"
                                        >
                                            <X className="size-4" />
                                        </button>
                                    </li>
                                ))}
                            </ul>
                        )}
                    </Step>

                    {aiOn && (
                        <div className="mt-8 flex items-start gap-3 rounded-lg border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-950">
                            <Bot className="mt-0.5 size-5 shrink-0 text-blue-700" />
                            <p>
                                <span className="font-semibold">AI billing is on.</span> Once these timesheets are read, invoices are made
                                automatically from each customer's documents. They wait for your approval on the{" "}
                                <Link to="/sales/invoices" className="font-semibold text-blue-700 hover:underline">
                                    Invoices
                                </Link>{" "}
                                page.
                            </p>
                        </div>
                    )}

                    {aiKnown && !aiOn && (
                        <div className="mt-8 flex items-start gap-3 rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-700">
                            <Bot className="mt-0.5 size-5 shrink-0 text-slate-500" />
                            <p>
                                <span className="font-semibold text-slate-900">AI billing is off.</span> Timesheets are read and kept here, but no
                                invoices are made. Turn it on in{" "}
                                <Link to="/sales/invoices/new" className="font-semibold text-blue-700 hover:underline">
                                    Create Invoice → AI
                                </Link>
                                .
                            </p>
                        </div>
                    )}

                    {/* 2. Preview (old manual step, switched off) */}
                    {SHOW_MANUAL_STEP && !aiOn && aiKnown && docs.length > 0 && (
                        <Step n={2} title="Check The Invoices">
                            <div className="mb-4 flex flex-wrap items-center gap-3 text-sm">
                                <label htmlFor="run-date" className="font-semibold text-slate-700">
                                    Invoice Date
                                </label>
                                <input
                                    id="run-date"
                                    type="date"
                                    value={issueDate}
                                    onChange={(e) => setIssueDate(e.target.value || today())}
                                    className="h-10 rounded-md border border-slate-300 px-3"
                                />
                                <span className="text-slate-500">Due dates follow each customer's payment terms.</span>
                            </div>

                            {busy && (
                                <p className="flex items-center gap-2 text-sm text-slate-600">
                                    <LoaderCircle className="size-4 animate-spin" /> Reading timesheets…
                                </p>
                            )}
                            {!busy && planQ.isFetching && !plan && <div className="h-32 animate-pulse rounded-lg bg-slate-100" />}
                            {planQ.isError && <p className="text-sm text-red-700">Couldn't prepare the invoices: {(planQ.error as Error).message}</p>}

                            {plan && !busy && (
                                <div className="flex flex-col gap-5">
                                    {plan.groups.length === 0 && (
                                        <p className="text-sm text-slate-600">No invoices yet: pick a customer for the timesheets above.</p>
                                    )}
                                    {plan.groups.map((g) => (
                                        <div key={g.customer_id} className="overflow-hidden rounded-lg border border-slate-200 bg-white">
                                            <div className="flex flex-wrap items-baseline justify-between gap-2 bg-slate-50 px-4 py-3">
                                                <p className="font-semibold text-slate-900">{g.customer_name}</p>
                                                <p className="text-xs text-slate-500">
                                                    {g.period_start && g.period_end ? `${formatDate(g.period_start)} – ${formatDate(g.period_end)}` : ""}
                                                    {g.split ? ` · ${SPLIT_TEXT[g.split] ?? g.split}` : ""}
                                                </p>
                                            </div>
                                            <ul className="divide-y divide-slate-100">
                                                {g.invoices.map((inv) => {
                                                    const k = keyOf(g.customer_id, inv.label)
                                                    const blocked = !!inv.existing_invoice || inv.lines.length === 0
                                                    return (
                                                        <li key={k}>
                                                            <label className={cn("flex flex-wrap items-center gap-3 px-4 py-3 text-sm", !blocked && "cursor-pointer hover:bg-slate-50")}>
                                                                <input
                                                                    type="checkbox"
                                                                    className="size-4 accent-blue-700"
                                                                    disabled={blocked}
                                                                    checked={!blocked && chosen.has(k)}
                                                                    onChange={(e) =>
                                                                        setSelected((s) => {
                                                                            const n = new Set(s ?? [])
                                                                            if (e.target.checked) n.add(k)
                                                                            else n.delete(k)
                                                                            return n
                                                                        })
                                                                    }
                                                                />
                                                                <span className="min-w-0 flex-1">
                                                                    <span className="font-medium text-slate-900">{inv.label}</span>
                                                                    <span className="block text-xs text-slate-500">
                                                                        {inv.lines
                                                                            .map((l) => `${l.quantity ?? "—"} × ${l.unit_price ? formatCurrency(l.unit_price, inv.currency) : "—"}`)
                                                                            .join(" + ")}
                                                                        {inv.reference ? ` · PO ${inv.reference}` : ""}
                                                                    </span>
                                                                </span>
                                                                <span className="w-32 text-right font-semibold tabular-nums text-slate-900">
                                                                    {formatCurrency(inv.total, inv.currency)}
                                                                </span>
                                                                <span className="w-48 text-right text-xs">
                                                                    {inv.existing_invoice ? (
                                                                        <Link to={`/sales/invoices/${inv.existing_invoice.id}`} className="font-semibold text-slate-600 hover:underline">
                                                                            Already invoiced ({inv.existing_invoice.number})
                                                                        </Link>
                                                                    ) : inv.review_fields.length > 0 ? (
                                                                        <span className="inline-flex items-center gap-1 font-medium text-amber-700">
                                                                            <TriangleAlert className="size-3.5" />
                                                                            {inv.review_fields.length} to review
                                                                        </span>
                                                                    ) : (
                                                                        <span className="inline-flex items-center gap-1 font-medium text-green-700">
                                                                            <CircleCheck className="size-3.5" /> Ready
                                                                        </span>
                                                                    )}
                                                                </span>
                                                            </label>
                                                        </li>
                                                    )
                                                })}
                                            </ul>
                                            {g.notes.length > 0 && <p className="border-t border-slate-100 px-4 py-2 text-xs text-amber-800">{g.notes.join(" ")}</p>}
                                        </div>
                                    ))}

                                    {foreignChosen.length > 0 && (
                                        <div className="rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm">
                                            <p className="mb-2 font-semibold text-slate-900">Exchange rates</p>
                                            {foreignChosen.map((code) => (
                                                <div key={code} className="flex flex-wrap items-center gap-2 py-1">
                                                    <label htmlFor={`rate-${code}`}>1 {code} =</label>
                                                    <input
                                                        id={`rate-${code}`}
                                                        type="number"
                                                        min="0"
                                                        step="any"
                                                        value={rates[code] ?? ""}
                                                        onChange={(e) => setRates((r) => ({ ...r, [code]: e.target.value }))}
                                                        className="h-9 w-32 rounded-md border border-slate-300 px-3 text-right"
                                                    />
                                                    <span>{plan.home_currency}</span>
                                                    <span className="text-xs text-slate-500">
                                                        {plan.rates[code]?.rate
                                                            ? `ECB reference rate, ${formatDate(plan.rates[code].rate_date)}`
                                                            : plan.rates[code]?.error ?? ""}
                                                    </span>
                                                </div>
                                            ))}
                                        </div>
                                    )}
                                </div>
                            )}
                        </Step>
                    )}

                    {/* Create */}
                    {SHOW_MANUAL_STEP && !aiOn && plan && !busy && plan.groups.length > 0 && (
                        <div className="sticky bottom-0 z-10 -mx-4 mt-6 flex flex-wrap items-center justify-end gap-3 border-t border-slate-200 bg-white/95 px-4 py-4 backdrop-blur">
                            {missingRate && <span className="text-sm text-amber-700">Enter the exchange rate first.</span>}
                            <button
                                type="button"
                                onClick={() => create.mutate()}
                                disabled={chosen.size === 0 || missingRate || create.isPending}
                                className="inline-flex items-center gap-2 rounded-full bg-blue-700 px-6 py-3 text-base font-semibold text-white hover:bg-blue-800 disabled:cursor-not-allowed disabled:bg-slate-300"
                            >
                                {create.isPending ? <LoaderCircle className="size-5 animate-spin" /> : <Sparkles className="size-5" />}
                                Create {chosen.size} draft {chosen.size === 1 ? "invoice" : "invoices"}
                            </button>
                        </div>
                    )}
                </>
            )}
        </div>
    )
}

function Step({ n, title, children }: { n: number; title: string; children: ReactNode }) {
    return (
        <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="mb-4 flex items-center gap-2.5 text-lg font-semibold text-slate-900">
                <span className="flex size-7 items-center justify-center rounded-full bg-blue-600 text-sm font-bold text-white">{n}</span>
                {title}
            </h2>
            {children}
        </section>
    )
}

function DocState({ doc, customers, onAssign }: { doc: RunDoc; customers: CustomerLite[]; onAssign: (customerId: string) => void }) {
    if (doc.status === "processing" || doc.status === "extracting") {
        return (
            <span className="inline-flex items-center gap-1.5 text-xs text-blue-800">
                <LoaderCircle className="size-3.5 animate-spin" /> {doc.status === "processing" ? "Reading…" : "Extracting…"}
            </span>
        )
    }
    if (doc.status !== "extracted") {
        return (
            <span className="inline-flex max-w-72 items-center gap-1.5 text-xs text-red-700" title={doc.error ?? undefined}>
                <CircleAlert className="size-3.5 shrink-0" />
                <span className="truncate">{doc.error ?? "Couldn't read this file"}</span>
            </span>
        )
    }
    if (doc.customer_id) {
        return (
            <span className="inline-flex items-center gap-1.5 text-xs text-green-800">
                <CircleCheck className="size-3.5" /> {doc.customer_name}
            </span>
        )
    }
    const suggested = customers.filter((c) => doc.suggested_customer_ids.includes(c.id))
    const others = customers.filter((c) => !doc.suggested_customer_ids.includes(c.id))
    return (
        <span className="inline-flex flex-wrap items-center gap-2 text-xs">
            <span className="inline-flex items-center gap-1 font-medium text-amber-700">
                <TriangleAlert className="size-3.5" />
                {suggested.length > 1 ? "Found at several customers" : "Customer not found"}
            </span>
            <select
                aria-label="Choose Customer"
                defaultValue=""
                onChange={(e) => e.target.value && onAssign(e.target.value)}
                className="h-8 rounded-md border border-amber-300 bg-white px-2 text-sm"
            >
                <option value="" disabled>
                    Choose Customer…
                </option>
                {suggested.length > 0 && (
                    <optgroup label="Suggested">
                        {suggested.map((c) => (
                            <option key={c.id} value={c.id}>
                                {c.company || c.name}
                            </option>
                        ))}
                    </optgroup>
                )}
                <optgroup label="All Customers">
                    {others.map((c) => (
                        <option key={c.id} value={c.id}>
                            {c.company || c.name}
                        </option>
                    ))}
                </optgroup>
            </select>
        </span>
    )
}

function ResultView({ result, onStartOver }: { result: CreateResult; onStartOver: () => void }) {
    return (
        <section className="mt-8 rounded-lg border border-slate-200 bg-white p-5">
            <p className="mb-4 flex items-center gap-2 text-lg font-semibold text-slate-900">
                <CircleCheck className="size-5 text-green-700" />
                {result.created.length} draft {result.created.length === 1 ? "invoice" : "invoices"} created
            </p>
            {result.created.length > 0 && (
                <ul className="divide-y divide-slate-100 rounded-md border border-slate-200">
                    {result.created.map((c) => (
                        <li key={c.id} className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm">
                            <span className="w-24 font-semibold text-slate-900">{c.number}</span>
                            <span className="min-w-0 flex-1 truncate text-slate-700">{c.title}</span>
                            <span className="w-32 text-right tabular-nums">{formatCurrency(c.total, c.currency)}</span>
                            <span className="w-44 text-right">
                                {c.review_count > 0 ? (
                                    <Link to={`/sales/invoices/${c.id}/edit`} className="inline-flex items-center gap-1 font-semibold text-amber-700 hover:underline">
                                        <TriangleAlert className="size-3.5" /> {c.review_count} to review · Open
                                    </Link>
                                ) : (
                                    <Link to={`/sales/invoices/${c.id}`} className="font-semibold text-blue-700 hover:underline">
                                        Ready · View
                                    </Link>
                                )}
                            </span>
                        </li>
                    ))}
                </ul>
            )}
            {result.failed.length > 0 && (
                <div className="mt-4 rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
                    <p className="mb-1 font-semibold">Not Created</p>
                    <ul className="list-disc pl-5">
                        {result.failed.map((f) => (
                            <li key={f.title}>
                                {f.title}: {f.reason}
                            </li>
                        ))}
                    </ul>
                </div>
            )}
            <div className="mt-5 flex flex-wrap gap-3">
                <Link to="/sales/invoices" className="rounded-full border-2 border-blue-600 px-5 py-2 font-semibold text-blue-700 hover:bg-blue-50">
                    Go To Invoices
                </Link>
                <button type="button" onClick={onStartOver} className="rounded-full px-5 py-2 font-semibold text-slate-700 hover:bg-slate-100">
                    Start A New Run
                </button>
            </div>
        </section>
    )
}
