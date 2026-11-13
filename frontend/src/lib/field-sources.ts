// Where each invoice value came from (backend/app/core/field_sources.py):
// "See Invoice Details" on Documents → By Customer, and the
// "from PO / MSA / Timesheet" labels after Fill This Invoice.

import { API_URL } from "@/lib/config"
import { apiDownload, getToken, handleUnauthorized } from "@/lib/api"

export type SourceRef = {
    doc_id: string
    customer_id: string | null
    filename: string
    doc_type: string
    /** "PO", "MSA", "SOW", "Timesheet", … */
    type_label: string
    uploaded_at: string | null
    content_type: string | null
    /** the field inside the document, e.g. "resources.0.rate" */
    path: string
    value: string | number | boolean | null
    /** a few lines of the document around the value */
    lines: string[]
    /** which of `lines` holds the value (null: not found in the text) */
    highlight: number | null
    entered_by_you: boolean
    confirmed: boolean
    review: boolean
}

export type InvoiceField = {
    key: string
    label: string
    value: string | null
    status: "ok" | "check" | "waiting" | "missing"
    /** other documents disagree: "SOW says 80.00" */
    note: string | null
    /** "from PO, MSA" */
    from: string
    sources: SourceRef[]
    /** "text" | "email" | "currency" | "days" | "money" | "number" */
    kind: string
    /** the value as stored, for Edit */
    raw: string | null
    /** where Edit saves it: [[document id, field path], ...]; empty = can't be edited here */
    targets: [string, string][]
}

export type InvoiceDetails = {
    customer_id: string
    name: string
    archived: boolean
    top: InvoiceField[]
    consultants: { name: string; role: string | null; fields: InvoiceField[] }[]
    to_check: number
    checked: number
    total: number
    waiting_timesheet: boolean
    latest_timesheet: string | null
    has_contract: boolean
}

export type CustomerGroup = {
    customer_id: string
    name: string
    archived: boolean
    documents: { id: string; original_filename: string; doc_type: string; status: string; uploaded_at: string | null; review_count: number }[]
    timesheets_total: number
    reading: boolean
    to_check: number
    waiting_timesheet: boolean
    latest_timesheet: string | null
}

/** "from PO, MSA" for a list of sources. */
export function fromLabel(refs: SourceRef[]): string {
    const names: string[] = []
    for (const r of refs) if (!names.includes(r.type_label)) names.push(r.type_label)
    return names.length ? `from ${names.join(", ")}` : ""
}

/** Show the document: a PDF or picture opens in a new tab, anything else downloads. */
export async function openDocument(businessId: string, ref: Pick<SourceRef, "doc_id" | "filename" | "content_type">) {
    const path = `/api/businesses/${businessId}/document-inbox/${ref.doc_id}/file`
    const type = ref.content_type ?? ""
    const viewable = type === "application/pdf" || type.startsWith("image/") || /\.(pdf|png|jpe?g)$/i.test(ref.filename)
    if (!viewable) return apiDownload(path, undefined, ref.filename)
    const tab = window.open("", "_blank") // opened now, so the browser doesn't block it
    try {
        const token = getToken()
        const res = await fetch(new URL(path, API_URL), { headers: token ? { Authorization: `Bearer ${token}` } : {} })
        if (res.status === 401) {
            handleUnauthorized()
            throw new Error("Not signed in")
        }
        if (!res.ok) throw new Error(`Couldn't open the document (${res.status})`)
        const url = URL.createObjectURL(await res.blob())
        if (tab) tab.location.href = url
        else window.location.assign(url)
        setTimeout(() => URL.revokeObjectURL(url), 60_000)
    } catch (e) {
        tab?.close()
        throw e
    }
}
