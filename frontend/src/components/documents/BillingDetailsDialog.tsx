import { useMemo, useState, type ReactNode } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Check, CircleCheck, LoaderCircle, Plus, RotateCcw, TriangleAlert } from "lucide-react"
import { apiGet, apiSend } from "@/lib/api"
import { cn } from "@/lib/utils"
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog"

// ---------------------------------------------------------------------------
// Shapes of GET/PATCH /document-inbox/{id}/details (app/core/document_edits.py)
// ---------------------------------------------------------------------------

type FieldValue = string | number | boolean | null
type Field = { path: string; value: FieldValue; review: boolean; edited: boolean; confirmed: boolean; ai_value: FieldValue }
type Details = {
    id: string
    original_filename: string
    doc_type: string
    status: string
    error: string | null
    fields: { top: Field[]; resources: Field[][]; timesheets: Field[][] }
    review_count: number
}

type Kind = "text" | "money" | "number" | "date" | "currency" | "select" | "email"

const LABELS: Record<string, string> = {
    "bill_to.name": "Customer (bill to)",
    "bill_to.email": "Customer email",
    "bill_to.address": "Billing address",
    "invoicing.send_to_email": "Send invoices to",
    po_number: "PO number",
    currency: "Currency",
    payment_terms_days: "Payment terms (days)",
    "invoicing.separate_invoice_per": "Invoices",
    "invoicing.frequency": "Invoice how often",
    name: "Name",
    role: "Role",
    kind: "Person or service",
    rate: "Rate",
    rate_unit: "Per",
    overtime_rate: "Overtime rate",
    start_date: "Start date",
    end_date: "End date",
    end_client: "End client",
    period_start: "Period from",
    period_end: "Period to",
    regular_hours: "Regular hours",
    overtime_hours: "Overtime hours",
    days_worked: "Days worked",
    leave_days: "Leave days",
    approved: "Approved",
}

const OPTIONS: Record<string, { value: string; label: string }[]> = {
    rate_unit: [
        { value: "hour", label: "Hour" },
        { value: "day", label: "Day" },
        { value: "week", label: "Week" },
        { value: "month", label: "Month" },
        { value: "fixed", label: "Fixed price" },
    ],
    kind: [
        { value: "person", label: "Person" },
        { value: "service", label: "Service" },
    ],
    separate_invoice_per: [
        { value: "none", label: "One invoice for all" },
        { value: "consultant", label: "One per consultant" },
        { value: "po", label: "One per PO" },
    ],
    frequency: [
        { value: "monthly", label: "Monthly" },
        { value: "semi_monthly", label: "Twice a month" },
        { value: "biweekly", label: "Every 2 weeks" },
        { value: "weekly", label: "Weekly" },
        { value: "milestone", label: "On milestones" },
        { value: "other", label: "Other" },
    ],
    approved: [
        { value: "true", label: "Yes" },
        { value: "false", label: "No" },
    ],
}

function keyOf(path: string): string {
    return path.split(".").pop()!
}

function kindOf(path: string): Kind {
    const k = keyOf(path)
    if (k in OPTIONS) return "select"
    if (k === "rate" || k === "overtime_rate") return "money"
    if (["payment_terms_days", "regular_hours", "overtime_hours", "days_worked", "leave_days"].includes(k)) return "number"
    if (k.endsWith("_date") || k === "period_start" || k === "period_end") return "date"
    if (k === "currency") return "currency"
    if (k.endsWith("email")) return "email"
    return "text"
}

function asText(v: FieldValue): string {
    if (v === null || v === undefined) return ""
    if (typeof v === "boolean") return v ? "true" : "false"
    return String(v)
}

function shown(path: string, v: FieldValue): string {
    if (v === null || v === undefined || v === "") return "blank"
    const opt = OPTIONS[keyOf(path)]?.find((o) => o.value === asText(v))
    return opt ? opt.label : asText(v)
}

const ROW_LIMIT = 50

export function BillingDetailsDialog({ businessId, docId, onClose }: { businessId: string; docId: string | null; onClose: () => void }) {
    return (
        <Dialog open={!!docId} onOpenChange={(v) => !v && onClose()}>
            <DialogContent className="max-h-[92vh] overflow-hidden sm:max-w-3xl">
                {docId && <DetailsBody key={docId} businessId={businessId} docId={docId} onClose={onClose} />}
            </DialogContent>
        </Dialog>
    )
}

function DetailsBody({ businessId, docId, onClose }: { businessId: string; docId: string; onClose: () => void }) {
    const queryClient = useQueryClient()
    const url = `/api/businesses/${businessId}/document-inbox/${docId}/details`
    const q = useQuery({ queryKey: ["doc-details", docId], queryFn: () => apiGet<Details>(url) })
    const [draft, setDraft] = useState<Record<string, string>>({})
    const [extraRows, setExtraRows] = useState(0)
    const [error, setError] = useState<string | null>(null)
    const [saved, setSaved] = useState(false)

    const data = q.data
    const isTimesheet = data?.doc_type === "timesheet"
    const listKey = isTimesheet ? "timesheets" : "resources"
    const fieldsByPath = useMemo(() => {
        const m: Record<string, Field> = {}
        if (!data) return m
        for (const f of data.fields.top) m[f.path] = f
        for (const sec of ["resources", "timesheets"] as const) for (const row of data.fields[sec]) for (const f of row) m[f.path] = f
        return m
    }, [data])

    const save = useMutation({
        mutationFn: ({ changes, undo }: { changes?: Record<string, string | null>; undo?: string[]; newRowsFrom?: number }) =>
            apiSend<Details>("PATCH", url, { changes, undo }),
        onMutate: () => {
            setError(null)
            setSaved(false)
        },
        onSuccess: (res, sent) => {
            // Keep whatever the user is still typing elsewhere; drop what was saved.
            const done = new Set([...Object.keys(sent.changes ?? {}), ...(sent.undo ?? [])])
            const isSentNewRow = (k: string) => {
                const m = k.match(/^(?:resources|timesheets)\.(\d+)\./)
                return sent.newRowsFrom !== undefined && !!m && Number(m[1]) >= sent.newRowsFrom
            }
            const savedRows = (res.fields as Details["fields"])[res.doc_type === "timesheet" ? "timesheets" : "resources"].length
            setDraft((d) => {
                const rest = Object.fromEntries(Object.entries(d).filter(([k]) => !done.has(k) && !isSentNewRow(k)))
                const pending = Object.keys(rest)
                    .map((k) => k.match(/^(?:resources|timesheets)\.(\d+)\./))
                    .filter((m): m is RegExpMatchArray => !!m)
                    .map((m) => Number(m[1]) + 1)
                setExtraRows(Math.max(0, ...pending) > savedRows ? Math.max(...pending) - savedRows : 0)
                return rest
            })
            queryClient.setQueryData(["doc-details", docId], res)
            queryClient.invalidateQueries({ queryKey: ["document-inbox", businessId] })
            queryClient.invalidateQueries({ queryKey: ["customer-documents"] })
            setSaved(true)
        },
        onError: (e) => setError((e as Error).message),
    })

    const changes = useMemo(() => {
        const out: Record<string, string | null> = {}
        for (const [path, v] of Object.entries(draft)) {
            const before = asText(fieldsByPath[path]?.value ?? null)
            if (v.trim() !== before) out[path] = v.trim() === "" ? null : v.trim()
        }
        return out
    }, [draft, fieldsByPath])
    const dirty = Object.keys(changes).length > 0

    if (q.isLoading || !data) {
        return (
            <>
                <DialogHeader>
                    <DialogTitle>Billing details</DialogTitle>
                </DialogHeader>
                {q.isError ? <p className="text-sm text-red-700">{(q.error as Error).message}</p> : <div className="h-64 animate-pulse rounded bg-slate-100" />}
            </>
        )
    }

    const valueOf = (path: string) => (path in draft ? draft[path] : asText(fieldsByPath[path]?.value ?? null))
    const setValue = (path: string, v: string) => {
        setSaved(false)
        setDraft((d) => ({ ...d, [path]: v }))
    }
    const rows = data.fields[listKey]
    const rowCount = rows.length + extraRows
    const rowKeys = isTimesheet
        ? ["name", "period_start", "period_end", "regular_hours", "overtime_hours", "days_worked", "leave_days", "approved"]
        : ["name", "role", "rate", "rate_unit", "overtime_rate", "start_date", "end_date", "end_client", "po_number", "kind"]
    const topPaths = isTimesheet ? ["bill_to.name", "po_number"] : data.fields.top.map((f) => f.path)

    function addRow() {
        // A new row only gets saved once it has a name; rows are added in order.
        setExtraRows((n) => n + 1)
    }
    function submit() {
        // New rows: skip empty ones and number the rest straight after the
        // saved rows; each needs a name.
        const out: Record<string, string | null> = {}
        const extra = new Map<number, number>()
        for (let i = rows.length; i < rowCount; i++) {
            const filled = rowKeys.some((k) => (draft[`${listKey}.${i}.${k}`] ?? "").trim() !== "")
            if (!filled) continue
            if (!(draft[`${listKey}.${i}.name`] ?? "").trim()) return setError("Give each new row a name.")
            extra.set(i, rows.length + extra.size)
        }
        for (const [p, v] of Object.entries(changes)) {
            const m = p.match(/^(resources|timesheets)\.(\d+)\.(.+)$/)
            if (m && Number(m[2]) >= rows.length) {
                const to = extra.get(Number(m[2]))
                if (to === undefined || v === null) continue
                out[`${m[1]}.${to}.${m[3]}`] = v
            } else out[p] = v
        }
        save.mutate({ changes: out, newRowsFrom: rows.length })
    }

    const field = (path: string, wide = false) => (
        <FieldInput
            key={path}
            path={path}
            field={fieldsByPath[path]}
            value={valueOf(path)}
            changed={path in changes}
            wide={wide}
            onChange={(v) => setValue(path, v)}
            onConfirm={() => save.mutate({ changes: { [path]: asText(fieldsByPath[path]?.value ?? null) } })}
            onUndo={() => save.mutate({ undo: [path] })}
            busy={save.isPending}
        />
    )

    return (
        <>
            <DialogHeader>
                <DialogTitle className="pr-6">Billing details</DialogTitle>
                <p className="truncate text-sm text-slate-500" title={data.original_filename}>
                    {data.original_filename}
                </p>
            </DialogHeader>

            <div className="-mx-6 max-h-[62vh] overflow-y-auto px-6">
                {data.status !== "extracted" && (
                    <p className="mb-4 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
                        {data.status === "processing" || data.status === "extracting"
                            ? "This document is still being read."
                            : "The AI couldn't read this document. You can fill in the details yourself."}
                    </p>
                )}
                {data.review_count > 0 && (
                    <p className="mb-4 flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
                        <TriangleAlert className="mt-0.5 size-4 shrink-0" />
                        <span>
                            {data.review_count === 1 ? "1 detail needs" : `${data.review_count} details need`} a quick check. Fix it, or press{" "}
                            <span className="font-semibold">Looks right</span>.
                        </span>
                    </p>
                )}

                <Section title={isTimesheet ? "Customer" : "Customer and terms"}>
                    <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2">{topPaths.map((p) => field(p, p === "bill_to.address"))}</div>
                </Section>

                <Section title={isTimesheet ? "People and hours" : "Consultants and services"}>
                    {rowCount === 0 && <p className="mb-3 text-sm text-slate-500">None found in this document.</p>}
                    <div className="flex flex-col gap-3">
                        {Array.from({ length: rowCount }, (_, i) => (
                            <div key={i} className="rounded-lg border border-slate-200 p-3">
                                <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2">{rowKeys.map((k) => field(`${listKey}.${i}.${k}`))}</div>
                            </div>
                        ))}
                    </div>
                    {rowCount < ROW_LIMIT && (
                        <button type="button" onClick={addRow} className="mt-3 inline-flex items-center gap-1 text-sm font-semibold text-blue-700 hover:underline">
                            <Plus className="size-4" /> {isTimesheet ? "Add a person" : "Add a consultant or service"}
                        </button>
                    )}
                </Section>
            </div>

            <div className="mt-2 flex flex-wrap items-center justify-end gap-3 border-t border-slate-200 pt-4">
                {error && <p className="mr-auto text-sm text-red-700">{error}</p>}
                {saved && !dirty && !error && (
                    <p className="mr-auto inline-flex items-center gap-1 text-sm text-green-800">
                        <CircleCheck className="size-4" /> Saved. New invoices from this document will use these details.
                    </p>
                )}
                <button type="button" onClick={onClose} className="rounded-full border-2 border-slate-300 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50">
                    {dirty ? "Cancel" : "Close"}
                </button>
                <button
                    type="button"
                    disabled={!dirty || save.isPending || data.status === "processing" || data.status === "extracting"}
                    onClick={submit}
                    className="inline-flex items-center gap-2 rounded-full bg-blue-700 px-5 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:bg-slate-300"
                >
                    {save.isPending && <LoaderCircle className="size-4 animate-spin" />}
                    Save {dirty ? `${Object.keys(changes).length} ${Object.keys(changes).length === 1 ? "change" : "changes"}` : ""}
                </button>
            </div>
        </>
    )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
    return (
        <section className="mb-5">
            <h3 className="mb-3 text-sm font-semibold tracking-wide text-slate-500 uppercase">{title}</h3>
            {children}
        </section>
    )
}

function FieldInput({
    path,
    field,
    value,
    changed,
    wide,
    onChange,
    onConfirm,
    onUndo,
    busy,
}: {
    path: string
    field: Field | undefined
    value: string
    changed: boolean
    wide: boolean
    onChange: (v: string) => void
    onConfirm: () => void
    onUndo: () => void
    busy: boolean
}) {
    const key = keyOf(path)
    const kind = kindOf(path)
    const id = `fld-${path.replace(/\./g, "-")}`
    const review = !!field?.review && !changed
    const cls = cn(
        "h-10 w-full rounded-md border px-3 text-sm",
        review ? "border-amber-400 bg-amber-50" : changed ? "border-blue-400 bg-blue-50/40" : "border-slate-300 bg-white"
    )
    let input: ReactNode
    if (kind === "select") {
        input = (
            <select id={id} value={value} onChange={(e) => onChange(e.target.value)} className={cls}>
                <option value="">—</option>
                {OPTIONS[key].map((o) => (
                    <option key={o.value} value={o.value}>
                        {o.label}
                    </option>
                ))}
            </select>
        )
    } else if (key === "address") {
        input = (
            <textarea
                id={id}
                value={value}
                rows={2}
                onChange={(e) => onChange(e.target.value)}
                placeholder="Not in the document"
                className={cn(cls, "h-auto py-2")}
            />
        )
    } else {
        input = (
            <input
                id={id}
                type={kind === "date" ? "date" : kind === "email" ? "email" : "text"}
                inputMode={kind === "money" || kind === "number" ? "decimal" : undefined}
                value={value}
                maxLength={kind === "currency" ? 3 : 255}
                onChange={(e) => onChange(kind === "currency" ? e.target.value.toUpperCase() : e.target.value)}
                placeholder={kind === "date" ? undefined : "Not in the document"}
                className={cls}
            />
        )
    }
    return (
        <div className={cn("flex flex-col gap-1", wide && "sm:col-span-2")}>
            <label htmlFor={id} className="text-xs font-semibold text-slate-600">
                {LABELS[path] ?? LABELS[key] ?? key}
            </label>
            {input}
            {review && (
                <span className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="inline-flex items-center gap-1 font-medium text-amber-800">
                        <TriangleAlert className="size-3.5" /> Review it once
                    </span>
                    <button type="button" disabled={busy} onClick={onConfirm} className="inline-flex items-center gap-0.5 font-semibold text-blue-700 hover:underline">
                        <Check className="size-3.5" /> Looks right
                    </button>
                </span>
            )}
            {field?.edited && !changed && (
                <span className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
                    <span className="font-medium text-blue-800">Edited by you</span>
                    <span>· AI read: {shown(path, field.ai_value)}</span>
                    <button type="button" disabled={busy} onClick={onUndo} className="inline-flex items-center gap-0.5 font-semibold text-blue-700 hover:underline">
                        <RotateCcw className="size-3" /> Undo
                    </button>
                </span>
            )}
            {field?.confirmed && !changed && <span className="text-xs font-medium text-green-800">Checked by you</span>}
        </div>
    )
}
