import { useRef, useState, type ReactNode } from "react"
import { ChevronDown, CloudUpload, FileText, X } from "lucide-react"
import { cn } from "@/lib/utils"
import type { Attachment } from "@/lib/invoice-types"

export function Collapsible({ title, defaultOpen = false, children }: { title: string; defaultOpen?: boolean; children: ReactNode }) {
    const [open, setOpen] = useState(defaultOpen)
    return (
        <section className="mb-6 rounded-lg border border-slate-200 bg-white">
            <button
                type="button"
                aria-expanded={open}
                onClick={() => setOpen((o) => !o)}
                className="flex w-full items-center justify-between px-6 py-5 text-left text-lg font-semibold text-slate-900"
            >
                {title}
                <ChevronDown className={cn("size-5 transition-transform", open && "rotate-180")} />
            </button>
            {open && <div className="px-6 pb-6">{children}</div>}
        </section>
    )
}

export function TagsInput({ tags, onChange }: { tags: string[]; onChange: (t: string[]) => void }) {
    const [text, setText] = useState("")
    function add(raw: string) {
        const t = raw.trim().slice(0, 40)
        if (!t || tags.some((x) => x.toLowerCase() === t.toLowerCase()) || tags.length >= 20) return
        onChange([...tags, t])
    }
    return (
        <section className="mb-6 rounded-lg border border-slate-200 bg-white p-6">
            <label htmlFor="tags-input" className="mb-2 block font-semibold text-slate-700">
                Tags
            </label>
            <div className="flex min-h-12 flex-wrap items-center gap-2 rounded-md border border-slate-300 bg-slate-50 px-3 py-2 focus-within:border-blue-500 focus-within:bg-white">
                {tags.map((t) => (
                    <span key={t} className="flex items-center gap-1 rounded-full bg-blue-100 py-0.5 pr-1 pl-3 text-sm text-blue-900">
                        {t}
                        <button type="button" aria-label={`Remove tag ${t}`} onClick={() => onChange(tags.filter((x) => x !== t))} className="rounded-full p-0.5 hover:bg-blue-200">
                            <X className="size-3.5" />
                        </button>
                    </span>
                ))}
                <input
                    id="tags-input"
                    value={text}
                    onChange={(e) => setText(e.target.value)}
                    onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === ",") {
                            e.preventDefault()
                            add(text)
                            setText("")
                        } else if (e.key === "Backspace" && !text && tags.length) {
                            onChange(tags.slice(0, -1))
                        }
                    }}
                    onBlur={() => {
                        add(text)
                        setText("")
                    }}
                    placeholder={tags.length ? "" : "Search or add a new tag"}
                    className="min-w-40 flex-1 bg-transparent text-base outline-none placeholder:text-slate-400 placeholder:italic"
                />
            </div>
            <p className="mt-2 text-sm text-slate-600">Tags group invoices by project, client type or anything else. Press Enter to add.</p>
        </section>
    )
}

const MAX_BYTES = 20 * 1024 * 1024
const ACCEPT = [
    "application/pdf", "image/jpeg", "image/png", "image/gif", "image/webp", "text/plain", "text/csv",
    "application/msword", "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-excel", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-powerpoint", "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/zip",
]

function size(bytes: number) {
    return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

/** Existing attachments (edit mode) plus files queued to upload on save. */
export function AttachmentsBox({
    existing,
    pending,
    onAdd,
    onRemovePending,
    onRemoveExisting,
    onOpenExisting,
}: {
    existing: Attachment[]
    pending: File[]
    onAdd: (files: File[]) => void
    onRemovePending: (index: number) => void
    onRemoveExisting: (a: Attachment) => void
    onOpenExisting: (a: Attachment) => void
}) {
    const input = useRef<HTMLInputElement>(null)
    const [dragging, setDragging] = useState(false)
    const [error, setError] = useState<string | null>(null)

    function accept(list: FileList | null) {
        if (!list) return
        setError(null)
        const ok: File[] = []
        for (const f of Array.from(list)) {
            if (f.size > MAX_BYTES) setError(`${f.name} is larger than 20 MB.`)
            else if (f.type && !ACCEPT.includes(f.type)) setError(`${f.name}: that file type isn't supported.`)
            else ok.push(f)
        }
        if (existing.length + pending.length + ok.length > 10) {
            setError("An invoice can have at most 10 attachments.")
            return
        }
        if (ok.length) onAdd(ok)
    }

    return (
        <section className="mb-6 rounded-lg border border-slate-200 bg-white p-6">
            <h2 className="mb-4 border-b border-slate-200 pb-4 text-2xl font-semibold text-slate-900">Attachments</h2>
            {(existing.length > 0 || pending.length > 0) && (
                <ul className="mb-4 divide-y divide-slate-100 rounded-md border border-slate-200">
                    {existing.map((a) => (
                        <li key={a.id} className="flex items-center gap-3 px-4 py-2.5 text-sm">
                            <FileText className="size-4 text-slate-500" />
                            <button type="button" onClick={() => onOpenExisting(a)} className="flex-1 truncate text-left text-blue-700 hover:underline">
                                {a.original_filename}
                            </button>
                            <span className="text-slate-500">{size(a.size_bytes)}</span>
                            <button type="button" aria-label={`Remove ${a.original_filename}`} onClick={() => onRemoveExisting(a)} className="text-slate-500 hover:text-red-600">
                                <X className="size-4" />
                            </button>
                        </li>
                    ))}
                    {pending.map((f, i) => (
                        <li key={`${f.name}-${i}`} className="flex items-center gap-3 px-4 py-2.5 text-sm">
                            <FileText className="size-4 text-slate-500" />
                            <span className="flex-1 truncate">{f.name}</span>
                            <span className="text-xs font-medium text-amber-700">Uploads when you save</span>
                            <span className="text-slate-500">{size(f.size)}</span>
                            <button type="button" aria-label={`Remove ${f.name}`} onClick={() => onRemovePending(i)} className="text-slate-500 hover:text-red-600">
                                <X className="size-4" />
                            </button>
                        </li>
                    ))}
                </ul>
            )}
            <div
                role="button"
                tabIndex={0}
                onClick={() => input.current?.click()}
                onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}
                onDragOver={(e) => {
                    e.preventDefault()
                    setDragging(true)
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(e) => {
                    e.preventDefault()
                    setDragging(false)
                    accept(e.dataTransfer.files)
                }}
                className={cn(
                    "flex cursor-pointer flex-col items-center gap-4 rounded-xl border-2 border-dashed px-6 py-10 sm:flex-row sm:gap-8 sm:px-12",
                    dragging ? "border-blue-600 bg-blue-50" : "border-blue-300 hover:bg-slate-50"
                )}
            >
                <CloudUpload className="size-20 text-blue-300" strokeWidth={1.2} />
                <div>
                    <p className="text-xl font-semibold text-slate-500">Drag files here or click to upload</p>
                    <p className="mt-2 text-slate-500">Max 20MB · PDF, images, Word, Excel, CSV, ZIP</p>
                </div>
            </div>
            <input
                ref={input}
                type="file"
                multiple
                accept={ACCEPT.join(",")}
                className="hidden"
                onChange={(e) => {
                    accept(e.target.files)
                    e.target.value = ""
                }}
            />
            {error && <p className="mt-2 text-sm text-red-600">{error}</p>}
        </section>
    )
}
