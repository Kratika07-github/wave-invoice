import { useEffect, useMemo, useRef, useState, type DragEvent, type FormEvent } from "react"
import { Link, useSearchParams } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Archive, CircleAlert, CircleCheck, FileText, LoaderCircle, Plus, RefreshCw, Trash2, TriangleAlert, Upload, UserPlus, Users, X } from "lucide-react"
import { apiDownload, apiGet, apiSend, apiUploadMany } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { ACCEPTED_FILES, DOC_TYPES, type DocType } from "@/lib/customer-documents"
import { formatDate } from "@/lib/format"
import type { CustomerLite } from "@/lib/invoice-types"
import { cn } from "@/lib/utils"
import { StatCard } from "@/components/page-kit"
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { BillingDetailsDialog } from "@/components/documents/BillingDetailsDialog"
import { ByCustomer } from "@/components/documents/ByCustomer"

// ---------------------------------------------------------------------------
// Shapes of backend/app/api/document_inbox.py
// ---------------------------------------------------------------------------

type State = "assigned" | "new_customer" | "needs_input" | "reading" | "unread" | "archived"

type NewCustomer = { company: string; name: string; email: string | null; phone?: string | null; billing_address: string | null }

type InboxDoc = {
    id: string
    original_filename: string
    doc_type: DocType
    status: string
    error: string | null
    uploaded_at: string | null
    source: "inbox" | "customer"
    customer_id: string | null
    customer_name: string | null
    state: State
    reason: string | null
    note: string | null
    filed_by_user: boolean
    bill_to: string | null
    suggestions: string[]
    new_customer: NewCustomer | null
    /** state "archived": the document is for this archived customer */
    archived?: { id: string; name: string } | null
    review_count: number
}

type CompanyNames = { name: string; other_names: string[] }

// Shown in a yellow alert only when there are some (no filter chips).
const FILTERS: { key: "needs" | "new"; one: string; many: string; match: (d: InboxDoc) => boolean }[] = [
    { key: "needs", one: "1 document needs your input", many: "documents need your input", match: (d) => d.state === "needs_input" || d.state === "unread" || d.state === "archived" },
    { key: "new", one: "1 is from a new customer", many: "are from new customers", match: (d) => d.state === "new_customer" },
]
type View = "all" | "customer"
const TYPE_TINT: Record<string, string> = {
    msa: "bg-slate-100 text-slate-700",
    sow: "bg-indigo-100 text-indigo-700",
    po: "bg-blue-100 text-blue-700",
    timesheet: "bg-violet-100 text-violet-700",
    rate_card: "bg-green-100 text-green-700",
    other: "bg-amber-100 text-amber-700",
}

export default function Documents() {
    const { business } = useBusiness()
    const queryClient = useQueryClient()
    const inputRef = useRef<HTMLInputElement>(null)
    const [dragging, setDragging] = useState(false)
    const [rejected, setRejected] = useState<{ filename: string; reason: string }[]>([])
    // ?filter=needs / new (the alert's list), ?view=customer or ?filter=filed (By Customer): opened from the search box
    const [params] = useSearchParams()
    const filterOf = (v: string | null) => FILTERS.find((f) => f.key === v)?.key ?? null
    const viewOf = (view: string | null, f: string | null): View | null => (view === "customer" || f === "filed" ? "customer" : view === "all" || filterOf(f) ? "all" : null)
    const [filter, setFilter] = useState<(typeof FILTERS)[number]["key"] | null>(() => filterOf(params.get("filter")))
    const [view, setView] = useState<View>(() => viewOf(params.get("view"), params.get("filter")) ?? "all")
    const filterLink = params.get("filter")
    const viewLink = params.get("view")
    useEffect(() => {
        const f = filterOf(filterLink)
        if (f) setFilter(f)
        const v = viewOf(viewLink, filterLink)
        if (v) setView(v)
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [filterLink, viewLink])
    const [creating, setCreating] = useState<InboxDoc | null>(null)
    const [notice, setNotice] = useState<string | null>(null)
    const [detailsId, setDetailsId] = useState<string | null>(null)

    const base = business ? `/api/businesses/${business.id}/document-inbox` : ""
    const listKey = ["document-inbox", business?.id]
    const docsQ = useQuery({
        queryKey: listKey,
        queryFn: () => apiGet<InboxDoc[]>(base),
        enabled: !!business,
        refetchInterval: (q) => (q.state.data?.some((d) => d.state === "reading") ? 2000 : false),
    })
    const docs = useMemo(() => docsQ.data ?? [], [docsQ.data])
    const customersQ = useQuery({
        queryKey: ["customers", business?.id],
        queryFn: () => apiGet<CustomerLite[]>(`/api/businesses/${business!.id}/customers`),
        enabled: !!business,
    })
    const customers = (customersQ.data ?? []).filter((c) => !c.archived_at) // archived: not offered for filing

    function refresh() {
        queryClient.invalidateQueries({ queryKey: listKey })
        queryClient.invalidateQueries({ queryKey: ["customers", business?.id] })
        queryClient.invalidateQueries({ queryKey: ["customer-document-counts", business?.id] })
        queryClient.invalidateQueries({ queryKey: ["customer-documents"] })
    }

    const upload = useMutation({
        mutationFn: (files: File[]) => apiUploadMany<{ uploaded: InboxDoc[]; rejected: { filename: string; reason: string }[] }>(base, files),
        onMutate: () => {
            setRejected([])
            setNotice(null)
        },
        onSuccess: (res) => {
            setRejected(res.rejected)
            setFilter(null)
            setView("all")
            refresh()
        },
        onError: (e) => setNotice((e as Error).message),
    })
    const fileDoc = useMutation({
        mutationFn: (v: { id: string; customer_id?: string | null; doc_type?: DocType }) => {
            const { id, ...body } = v
            return apiSend<InboxDoc>("PATCH", `${base}/${id}`, body)
        },
        onSuccess: refresh,
        onError: (e) => setNotice((e as Error).message),
    })
    // Restore the archived customer: the waiting document (and any other for it) is filed under it.
    const restoreFor = useMutation({
        mutationFn: (customerId: string) => apiSend("POST", `/api/businesses/${business!.id}/customers/${customerId}/restore`),
        onSuccess: refresh,
        onError: (e) => setNotice((e as Error).message),
    })
    const retry = useMutation({
        mutationFn: (id: string) => apiSend<InboxDoc>("POST", `${base}/${id}/retry`),
        onSuccess: refresh,
        onError: (e) => setNotice((e as Error).message),
    })
    const remove = useMutation({
        mutationFn: (id: string) => apiSend<void>("DELETE", `${base}/${id}`),
        onSuccess: refresh,
        onError: (e) => setNotice((e as Error).message),
    })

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

    const counts = Object.fromEntries(FILTERS.map((f) => [f.key, docs.filter(f.match).length])) as Record<(typeof FILTERS)[number]["key"], number>
    const active = filter && counts[filter] > 0 ? FILTERS.find((f) => f.key === filter)! : null
    const shown = active ? docs.filter(active.match) : docs
    const filedCount = new Set(docs.filter((d) => d.customer_id).map((d) => d.customer_id)).size
    const openFile = (id: string, name: string) => apiDownload(`${base}/${id}/file`, undefined, name).catch((e) => setNotice((e as Error).message))

    return (
        <div className="mx-auto max-w-5xl pb-24">
            <h1 className="text-3xl font-bold tracking-tight text-slate-900">Documents</h1>
            <p className="mt-2 max-w-3xl text-sm text-slate-500">
                Upload MSAs, SOWs / work orders and POs for all your customers at once. Each one is read and filed under its customer. Anything
                unclear waits here for you. Timesheets go on{" "}
                <Link to="/sales/bill-from-timesheets" className="font-semibold text-blue-700 hover:underline">
                    Bill From Timesheets
                </Link>
                .
            </p>

            {docs.length > 0 && (
                <div className="mt-6 grid grid-cols-1 gap-3.5 sm:grid-cols-3">
                    <StatCard icon={<FileText />} tone="blue" label="Documents" value={docs.length} hint="uploaded so far" />
                    <StatCard icon={<Users />} tone="green" label="Customers with files" value={filedCount} hint="filed under a customer" />
                    <StatCard
                        icon={<TriangleAlert />}
                        tone={counts.needs + counts.new > 0 ? "amber" : "slate"}
                        label="Waiting for you"
                        value={counts.needs + counts.new}
                        hint={counts.needs + counts.new > 0 ? "to check or file" : "all filed"}
                    />
                </div>
            )}

            {business && <CompanyNamesCard businessId={business.id} onSaved={refresh} />}

            <div
                onDragOver={(e) => {
                    e.preventDefault()
                    setDragging(true)
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={onDrop}
                className={cn(
                    "mt-6 flex flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed px-6 py-9 text-center transition-colors",
                    dragging ? "border-blue-500 bg-blue-50" : "border-blue-200 bg-white hover:border-blue-300"
                )}
            >
                {upload.isPending ? (
                    <LoaderCircle className="size-7 animate-spin text-blue-600" />
                ) : (
                    <span className="flex size-12 items-center justify-center rounded-2xl bg-blue-50 text-blue-600">
                        <Upload className="size-6" strokeWidth={1.75} />
                    </span>
                )}
                <p className="font-medium text-slate-800">
                    Drag documents here or{" "}
                    <button type="button" onClick={() => inputRef.current?.click()} className="font-semibold text-blue-700 hover:underline">
                        browse
                    </button>
                </p>
                <p className="text-xs text-slate-500">PDF, Word, Excel, CSV or a photo · up to 50 at once · 25 MB each</p>
                <input ref={inputRef} type="file" multiple accept={ACCEPTED_FILES} className="hidden" onChange={(e) => pick(e.target.files)} />
            </div>
            {rejected.length > 0 && <p className="mt-2 text-sm text-red-700">Not uploaded: {rejected.map((r) => `${r.filename} (${r.reason})`).join("; ")}</p>}
            {notice && (
                <p role="status" className="mt-3 rounded-md border border-blue-200 bg-blue-50 px-3 py-2 text-sm text-blue-900">
                    {notice}
                </p>
            )}

            {docs.length > 0 && (
                <div role="tablist" aria-label="Documents View" className="mt-6 inline-flex gap-1 rounded-xl bg-slate-200/60 p-1 text-sm">
                    {(
                        [
                            ["all", "All Documents", docs.length],
                            ["customer", "By Customer", filedCount],
                        ] as const
                    ).map(([key, label, n]) => (
                        <button
                            key={key}
                            type="button"
                            role="tab"
                            aria-selected={view === key}
                            onClick={() => setView(key)}
                            className={cn(
                                "rounded-lg px-4 py-2",
                                view === key ? "bg-white font-semibold text-slate-900 shadow-sm" : "font-medium text-slate-600 hover:bg-white/60 hover:text-slate-900"
                            )}
                        >
                            {label} <span className="tabular-nums">({n})</span>
                        </button>
                    ))}
                </div>
            )}

            {view === "all" && (counts.needs > 0 || counts.new > 0) && (
                <div role="status" className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-1 rounded-lg border border-amber-300 bg-amber-50 px-4 py-2.5 text-sm text-amber-900">
                    <TriangleAlert className="size-4 shrink-0" />
                    {FILTERS.filter((f) => counts[f.key] > 0).map((f) => (
                        <span key={f.key}>
                            <span className="font-semibold">{counts[f.key] === 1 ? f.one : `${counts[f.key]} ${f.many}`}</span>{" "}
                            {active?.key === f.key ? (
                                <button type="button" onClick={() => setFilter(null)} className="font-semibold text-blue-700 underline">
                                    Show All
                                </button>
                            ) : (
                                <button type="button" onClick={() => setFilter(f.key)} className="font-semibold text-blue-700 underline">
                                    Show
                                </button>
                            )}
                        </span>
                    ))}
                </div>
            )}

            {view === "customer" && business ? (
                <ByCustomer businessId={business.id} onOpenDoc={openFile} />
            ) : docsQ.isLoading ? (
                <div className="mt-4 h-40 animate-pulse rounded-lg bg-slate-100" />
            ) : docs.length === 0 ? (
                <p className="mt-6 text-sm text-slate-500">No documents yet.</p>
            ) : shown.length === 0 ? (
                <p className="mt-4 text-sm text-slate-500">Nothing here.</p>
            ) : (
                <ul className="mt-4 divide-y divide-slate-100 rounded-2xl border border-slate-200 bg-white shadow-sm">
                    {shown.map((d) => (
                        <li key={d.id} className="flex flex-col gap-2 px-4 py-3 text-sm hover:bg-slate-50/60 md:flex-row md:items-center md:gap-3">
                            <div className="flex min-w-0 flex-1 items-center gap-3">
                                <span className={cn("flex size-9 shrink-0 items-center justify-center rounded-lg", TYPE_TINT[d.doc_type] ?? "bg-slate-100 text-slate-600")}>
                                    <FileText className="size-4" />
                                </span>
                                <button
                                    type="button"
                                    onClick={() => openFile(d.id, d.original_filename)}
                                    className="min-w-0 truncate text-left font-medium text-slate-900 hover:text-blue-700 hover:underline"
                                    title={d.original_filename}
                                >
                                    {d.original_filename}
                                </button>
                                {d.uploaded_at && <span className="hidden shrink-0 text-xs text-slate-400 lg:inline">{formatDate(d.uploaded_at)}</span>}
                            </div>
                            <select
                                aria-label={`Type of ${d.original_filename}`}
                                value={d.doc_type}
                                onChange={(e) => fileDoc.mutate({ id: d.id, doc_type: e.target.value as DocType })}
                                className="h-8 w-full rounded-md border border-slate-300 bg-white px-2 text-sm md:w-40"
                            >
                                {DOC_TYPES.map((t) => (
                                    <option key={t.value} value={t.value}>
                                        {t.label}
                                    </option>
                                ))}
                            </select>
                            <button
                                type="button"
                                disabled={d.state === "reading"}
                                onClick={() => setDetailsId(d.id)}
                                className={cn(
                                    "inline-flex h-8 shrink-0 items-center justify-center gap-1 rounded-md border px-2.5 text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-50",
                                    d.review_count > 0 ? "border-amber-300 bg-amber-50 text-amber-800 hover:bg-amber-100" : "border-slate-300 text-slate-700 hover:bg-slate-50"
                                )}
                            >
                                {d.review_count > 0 && <TriangleAlert className="size-3.5" />}
                                {d.review_count > 0 ? `${d.review_count} to check` : "Billing Details"}
                            </button>
                            <div className="md:w-80">
                                <Filing
                                    doc={d}
                                    customers={customers}
                                    onFile={(cid) => fileDoc.mutate({ id: d.id, customer_id: cid })}
                                    onCreate={() => setCreating(d)}
                                    onRetry={() => retry.mutate(d.id)}
                                    onRestore={(cid) => restoreFor.mutate(cid)}
                                />
                            </div>
                            <button
                                type="button"
                                aria-label={`Delete ${d.original_filename}`}
                                title="Delete"
                                onClick={() => window.confirm(`Delete ${d.original_filename}?`) && remove.mutate(d.id)}
                                className="self-end text-slate-400 hover:text-red-600 md:self-auto"
                            >
                                <Trash2 className="size-4" />
                            </button>
                        </li>
                    ))}
                </ul>
            )}

            {business && <BillingDetailsDialog businessId={business.id} docId={detailsId} onClose={() => setDetailsId(null)} />}
            <NewCustomerDialog
                doc={creating}
                base={base}
                onClose={() => setCreating(null)}
                onDone={(n, name) => {
                    setCreating(null)
                    setNotice(`${name} added as a customer${n > 0 ? `, and ${n} more ${n === 1 ? "document" : "documents"} filed under them` : ""}.`)
                    refresh()
                }}
            />
        </div>
    )
}

// ---------------------------------------------------------------------------

function Filing({
    doc,
    customers,
    onFile,
    onCreate,
    onRetry,
    onRestore,
}: {
    doc: InboxDoc
    customers: CustomerLite[]
    onRestore?: (customerId: string) => void
    onFile: (customerId: string | null) => void
    onCreate: () => void
    onRetry: () => void
}) {
    const [changing, setChanging] = useState(false)

    if (doc.state === "reading") {
        return (
            <span className="inline-flex items-center gap-1.5 text-xs text-blue-800">
                <LoaderCircle className="size-3.5 animate-spin" /> {doc.status === "extracting" ? "Finding the customer…" : "Reading…"}
            </span>
        )
    }
    if (doc.state === "assigned" && !changing) {
        return (
            <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
                <span className="inline-flex items-center gap-1 font-medium text-green-800">
                    <CircleCheck className="size-3.5 shrink-0" />
                    <Link to={`/sales/customers/${doc.customer_id}?tab=documents`} className="hover:underline">
                        {doc.customer_name}
                    </Link>
                </span>
                {doc.source === "inbox" && (
                    <button type="button" onClick={() => setChanging(true)} className="font-semibold text-blue-700 hover:underline">
                        Change
                    </button>
                )}
                {worthNoting(doc) && <span className="w-full text-amber-800">{worthNoting(doc)}</span>}
            </span>
        )
    }

    const picker = (
        <CustomerPicker
            customers={customers}
            suggested={doc.suggestions}
            onPick={(cid) => {
                setChanging(false)
                onFile(cid)
            }}
            onCreate={doc.new_customer ? onCreate : undefined}
        />
    )
    if (changing) {
        return (
            <span className="flex flex-wrap items-center gap-2 text-xs">
                {picker}
                <button type="button" onClick={() => setChanging(false)} aria-label="Cancel" className="text-slate-400 hover:text-slate-700">
                    <X className="size-4" />
                </button>
            </span>
        )
    }
    if (doc.state === "archived" && doc.archived) {
        const a = doc.archived
        return (
            <span className="flex flex-col gap-1.5 text-xs">
                <span className="inline-flex items-center gap-1 font-medium text-amber-800">
                    <Archive className="size-3.5 shrink-0" /> This is for {a.name}, which is archived.
                </span>
                <span className="flex flex-wrap items-center gap-2">
                    <button type="button" onClick={() => onRestore?.(a.id)} className="rounded-full bg-blue-700 px-3 py-1 font-semibold text-white hover:bg-blue-800">
                        Restore &amp; Save Here
                    </button>
                    <button
                        type="button"
                        onClick={() => onFile(a.id)}
                        className="rounded-full border border-slate-300 px-3 py-1 font-semibold text-slate-700 hover:bg-slate-50"
                    >
                        Save Without Restoring
                    </button>
                    {customers.length > 0 && <CustomerPicker customers={customers} suggested={[]} onPick={onFile} label="or file under…" />}
                </span>
            </span>
        )
    }
    if (doc.state === "new_customer" && doc.new_customer) {
        return (
            <span className="flex flex-col gap-1.5 text-xs">
                <span className="inline-flex items-center gap-1 font-medium text-blue-800">
                    <UserPlus className="size-3.5 shrink-0" /> New customer: {doc.new_customer.company}
                </span>
                <span className="flex flex-wrap items-center gap-2">
                    <button type="button" onClick={onCreate} className="rounded-full bg-blue-700 px-3 py-1 font-semibold text-white hover:bg-blue-800">
                        Add Customer
                    </button>
                    {customers.length > 0 && <CustomerPicker customers={customers} suggested={doc.suggestions} onPick={onFile} label="or file under…" />}
                </span>
            </span>
        )
    }
    if (doc.state === "unread") {
        return (
            <span className="flex flex-col gap-1.5 text-xs">
                <span className={cn("inline-flex items-center gap-1", doc.error ? "text-red-700" : "text-amber-800")} title={doc.error ?? undefined}>
                    <CircleAlert className="size-3.5 shrink-0" />
                    <span className="line-clamp-2">{doc.error ?? doc.reason ?? "Couldn't read this file"}</span>
                </span>
                <span className="flex flex-wrap items-center gap-2">
                    <button type="button" onClick={onRetry} className="inline-flex items-center gap-1 font-semibold text-blue-700 hover:underline">
                        <RefreshCw className="size-3.5" /> Try Again
                    </button>
                    {picker}
                </span>
            </span>
        )
    }
    return (
        <span className="flex flex-col gap-1.5 text-xs">
            <span className="inline-flex items-start gap-1 font-medium text-amber-800">
                <TriangleAlert className="mt-px size-3.5 shrink-0" />
                <span>{doc.reason ?? "Pick the customer."}</span>
            </span>
            {doc.note && doc.note !== doc.reason && <span className="text-slate-500">{doc.note}</span>}
            {picker}
        </span>
    )
}

// The line under a filed document, only when it's worth a look: the document
// names the customer differently, or it was matched by email only. "Filed by
// you" and a plain same-name match say nothing new.
const _NOISE = new Set(["inc", "llc", "ltd", "pvt", "private", "limited", "corp", "corporation", "co", "the", "company"])
const nameKey = (s: string) =>
    s
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, " ")
        .split(" ")
        .filter((w) => w && !_NOISE.has(w))
        .join(" ")

function worthNoting(doc: InboxDoc): string | null {
    if (doc.source !== "inbox" || !doc.reason || doc.filed_by_user) return null
    const m = /^Bills "(.+?)"/.exec(doc.reason)
    if (m) return doc.customer_name && nameKey(m[1]) !== nameKey(doc.customer_name.replace(/ \(archived\)$/, "")) ? `The document bills "${m[1]}" — check this is the right customer.` : null
    if (doc.reason.startsWith("Invoices go to")) return `${doc.reason} — check this is the right customer.`
    return null
}

function CustomerPicker({
    customers,
    suggested,
    onPick,
    onCreate,
    label = "Choose Customer…",
}: {
    customers: CustomerLite[]
    suggested: string[]
    onPick: (customerId: string) => void
    onCreate?: () => void
    label?: string
}) {
    const sug = customers.filter((c) => suggested.includes(c.id))
    const rest = customers.filter((c) => !suggested.includes(c.id))
    return (
        <select
            aria-label="Choose Customer"
            value=""
            onChange={(e) => {
                if (e.target.value === "__new") onCreate?.()
                else if (e.target.value) onPick(e.target.value)
            }}
            className="h-8 max-w-full rounded-md border border-amber-300 bg-white px-2 text-sm"
        >
            <option value="" disabled>
                {label}
            </option>
            {sug.length > 0 && (
                <optgroup label="Suggested">
                    {sug.map((c) => (
                        <option key={c.id} value={c.id}>
                            {c.company || c.name}
                        </option>
                    ))}
                </optgroup>
            )}
            {rest.length > 0 && (
                <optgroup label={sug.length ? "All customers" : "Customers"}>
                    {rest.map((c) => (
                        <option key={c.id} value={c.id}>
                            {c.company || c.name}
                        </option>
                    ))}
                </optgroup>
            )}
            {onCreate && <option value="__new">+ Add As A New Customer</option>}
        </select>
    )
}

// ---------------------------------------------------------------------------

function CompanyNamesCard({ businessId, onSaved }: { businessId: string; onSaved: () => void }) {
    const queryClient = useQueryClient()
    const base = `/api/businesses/${businessId}/document-inbox/company-names`
    const q = useQuery({ queryKey: ["company-names", businessId], queryFn: () => apiGet<CompanyNames>(base) })
    const [draft, setDraft] = useState("")
    const [error, setError] = useState<string | null>(null)
    const save = useMutation({
        mutationFn: (other_names: string[]) => apiSend<CompanyNames>("POST", base, { other_names }),
        onMutate: () => setError(null),
        onSuccess: (res) => {
            queryClient.setQueryData(["company-names", businessId], res)
            setDraft("")
            onSaved()
        },
        onError: (e) => setError((e as Error).message),
    })
    const names = q.data?.other_names ?? []

    function add(e: FormEvent) {
        e.preventDefault()
        const v = draft.trim()
        if (names.length >= 20) return setError("You can add up to 20 names.")
        if (v && !names.some((n) => n.toLowerCase() === v.toLowerCase())) save.mutate([...names, v])
    }

    return (
        <section className="mt-6 rounded-lg border border-slate-200 bg-white px-4 py-3">
            <p className="text-sm text-slate-700">
                <span className="font-semibold text-slate-900">Your company:</span> {q.data?.name ?? "…"}
                <span className="text-slate-500"> · documents naming you are never filed as a customer.</span>
            </p>
            <div className="mt-2 flex flex-wrap items-center gap-2">
                <span className="text-sm text-slate-600">Other names:</span>
                {names.map((n) => (
                    <span key={n} className="inline-flex items-center gap-1 rounded-full bg-slate-100 py-1 pr-1.5 pl-3 text-sm text-slate-800">
                        {n}
                        <button
                            type="button"
                            aria-label={`Remove ${n}`}
                            onClick={() => save.mutate(names.filter((x) => x !== n))}
                            className="rounded-full p-0.5 text-slate-500 hover:bg-slate-200 hover:text-slate-800"
                        >
                            <X className="size-3.5" />
                        </button>
                    </span>
                ))}
                <form onSubmit={add} className="flex items-center gap-1">
                    <input
                        value={draft}
                        onChange={(e) => setDraft(e.target.value)}
                        placeholder="e.g. Wellaar LLC"
                        aria-label="Add Another Company Name"
                        maxLength={255}
                        className="h-8 w-44 rounded-md border border-slate-300 px-2 text-sm"
                    />
                    <button
                        type="submit"
                        disabled={!draft.trim() || save.isPending}
                        aria-label="Add Name"
                        className="inline-flex h-8 items-center gap-1 rounded-md border border-slate-300 px-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                    >
                        <Plus className="size-3.5" /> Add
                    </button>
                </form>
            </div>
            {error && <p className="mt-2 text-sm text-red-700">{error}</p>}
        </section>
    )
}

function NewCustomerDialog({
    doc,
    base,
    onClose,
    onDone,
}: {
    doc: InboxDoc | null
    base: string
    onClose: () => void
    onDone: (alsoFiled: number, name: string) => void
}) {
    return (
        <Dialog open={!!doc} onOpenChange={(v) => !v && onClose()}>
            <DialogContent className="sm:max-w-lg">
                <DialogHeader>
                    <DialogTitle>Add Customer</DialogTitle>
                </DialogHeader>
                {doc && <NewCustomerForm key={doc.id} doc={doc} base={base} onDone={onDone} onCancel={onClose} />}
            </DialogContent>
        </Dialog>
    )
}

function NewCustomerForm({
    doc,
    base,
    onDone,
    onCancel,
}: {
    doc: InboxDoc
    base: string
    onDone: (alsoFiled: number, name: string) => void
    onCancel: () => void
}) {
    const nc = doc.new_customer
    const [form, setForm] = useState({
        company: nc?.company ?? doc.bill_to ?? "",
        name: nc?.name ?? "Accounts Payable",
        email: nc?.email ?? "",
        phone: nc?.phone ?? "",
        billing_address: nc?.billing_address ?? "",
    })
    const [error, setError] = useState<string | null>(null)
    const create = useMutation({
        mutationFn: () =>
            apiSend<{ customer_id: string; also_filed: number }>("POST", `${base}/${doc.id}/create-customer`, {
                company: form.company.trim() || null,
                name: form.name.trim() || form.company.trim(),
                email: form.email.trim() || null,
                phone: form.phone.trim() || null,
                billing_address: form.billing_address.trim() || null,
            }),
        onSuccess: (res) => onDone(res.also_filed, form.company.trim() || form.name.trim()),
        onError: (e) => setError((e as Error).message),
    })
    const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))

    return (
        <form
            onSubmit={(e) => {
                e.preventDefault()
                if (!form.company.trim() && !form.name.trim()) return setError("Enter the company name.")
                create.mutate()
            }}
            className="flex flex-col gap-3 text-sm"
        >
            <p className="text-slate-600">
                From <span className="font-medium text-slate-800">{doc.original_filename}</span>. Check the details; you can change them later on the
                customer.
            </p>
            {[
                ["company", "Company", "text"],
                ["name", "Contact Name", "text"],
                ["email", "Email", "email"],
                ["phone", "Phone", "tel"],
            ].map(([k, label, type]) => (
                <label key={k} className="flex flex-col gap-1">
                    <span className="font-semibold text-slate-700">{label}</span>
                    <input
                        type={type}
                        value={form[k as keyof typeof form]}
                        onChange={set(k as keyof typeof form)}
                        className="h-10 rounded-md border border-slate-300 px-3"
                    />
                </label>
            ))}
            <label className="flex flex-col gap-1">
                <span className="font-semibold text-slate-700">Billing Address</span>
                <textarea value={form.billing_address} onChange={set("billing_address")} rows={3} className="rounded-md border border-slate-300 px-3 py-2" />
            </label>
            {error && <p className="text-red-700">{error}</p>}
            <div className="mt-2 flex justify-end gap-2">
                <button type="button" onClick={onCancel} className="rounded-full border-2 border-slate-300 px-4 py-2 font-semibold text-slate-700 hover:bg-slate-50">
                    Cancel
                </button>
                <button
                    type="submit"
                    disabled={create.isPending}
                    className="inline-flex items-center gap-2 rounded-full bg-blue-700 px-5 py-2 font-semibold text-white hover:bg-blue-800 disabled:bg-slate-300"
                >
                    {create.isPending && <LoaderCircle className="size-4 animate-spin" />}
                    Add customer and file
                </button>
            </div>
        </form>
    )
}
