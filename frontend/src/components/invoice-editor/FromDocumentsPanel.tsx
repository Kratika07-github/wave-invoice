import { useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { Link } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { CircleAlert, FileSpreadsheet, FileText, LoaderCircle, RefreshCw, Sparkles, Upload } from "lucide-react"
import { apiGet, apiSend, apiUploadMany } from "@/lib/api"
import { ACCEPTED_FILES, BUSY_STATUSES, DOC_TYPES, type AiStatus, type CustomerDocument, type UploadResult } from "@/lib/customer-documents"
import { formatDate } from "@/lib/format"
import type { FillProposal, FillResult, FillSnapshot } from "@/lib/invoice-fill"
import { cn } from "@/lib/utils"

const STATUS_TEXT: Record<string, string> = {
    processing: "Reading…",
    extracting: "Extracting…",
    text_ready: "Not Extracted",
    scanned: "Scanned — couldn't read",
    failed: "Failed",
}

/** The "From documents" tab of the invoice editor: pick the customer's
 *  documents (or upload a new timesheet here) and fill the form below. */
export function FromDocumentsPanel({
    businessId,
    customerId,
    invoiceId,
    customerName,
    filledLabel,
    fillSource,
    canRefill,
    onFill,
    onRefill,
}: {
    businessId: string
    customerId: string
    /** The invoice being edited (refilling it shouldn't warn about itself). */
    invoiceId?: string
    customerName: string | null
    /** Label of the proposal currently in the form, if any. */
    filledLabel: string | null
    fillSource: FillSnapshot | null
    canRefill: boolean
    onFill: (result: FillResult, proposal: FillProposal) => void
    onRefill: (result: FillResult, proposal: FillProposal) => void
}) {
    const queryClient = useQueryClient()
    const inputRef = useRef<HTMLInputElement>(null)
    const [selected, setSelected] = useState<Set<string>>(new Set())
    const [touched, setTouched] = useState(false)
    const [result, setResult] = useState<FillResult | null>(null)
    const [error, setError] = useState<string | null>(null)
    const [rejected, setRejected] = useState<UploadResult["rejected"]>([])

    const base = `/api/businesses/${businessId}/customers/${customerId}/documents`
    const listKey = ["customer-documents", businessId, customerId]
    const aiQ = useQuery({
        queryKey: ["ai-status", businessId],
        queryFn: () => apiGet<AiStatus>(`/api/businesses/${businessId}/ai-status`),
        staleTime: 60_000,
    })
    const docsQ = useQuery({
        queryKey: listKey,
        queryFn: () => apiGet<CustomerDocument[]>(base),
        enabled: !!customerId,
        refetchInterval: (q) => (q.state.data?.some((d) => BUSY_STATUSES.includes(d.status)) ? 2000 : false),
    })
    const docs = useMemo(() => docsQ.data ?? [], [docsQ.data])
    const extracted = docs.filter((d) => d.status === "extracted")
    const busy = docs.some((d) => BUSY_STATUSES.includes(d.status))

    // Tick every extracted document by default, and newly extracted ones as
    // they finish (until the user changes the selection themselves).
    useEffect(() => {
        if (touched) return
        setSelected(new Set(docs.filter((d) => d.status === "extracted").map((d) => d.id)))
    }, [docs, touched])

    // Different customer -> start over.
    useEffect(() => {
        setTouched(false)
        setResult(null)
        setError(null)
    }, [customerId])

    const upload = useMutation({
        mutationFn: (files: File[]) => apiUploadMany<UploadResult>(base, files),
        onMutate: () => {
            setRejected([])
            setError(null)
        },
        onSuccess: (res) => {
            setRejected(res.rejected)
            setTouched(false) // let the new files be ticked once extracted
            queryClient.invalidateQueries({ queryKey: listKey })
            queryClient.invalidateQueries({ queryKey: ["customer-document-counts", businessId] })
        },
        onError: (e) => setError((e as Error).message),
    })

    const fill = useMutation({
        mutationFn: () => apiSend<FillResult>("POST", `${base}/fill-invoice`, { document_ids: [...selected], invoice_id: invoiceId ?? null }),
        onSuccess: (res) => {
            setResult(res)
            setError(null)
            if (res.proposals.length === 1) onFill(res, res.proposals[0])
        },
        onError: (e) => setError((e as Error).message),
    })
    const refill = useMutation({
        mutationFn: () => apiSend<FillResult>("POST", `${base}/fill-invoice`, { document_ids: null, invoice_id: invoiceId ?? null }),
        onSuccess: (res) => {
            const p = res.proposals.find((x) => x.label === fillSource?.proposal_label) ?? res.proposals[0]
            if (p) onRefill(res, p)
            else setError("The documents no longer give anything to fill.")
        },
        onError: (e) => setError((e as Error).message),
    })

    if (!customerId) {
        return (
            <Box>
                <p className="text-slate-700">
                    First choose the customer in the <span className="font-semibold">Bill To</span> box below. Their documents will show up
                    here.
                </p>
            </Box>
        )
    }

    const changedSinceFill =
        canRefill &&
        fillSource &&
        docs.some((d) => d.status === "extracted" && d.extracted_at && Date.parse(d.extracted_at) > Date.parse(fillSource.filled_at))

    return (
        <Box>
            {aiQ.isSuccess && !aiQ.data.enabled && (
                <p className="mb-4 rounded-md bg-blue-50 px-3 py-2 text-sm text-blue-900">
                    AI extraction is off, so documents can't be read yet. Add <code>GROQ_API_KEY</code> to <code>backend/.env</code> and
                    restart the backend.
                </p>
            )}

            {changedSinceFill && (
                <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-md border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900">
                    <span>This customer's documents changed after this invoice was filled.</span>
                    <button
                        type="button"
                        onClick={() => refill.mutate()}
                        disabled={refill.isPending}
                        className="inline-flex items-center gap-1.5 font-semibold text-amber-900 underline-offset-2 hover:underline"
                    >
                        <RefreshCw className={cn("size-4", refill.isPending && "animate-spin")} />
                        Refill Unchanged Fields
                    </button>
                </div>
            )}

            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <p className="font-semibold text-slate-900">
                    Documents For {customerName ?? "this customer"}
                    {docs.length > 0 && <span className="ml-1 font-normal text-slate-500">({docs.length})</span>}
                </p>
                <button
                    type="button"
                    onClick={() => inputRef.current?.click()}
                    disabled={upload.isPending}
                    className="inline-flex items-center gap-1.5 text-sm font-semibold text-blue-700 hover:underline disabled:opacity-60"
                >
                    {upload.isPending ? <LoaderCircle className="size-4 animate-spin" /> : <Upload className="size-4" />}
                    Upload timesheet or document
                </button>
                <input
                    ref={inputRef}
                    type="file"
                    multiple
                    accept={ACCEPTED_FILES}
                    className="hidden"
                    onChange={(e) => {
                        const files = Array.from(e.target.files ?? [])
                        if (files.length) upload.mutate(files)
                        e.target.value = ""
                    }}
                />
            </div>

            {docsQ.isLoading && <div className="h-24 animate-pulse rounded bg-slate-100" />}
            {docsQ.isSuccess && docs.length === 0 && (
                <p className="rounded-md border border-dashed border-slate-300 px-4 py-6 text-center text-sm text-slate-600">
                    No documents yet. Upload this customer's MSA, PO and this month's timesheet, or add them on the{" "}
                    <Link to={`/sales/customers/${customerId}?tab=documents`} className="font-semibold text-blue-700 hover:underline">
                        customer's page
                    </Link>
                    .
                </p>
            )}

            {docs.length > 0 && (
                <ul className="divide-y divide-slate-100 rounded-md border border-slate-200 bg-white">
                    {docs.map((d) => {
                        const ok = d.status === "extracted"
                        const xl = /\.(xlsx|xlsm|csv)$/i.test(d.original_filename)
                        const Icon = xl ? FileSpreadsheet : FileText
                        return (
                            <li key={d.id}>
                                <label className={cn("flex items-center gap-3 px-3 py-2.5 text-sm", ok ? "cursor-pointer hover:bg-slate-50" : "opacity-70")}>
                                    <input
                                        type="checkbox"
                                        className="size-4 accent-blue-700"
                                        disabled={!ok}
                                        checked={ok && selected.has(d.id)}
                                        onChange={(e) => {
                                            setTouched(true)
                                            setSelected((s) => {
                                                const n = new Set(s)
                                                if (e.target.checked) n.add(d.id)
                                                else n.delete(d.id)
                                                return n
                                            })
                                        }}
                                    />
                                    <Icon className={cn("size-4 shrink-0", xl ? "text-green-700" : "text-red-600")} />
                                    <span className="min-w-0 flex-1 truncate text-slate-900" title={d.original_filename}>
                                        {d.original_filename}
                                    </span>
                                    <span className="hidden w-32 text-slate-500 sm:block">{DOC_TYPES.find((t) => t.value === d.doc_type)?.label}</span>
                                    <span className={cn("w-28 text-right text-xs", ok ? "text-slate-500" : "text-amber-700")}>
                                        {ok ? formatDate(d.uploaded_at) : (
                                            <span className="inline-flex items-center gap-1">
                                                {BUSY_STATUSES.includes(d.status) && <LoaderCircle className="size-3 animate-spin" />}
                                                {STATUS_TEXT[d.status] ?? d.status}
                                            </span>
                                        )}
                                    </span>
                                </label>
                            </li>
                        )
                    })}
                </ul>
            )}

            {rejected.length > 0 && (
                <p className="mt-3 text-sm text-red-700">
                    Not uploaded: {rejected.map((r) => `${r.filename} (${r.reason})`).join("; ")}
                </p>
            )}
            {error && (
                <p className="mt-3 flex items-start gap-1.5 text-sm text-red-700">
                    <CircleAlert className="mt-0.5 size-4 shrink-0" />
                    {error}
                </p>
            )}

            <div className="mt-4 flex flex-wrap items-center gap-3">
                <button
                    type="button"
                    onClick={() => fill.mutate()}
                    disabled={selected.size === 0 || fill.isPending}
                    className="inline-flex items-center gap-2 rounded-full bg-blue-700 px-5 py-2.5 font-semibold text-white hover:bg-blue-800 disabled:cursor-not-allowed disabled:bg-slate-300"
                >
                    {fill.isPending ? <LoaderCircle className="size-4 animate-spin" /> : <Sparkles className="size-4" />}
                    Fill invoice from documents
                </button>
                {busy && <span className="text-sm text-slate-500">Some documents are still being read…</span>}
                {!busy && extracted.length === 0 && docs.length > 0 && (
                    <span className="text-sm text-slate-500">No document has been extracted yet.</span>
                )}
            </div>

            {result && (
                <div className="mt-5 flex flex-col gap-3">
                    {result.notes.length > 0 && (
                        <ul className="list-disc pl-5 text-sm text-amber-800">
                            {result.notes.map((n) => (
                                <li key={n}>{n}</li>
                            ))}
                        </ul>
                    )}
                    {result.proposals
                        .filter((p) => p.existing_invoice)
                        .map((p) => (
                            <p key={`dup-${p.label}`} className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">
                                <span className="font-semibold">Already invoiced:</span>{" "}
                                {result.proposals.length > 1 ? `${p.label} for this period` : "this period"} is on invoice{" "}
                                <Link to={`/sales/invoices/${p.existing_invoice!.id}`} className="font-semibold underline">
                                    {p.existing_invoice!.number}
                                </Link>
                                . Check the timesheets before saving so the same hours aren't billed twice.
                            </p>
                        ))}
                    {result.proposals.length > 1 && (
                        <div>
                            <p className="mb-2 text-sm text-slate-700">
                                {result.split === "consultant"
                                    ? "The documents ask for a separate invoice per consultant."
                                    : "These consultants are on different purchase orders."}{" "}
                                That makes {result.proposals.length} invoices. Fill one, save it, then come back for the next.
                            </p>
                            <ul className="flex flex-col gap-2">
                                {result.proposals.map((p) => (
                                    <li
                                        key={p.label}
                                        className={cn(
                                            "flex flex-wrap items-center justify-between gap-2 rounded-md border px-3 py-2 text-sm",
                                            filledLabel === p.label ? "border-blue-300 bg-blue-50" : "border-slate-200 bg-white"
                                        )}
                                    >
                                        <span>
                                            <span className="font-semibold text-slate-900">{p.label}</span>
                                            <span className="ml-2 text-slate-500">
                                                {p.lines.length} {p.lines.length === 1 ? "line" : "lines"}
                                                {p.reference ? ` · PO ${p.reference}` : ""}
                                            </span>
                                        </span>
                                        {filledLabel === p.label ? (
                                            <span className="font-semibold text-blue-800">In the form below</span>
                                        ) : (
                                            <button type="button" onClick={() => onFill(result, p)} className="font-semibold text-blue-700 hover:underline">
                                                Fill This Invoice
                                            </button>
                                        )}
                                    </li>
                                ))}
                            </ul>
                        </div>
                    )}
                </div>
            )}
        </Box>
    )
}

function Box({ children }: { children: ReactNode }) {
    return <section className="mb-8 rounded-xl border border-blue-100 bg-blue-50/40 p-5">{children}</section>
}
