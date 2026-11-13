import { useState } from "react"
import { Link } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Archive, CircleCheck, Clock, Eye, FileSpreadsheet, FileText, LoaderCircle, Pencil, Sparkles, TriangleAlert } from "lucide-react"
import { apiGet, apiSend } from "@/lib/api"
import { CURRENCIES, currencyLabel } from "@/lib/currency"
import type { CustomerGroup, InvoiceDetails, InvoiceField } from "@/lib/field-sources"
import { cn } from "@/lib/utils"
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { BillingDetailsDialog } from "@/components/documents/BillingDetailsDialog"
import { SourcePanel } from "@/components/documents/SourcePanel"

const TYPE_SHORT: Record<string, string> = { msa: "MSA", sow: "SOW", po: "PO", rate_card: "Rate card", timesheet: "Timesheet", other: "Other" }

/** Documents → By Customer: each company's MSA / PO / SOW / timesheets together. */
export function ByCustomer({ businessId, onOpenDoc }: { businessId: string; onOpenDoc: (docId: string, filename: string) => void }) {
    const [detailsFor, setDetailsFor] = useState<string | null>(null)
    const [billingDoc, setBillingDoc] = useState<string | null>(null)
    const q = useQuery({
        queryKey: ["document-inbox", businessId, "by-customer"],
        queryFn: () => apiGet<CustomerGroup[]>(`/api/businesses/${businessId}/document-inbox/by-customer`),
        refetchInterval: (s) => (s.state.data?.some((g) => g.reading) ? 3000 : false),
    })
    const groups = q.data ?? []

    if (q.isLoading) return <div className="mt-4 h-40 animate-pulse rounded-lg bg-slate-100" />
    if (q.isError) return <p className="mt-4 text-sm text-red-700">Couldn't load the documents. Refresh the page to try again.</p>
    if (groups.length === 0) return <p className="mt-4 text-sm text-slate-500">No documents are filed under a customer yet.</p>

    return (
        <div className="mt-4 flex flex-col gap-3">
            {groups.map((g) => (
                <section key={g.customer_id} className="rounded-lg border border-slate-200 bg-white">
                    <div className="flex flex-col gap-2 border-b border-slate-100 bg-slate-50 px-4 py-3 md:flex-row md:items-center md:justify-between">
                        <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
                            <Link to={`/sales/customers/${g.customer_id}?tab=documents`} className="font-semibold text-slate-900 hover:text-blue-700 hover:underline">
                                {g.name}
                            </Link>
                            {g.archived && (
                                <span className="inline-flex items-center gap-1 text-xs text-slate-500">
                                    <Archive className="size-3.5" /> archived
                                </span>
                            )}
                            <GroupStatus g={g} />
                        </span>
                        <button
                            type="button"
                            onClick={() => setDetailsFor(g.customer_id)}
                            className="inline-flex h-8 shrink-0 items-center justify-center gap-1.5 self-start rounded-md bg-blue-700 px-3 text-sm font-semibold text-white hover:bg-blue-800 md:self-auto"
                        >
                            <Eye className="size-4" /> See Invoice Details
                        </button>
                    </div>
                    <ul className="divide-y divide-slate-100">
                        {g.documents.map((d) => {
                            const Icon = d.doc_type === "timesheet" ? FileSpreadsheet : FileText
                            return (
                                <li key={d.id} className="flex items-center gap-3 px-4 py-2.5 text-sm">
                                    <Icon className="size-4 shrink-0 text-slate-500" />
                                    <button
                                        type="button"
                                        onClick={() => onOpenDoc(d.id, d.original_filename)}
                                        title={d.original_filename}
                                        className="min-w-0 flex-1 truncate text-left text-slate-900 hover:text-blue-700 hover:underline"
                                    >
                                        {d.original_filename}
                                    </button>
                                    <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-xs font-semibold text-slate-600">
                                        {TYPE_SHORT[d.doc_type] ?? d.doc_type}
                                    </span>
                                    {d.status === "processing" || d.status === "extracting" ? (
                                        <LoaderCircle className="size-4 animate-spin text-blue-600" />
                                    ) : (
                                        <button
                                            type="button"
                                            onClick={() => setBillingDoc(d.id)}
                                            className={cn(
                                                "inline-flex h-7 shrink-0 items-center gap-1 rounded-md border px-2.5 text-xs font-semibold",
                                                d.review_count > 0
                                                    ? "border-amber-300 bg-amber-50 text-amber-800 hover:bg-amber-100"
                                                    : "border-slate-300 text-slate-700 hover:bg-slate-50"
                                            )}
                                        >
                                            {d.review_count > 0 && <TriangleAlert className="size-3.5" />}
                                            {d.review_count > 0 ? `${d.review_count} to check` : "Billing Details"}
                                        </button>
                                    )}
                                </li>
                            )
                        })}
                    </ul>
                    {g.timesheets_total > g.documents.filter((d) => d.doc_type === "timesheet").length && (
                        <p className="border-t border-slate-100 px-4 py-2 text-xs text-slate-500">
                            Showing the latest timesheets.{" "}
                            <Link to={`/sales/customers/${g.customer_id}?tab=documents`} className="font-semibold text-blue-700 hover:underline">
                                All {g.timesheets_total} on the customer
                            </Link>
                        </p>
                    )}
                </section>
            ))}
            <InvoiceDetailsDialog businessId={businessId} customerId={detailsFor} onClose={() => setDetailsFor(null)} />
            <BillingDetailsDialog businessId={businessId} docId={billingDoc} onClose={() => setBillingDoc(null)} />
        </div>
    )
}

function GroupStatus({ g }: { g: CustomerGroup }) {
    if (g.reading)
        return (
            <span className="inline-flex items-center gap-1 rounded-full bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-800">
                <LoaderCircle className="size-3.5 animate-spin" /> Reading…
            </span>
        )
    if (g.to_check > 0)
        return (
            <span className="rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-xs font-semibold text-amber-800">{g.to_check} to check</span>
        )
    return (
        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-semibold text-emerald-700">
            <CircleCheck className="size-3.5" />
            All checked · {g.latest_timesheet ? `latest timesheet ${g.latest_timesheet}` : "waiting for a timesheet"}
        </span>
    )
}

// ---------------------------------------------------------------------------
// See Invoice Details
// ---------------------------------------------------------------------------

export function InvoiceDetailsDialog({ businessId, customerId, onClose }: { businessId: string; customerId: string | null; onClose: () => void }) {
    return (
        <Dialog open={!!customerId} onOpenChange={(v) => !v && onClose()}>
            <DialogContent showCloseButton={false} className="max-h-[92vh] overflow-hidden p-0 sm:max-w-5xl">
                {customerId && <DetailsBody key={customerId} businessId={businessId} customerId={customerId} onClose={onClose} />}
            </DialogContent>
        </Dialog>
    )
}

function DetailsBody({ businessId, customerId, onClose }: { businessId: string; customerId: string; onClose: () => void }) {
    const queryClient = useQueryClient()
    const q = useQuery({
        queryKey: ["document-inbox", businessId, "invoice-details", customerId],
        queryFn: () => apiGet<InvoiceDetails>(`/api/businesses/${businessId}/document-inbox/invoice-details/${customerId}`),
    })
    const [open, setOpen] = useState<{ group: string; key: string } | null>(null)
    const [billingDoc, setBillingDoc] = useState<string | null>(null)
    const d = q.data
    const all: { group: string; f: InvoiceField }[] = d
        ? [...d.top.map((f) => ({ group: "", f })), ...d.consultants.flatMap((c) => c.fields.map((f) => ({ group: c.name, f })))]
        : []
    const selected = open ? all.find((x) => x.group === open.group && x.f.key === open.key)?.f : undefined

    // Edit: change any value here; it's saved into the document it came from
    // (same as Billing Details), so every invoice made afterwards uses it.
    const [editing, setEditing] = useState(false)
    const [draft, setDraft] = useState<Record<string, string>>({})
    const [error, setError] = useState<string | null>(null)
    const changed = all.filter((x) => x.f.targets.length > 0 && `${x.group}|${x.f.key}` in draft && draft[`${x.group}|${x.f.key}`].trim() !== (x.f.raw ?? ""))
    const save = useMutation({
        mutationFn: async () => {
            const byDoc: Record<string, Record<string, string | null>> = {}
            for (const x of changed) {
                const v = draft[`${x.group}|${x.f.key}`].trim()
                for (const [docId, path] of x.f.targets) (byDoc[docId] ??= {})[path] = v === "" ? null : v
            }
            for (const [docId, changes] of Object.entries(byDoc))
                await apiSend("PATCH", `/api/businesses/${businessId}/document-inbox/${docId}/details`, { changes })
        },
        onMutate: () => setError(null),
        onSuccess: () => {
            setEditing(false)
            setDraft({})
        },
        onError: (e) => setError((e as Error).message),
        onSettled: () => {
            queryClient.invalidateQueries({ queryKey: ["document-inbox", businessId] })
            queryClient.invalidateQueries({ queryKey: ["doc-details"] })
            queryClient.invalidateQueries({ queryKey: ["customer-documents"] })
        },
    })
    const edit = editing ? { draft, set: (k: string, v: string) => setDraft((d) => ({ ...d, [k]: v })) } : null

    return (
        <div className="flex max-h-[92vh] flex-col md:flex-row">
            <div className={cn("flex min-w-0 flex-col overflow-y-auto p-6", selected ? "md:w-[58%]" : "w-full")}>
                <DialogHeader>
                    <DialogTitle>Invoice Details{d ? ` · ${d.name}` : ""}</DialogTitle>
                </DialogHeader>
                {q.isLoading || !d ? (
                    <div className="mt-4 h-48 animate-pulse rounded-lg bg-slate-100" />
                ) : (
                    <>
                        <p className="mt-1 mb-4 text-sm text-slate-500">
                            {editing ? (
                                <>Change what's wrong and press Save. It's saved in the document it came from, so every invoice afterwards uses it.</>
                            ) : (
                                <>
                                    What the invoice will be filled with. {d.checked} of {d.total} checked
                                    {d.waiting_timesheet ? " · hours come with the timesheet" : ""}. Click a "from …" to see the line in the document.
                                </>
                            )}
                        </p>
                        {!d.has_contract && (
                            <p className="mb-4 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
                                No MSA, PO or SOW for this customer yet, so the rates and terms can't be filled.
                            </p>
                        )}
                        <Rows fields={d.top} group="" open={open} onOpen={setOpen} edit={edit} />
                        {d.consultants.map((c) => (
                            <div key={c.name} className="mt-4">
                                <p className="mb-1 text-xs font-semibold tracking-wide text-slate-500 uppercase">
                                    {c.name}
                                    {c.role ? ` · ${c.role}` : ""}
                                </p>
                                <Rows fields={c.fields} group={c.name} open={open} onOpen={setOpen} edit={edit} />
                            </div>
                        ))}
                        {d.consultants.length === 0 && d.has_contract && <p className="mt-4 text-sm text-slate-500">No consultants or rates were found in the documents.</p>}
                        {error && <p className="mt-3 text-sm text-red-700">{error}</p>}
                        <div className="mt-5 flex justify-end gap-2">
                            {editing ? (
                                <>
                                    <button
                                        type="button"
                                        onClick={() => {
                                            setEditing(false)
                                            setDraft({})
                                            setError(null)
                                        }}
                                        className="rounded-full border-2 border-slate-300 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
                                    >
                                        Cancel
                                    </button>
                                    <button
                                        type="button"
                                        onClick={() => save.mutate()}
                                        disabled={changed.length === 0 || save.isPending}
                                        className="inline-flex items-center gap-2 rounded-full bg-blue-700 px-5 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:bg-slate-300"
                                    >
                                        {save.isPending && <LoaderCircle className="size-4 animate-spin" />}
                                        Save
                                    </button>
                                </>
                            ) : (
                                <>
                                    <button type="button" onClick={onClose} className="rounded-full border-2 border-slate-300 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50">
                                        Close
                                    </button>
                                    {d.has_contract && (
                                        <button
                                            type="button"
                                            onClick={() => {
                                                setEditing(true)
                                                setOpen(null)
                                            }}
                                            className="inline-flex items-center gap-1.5 rounded-full bg-blue-700 px-5 py-2 text-sm font-semibold text-white hover:bg-blue-800"
                                        >
                                            <Pencil className="size-4" /> Edit
                                        </button>
                                    )}
                                </>
                            )}
                        </div>
                    </>
                )}
            </div>
            {selected && (
                <div className="overflow-y-auto border-t border-slate-200 md:w-[42%] md:border-t-0 md:border-l">
                    <SourcePanel
                        businessId={businessId}
                        title={open!.group ? `${open!.group}'s ${selected.label.toLowerCase()}` : selected.label}
                        refs={selected.sources}
                        onClose={() => setOpen(null)}
                        onChange={(docId) => setBillingDoc(docId)}
                    />
                </div>
            )}
            <BillingDetailsDialog businessId={businessId} docId={billingDoc} onClose={() => setBillingDoc(null)} />
        </div>
    )
}

function Rows({
    fields,
    group,
    open,
    onOpen,
    edit,
}: {
    fields: InvoiceField[]
    group: string
    open: { group: string; key: string } | null
    onOpen: (v: { group: string; key: string }) => void
    edit: { draft: Record<string, string>; set: (k: string, v: string) => void } | null
}) {
    return (
        <div className="rounded-lg border border-slate-200 px-4">
            {fields.map((f) => {
                const active = open?.group === group && open.key === f.key
                return (
                    <div
                        key={f.key}
                        className={cn(
                            "grid grid-cols-1 gap-1 border-b border-slate-100 py-2.5 text-sm last:border-0 sm:grid-cols-[140px_1fr_auto] sm:items-center sm:gap-3",
                            active && "-mx-4 bg-blue-50/60 px-4"
                        )}
                    >
                        <span className="font-semibold text-slate-600">{f.label}</span>
                        <span className="min-w-0">
                            {edit && f.targets.length > 0 ? (
                                <FieldInput f={f} value={edit.draft[`${group}|${f.key}`] ?? f.raw ?? ""} onChange={(v) => edit.set(`${group}|${f.key}`, v)} />
                            ) : (
                                <span className={cn("break-words", f.value ? "text-slate-900" : "text-slate-400 italic")}>
                                    {f.value ?? (f.status === "waiting" ? "—" : "Not in the documents")}
                                </span>
                            )}
                            {edit && f.targets.length === 0 && f.value && (
                                <span className="block text-xs text-slate-500">Added up from more than one timesheet: change it in each timesheet's Billing Details.</span>
                            )}
                            {f.note && <span className="block text-xs text-amber-800">{f.note}</span>}
                        </span>
                        {f.status === "waiting" ? (
                            <span className="inline-flex items-center gap-1 text-xs text-slate-500">
                                <Clock className="size-3.5" /> waiting for timesheet
                            </span>
                        ) : f.status === "missing" ? (
                            <span />
                        ) : (
                            <span className="inline-flex items-center gap-2">
                                <button
                                    type="button"
                                    onClick={() => onOpen({ group, key: f.key })}
                                    className={cn(
                                        "inline-flex items-center gap-1 text-xs font-medium hover:underline",
                                        f.status === "check" ? "text-amber-800" : "text-emerald-700"
                                    )}
                                >
                                    <Sparkles className="size-3.5" />
                                    {f.from || "see source"}
                                </button>
                                {f.status === "ok" ? (
                                    <CircleCheck className="size-4 text-emerald-600" aria-label="Checked" />
                                ) : (
                                    <span className="rounded-full border border-amber-300 bg-amber-50 px-2 text-[11px] font-semibold text-amber-800">check</span>
                                )}
                            </span>
                        )}
                    </div>
                )
            })}
        </div>
    )
}

function FieldInput({ f, value, onChange }: { f: InvoiceField; value: string; onChange: (v: string) => void }) {
    const cls = "h-9 w-full max-w-xs rounded-md border border-slate-300 bg-white px-2.5 text-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-200 focus:outline-none"
    const label = `${f.label}`
    if (f.kind === "currency")
        return (
            <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} className={cls}>
                {!value && <option value="">Choose…</option>}
                {CURRENCIES.map((c) => (
                    <option key={c.code} value={c.code}>
                        {currencyLabel(c.code)}
                    </option>
                ))}
            </select>
        )
    if (f.kind === "days")
        return (
            <span className="inline-flex items-center gap-2">
                <input aria-label={label} type="number" min="0" step="1" value={value} onChange={(e) => onChange(e.target.value)} className={cn(cls, "w-24")} />
                <span className="text-slate-500">days</span>
            </span>
        )
    const type = f.kind === "money" || f.kind === "number" ? "number" : f.kind === "email" ? "email" : "text"
    return <input aria-label={label} type={type} min={type === "number" ? "0" : undefined} step={type === "number" ? "any" : undefined} value={value} onChange={(e) => onChange(e.target.value)} className={cls} />
}
