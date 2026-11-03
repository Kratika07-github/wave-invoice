import { useMemo, useRef, useState, type DragEvent, type FormEvent } from "react"
import { Link } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { CircleAlert, CircleCheck, FileText, LoaderCircle, Plus, RefreshCw, Trash2, TriangleAlert, Upload, UserPlus, X } from "lucide-react"
import { apiDownload, apiGet, apiSend, apiUploadMany } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { ACCEPTED_FILES, DOC_TYPES, type DocType } from "@/lib/customer-documents"
import { formatDate } from "@/lib/format"
import type { CustomerLite } from "@/lib/invoice-types"
import { cn } from "@/lib/utils"
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { BillingDetailsDialog } from "@/components/documents/BillingDetailsDialog"

// ---------------------------------------------------------------------------
// Shapes of backend/app/api/document_inbox.py
// ---------------------------------------------------------------------------

type State = "assigned" | "new_customer" | "needs_input" | "reading" | "unread"

type NewCustomer = { company: string; name: string; email: string | null; billing_address: string | null }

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
    review_count: number
}

type CompanyNames = { name: string; other_names: string[] }

const FILTERS: { key: "all" | "needs" | "new" | "filed" | "reading"; label: string; match: (d: InboxDoc) => boolean }[] = [
    { key: "all", label: "All", match: () => true },
    { key: "needs", label: "Needs your input", match: (d) => d.state === "needs_input" || d.state === "unread" },
    { key: "new", label: "New customers", match: (d) => d.state === "new_customer" },
    { key: "filed", label: "Filed", match: (d) => d.state === "assigned" },
    { key: "reading", label: "Reading", match: (d) => d.state === "reading" },
]

export default function Documents() {
    const { business } = useBusiness()
    const queryClient = useQueryClient()
    const inputRef = useRef<HTMLInputElement>(null)
    const [dragging, setDragging] = useState(false)
    const [rejected, setRejected] = useState<{ filename: string; reason: string }[]>([])
    const [filter, setFilter] = useState<(typeof FILTERS)[number]["key"]>("all")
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
    const customers = customersQ.data ?? []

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
            setFilter("all")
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

    const counts = Object.fromEntries(FILTERS.map((f) => [f.key, docs.filter(f.match).length]))
    const shown = docs.filter(FILTERS.find((f) => f.key === filter)!.match)

    return (
        <div className="mx-auto max-w-5xl pb-24">
            <h1 className="text-3xl font-semibold text-slate-900 sm:text-4xl">Documents</h1>
            <p className="mt-2 max-w-3xl text-slate-600">
                Upload MSAs, SOWs / work orders and POs for all your customers at once. Each one is read and filed under its customer. Anything
                unclear waits here for you. Timesheets go on{" "}
                <Link to="/sales/bill-from-timesheets" className="font-semibold text-blue-700 hover:underline">
                    Bill from Timesheets
                </Link>
                .
            </p>

            {business && <CompanyNamesCard businessId={business.id} onSaved={refresh} />}

            <div
                onDragOver={(e) => {
                    e.preventDefault()
                    setDragging(true)
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={onDrop}
                className={cn(
                    "mt-6 flex flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed px-6 py-8 text-center",
                    dragging ? "border-blue-500 bg-blue-50" : "border-slate-300 bg-white"
                )}
            >
                {upload.isPending ? <LoaderCircle className="size-7 animate-spin text-blue-600" /> : <Upload className="size-7 text-slate-400" strokeWidth={1.5} />}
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
                <div role="tablist" aria-label="Filter documents" className="mt-6 flex flex-wrap gap-2">
                    {FILTERS.map((f) => (
                        <button
                            key={f.key}
                            type="button"
                            role="tab"
                            aria-selected={filter === f.key}
                            onClick={() => setFilter(f.key)}
                            className={cn(
                                "rounded-full border px-3 py-1.5 text-sm font-medium",
                                filter === f.key ? "border-blue-700 bg-blue-700 text-white" : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                            )}
                        >
                            {f.label}
                            <span className={cn("ml-1.5 tabular-nums", filter === f.key ? "text-blue-100" : "text-slate-500")}>{counts[f.key]}</span>
                        </button>
                    ))}
                </div>
            )}

            {docsQ.isLoading ? (
                <div className="mt-4 h-40 animate-pulse rounded-lg bg-slate-100" />
            ) : docs.length === 0 ? (
                <p className="mt-6 text-sm text-slate-500">No documents yet.</p>
            ) : shown.length === 0 ? (
                <p className="mt-4 text-sm text-slate-500">Nothing here.</p>
            ) : (
                <ul className="mt-4 divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white">
                    {shown.map((d) => (
                        <li key={d.id} className="flex flex-col gap-2 px-4 py-3 text-sm md:flex-row md:items-center md:gap-3">
                            <div className="flex min-w-0 flex-1 items-center gap-2">
                                <FileText className="size-4 shrink-0 text-slate-500" />
                                <button
                                    type="button"
                                    onClick={() => apiDownload(`${base}/${d.id}/file`, undefined, d.original_filename).catch((e) => setNotice((e as Error).message))}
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
                                {d.review_count > 0 ? `${d.review_count} to check` : "Details"}
                            </button>
                            <div className="md:w-80">
                                <Filing
                                    doc={d}
                                    customers={customers}
                                    onFile={(cid) => fileDoc.mutate({ id: d.id, customer_id: cid })}
                                    onCreate={() => setCreating(d)}
                                    onRetry={() => retry.mutate(d.id)}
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
}: {
    doc: InboxDoc
    customers: CustomerLite[]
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
                {doc.reason && doc.source === "inbox" && <span className="w-full text-slate-500">{doc.reason}</span>}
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
    if (doc.state === "new_customer" && doc.new_customer) {
        return (
            <span className="flex flex-col gap-1.5 text-xs">
                <span className="inline-flex items-center gap-1 font-medium text-blue-800">
                    <UserPlus className="size-3.5 shrink-0" /> New customer: {doc.new_customer.company}
                </span>
                <span className="flex flex-wrap items-center gap-2">
                    <button type="button" onClick={onCreate} className="rounded-full bg-blue-700 px-3 py-1 font-semibold text-white hover:bg-blue-800">
                        Add customer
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
                        <RefreshCw className="size-3.5" /> Try again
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

function CustomerPicker({
    customers,
    suggested,
    onPick,
    onCreate,
    label = "Choose customer…",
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
            aria-label="Choose customer"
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
            {onCreate && <option value="__new">+ Add as a new customer</option>}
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
                        aria-label="Add another company name"
                        maxLength={255}
                        className="h-8 w-44 rounded-md border border-slate-300 px-2 text-sm"
                    />
                    <button
                        type="submit"
                        disabled={!draft.trim() || save.isPending}
                        aria-label="Add name"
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
                    <DialogTitle>Add customer</DialogTitle>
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
        phone: "",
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
                ["name", "Contact name", "text"],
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
                <span className="font-semibold text-slate-700">Billing address</span>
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
