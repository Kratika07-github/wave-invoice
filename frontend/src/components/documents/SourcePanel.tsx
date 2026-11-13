import { useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { CircleCheck, Eye, FileSpreadsheet, FileText, LoaderCircle, Pencil, Sparkles, X } from "lucide-react"
import { apiSend } from "@/lib/api"
import { formatDate } from "@/lib/format"
import { fromLabel, openDocument, type SourceRef } from "@/lib/field-sources"
import { cn } from "@/lib/utils"

/** "✨ from PO" next to a filled value. Click: show where it came from. */
export function FromTag({
    refs,
    onOpen,
    edited = false,
    note,
    className,
}: {
    refs: SourceRef[]
    /** other documents disagree: "SOW says 80.00" */
    note?: string | null
    onOpen: () => void
    /** the user changed the value after it was filled */
    edited?: boolean
    className?: string
}) {
    if (edited) return <span className={cn("text-xs font-medium text-violet-700", className)}>edited by you</span>
    if (!refs.length) return null
    const label = fromLabel(refs)
    const check = !!note || refs.some((r) => r.review && !r.confirmed)
    return (
        <button
            type="button"
            onClick={onOpen}
            title="See where this came from"
            className={cn(
                "inline-flex flex-wrap items-center gap-x-1 text-xs font-medium hover:underline",
                check ? "text-amber-800" : "text-emerald-700",
                className
            )}
        >
            <span className="inline-flex items-center gap-1 whitespace-nowrap">
                <Sparkles className="size-3.5 shrink-0" />
                {label}
            </span>
            {note && <span className="block w-full text-[11px] font-normal">{note}</span>}
        </button>
    )
}

/** Where one value came from: the document, the line in it, and
 *  Looks Right / Change / Open The Full Document. */
export function SourcePanel({
    businessId,
    title,
    refs,
    onClose,
    onChange,
    onConfirmed,
}: {
    businessId: string
    /** e.g. "Overtime Rate" */
    title: string
    refs: SourceRef[]
    onClose: () => void
    /** "Change": open this document's Billing Details */
    onChange: (docId: string) => void
    onConfirmed?: (ref: SourceRef) => void
}) {
    return (
        <div className="flex flex-col gap-5 p-5">
            <div className="flex items-start justify-between gap-3">
                <p className="text-xs font-semibold tracking-wide text-slate-500 uppercase">{title} came from</p>
                <button type="button" onClick={onClose} aria-label="Close" className="text-slate-400 hover:text-slate-700">
                    <X className="size-5" />
                </button>
            </div>
            {refs.length === 0 && <p className="text-sm text-slate-600">This wasn't found in any document.</p>}
            {refs.map((r) => (
                <OneSource key={`${r.doc_id}:${r.path}`} businessId={businessId} r={r} onChange={onChange} onConfirmed={onConfirmed} />
            ))}
        </div>
    )
}

function OneSource({
    businessId,
    r,
    onChange,
    onConfirmed,
}: {
    businessId: string
    r: SourceRef
    onChange: (docId: string) => void
    onConfirmed?: (ref: SourceRef) => void
}) {
    const queryClient = useQueryClient()
    const [error, setError] = useState<string | null>(null)
    const [done, setDone] = useState(r.confirmed)
    const confirm = useMutation({
        // Same as "Looks Right" in Billing Details: the AI's own value, saved as checked.
        mutationFn: () => apiSend("PATCH", `/api/businesses/${businessId}/document-inbox/${r.doc_id}/details`, { changes: { [r.path]: r.value } }),
        onMutate: () => setError(null),
        onSuccess: () => {
            setDone(true)
            onConfirmed?.({ ...r, confirmed: true, review: false })
            queryClient.invalidateQueries({ queryKey: ["document-inbox", businessId] })
            queryClient.invalidateQueries({ queryKey: ["doc-details", r.doc_id] })
            queryClient.invalidateQueries({ queryKey: ["customer-documents"] })
        },
        onError: (e) => setError((e as Error).message),
    })
    const sheet = r.doc_type === "timesheet" || /\.(xlsx?|csv)$/i.test(r.filename)
    const Icon = sheet ? FileSpreadsheet : FileText
    const shown = r.value === null || r.value === undefined ? "—" : String(r.value)

    return (
        <div className="flex flex-col gap-3">
            <div>
                <p className="flex items-center gap-1.5 font-semibold break-all text-slate-900">
                    <Icon className="size-4 shrink-0" />
                    {r.filename}
                </p>
                <p className="text-xs text-slate-500">
                    {r.type_label}
                    {r.uploaded_at && ` · uploaded ${formatDate(r.uploaded_at)}`}
                </p>
            </div>
            {r.entered_by_you ? (
                <p className="rounded-lg border border-violet-200 bg-violet-50 px-3 py-2 text-sm text-violet-900">You entered this in Billing Details.</p>
            ) : r.lines.length > 0 ? (
                <div className="overflow-x-auto rounded-lg border border-slate-200 bg-slate-50 p-3 font-mono text-[11px] leading-5 text-slate-500">
                    {r.lines.map((ln, i) => (
                        <div key={i} className="whitespace-pre-wrap">
                            {i === r.highlight ? <mark className="rounded bg-yellow-200 px-0.5 text-slate-900">{ln}</mark> : ln}
                        </div>
                    ))}
                </div>
            ) : (
                <p className="text-sm text-slate-500">The exact line couldn't be found in the text. Open the document to check it.</p>
            )}
            <p className="text-sm text-slate-800">
                Read as <span className="font-semibold">{shown}</span>
            </p>
            {error && <p className="text-sm text-red-700">{error}</p>}
            <div className="grid grid-cols-2 gap-2">
                {done || r.entered_by_you ? (
                    <span className="inline-flex items-center justify-center gap-1.5 rounded-md bg-emerald-50 px-3 py-2 text-sm font-semibold text-emerald-800">
                        <CircleCheck className="size-4" /> {r.entered_by_you ? "Entered By You" : "Checked"}
                    </span>
                ) : (
                    <button
                        type="button"
                        onClick={() => confirm.mutate()}
                        disabled={confirm.isPending || r.value === null}
                        className="inline-flex items-center justify-center gap-1.5 rounded-md bg-emerald-600 px-3 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
                    >
                        {confirm.isPending ? <LoaderCircle className="size-4 animate-spin" /> : <CircleCheck className="size-4" />}
                        Looks Right
                    </button>
                )}
                <button
                    type="button"
                    onClick={() => onChange(r.doc_id)}
                    className="inline-flex items-center justify-center gap-1.5 rounded-md border border-slate-300 px-3 py-2 text-sm font-semibold text-slate-800 hover:bg-slate-50"
                >
                    <Pencil className="size-4" /> Change
                </button>
                <button
                    type="button"
                    onClick={() => openDocument(businessId, r).catch((e) => setError((e as Error).message))}
                    className="col-span-2 inline-flex items-center justify-center gap-1.5 rounded-md border border-blue-300 px-3 py-2 text-sm font-semibold text-blue-700 hover:bg-blue-50"
                >
                    <Eye className="size-4" /> Open The Full Document
                </button>
            </div>
        </div>
    )
}
