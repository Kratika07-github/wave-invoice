// Shapes of backend/app/schemas/customer_document.py

export type DocType = "msa" | "sow" | "po" | "timesheet" | "rate_card" | "other"

export type DocStatus = "processing" | "text_ready" | "scanned" | "failed" | "extracting" | "extracted"

export type CustomerDocument = {
    id: string
    customer_id: string
    doc_type: DocType
    status: DocStatus
    error: string | null
    original_filename: string
    content_type: string | null
    size_bytes: number
    page_count: number | null
    text_source: "text" | "ai_vision" | null
    extracted_at: string | null
    uploaded_at: string
    updated_at: string | null
}

export type UploadResult = {
    uploaded: CustomerDocument[]
    rejected: { filename: string; reason: string }[]
}

export const DOC_TYPES: { value: DocType; label: string }[] = [
    { value: "msa", label: "MSA" },
    { value: "sow", label: "SOW / Work order" },
    { value: "po", label: "Purchase Order" },
    { value: "timesheet", label: "Timesheet" },
    { value: "rate_card", label: "Rate Card" },
    { value: "other", label: "Other" },
]

export const ACCEPTED_FILES = ".pdf,.docx,.xlsx,.xlsm,.csv,.txt,.png,.jpg,.jpeg,.webp"

// Statuses that will change on their own — the list polls while any exist.
export const BUSY_STATUSES: DocStatus[] = ["processing", "extracting"]

export function formatBytes(n: number): string {
    if (n < 1024) return `${n} B`
    if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`
    return `${(n / (1024 * 1024)).toFixed(1)} MB`
}

export type Extraction = {
    id: string
    status: DocStatus
    values: Record<string, unknown> | null
    confidence: Record<string, number>
    review_fields: string[]
    model: string | null
    extracted_at: string | null
}

export type AiStatus = {
    enabled: boolean
    provider: string
    model: string
    vision_model: string | null
}
