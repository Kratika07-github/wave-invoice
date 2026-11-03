import { useEffect, useMemo, useRef, useState } from "react"
import { Search, UserPlus } from "lucide-react"
import { apiSend } from "@/lib/api"
import type { CustomerLite } from "@/lib/invoice-types"
import { cn } from "@/lib/utils"
import { ReviewHint } from "@/components/invoice-editor/ReviewHint"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"

/** Wave's "Add A Customer" box: pick an existing customer or create one
 *  without leaving the invoice. */
export function CustomerCard({
    businessId,
    customers,
    value,
    onChange,
    onCreated,
    invalid,
    addLabel = "Add A Customer",
    flagged = false,
    flaggedNote,
    onSeen,
}: {
    businessId: string
    customers: CustomerLite[]
    value: string
    onChange: (id: string) => void
    onCreated: (c: CustomerLite) => void
    invalid?: boolean
    addLabel?: string
    /** Documents seem to bill someone else: show "Review it once". */
    flagged?: boolean
    flaggedNote?: string | null
    onSeen?: () => void
}) {
    const [picking, setPicking] = useState(false)
    const [query, setQuery] = useState("")
    const [createOpen, setCreateOpen] = useState(false)
    const boxRef = useRef<HTMLDivElement>(null)
    const selected = customers.find((c) => c.id === value)

    useEffect(() => {
        if (!picking) return
        const close = (e: MouseEvent) => {
            if (boxRef.current && !boxRef.current.contains(e.target as Node)) setPicking(false)
        }
        document.addEventListener("mousedown", close)
        return () => document.removeEventListener("mousedown", close)
    }, [picking])

    const matches = useMemo(() => {
        const q = query.trim().toLowerCase()
        return customers
            .filter((c) => !q || `${c.name} ${c.company ?? ""} ${c.email ?? ""}`.toLowerCase().includes(q))
            .slice(0, 50)
    }, [customers, query])

    return (
        <div ref={boxRef} className="relative w-full md:max-w-md">
            {selected ? (
                <div
                    onClick={() => flagged && onSeen?.()}
                    className={cn(
                        "rounded-md border p-5 text-sm leading-6",
                        flagged ? "border-amber-400 bg-amber-50/50 ring-2 ring-amber-100" : "border-slate-200"
                    )}
                >
                    <div className="mb-1 text-xs font-semibold tracking-wide text-slate-500 uppercase">Bill To</div>
                    <div className="text-base font-semibold text-slate-900">{selected.company || selected.name}</div>
                    {selected.company && selected.company !== selected.name && <div>{selected.name}</div>}
                    {selected.billing_address && <div className="whitespace-pre-line text-slate-700">{selected.billing_address}</div>}
                    {selected.phone && <div className="text-slate-700">{selected.phone}</div>}
                    {selected.email && <div className="text-slate-700">{selected.email}</div>}
                    <ReviewHint show={flagged} />
                    {flagged && flaggedNote && <div className="text-xs text-amber-800">{flaggedNote}</div>}
                    <button
                        type="button"
                        onClick={() => {
                            setQuery("")
                            setPicking(true)
                        }}
                        className="mt-2 font-semibold text-blue-700 hover:underline"
                    >
                        Choose A Different Customer
                    </button>
                </div>
            ) : (
                <button
                    type="button"
                    onClick={() => setPicking(true)}
                    className={cn(
                        "flex h-44 w-full items-center justify-center gap-3 rounded-md border bg-white text-lg font-semibold text-blue-700 transition-colors hover:bg-slate-50",
                        invalid ? "border-red-400 ring-2 ring-red-100" : "border-slate-300"
                    )}
                >
                    <UserPlus className="size-9 text-slate-400" strokeWidth={1.5} />
                    {addLabel}
                </button>
            )}

            {picking && (
                <div className="absolute top-full left-0 z-30 mt-1 w-full rounded-md border border-slate-200 bg-white shadow-lg">
                    <div className="flex items-center gap-2 border-b border-slate-200 px-3">
                        <Search className="size-4 text-slate-400" />
                        <input
                            autoFocus
                            value={query}
                            onChange={(e) => setQuery(e.target.value)}
                            placeholder="Type A Customer Name"
                            className="h-11 flex-1 text-sm outline-none"
                        />
                    </div>
                    <ul className="max-h-64 overflow-y-auto py-1">
                        {matches.length === 0 && <li className="px-4 py-3 text-sm text-slate-500">No matching customers</li>}
                        {matches.map((c) => (
                            <li key={c.id}>
                                <button
                                    type="button"
                                    onClick={() => {
                                        onChange(c.id)
                                        setPicking(false)
                                    }}
                                    className="flex w-full flex-col px-4 py-2 text-left hover:bg-blue-50"
                                >
                                    <span className="text-sm font-medium text-slate-900">{c.company || c.name}</span>
                                    {(c.company || c.email) && (
                                        <span className="text-xs text-slate-500">{[c.company ? c.name : null, c.email].filter(Boolean).join(" · ")}</span>
                                    )}
                                </button>
                            </li>
                        ))}
                    </ul>
                    <button
                        type="button"
                        onClick={() => {
                            setPicking(false)
                            setCreateOpen(true)
                        }}
                        className="flex w-full items-center gap-2 border-t border-slate-200 px-4 py-3 text-sm font-semibold text-blue-700 hover:bg-blue-50"
                    >
                        <UserPlus className="size-4" />
                        Create A New Customer{query.trim() ? ` "${query.trim()}"` : ""}
                    </button>
                </div>
            )}

            <NewCustomerDialog
                businessId={businessId}
                open={createOpen}
                initialName={query.trim()}
                onOpenChange={setCreateOpen}
                onCreated={(c) => {
                    onCreated(c)
                    onChange(c.id)
                }}
            />
        </div>
    )
}

function NewCustomerDialog({
    businessId,
    open,
    initialName,
    onOpenChange,
    onCreated,
}: {
    businessId: string
    open: boolean
    initialName: string
    onOpenChange: (v: boolean) => void
    onCreated: (c: CustomerLite) => void
}) {
    const empty = { name: "", company: "", email: "", phone: "", billing_address: "" }
    const [form, setForm] = useState(empty)
    const [saving, setSaving] = useState(false)
    const [error, setError] = useState<string | null>(null)

    useEffect(() => {
        if (open) {
            setForm({ ...empty, name: initialName })
            setError(null)
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [open])

    async function save() {
        if (!form.name.trim()) return setError("Customer name is required.")
        setSaving(true)
        try {
            const body = Object.fromEntries(Object.entries(form).map(([k, v]) => [k, v.trim() || null]))
            const created = await apiSend<CustomerLite>("POST", `/api/businesses/${businessId}/customers`, body)
            onCreated(created)
            onOpenChange(false)
        } catch (e) {
            setError((e as Error).message)
        } finally {
            setSaving(false)
        }
    }

    const set = (k: keyof typeof empty) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))

    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="sm:max-w-lg">
                <DialogHeader>
                    <DialogTitle>Add A Customer</DialogTitle>
                </DialogHeader>
                <div className="flex flex-col gap-4">
                    <div className="grid gap-4 sm:grid-cols-2">
                        <div className="flex flex-col gap-1.5">
                            <Label htmlFor="nc-name">Contact Name *</Label>
                            <Input id="nc-name" value={form.name} onChange={set("name")} />
                        </div>
                        <div className="flex flex-col gap-1.5">
                            <Label htmlFor="nc-company">Company</Label>
                            <Input id="nc-company" value={form.company} onChange={set("company")} />
                        </div>
                        <div className="flex flex-col gap-1.5">
                            <Label htmlFor="nc-email">Email</Label>
                            <Input id="nc-email" type="email" value={form.email} onChange={set("email")} />
                        </div>
                        <div className="flex flex-col gap-1.5">
                            <Label htmlFor="nc-phone">Phone</Label>
                            <Input id="nc-phone" value={form.phone} onChange={set("phone")} />
                        </div>
                    </div>
                    <div className="flex flex-col gap-1.5">
                        <Label htmlFor="nc-address">Billing Address</Label>
                        <Textarea id="nc-address" rows={3} value={form.billing_address} onChange={set("billing_address")} />
                    </div>
                    {error && <p className="text-sm text-red-600">{error}</p>}
                </div>
                <DialogFooter>
                    <Button variant="outline" onClick={() => onOpenChange(false)}>
                        Cancel
                    </Button>
                    <Button onClick={save} disabled={saving}>
                        {saving ? "Saving..." : "Save Customer"}
                    </Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    )
}
