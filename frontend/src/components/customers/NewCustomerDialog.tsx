import { useEffect, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Building2, CircleCheck, FileText, LoaderCircle, Sparkles, TriangleAlert, Upload, X } from "lucide-react"
import { apiGet, apiSend, apiUploadMany } from "@/lib/api"
import { ACCEPTED_FILES } from "@/lib/customer-documents"
import { formatCurrency } from "@/lib/currency"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog"

type FieldKey = "company" | "name" | "email" | "phone" | "billing_address"
type DraftField = { value: string | null; source: string | null; source_file?: string; warning: string | null }
type Draft = {
    state: "reading" | "ready"
    documents: { id: string; filename: string; doc_type: string; status: string; error: string | null; read: boolean }[]
    fields?: Record<FieldKey, DraftField>
    choices?: { company: string; role: string; default: boolean }[]
    existing?: { id: string; name: string; archived?: boolean } | null
    also_found?: {
        payment_terms_days: number | null
        currency: string | null
        po_number: string | null
        consultants: { name: string; rate: string | null; unit: string | null }[]
        more_consultants: number
        end_client: string | null
    }
    review_count?: number
    note?: string
}

const FIELDS: { key: FieldKey; label: string; type?: string; area?: boolean }[] = [
    { key: "company", label: "Company" },
    { key: "name", label: "Contact Name" },
    { key: "email", label: "Email", type: "email" },
    { key: "phone", label: "Phone", type: "tel" },
    { key: "billing_address", label: "Billing Address", area: true },
]
const TYPE: Record<string, string> = { msa: "MSA", po: "PO", sow: "SOW", rate_card: "Rate card", timesheet: "Timesheet", other: "Other" }
const EMPTY: Record<FieldKey, string> = { company: "", name: "", email: "", phone: "", billing_address: "" }
const UNIT: Record<string, string> = { hour: "hr", day: "day", week: "week", month: "month", fixed: "fixed" }

/** New Customer: fill it in by hand, or from the customer's documents (MSA / PO / SOW), checked before saving. */
export function NewCustomerDialog({
    open,
    onOpenChange,
    businessId,
    onCreated,
    onOpenExisting,
}: {
    open: boolean
    onOpenChange: (open: boolean) => void
    businessId: string
    onCreated: (customerId: string) => void
    onOpenExisting: (customerId: string) => void
}) {
    const queryClient = useQueryClient()
    const base = `/api/businesses/${businessId}`
    const inputRef = useRef<HTMLInputElement>(null)
    const [form, setForm] = useState(EMPTY)
    const [touched, setTouched] = useState<Set<FieldKey>>(new Set())
    const [docIds, setDocIds] = useState<string[]>([])
    const [rejected, setRejected] = useState<string[]>([])
    const [error, setError] = useState<string | null>(null)
    const [filledFrom, setFilledFrom] = useState<string>("") // the doc ids the form was last filled from
    const [saved, setSaved] = useState(false)

    useEffect(() => {
        if (open) {
            setForm(EMPTY)
            setTouched(new Set())
            setDocIds([])
            setRejected([])
            setError(null)
            setFilledFrom("")
            setSaved(false)
        }
    }, [open])

    const upload = useMutation({
        mutationFn: (files: File[]) =>
            apiUploadMany<{ uploaded: { id: string }[]; rejected: { filename: string; reason: string }[] }>(`${base}/document-inbox`, files),
        onSuccess: (r) => {
            setDocIds((ids) => [...ids, ...r.uploaded.map((d) => d.id)].slice(0, 10))
            setRejected(r.rejected.map((x) => `${x.filename}: ${x.reason}`))
        },
        onError: (e) => setError((e as Error).message),
    })

    const draftQ = useQuery({
        queryKey: ["customer-draft", businessId, docIds.join(",")],
        queryFn: () => apiSend<Draft>("POST", `${base}/document-inbox/customer-draft`, { document_ids: docIds }),
        enabled: open && docIds.length > 0,
        refetchInterval: (q) => ((q.state.data as Draft | undefined)?.state === "reading" ? 2000 : false),
    })
    const draft = docIds.length ? draftQ.data : undefined
    const ready = draft?.state === "ready" ? draft : undefined

    // fill the form once the documents are read (fields the user typed in are kept)
    useEffect(() => {
        if (!ready?.fields) return
        const key = docIds.join(",")
        if (filledFrom === key) return
        setFilledFrom(key)
        setForm((f) => {
            const next = { ...f }
            for (const { key: k } of FIELDS) if (!touched.has(k) && ready.fields![k]?.value) next[k] = ready.fields![k].value ?? ""
            return next
        })
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [ready, docIds])

    const create = useMutation({
        mutationFn: () => {
            const body = {
                company: form.company.trim() || null,
                name: form.name.trim() || form.company.trim(),
                email: form.email.trim() || null,
                phone: form.phone.trim() || null,
                billing_address: form.billing_address.trim() || null,
            }
            return docIds.length
                ? apiSend<{ customer_id: string }>("POST", `${base}/document-inbox/create-customer-from-documents`, { ...body, document_ids: docIds })
                : apiSend<{ id: string }>("POST", `${base}/customers`, body).then((c) => ({ customer_id: c.id }))
        },
        onSuccess: (r) => {
            setSaved(true)
            void queryClient.invalidateQueries()
            onOpenChange(false)
            onCreated(r.customer_id)
        },
        onError: (e) => setError((e as Error).message),
    })

    // file the documents under an existing customer instead
    const fileThere = useMutation({
        mutationFn: async (customerId: string) => {
            for (const id of docIds) await apiSend("PATCH", `${base}/document-inbox/${id}`, { customer_id: customerId })
            return customerId
        },
        onSuccess: (customerId) => {
            setSaved(true)
            void queryClient.invalidateQueries()
            onOpenChange(false)
            onOpenExisting(customerId)
        },
        onError: (e) => setError((e as Error).message),
    })

    // an archived customer: bring it back (and file the documents there)
    const restoreThere = useMutation({
        mutationFn: async (customerId: string) => {
            await apiSend("POST", `${base}/customers/${customerId}/restore`)
            for (const id of docIds) await apiSend("PATCH", `${base}/document-inbox/${id}`, { customer_id: customerId })
            return customerId
        },
        onSuccess: (customerId) => {
            setSaved(true)
            void queryClient.invalidateQueries()
            onOpenChange(false)
            onOpenExisting(customerId)
        },
        onError: (e) => setError((e as Error).message),
    })

    // typing a company name an archived customer has: offer to restore it instead of a second one
    const [nameToCheck, setNameToCheck] = useState("")
    useEffect(() => {
        const t = setTimeout(() => setNameToCheck(form.company.trim()), 400)
        return () => clearTimeout(t)
    }, [form.company])
    const archivedQ = useQuery({
        queryKey: ["customer-archived-match", businessId, nameToCheck],
        queryFn: () => apiGet<{ id: string; name: string } | null>(`${base}/customers/archived-match`, { name: nameToCheck }),
        enabled: open && nameToCheck.length >= 2 && !ready?.existing,
    })
    const archivedMatch = !ready?.existing && nameToCheck === form.company.trim() && archivedQ.data?.id ? archivedQ.data : null

    // closing without saving: the uploaded documents aren't kept
    function close(o: boolean) {
        if (!o && !saved && docIds.length && !create.isPending) {
            for (const id of docIds) void apiSend("DELETE", `${base}/document-inbox/${id}`).catch(() => {})
            void queryClient.invalidateQueries({ queryKey: ["document-inbox"] })
        }
        onOpenChange(o)
    }

    function removeDoc(id: string) {
        void apiSend("DELETE", `${base}/document-inbox/${id}`).catch(() => {})
        setDocIds((ids) => ids.filter((x) => x !== id))
        setFilledFrom("")
    }

    const set = (k: FieldKey) => (e: { target: { value: string } }) => {
        setForm((f) => ({ ...f, [k]: e.target.value }))
        setTouched((t) => new Set(t).add(k))
    }
    const reading = docIds.length > 0 && draft?.state !== "ready"
    const emailOk = !form.email.trim() || /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email.trim())
    const canSave = (form.company.trim() || form.name.trim()) && emailOk && !reading && !create.isPending
    const a = ready?.also_found
    const alsoFound = a
        ? [
              a.payment_terms_days != null ? `Net ${a.payment_terms_days}` : null,
              a.currency,
              a.po_number ? `PO ${a.po_number}` : null,
              a.consultants.length
                  ? `${a.consultants.length + a.more_consultants} consultant${a.consultants.length + a.more_consultants === 1 ? "" : "s"}: ` +
                    a.consultants
                        .map((c) => (c.rate ? `${c.name} (${a.currency ? formatCurrency(c.rate, a.currency) : c.rate}/${UNIT[c.unit ?? ""] ?? c.unit ?? "?"})` : c.name))
                        .join(", ")
                  : null,
              a.end_client ? `end client: ${a.end_client}` : null,
          ].filter(Boolean)
        : []

    return (
        <Dialog open={open} onOpenChange={close}>
            <DialogContent className="max-h-[calc(100vh-2rem)] overflow-y-auto sm:max-w-xl">
                <DialogHeader>
                    <DialogTitle>New Customer</DialogTitle>
                </DialogHeader>

                {docIds.length === 0 ? (
                    <div
                        className="flex flex-col items-center gap-2 rounded-xl border-2 border-dashed border-blue-300 bg-blue-50/50 px-6 py-5 text-center"
                        onDragOver={(e) => e.preventDefault()}
                        onDrop={(e) => {
                            e.preventDefault()
                            const files = Array.from(e.dataTransfer.files)
                            if (files.length) upload.mutate(files.slice(0, 10))
                        }}
                    >
                        <Upload className="size-7 text-blue-600" />
                        <p className="font-semibold text-slate-900">Fill from documents</p>
                        <p className="text-sm text-slate-600">
                            Drop the customer's <b>MSA, PO or SOW</b> (one or more). We'll read them and fill this in for you to check.
                        </p>
                        <button
                            type="button"
                            onClick={() => inputRef.current?.click()}
                            disabled={upload.isPending}
                            className="mt-1 rounded-full border border-blue-600 px-4 py-1.5 text-sm font-semibold text-blue-700 hover:bg-blue-50 disabled:opacity-50"
                        >
                            {upload.isPending ? "Uploading…" : "Choose Files"}
                        </button>
                        <p className="text-xs text-slate-500">Best: MSA (legal name, address) + PO (billing email, bill-to address). PDF, Word, Excel or a scan.</p>
                        <input
                            ref={inputRef}
                            type="file"
                            multiple
                            accept={ACCEPTED_FILES}
                            className="hidden"
                            onChange={(e) => {
                                const files = Array.from(e.target.files ?? [])
                                if (files.length) upload.mutate(files.slice(0, 10))
                                e.target.value = ""
                            }}
                        />
                    </div>
                ) : (
                    <div className="flex flex-col gap-2">
                        {reading && <p className="text-sm font-semibold text-slate-800">Reading {docIds.length === 1 ? "the document" : `${docIds.length} documents`}…</p>}
                        {(draft?.documents ?? docIds.map((id) => ({ id, filename: "Uploading…", doc_type: "", read: false, error: null, status: "" }))).map((d) => (
                            <div key={d.id} className="flex items-center gap-2 rounded-md border border-slate-200 bg-white px-3 py-2 text-sm">
                                <FileText className="size-4 shrink-0 text-slate-500" />
                                <span className="flex-1 truncate text-slate-800" title={d.error ?? undefined}>
                                    {d.filename}
                                </span>
                                {d.read && d.doc_type && <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs font-semibold text-slate-600">{TYPE[d.doc_type] ?? d.doc_type}</span>}
                                {d.read ? (
                                    d.status === "extracted" ? <CircleCheck className="size-4 text-emerald-600" /> : <TriangleAlert className="size-4 text-amber-600" aria-label="Couldn't read" />
                                ) : (
                                    <LoaderCircle className="size-4 animate-spin text-blue-600" />
                                )}
                                <button type="button" aria-label={`Remove ${d.filename}`} onClick={() => removeDoc(d.id)} className="text-slate-400 hover:text-slate-700">
                                    <X className="size-4" />
                                </button>
                            </div>
                        ))}
                        {reading && <p className="text-xs text-slate-500">Usually 10–30 seconds. The form fills in as soon as they're read.</p>}
                        {!reading && docIds.length < 10 && (
                            <button type="button" onClick={() => inputRef.current?.click()} className="self-start text-sm font-semibold text-blue-700 hover:underline">
                                + Add another document
                            </button>
                        )}
                        <input
                            ref={inputRef}
                            type="file"
                            multiple
                            accept={ACCEPTED_FILES}
                            className="hidden"
                            onChange={(e) => {
                                const files = Array.from(e.target.files ?? [])
                                if (files.length) upload.mutate(files.slice(0, 10 - docIds.length))
                                e.target.value = ""
                            }}
                        />
                    </div>
                )}
                {rejected.length > 0 && <p className="text-sm text-amber-800">Not added: {rejected.join("; ")}</p>}

                {ready?.existing ? (
                    <div className="flex items-start gap-2 rounded-md bg-amber-50 px-3 py-3 text-sm text-amber-900">
                        <Building2 className="mt-0.5 size-4 shrink-0" />
                        <div>
                            <p>
                                <b>{ready.existing.name}</b> is already a customer{ready.existing.archived ? <> (<b>archived</b>)</> : null}, so a new one isn't made.
                            </p>
                            <div className="mt-2 flex flex-wrap gap-2">
                                <button type="button" onClick={() => { setSaved(true); onOpenChange(false); onOpenExisting(ready.existing!.id) }} className="rounded-full border border-blue-600 px-3 py-1 text-xs font-semibold text-blue-700">
                                    Open {ready.existing.name}
                                </button>
                                {ready.existing.archived ? (
                                    <button type="button" disabled={restoreThere.isPending} onClick={() => restoreThere.mutate(ready.existing!.id)} className="rounded-full bg-blue-600 px-3 py-1 text-xs font-semibold text-white disabled:opacity-50">
                                        {restoreThere.isPending ? "Restoring…" : "Restore & Save Documents"}
                                    </button>
                                ) : (
                                    <button type="button" disabled={fileThere.isPending} onClick={() => fileThere.mutate(ready.existing!.id)} className="rounded-full bg-blue-600 px-3 py-1 text-xs font-semibold text-white disabled:opacity-50">
                                        {fileThere.isPending ? "Saving…" : `Save documents to ${ready.existing.name}`}
                                    </button>
                                )}
                            </div>
                        </div>
                    </div>
                ) : (
                    ready?.fields && (
                        <div className="flex items-start gap-2 rounded-md bg-emerald-50 px-3 py-2 text-sm text-emerald-900">
                            <CircleCheck className="mt-0.5 size-4 shrink-0 text-emerald-600" />
                            <span>
                                Filled from your documents. <b>Check the details</b>
                                {ready.review_count ? ` (${ready.review_count} need${ready.review_count === 1 ? "s" : ""} a look)` : ""}, then create the customer.
                            </span>
                        </div>
                    )
                )}
                {ready?.note && <p className="rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-900">{ready.note}</p>}

                {ready?.choices && ready.choices.length > 0 && !ready.existing && (
                    <div className="rounded-md bg-blue-50 px-3 py-3 text-sm text-blue-950">
                        <p className="mb-2">{ready.choices.length > 1 ? "The documents name more than one company. Who do you invoice?" : "Is this who you invoice?"}</p>
                        {ready.choices.map((c) => (
                            <label key={c.company} className="mt-1.5 flex cursor-pointer items-start gap-2">
                                <input
                                    type="radio"
                                    name="bill-who"
                                    className="mt-1 size-4"
                                    checked={form.company === c.company}
                                    onChange={() => {
                                        setForm((f) => ({ ...f, company: c.company }))
                                        setTouched((t) => new Set(t).add("company"))
                                    }}
                                />
                                <span>
                                    <b>{c.company}</b>
                                    <br />
                                    <span className="text-xs text-slate-600">
                                        {c.role}
                                        {c.default ? " · usual choice" : ""}
                                    </span>
                                </span>
                            </label>
                        ))}
                    </div>
                )}

                {docIds.length === 0 && (
                    <div className="flex items-center gap-3 text-xs text-slate-400">
                        <div className="h-px flex-1 bg-slate-200" />
                        or fill it in yourself
                        <div className="h-px flex-1 bg-slate-200" />
                    </div>
                )}

                <form
                    className={cn("flex flex-col gap-3", reading && "pointer-events-none opacity-60")}
                    onSubmit={(e) => {
                        e.preventDefault()
                        setError(null)
                        if (!form.company.trim() && !form.name.trim()) return setError("Enter the company (or a contact name).")
                        if (!emailOk) return setError("That email doesn't look right.")
                        create.mutate()
                    }}
                >
                    {FIELDS.map(({ key, label, type, area }) => {
                        const f = ready?.fields?.[key]
                        const fromDoc = f?.value && form[key] === f.value
                        const warn = fromDoc || (key === "company" && !form.company) ? f?.warning : null
                        const archivedHere = key === "company" ? archivedMatch : null
                        const cls = cn(
                            "w-full rounded-md border px-3 text-sm focus:border-blue-500 focus:outline-none",
                            warn || archivedHere ? "border-amber-400 bg-amber-50" : "border-slate-300",
                            area ? "py-2" : "h-10"
                        )
                        return (
                            <div key={key} className="flex flex-col gap-1">
                                <div className="flex items-center justify-between gap-2">
                                    <label htmlFor={`nc-${key}`} className="text-sm font-semibold text-slate-800">
                                        {label}
                                    </label>
                                    {fromDoc && f?.source && !warn && (
                                        <span className="inline-flex items-center gap-1 text-xs text-emerald-700" title={f.source_file}>
                                            <Sparkles className="size-3" />
                                            from {f.source}
                                        </span>
                                    )}
                                </div>
                                {area ? (
                                    <textarea id={`nc-${key}`} rows={2} value={form[key]} onChange={set(key)} className={cls} />
                                ) : (
                                    <input id={`nc-${key}`} type={type ?? "text"} value={form[key]} onChange={set(key)} className={cls} />
                                )}
                                {warn && (
                                    <span className="flex items-start gap-1 text-xs text-amber-800">
                                        <TriangleAlert className="mt-0.5 size-3.5 shrink-0" />
                                        {warn}
                                    </span>
                                )}
                                {archivedHere && (
                                    <span className="flex flex-wrap items-start gap-1 text-xs text-amber-800">
                                        <TriangleAlert className="mt-0.5 size-3.5 shrink-0" />
                                        An archived customer has this name ({archivedHere.name}).
                                        <button
                                            type="button"
                                            disabled={restoreThere.isPending}
                                            onClick={() => restoreThere.mutate(archivedHere.id)}
                                            className="font-semibold text-blue-700 hover:underline disabled:opacity-50"
                                        >
                                            {restoreThere.isPending ? "Restoring…" : "Restore it"}
                                        </button>
                                        instead of making a second one?
                                    </span>
                                )}
                            </div>
                        )
                    })}

                    {alsoFound.length > 0 && (
                        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm">
                            <p className="mb-1 font-semibold text-slate-800">Also found (used when you invoice them)</p>
                            <p className="text-slate-600">{alsoFound.join(" · ")}</p>
                        </div>
                    )}
                    {docIds.length > 0 && !ready?.existing && (
                        <p className="text-xs text-slate-500">
                            {docIds.length === 1 ? "The document" : `All ${docIds.length} documents`} will be saved under this customer (its Documents tab and the
                            Documents page).
                        </p>
                    )}
                    {error && <p className="text-sm text-red-600">{error}</p>}
                    <div className="flex justify-end gap-2">
                        <Button type="button" variant="outline" onClick={() => close(false)}>
                            Cancel
                        </Button>
                        {!ready?.existing && (
                            <Button type="submit" disabled={!canSave}>
                                {create.isPending ? "Creating…" : "Create Customer"}
                            </Button>
                        )}
                    </div>
                </form>
            </DialogContent>
        </Dialog>
    )
}
