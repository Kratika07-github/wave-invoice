import { useState, type FormEvent } from "react"
import { useNavigate } from "react-router-dom"
import { Check, ChevronDown, LoaderCircle, Plus } from "lucide-react"
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuLabel,
    DropdownMenuSeparator,
    DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { useBusiness, type Business } from "@/lib/business-context"
import { API_URL } from "@/lib/config"
import { CURRENCIES, currencyLabel } from "@/lib/currency"
import { initialsOf } from "@/components/UserAvatar"

/** The business's logo, or its initials on a small blue square. */
export function BusinessLogo({ b, version, size = 24 }: { b: Business; version: number; size?: number }) {
    const [broken, setBroken] = useState(false)
    if (b.has_logo && !broken) {
        return (
            <img
                src={`${API_URL}/api/businesses/${b.id}/logo?v=${version}`}
                alt=""
                onError={() => setBroken(true)}
                style={{ width: size, height: size }}
                className="shrink-0 rounded-md border border-slate-200 bg-white object-contain"
            />
        )
    }
    return (
        <span style={{ width: size, height: size }} className="flex shrink-0 items-center justify-center rounded-md bg-blue-600 text-[10px] font-bold text-white">
            {initialsOf(b.name)}
        </span>
    )
}

/** Top bar: which business is open, switch to another, or add one. */
export function BusinessSwitcher() {
    const { business, businesses, switchBusiness, logoVersion } = useBusiness()
    const navigate = useNavigate()
    const [adding, setAdding] = useState(false)
    if (!business) return null

    return (
        <>
            <DropdownMenu>
                <DropdownMenuTrigger asChild>
                    <button
                        type="button"
                        aria-label={`Business: ${business.name}. Switch business`}
                        className="flex h-10 max-w-56 min-w-0 items-center gap-2 rounded-lg border border-slate-200 px-2.5 text-sm font-semibold text-slate-900 hover:bg-slate-50"
                    >
                        <BusinessLogo b={business} version={logoVersion} />
                        <span className="hidden truncate md:inline">{business.name}</span>
                        <ChevronDown className="size-4 shrink-0 text-slate-500" />
                    </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-72">
                    <DropdownMenuLabel className="text-xs font-normal text-slate-500">Your Businesses</DropdownMenuLabel>
                    {businesses.map((b) => (
                        <DropdownMenuItem
                            key={b.id}
                            onSelect={() => {
                                if (b.id === business.id) return
                                switchBusiness(b.id)
                                navigate("/") // the page open now belongs to the other business
                            }}
                            className="gap-2.5"
                        >
                            <BusinessLogo b={b} version={logoVersion} />
                            <span className="flex min-w-0 flex-1 flex-col">
                                <span className="truncate font-medium text-slate-900">{b.name}</span>
                                <span className="text-xs text-slate-500">{b.currency}</span>
                            </span>
                            {b.id === business.id && <Check className="size-4 text-blue-700" aria-label="Open now" />}
                        </DropdownMenuItem>
                    ))}
                    <DropdownMenuSeparator />
                    <DropdownMenuItem onSelect={() => setTimeout(() => setAdding(true), 0)} className="gap-2.5 font-semibold text-blue-700">
                        <Plus className="size-4" /> Add A Business
                    </DropdownMenuItem>
                </DropdownMenuContent>
            </DropdownMenu>
            <AddBusinessDialog open={adding} onClose={() => setAdding(false)} defaultCurrency={business.currency} />
        </>
    )
}

function AddBusinessDialog({ open, onClose, defaultCurrency }: { open: boolean; onClose: () => void; defaultCurrency: string }) {
    return (
        <Dialog open={open} onOpenChange={(v: boolean) => !v && onClose()}>
            <DialogContent className="sm:max-w-lg">
                <DialogHeader>
                    <DialogTitle>Add A Business</DialogTitle>
                </DialogHeader>
                {open && <AddBusinessForm onClose={onClose} defaultCurrency={defaultCurrency} />}
            </DialogContent>
        </Dialog>
    )
}

function AddBusinessForm({ onClose, defaultCurrency }: { onClose: () => void; defaultCurrency: string }) {
    const { addBusiness } = useBusiness()
    const navigate = useNavigate()
    const [form, setForm] = useState({ name: "", currency: defaultCurrency || "INR", email: "", phone: "", address: "" })
    const [error, setError] = useState<string | null>(null)
    const [saving, setSaving] = useState(false)
    const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))

    async function submit(e: FormEvent) {
        e.preventDefault()
        if (!form.name.trim()) return setError("Enter the business name.")
        setSaving(true)
        setError(null)
        try {
            await addBusiness({
                name: form.name.trim(),
                currency: form.currency,
                email: form.email.trim() || null,
                phone: form.phone.trim() || null,
                address: form.address.trim() || null,
            })
            onClose()
            navigate("/")
        } catch (err) {
            setError(err instanceof Error ? err.message : "Couldn't add the business.")
        } finally {
            setSaving(false)
        }
    }

    const field = "h-10 rounded-md border border-slate-300 px-3"
    return (
        <form onSubmit={submit} className="flex flex-col gap-3 text-sm">
            <p className="text-slate-600">
                A separate business with its own customers, invoices, documents, mailbox and invoice numbers. Switch between your businesses from the top
                bar.
            </p>
            <label className="flex flex-col gap-1">
                <span className="font-semibold text-slate-700">Business Name</span>
                <input id="nb-name" value={form.name} onChange={set("name")} maxLength={255} className={field} autoFocus />
            </label>
            <label className="flex flex-col gap-1">
                <span className="font-semibold text-slate-700">Home Currency</span>
                <select value={form.currency} onChange={set("currency")} className={field}>
                    {CURRENCIES.map((c) => (
                        <option key={c.code} value={c.code}>
                            {currencyLabel(c.code)}
                        </option>
                    ))}
                </select>
                <span className="text-xs text-slate-500">Reports and the dashboard are shown in this. Each business has its own.</span>
            </label>
            <div className="grid gap-3 sm:grid-cols-2">
                <label className="flex flex-col gap-1">
                    <span className="font-semibold text-slate-700">Email</span>
                    <input type="email" value={form.email} onChange={set("email")} maxLength={255} className={field} />
                </label>
                <label className="flex flex-col gap-1">
                    <span className="font-semibold text-slate-700">Phone</span>
                    <input type="tel" value={form.phone} onChange={set("phone")} maxLength={50} className={field} />
                </label>
            </div>
            <label className="flex flex-col gap-1">
                <span className="font-semibold text-slate-700">Address</span>
                <textarea value={form.address} onChange={set("address")} rows={2} maxLength={500} className="rounded-md border border-slate-300 px-3 py-2" />
            </label>
            <p className="text-xs text-slate-500">Add the logo later from Edit Business Info on an invoice.</p>
            {error && <p className="text-red-700">{error}</p>}
            <div className="mt-2 flex justify-end gap-2">
                <button type="button" onClick={onClose} className="rounded-full border-2 border-slate-300 px-4 py-2 font-semibold text-slate-700 hover:bg-slate-50">
                    Cancel
                </button>
                <button
                    type="submit"
                    disabled={saving}
                    className="inline-flex items-center gap-2 rounded-full bg-blue-700 px-5 py-2 font-semibold text-white hover:bg-blue-800 disabled:bg-slate-300"
                >
                    {saving && <LoaderCircle className="size-4 animate-spin" />}
                    Add And Open It
                </button>
            </div>
        </form>
    )
}
