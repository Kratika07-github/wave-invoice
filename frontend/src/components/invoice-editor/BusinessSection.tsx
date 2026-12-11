import { useRef, useState } from "react"
import { useSearchParams } from "react-router-dom"
import { ChevronDown, CloudUpload, LoaderCircle } from "lucide-react"
import { apiSend, apiUpload } from "@/lib/api"
import { API_URL } from "@/lib/config"
import { useBusiness, type Business } from "@/lib/business-context"
import { CURRENCIES, currencyLabel } from "@/lib/currency"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"

const LOGO_TYPES = ["image/jpeg", "image/png", "image/gif", "image/webp"]

export function BusinessSection({
    title,
    summary,
    onTitle,
    onSummary,
    summaryPlaceholder = "Summary (e.g. project name, description of invoice)",
}: {
    title: string
    summary: string
    onTitle: (v: string) => void
    onSummary: (v: string) => void
    summaryPlaceholder?: string
}) {
    const { business, refresh, logoVersion } = useBusiness()
    const [open, setOpen] = useState(true)
    // ?business=1: "business info" / "home currency" from the search box opens the editor
    const [params] = useSearchParams()
    const [editOpen, setEditOpen] = useState(() => params.get("business") === "1")
    if (!business) return null

    return (
        <section className="mb-8 overflow-hidden rounded-lg border border-slate-200 bg-white">
            <button
                type="button"
                onClick={() => setOpen((o) => !o)}
                aria-expanded={open}
                className="flex w-full items-center justify-between bg-slate-100 px-6 py-4 text-left font-semibold text-slate-900"
            >
                Business address and contact details, title, summary, and logo
                <ChevronDown className={cn("size-5 transition-transform", open && "rotate-180")} />
            </button>
            {open && (
                <div className="flex flex-col gap-6 p-6 md:flex-row md:justify-between">
                    <LogoBox business={business} version={logoVersion} onChanged={refresh} />
                    <div className="flex w-full flex-col items-stretch gap-3 md:w-[46%]">
                        <input
                            value={title}
                            onChange={(e) => onTitle(e.target.value)}
                            maxLength={100}
                            aria-label="Title"
                            className="h-16 rounded-md border border-slate-300 px-4 text-right text-3xl text-slate-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-200"
                        />
                        <input
                            value={summary}
                            onChange={(e) => onSummary(e.target.value)}
                            maxLength={255}
                            placeholder={summaryPlaceholder}
                            aria-label="Summary"
                            className="h-12 rounded-md border border-slate-300 px-4 text-right text-base outline-none placeholder:text-slate-400 placeholder:italic focus:border-blue-500 focus:ring-2 focus:ring-blue-200"
                        />
                        <div className="mt-2 text-right text-sm leading-6 text-slate-800">
                            <div className="font-semibold">{business.name}</div>
                            {business.address && <div className="whitespace-pre-line">{business.address}</div>}
                            {business.phone && <div>{business.phone}</div>}
                            {business.email && <div>{business.email}</div>}
                            {business.gstin && <div>GSTIN: {business.gstin}</div>}
                            <button
                                type="button"
                                onClick={() => setEditOpen(true)}
                                className="mt-1 font-semibold text-blue-700 hover:underline"
                            >
                                Edit Business Info
                            </button>
                        </div>
                    </div>
                </div>
            )}
            <EditBusinessDialog business={business} open={editOpen} onOpenChange={setEditOpen} onSaved={refresh} />
        </section>
    )
}

function LogoBox({ business, version, onChanged }: { business: Business; version: number; onChanged: () => Promise<void> }) {
    const input = useRef<HTMLInputElement>(null)
    const [busy, setBusy] = useState(false)
    const [error, setError] = useState<string | null>(null)
    const [dragging, setDragging] = useState(false)

    async function upload(file: File | undefined) {
        if (!file) return
        setError(null)
        if (!LOGO_TYPES.includes(file.type)) return setError("Use a JPG, PNG or GIF image.")
        if (file.size > 5 * 1024 * 1024) return setError("The logo must be 5 MB or smaller.")
        setBusy(true)
        try {
            await apiUpload(`/api/businesses/${business.id}/logo`, file)
            await onChanged()
        } catch (e) {
            setError((e as Error).message)
        } finally {
            setBusy(false)
        }
    }

    async function remove() {
        setBusy(true)
        try {
            await apiSend("DELETE", `/api/businesses/${business.id}/logo`)
            await onChanged()
        } catch (e) {
            setError((e as Error).message)
        } finally {
            setBusy(false)
        }
    }

    return (
        <div className="w-full md:w-[42%]">
            {business.has_logo ? (
                <div className="flex flex-col items-start gap-3">
                    <img
                        src={`${API_URL}/api/businesses/${business.id}/logo?v=${version}`}
                        alt={`${business.name} logo`}
                        className="max-h-32 max-w-full rounded object-contain"
                    />
                    <div className="flex gap-4 text-sm font-semibold">
                        <button type="button" onClick={() => input.current?.click()} className="text-blue-700 hover:underline">
                            Change Logo
                        </button>
                        <button type="button" onClick={remove} className="text-red-600 hover:underline">
                            Remove Logo
                        </button>
                    </div>
                </div>
            ) : (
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
                        upload(e.dataTransfer.files[0])
                    }}
                    className={cn(
                        "flex cursor-pointer flex-col items-center justify-center rounded-md border-2 border-dashed px-6 py-8 text-center transition-colors",
                        dragging ? "border-blue-600 bg-blue-50" : "border-blue-400 hover:bg-slate-50"
                    )}
                >
                    {busy ? (
                        <LoaderCircle className="mb-3 size-10 animate-spin text-blue-600" />
                    ) : (
                        <CloudUpload className="mb-3 size-12 text-blue-500" />
                    )}
                    <p className="text-base text-slate-800">
                        <span className="font-semibold text-blue-700">Browse</span> or drop your logo here
                    </p>
                    <p className="mt-1 text-sm leading-6 text-slate-500">
                        Maximum 5MB in size.
                        <br />
                        JPG, PNG, or GIF formats.
                        <br />
                        Recommended size: 300 x 200 pixels.
                    </p>
                </div>
            )}
            <input
                ref={input}
                type="file"
                accept={LOGO_TYPES.join(",")}
                className="hidden"
                onChange={(e) => {
                    upload(e.target.files?.[0])
                    e.target.value = ""
                }}
            />
            {error && <p className="mt-2 text-sm text-red-600">{error}</p>}
        </div>
    )
}

function EditBusinessDialog({
    business,
    open,
    onOpenChange,
    onSaved,
}: {
    business: Business
    open: boolean
    onOpenChange: (v: boolean) => void
    onSaved: () => Promise<void>
}) {
    const [form, setForm] = useState({ name: "", address: "", phone: "", email: "", currency: "INR", gstin: "" })
    const [saving, setSaving] = useState(false)
    const [error, setError] = useState<string | null>(null)

    function openChange(v: boolean) {
        if (v) {
            setForm({
                name: business.name,
                address: business.address ?? "",
                phone: business.phone ?? "",
                email: business.email ?? "",
                currency: business.currency,
                gstin: business.gstin ?? "",
            })
            setError(null)
        }
        onOpenChange(v)
    }

    async function save() {
        if (!form.name.trim()) return setError("Business name is required.")
        setSaving(true)
        try {
            await apiSend("PATCH", `/api/businesses/${business.id}`, {
                name: form.name.trim(),
                address: form.address.trim() || null,
                phone: form.phone.trim() || null,
                email: form.email.trim() || null,
                currency: form.currency,
                gstin: form.gstin.trim() || null,
            })
            await onSaved()
            onOpenChange(false)
        } catch (e) {
            setError((e as Error).message)
        } finally {
            setSaving(false)
        }
    }

    const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))

    return (
        <Dialog open={open} onOpenChange={openChange}>
            <DialogContent className="sm:max-w-lg">
                <DialogHeader>
                    <DialogTitle>Edit Business Info</DialogTitle>
                </DialogHeader>
                <div className="flex flex-col gap-4">
                    <div className="flex flex-col gap-1.5">
                        <Label htmlFor="biz-name">Business Name</Label>
                        <Input id="biz-name" value={form.name} onChange={set("name")} />
                    </div>
                    <div className="flex flex-col gap-1.5">
                        <Label htmlFor="biz-address">Address</Label>
                        <Textarea id="biz-address" rows={3} value={form.address} onChange={set("address")} />
                    </div>
                    <div className="grid gap-4 sm:grid-cols-2">
                        <div className="flex flex-col gap-1.5">
                            <Label htmlFor="biz-phone">Phone</Label>
                            <Input id="biz-phone" value={form.phone} onChange={set("phone")} />
                        </div>
                        <div className="flex flex-col gap-1.5">
                            <Label htmlFor="biz-email">Email</Label>
                            <Input id="biz-email" type="email" value={form.email} onChange={set("email")} />
                        </div>
                    </div>
                    <div className="flex flex-col gap-1.5">
                        <Label htmlFor="biz-gstin">GSTIN / Tax ID</Label>
                        <Input id="biz-gstin" value={form.gstin} onChange={set("gstin")} maxLength={20} placeholder="Optional, printed on invoices" />
                    </div>
                    <div className="flex flex-col gap-1.5">
                        <Label htmlFor="biz-currency">Home Currency</Label>
                        <select
                            id="biz-currency"
                            value={form.currency}
                            onChange={set("currency")}
                            className="h-9 rounded-lg border border-slate-300 bg-white px-2 text-sm"
                        >
                            {CURRENCIES.map((c) => (
                                <option key={c.code} value={c.code}>
                                    {currencyLabel(c.code)}
                                </option>
                            ))}
                        </select>
                        <p className="text-xs text-slate-500">Reports and the dashboard are shown in this currency.</p>
                    </div>
                    {error && <p className="text-sm text-red-600">{error}</p>}
                </div>
                <DialogFooter>
                    <Button variant="outline" onClick={() => onOpenChange(false)}>
                        Cancel
                    </Button>
                    <Button onClick={save} disabled={saving}>
                        {saving ? "Saving..." : "Save"}
                    </Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    )
}
