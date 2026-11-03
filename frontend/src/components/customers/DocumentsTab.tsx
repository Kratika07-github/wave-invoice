import { useRef, useState, type DragEvent, type ReactNode } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
    CircleAlert,
    CircleCheck,
    Download,
    Eye,
    FileSpreadsheet,
    FileText,
    Image as ImageIcon,
    LoaderCircle,
    RotateCw,
    ScanLine,
    Sparkles,
    Trash2,
    Upload,
    X,
} from "lucide-react"
import { apiDownload, apiGet, apiSend, apiUploadMany } from "@/lib/api"
import {
    ACCEPTED_FILES,
    BUSY_STATUSES,
    DOC_TYPES,
    formatBytes,
    type AiStatus,
    type CustomerDocument,
    type DocStatus,
    type DocType,
    type Extraction,
    type UploadResult,
} from "@/lib/customer-documents"
import { formatDate } from "@/lib/format"
import { cn } from "@/lib/utils"
import { ExtractionView } from "@/components/customers/ExtractionView"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"

/** Customer page → Documents tab: upload MSA / SOW / PO / timesheets once;
 *  invoices are filled from them later. */
export function DocumentsTab({ businessId, customerId }: { businessId: string; customerId: string }) {
    const queryClient = useQueryClient()
    const inputRef = useRef<HTMLInputElement>(null)
    const [dragging, setDragging] = useState(false)
    const [rejected, setRejected] = useState<UploadResult["rejected"]>([])
    const [uploadError, setUploadError] = useState<string | null>(null)
    const [viewing, setViewing] = useState<CustomerDocument | null>(null)

    const base = `/api/businesses/${businessId}/customers/${customerId}/documents`
    const listKey = ["customer-documents", businessId, customerId]

    const docsQ = useQuery({
        queryKey: listKey,
        queryFn: () => apiGet<CustomerDocument[]>(base),
        // Keep polling while files are still being read.
        refetchInterval: (q) => (q.state.data?.some((d) => BUSY_STATUSES.includes(d.status)) ? 2000 : false),
    })
    const docs = docsQ.data ?? []
    const aiQ = useQuery({
        queryKey: ["ai-status", businessId],
        queryFn: () => apiGet<AiStatus>(`/api/businesses/${businessId}/ai-status`),
        staleTime: 60_000,
    })
    const aiOn = aiQ.data?.enabled ?? false

    const refresh = () => {
        queryClient.invalidateQueries({ queryKey: listKey })
        queryClient.invalidateQueries({ queryKey: ["customer-document-counts", businessId] })
    }

    const upload = useMutation({
        mutationFn: (files: File[]) => apiUploadMany<UploadResult>(base, files),
        onMutate: () => {
            setRejected([])
            setUploadError(null)
        },
        onSuccess: (res) => {
            setRejected(res.rejected)
            refresh()
        },
        onError: (e) => setUploadError((e as Error).message),
    })
    const changeType = useMutation({
        mutationFn: ({ id, doc_type }: { id: string; doc_type: DocType }) => apiSend("PATCH", `${base}/${id}`, { doc_type }),
        onSuccess: refresh,
        onError: (e) => alert((e as Error).message),
    })
    const reprocess = useMutation({
        mutationFn: (id: string) => apiSend("POST", `${base}/${id}/reprocess`),
        onSuccess: refresh,
        onError: (e) => alert((e as Error).message),
    })
    const extract = useMutation({
        mutationFn: (id: string) => apiSend("POST", `${base}/${id}/extract`),
        onSuccess: () => {
            refresh()
            setViewing(null)
        },
        onError: (e) => alert((e as Error).message),
    })
    const remove = useMutation({
        mutationFn: (id: string) => apiSend("DELETE", `${base}/${id}`),
        onSuccess: refresh,
        onError: (e) => alert((e as Error).message),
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

    return (
        <div className="flex min-w-0 flex-col gap-6">
            <p className="text-sm text-slate-600">
                Upload this customer's MSA, SOW / work orders, purchase orders and timesheets. They're read once, and invoices for
                this customer can later be filled from them.
            </p>

            {aiQ.isSuccess && !aiOn && (
                <div className="rounded-lg border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-900">
                    <p className="font-semibold">AI extraction is off</p>
                    <p className="mt-0.5">
                        Files are uploaded and read, but billing details aren't pulled out yet. Add <code>GROQ_API_KEY</code> to{" "}
                        <code>backend/.env</code> and restart the backend.
                    </p>
                </div>
            )}

            {/* Drop zone */}
            <div
                onDragOver={(e) => {
                    e.preventDefault()
                    setDragging(true)
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={onDrop}
                className={cn(
                    "flex flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed px-6 py-10 text-center transition-colors",
                    dragging ? "border-blue-500 bg-blue-50" : "border-slate-300 bg-white"
                )}
            >
                {upload.isPending ? (
                    <>
                        <LoaderCircle className="size-8 animate-spin text-blue-600" />
                        <p className="font-medium text-slate-800">Uploading…</p>
                    </>
                ) : (
                    <>
                        <Upload className="size-8 text-slate-400" strokeWidth={1.5} />
                        <p className="text-base font-medium text-slate-800">
                            Drag files here or{" "}
                            <button type="button" onClick={() => inputRef.current?.click()} className="font-semibold text-blue-700 hover:underline">
                                browse
                            </button>
                        </p>
                        <p className="text-xs text-slate-500">PDF, Word (.docx), Excel (.xlsx), CSV · several at once · up to 25 MB each</p>
                    </>
                )}
                <input ref={inputRef} type="file" multiple accept={ACCEPTED_FILES} className="hidden" onChange={(e) => pick(e.target.files)} />
            </div>

            {uploadError && <Notice onClose={() => setUploadError(null)}>{uploadError}</Notice>}
            {rejected.length > 0 && (
                <Notice onClose={() => setRejected([])}>
                    <p className="font-semibold">{rejected.length === 1 ? "1 file wasn't uploaded" : `${rejected.length} files weren't uploaded`}</p>
                    <ul className="mt-1 list-disc pl-5">
                        {rejected.map((r) => (
                            <li key={r.filename}>
                                <span className="font-medium">{r.filename}</span>: {r.reason}
                            </li>
                        ))}
                    </ul>
                </Notice>
            )}

            {/* List */}
            {docsQ.isLoading && <div className="h-32 animate-pulse rounded-lg bg-slate-100" />}
            {docsQ.isError && <p className="text-red-600">Couldn't load documents.</p>}
            {docsQ.isSuccess && docs.length === 0 && (
                <p className="py-6 text-center text-sm text-slate-500">No documents yet for this customer.</p>
            )}
            {docs.length > 0 && (
                <div className="relative -mx-4 min-w-0 overflow-x-auto px-4 sm:mx-0 sm:px-0">
                    <table className="w-full min-w-[640px] text-sm">
                        <thead>
                            <tr className="border-b-2 border-slate-200 text-left text-slate-700">
                                <th className="py-3 pr-3 font-semibold">File</th>
                                <th className="py-3 pr-3 font-semibold">Type</th>
                                <th className="py-3 pr-3 font-semibold">Uploaded</th>
                                <th className="py-3 pr-3 font-semibold">Status</th>
                                <th className="py-3 text-right font-semibold">
                                    <span className="sr-only">Actions</span>
                                </th>
                            </tr>
                        </thead>
                        <tbody>
                            {docs.map((d) => (
                                <tr key={d.id} className="border-b border-slate-100 align-top">
                                    <td className="py-3 pr-3">
                                        <div className="flex items-start gap-2">
                                            <FileIcon name={d.original_filename} />
                                            <div className="min-w-0">
                                                <p className="max-w-72 truncate font-medium text-slate-900" title={d.original_filename}>
                                                    {d.original_filename}
                                                </p>
                                                <p className="text-xs text-slate-500">
                                                    {formatBytes(d.size_bytes)}
                                                    {d.page_count ? ` · ${d.page_count} ${d.page_count === 1 ? "page" : "pages"}` : ""}
                                                    {d.text_source === "ai_vision" ? " · scan read by AI" : ""}
                                                </p>
                                            </div>
                                        </div>
                                    </td>
                                    <td className="py-2 pr-3">
                                        <Select value={d.doc_type} onValueChange={(v) => changeType.mutate({ id: d.id, doc_type: v as DocType })}>
                                            <SelectTrigger className="h-8 w-40" aria-label="Document Type">
                                                <SelectValue />
                                            </SelectTrigger>
                                            <SelectContent>
                                                {DOC_TYPES.map((t) => (
                                                    <SelectItem key={t.value} value={t.value}>
                                                        {t.label}
                                                    </SelectItem>
                                                ))}
                                            </SelectContent>
                                        </Select>
                                    </td>
                                    <td className="py-3 pr-3 whitespace-nowrap text-slate-700">{formatDate(d.uploaded_at)}</td>
                                    <td className="py-3 pr-3">
                                        <StatusPill status={d.status} />
                                        {d.error && (
                                            <p className={cn("mt-1 max-w-64 text-xs", d.status === "failed" ? "text-red-600" : "text-amber-700")}>
                                                {d.error}
                                            </p>
                                        )}
                                    </td>
                                    <td className="py-2">
                                        <div className="flex justify-end gap-1">
                                            {aiOn && d.status === "text_ready" && (
                                                <IconButton label={d.error ? "Extract again" : "Extract details"} onClick={() => extract.mutate(d.id)}>
                                                    <Sparkles />
                                                </IconButton>
                                            )}
                                            {(d.status === "text_ready" || d.status === "extracted") && (
                                                <IconButton label="View Details" onClick={() => setViewing(d)}>
                                                    <Eye />
                                                </IconButton>
                                            )}
                                            {d.status === "failed" && (
                                                <IconButton label="Try Again" onClick={() => reprocess.mutate(d.id)}>
                                                    <RotateCw />
                                                </IconButton>
                                            )}
                                            <IconButton
                                                label="Download"
                                                onClick={() =>
                                                    apiDownload(`${base}/${d.id}/file`, undefined, d.original_filename).catch(() =>
                                                        alert("Couldn't download that file.")
                                                    )
                                                }
                                            >
                                                <Download />
                                            </IconButton>
                                            <IconButton
                                                label="Delete"
                                                danger
                                                onClick={() => window.confirm(`Delete ${d.original_filename}?`) && remove.mutate(d.id)}
                                            >
                                                <Trash2 />
                                            </IconButton>
                                        </div>
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}

            <DocumentDialog
                base={base}
                doc={viewing}
                canExtract={aiOn}
                extracting={extract.isPending}
                onExtract={(id) => extract.mutate(id)}
                onClose={() => setViewing(null)}
            />
        </div>
    )
}

const STATUS: Record<DocStatus, { label: string; className: string; icon: typeof CircleCheck; spin?: boolean }> = {
    processing: { label: "Reading…", className: "bg-blue-50 text-blue-800", icon: LoaderCircle, spin: true },
    text_ready: { label: "Text Ready", className: "bg-green-50 text-green-800", icon: CircleCheck },
    scanned: { label: "Scanned — Fill Manually", className: "bg-amber-50 text-amber-800", icon: ScanLine },
    failed: { label: "Failed", className: "bg-red-50 text-red-700", icon: CircleAlert },
    extracting: { label: "Extracting…", className: "bg-blue-50 text-blue-800", icon: LoaderCircle, spin: true },
    extracted: { label: "Extracted", className: "bg-green-50 text-green-800", icon: CircleCheck },
}

function StatusPill({ status }: { status: DocStatus }) {
    const s = STATUS[status] ?? STATUS.failed
    const Icon = s.icon
    return (
        <span className={cn("inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium whitespace-nowrap", s.className)}>
            <Icon className={cn("size-3.5", s.spin && "animate-spin")} />
            {s.label}
        </span>
    )
}

function FileIcon({ name }: { name: string }) {
    const ext = name.split(".").pop()?.toLowerCase() ?? ""
    const cls = "mt-0.5 size-5 shrink-0"
    if (["xlsx", "xlsm", "csv"].includes(ext)) return <FileSpreadsheet className={cn(cls, "text-green-700")} />
    if (["png", "jpg", "jpeg", "webp"].includes(ext)) return <ImageIcon className={cn(cls, "text-slate-500")} />
    return <FileText className={cn(cls, ext === "pdf" ? "text-red-600" : "text-blue-700")} />
}

function IconButton({
    label,
    onClick,
    danger,
    children,
}: {
    label: string
    onClick: () => void
    danger?: boolean
    children: ReactNode
}) {
    return (
        <button
            type="button"
            title={label}
            aria-label={label}
            onClick={onClick}
            className={cn(
                "flex size-8 items-center justify-center rounded-md text-slate-500 transition-colors [&_svg]:size-4",
                danger ? "hover:bg-red-50 hover:text-red-600" : "hover:bg-slate-100 hover:text-slate-900"
            )}
        >
            {children}
        </button>
    )
}

function Notice({ children, onClose }: { children: ReactNode; onClose: () => void }) {
    return (
        <div className="flex items-start gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
            <CircleAlert className="mt-0.5 size-4 shrink-0" />
            <div className="flex-1">{children}</div>
            <button type="button" aria-label="Dismiss" onClick={onClose} className="text-red-700 hover:text-red-900">
                <X className="size-4" />
            </button>
        </div>
    )
}

/** One document: what AI extracted (default) and the raw text it read. */
function DocumentDialog({
    base,
    doc,
    canExtract,
    extracting,
    onExtract,
    onClose,
}: {
    base: string
    doc: CustomerDocument | null
    canExtract: boolean
    extracting: boolean
    onExtract: (id: string) => void
    onClose: () => void
}) {
    const hasExtraction = doc?.status === "extracted"
    const [tab, setTab] = useState<"values" | "text">("values")
    const [lastDoc, setLastDoc] = useState<string | null>(null)
    if (doc && doc.id !== lastDoc) {
        setLastDoc(doc.id)
        setTab(hasExtraction ? "values" : "text")
    }

    const extractionQ = useQuery({
        queryKey: ["customer-document-extraction", doc?.id, doc?.extracted_at],
        queryFn: () => apiGet<Extraction>(`${base}/${doc!.id}/extraction`),
        enabled: !!doc && hasExtraction,
    })
    const textQ = useQuery({
        queryKey: ["customer-document-text", doc?.id, doc?.updated_at],
        queryFn: () => apiGet<{ text: string | null }>(`${base}/${doc!.id}/text`),
        enabled: !!doc && tab === "text",
    })
    const reviewCount = extractionQ.data?.review_fields.length ?? 0

    return (
        <Dialog open={!!doc} onOpenChange={(v) => !v && onClose()}>
            <DialogContent className="sm:max-w-3xl">
                <DialogHeader>
                    <DialogTitle className="truncate pr-6">{doc?.original_filename}</DialogTitle>
                </DialogHeader>

                <div role="tablist" className="flex gap-5 border-b border-slate-200 text-sm">
                    {hasExtraction && (
                        <DialogTab active={tab === "values"} onClick={() => setTab("values")}>
                            Extracted Details
                            {reviewCount > 0 && (
                                <span className="ml-1.5 rounded-full bg-amber-100 px-1.5 text-xs font-semibold text-amber-800">{reviewCount}</span>
                            )}
                        </DialogTab>
                    )}
                    <DialogTab active={tab === "text"} onClick={() => setTab("text")}>
                        Document Text
                    </DialogTab>
                </div>

                <div className="max-h-[60vh] overflow-auto">
                    {tab === "values" && hasExtraction ? (
                        extractionQ.isLoading || !extractionQ.data ? (
                            <div className="h-64 animate-pulse rounded bg-slate-100" />
                        ) : (
                            <>
                                {reviewCount > 0 && (
                                    <p className="mb-4 text-sm text-amber-800">
                                        {reviewCount === 1 ? "1 detail needs" : `${reviewCount} details need`} a quick check — marked "Review it once".
                                    </p>
                                )}
                                <ExtractionView extraction={extractionQ.data} />
                            </>
                        )
                    ) : textQ.isLoading ? (
                        <div className="h-64 animate-pulse rounded bg-slate-100" />
                    ) : (
                        <pre className="rounded-md bg-slate-50 p-4 font-mono text-xs leading-5 whitespace-pre-wrap text-slate-800">
                            {textQ.data?.text || "No text."}
                        </pre>
                    )}
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2">
                    {canExtract && doc ? (
                        <Button variant="outline" onClick={() => onExtract(doc.id)} disabled={extracting}>
                            <Sparkles /> {hasExtraction ? "Extract again" : "Extract details"}
                        </Button>
                    ) : (
                        <span />
                    )}
                    <Button variant="outline" onClick={onClose}>
                        Close
                    </Button>
                </div>
            </DialogContent>
        </Dialog>
    )
}

function DialogTab({ active, onClick, children }: { active: boolean; onClick: () => void; children: ReactNode }) {
    return (
        <button
            type="button"
            role="tab"
            aria-selected={active}
            onClick={onClick}
            className={cn(
                "-mb-px flex items-center border-b-2 pb-2",
                active ? "border-blue-700 font-semibold text-blue-900" : "border-transparent text-slate-600 hover:text-slate-900"
            )}
        >
            {children}
        </button>
    )
}
