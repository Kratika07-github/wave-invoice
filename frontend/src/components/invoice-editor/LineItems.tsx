import { useEffect, useMemo, useRef, useState } from "react"
import { Check, ChevronDown, CirclePlus, GripVertical, Trash2 } from "lucide-react"
import { apiSend } from "@/lib/api"
import { formatCurrency } from "@/lib/currency"
import {
    BILLING_UNITS,
    LINE_UNITS,
    rateLabel,
    unitWords,
    type ColumnSettings,
    type ProductLite,
    type SalesTax,
} from "@/lib/invoice-types"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { ReviewHint, reviewCls } from "@/components/invoice-editor/ReviewHint"
import { SourceTag } from "@/components/invoice-editor/FieldSources"

export type DraftLine = {
    key: string
    product_service_id: string | null
    name: string
    description: string
    quantity: string
    unit_price: string
    /** hour / day / week / month / fixed; "" = no unit */
    unit: string
    /** "person" / "service" when filled from documents; "" otherwise */
    kind: string
    tax_ids: string[]
}

let keySeq = 0
export function newLine(partial: Partial<DraftLine> = {}): DraftLine {
    keySeq += 1
    return {
        key: `l${Date.now()}_${keySeq}`,
        product_service_id: null,
        name: "",
        description: "",
        quantity: "1",
        unit_price: "0.00",
        unit: "",
        kind: "",
        tax_ids: [],
        ...partial,
    }
}

const inputCls =
    "h-11 w-full rounded-md border border-slate-300 bg-white px-3 text-base outline-none placeholder:text-slate-400 placeholder:italic focus:border-blue-500 focus:ring-2 focus:ring-blue-200"

export function LineItems({
    lines,
    onChange,
    columns,
    products,
    taxes,
    currency,
    computed,
    businessId,
    onTaxCreated,
    errorKeys,
    addLabel = "Add an item",
    allowEmpty = false,
    review,
    onReviewed,
    onColumnsChange,
}: {
    lines: DraftLine[]
    onChange: (lines: DraftLine[]) => void
    columns: ColumnSettings
    products: ProductLite[]
    taxes: SalesTax[]
    currency: string
    computed: { amount: number; taxes: { key: string; amount: number }[] }[]
    businessId: string
    onTaxCreated: (t: SalesTax) => void
    errorKeys: Set<string>
    addLabel?: string
    allowEmpty?: boolean
    /** "<line key>.<name|quantity|unit_price>" that still need "Review it once". */
    review?: Set<string>
    onReviewed?: (key: string) => void
    /** Given (invoices): the quantity heading becomes a billing-unit dropdown. */
    onColumnsChange?: (c: ColumnSettings) => void
}) {
    const [dragIndex, setDragIndex] = useState<number | null>(null)
    const [overIndex, setOverIndex] = useState<number | null>(null)
    const [taxDialogFor, setTaxDialogFor] = useState<string | null>(null)

    const update = (key: string, patch: Partial<DraftLine>) =>
        onChange(lines.map((l) => (l.key === key ? { ...l, ...patch } : l)))
    const remove = (key: string) =>
        onChange(lines.length > 1 || allowEmpty ? lines.filter((l) => l.key !== key) : [newLine()])

    function drop(to: number) {
        if (dragIndex === null || dragIndex === to) return
        const next = [...lines]
        const [moved] = next.splice(dragIndex, 1)
        next.splice(to, 0, moved)
        onChange(next)
    }

    const flagged = (key: string, field: string) => !!review?.has(`${key}.${field}`)
    const seen = (key: string, field: string) => {
        if (flagged(key, field)) onReviewed?.(`${key}.${field}`)
    }

    // Per-line units (invoices): a line's unit drives the headings; the
    // heading dropdown sets every line at once.
    // Headings follow the lines automatically (see autoHeadings in DocumentForm).
    const setLineUnit = (key: string, unit: string) => onChange(lines.map((l) => (l.key === key ? { ...l, unit } : l)))
    const setAllUnits = (c: ColumnSettings, unit: string) => {
        onColumnsChange?.(c)
        onChange(lines.map((l) => ({ ...l, unit })))
    }
    const shared = new Set(lines.map((l) => l.unit))
    const newLineUnit = onColumnsChange && shared.size === 1 ? [...shared][0] : ""
    const sharedUnit = shared.size === 1 ? [...shared][0] : "mixed"
    const kindSet = new Set(lines.map((l) => l.kind))
    const newLineKind = kindSet.size === 1 ? [...kindSet][0] : "" // a new line on a consultants' invoice is a consultant

    const showName = !columns.hide_item_name
    const showDesc = !columns.hide_item_description

    return (
        <div>
            <div className="hidden grid-cols-[1fr_110px_130px_130px_40px] items-center gap-3 bg-slate-100 py-4 pr-4 pl-12 font-semibold text-slate-900 md:grid">
                <div>{columns.items_label}</div>
                <div className="text-right">
                    {columns.hide_units ? "" : onColumnsChange ? <UnitSelect columns={columns} unit={sharedUnit} onChange={setAllUnits} /> : columns.units_label}
                </div>
                <div className="text-right">{columns.hide_price ? "" : columns.price_label}</div>
                <div className="text-right">{columns.hide_amount ? "" : columns.amount_label}</div>
                <div />
            </div>
            {onColumnsChange && !columns.hide_units && (
                <div className="flex items-center gap-2 bg-slate-100 px-4 py-3 text-sm font-semibold text-slate-900 md:hidden">
                    Billed in
                    <UnitSelect columns={columns} unit={sharedUnit} onChange={setAllUnits} />
                </div>
            )}

            {lines.map((line, i) => {
                const calc = computed[i]
                return (
                    <div
                        key={line.key}
                        onDragOver={(e) => {
                            if (dragIndex === null) return
                            e.preventDefault()
                            setOverIndex(i)
                        }}
                        onDrop={(e) => {
                            e.preventDefault()
                            drop(i)
                            setDragIndex(null)
                            setOverIndex(null)
                        }}
                        className={cn(
                            "border-b border-slate-200 bg-blue-50/40 py-4 pr-4 pl-2",
                            overIndex === i && dragIndex !== null && dragIndex !== i && "border-t-2 border-t-blue-500",
                            dragIndex === i && "opacity-50"
                        )}
                    >
                        <div className="grid grid-cols-[32px_1fr] items-start gap-2 md:grid-cols-[32px_1fr_110px_130px_130px_40px] md:gap-3">
                            <span
                                draggable
                                onDragStart={(e) => {
                                    setDragIndex(i)
                                    e.dataTransfer.effectAllowed = "move"
                                }}
                                onDragEnd={() => {
                                    setDragIndex(null)
                                    setOverIndex(null)
                                }}
                                title="Drag to reorder"
                                className="mt-3 flex cursor-grab justify-center text-slate-400 active:cursor-grabbing"
                            >
                                <GripVertical className="size-5" />
                            </span>

                            <div className="flex flex-col gap-2 sm:flex-row">
                                {showName && (
                                    <ProductNameInput
                                        value={line.name}
                                        products={products}
                                        invalid={errorKeys.has(line.key)}
                                        flagged={flagged(line.key, "name")}
                                        sourceKey={`${line.key}.name`}
                                        onSeen={() => seen(line.key, "name")}
                                        onChange={(name) => update(line.key, { name, product_service_id: null })}
                                        onPick={(p) =>
                                            update(line.key, {
                                                name: p.name,
                                                description: p.description ?? line.description,
                                                unit_price: parseFloat(p.default_price).toFixed(2),
                                                product_service_id: p.id,
                                            })
                                        }
                                    />
                                )}
                                {showDesc && (
                                    <input
                                        value={line.description}
                                        onChange={(e) => update(line.key, { description: e.target.value })}
                                        placeholder="Enter item description"
                                        aria-label="Item description"
                                        className={cn(inputCls, showName ? "sm:flex-[1.6]" : "", errorKeys.has(line.key) && !showName && "border-red-400")}
                                    />
                                )}
                            </div>

                            <div className="col-start-2 grid grid-cols-3 gap-2 md:contents">
                                <div className="flex flex-col items-end">
                                    <input
                                        type="number"
                                        inputMode="decimal"
                                        min="0"
                                        step="any"
                                        value={line.quantity}
                                        onChange={(e) => update(line.key, { quantity: e.target.value })}
                                        onFocus={() => seen(line.key, "quantity")}
                                        aria-label={columns.units_label}
                                        className={cn(
                                            inputCls,
                                            "text-right",
                                            columns.hide_units && "md:invisible",
                                            flagged(line.key, "quantity") && reviewCls
                                        )}
                                    />
                                    <ReviewHint show={flagged(line.key, "quantity")} />
                                    <SourceTag k={`${line.key}.quantity`} value={line.quantity} className="mt-1 text-right" />
                                    {onColumnsChange && (
                                        <select
                                            aria-label="Unit"
                                            title="Billed per"
                                            value={line.unit}
                                            onChange={(e) => setLineUnit(line.key, e.target.value)}
                                            className="mt-1 h-7 w-full cursor-pointer rounded border border-slate-200 bg-white px-1 text-right text-xs text-slate-600 hover:border-slate-300"
                                        >
                                            <option value="">no unit</option>
                                            {LINE_UNITS.map((u) => (
                                                <option key={u.value} value={u.value}>
                                                    {u.many}
                                                </option>
                                            ))}
                                        </select>
                                    )}
                                </div>
                                <div className="flex flex-col items-end">
                                    <input
                                        type="number"
                                        inputMode="decimal"
                                        min="0"
                                        step="0.01"
                                        value={line.unit_price}
                                        onChange={(e) => update(line.key, { unit_price: e.target.value })}
                                        onFocus={() => seen(line.key, "unit_price")}
                                        onBlur={(e) => {
                                            const v = parseFloat(e.target.value)
                                            update(line.key, { unit_price: Number.isFinite(v) ? v.toFixed(2) : "0.00" })
                                        }}
                                        aria-label={columns.price_label}
                                        className={cn(
                                            inputCls,
                                            "text-right",
                                            columns.hide_price && "md:invisible",
                                            flagged(line.key, "unit_price") && reviewCls
                                        )}
                                    />
                                    <ReviewHint show={flagged(line.key, "unit_price")} />
                                    <SourceTag k={`${line.key}.unit_price`} value={line.unit_price} className="mt-1 text-right" />
                                    {onColumnsChange && unitWords(line.unit) && (
                                        <span className="mt-1.5 text-xs text-slate-500">per {unitWords(line.unit)!.one}</span>
                                    )}
                                </div>
                                <div className="flex h-11 items-center justify-end text-base tabular-nums text-slate-900">
                                    {formatCurrency(calc?.amount ?? 0, currency)}
                                </div>
                            </div>

                            <button
                                type="button"
                                onClick={() => remove(line.key)}
                                aria-label="Remove item"
                                className="col-start-2 mt-1 justify-self-end text-blue-600 hover:text-red-600 md:col-start-auto md:mt-3 md:justify-self-center"
                            >
                                <Trash2 className="size-5" />
                            </button>
                        </div>

                        <div className="mt-3 grid grid-cols-[32px_1fr] items-start gap-2 md:grid-cols-[32px_1fr_240px_130px_40px] md:gap-3">
                            <div />
                            <div className="hidden md:block" />
                            <div className="col-start-2 flex items-center gap-3 md:col-start-auto">
                                <span className="text-slate-700">Tax</span>
                                <TaxSelect
                                    taxes={taxes}
                                    selected={line.tax_ids}
                                    onChange={(ids) => update(line.key, { tax_ids: ids })}
                                    onCreateNew={() => setTaxDialogFor(line.key)}
                                />
                            </div>
                            <div className="col-start-2 flex flex-col items-end justify-center text-sm tabular-nums text-slate-700 md:col-start-auto md:min-h-11">
                                {calc && calc.taxes.length > 0
                                    ? calc.taxes.map((t) => {
                                          const tax = taxes.find((x) => x.id === t.key)
                                          return (
                                              <span key={t.key}>
                                                  {tax ? `${tax.abbreviation} ` : ""}
                                                  {formatCurrency(t.amount, currency)}
                                              </span>
                                          )
                                      })
                                    : "—"}
                            </div>
                        </div>
                    </div>
                )
            })}

            <div className="border-b border-slate-200 px-12 py-5">
                <button
                    type="button"
                    onClick={() => onChange([...lines, newLine({ unit: newLineUnit, kind: newLineKind })])}
                    className="flex items-center gap-2 text-lg font-semibold text-blue-700 hover:underline"
                >
                    <CirclePlus className="size-6" />
                    {addLabel}
                </button>
            </div>

            <NewTaxDialog
                businessId={businessId}
                open={taxDialogFor !== null}
                onOpenChange={(v) => !v && setTaxDialogFor(null)}
                onCreated={(t) => {
                    onTaxCreated(t)
                    if (taxDialogFor) {
                        const line = lines.find((l) => l.key === taxDialogFor)
                        if (line) update(line.key, { tax_ids: [...line.tax_ids, t.id] })
                    }
                    setTaxDialogFor(null)
                }}
            />
        </div>
    )
}

/** The quantity heading: shows the real heading text (which may be the
 *  client's own word) and opens a unit picker that sets every line at once. */
function UnitSelect({
    columns,
    unit,
    onChange,
}: {
    columns: ColumnSettings
    unit: string
    onChange: (c: ColumnSettings, unit: string) => void
}) {
    const options = [{ value: "", units_label: "Quantity", price_label: "Price", text: "No unit (Quantity)" }].concat(
        BILLING_UNITS.map((u) => ({ ...u, text: u.value === "fixed" ? "Fixed price (Qty)" : u.units_label }))
    )
    return (
        <span className="relative inline-flex items-center pr-5 font-semibold text-slate-900 hover:text-blue-700">
            {columns.units_label}
            <ChevronDown className="pointer-events-none absolute right-0 size-4" />
            <select
                aria-label="Billing unit"
                title="Billed per hour, day, week, month or a fixed quantity"
                value={unit}
                onChange={(e) => {
                    const u = options.find((x) => x.value === e.target.value)
                    if (u) onChange({ ...columns, units_label: u.units_label, price_label: u.price_label }, u.value)
                }}
                className="absolute inset-0 cursor-pointer opacity-0"
            >
                {unit === "mixed" && (
                    <option value="mixed" disabled>
                        Mixed units
                    </option>
                )}
                {options.map((u) => (
                    <option key={u.value} value={u.value}>
                        {u.text}
                    </option>
                ))}
            </select>
        </span>
    )
}

// ---------------------------------------------------------------------------
// Item name with product suggestions
// ---------------------------------------------------------------------------

function ProductNameInput({
    value,
    products,
    invalid,
    flagged = false,
    sourceKey,
    onSeen,
    onChange,
    onPick,
}: {
    value: string
    products: ProductLite[]
    invalid: boolean
    flagged?: boolean
    /** "<line key>.name": shows "from PO" when filled from documents */
    sourceKey?: string
    onSeen?: () => void
    onChange: (v: string) => void
    onPick: (p: ProductLite) => void
}) {
    const [open, setOpen] = useState(false)
    const [active, setActive] = useState(0)
    const matches = useMemo(() => {
        const q = value.trim().toLowerCase()
        return products.filter((p) => !q || p.name.toLowerCase().includes(q)).slice(0, 8)
    }, [products, value])

    return (
        <div className="relative sm:flex-1">
            <input
                value={value}
                onChange={(e) => {
                    onChange(e.target.value)
                    setOpen(true)
                    setActive(0)
                }}
                onFocus={() => {
                    setOpen(true)
                    onSeen?.()
                }}
                onBlur={() => setTimeout(() => setOpen(false), 120)}
                onKeyDown={(e) => {
                    if (!open || matches.length === 0) return
                    if (e.key === "ArrowDown") {
                        e.preventDefault()
                        setActive((a) => Math.min(a + 1, matches.length - 1))
                    } else if (e.key === "ArrowUp") {
                        e.preventDefault()
                        setActive((a) => Math.max(a - 1, 0))
                    } else if (e.key === "Enter") {
                        e.preventDefault()
                        onPick(matches[active])
                        setOpen(false)
                    } else if (e.key === "Escape") setOpen(false)
                }}
                placeholder="Enter item name"
                aria-label="Item name"
                autoComplete="off"
                className={cn(inputCls, invalid && "border-red-400 ring-2 ring-red-100", flagged && !invalid && reviewCls)}
            />
            <ReviewHint show={flagged} />
            {sourceKey && <SourceTag k={sourceKey} value={value} />}
            {open && matches.length > 0 && (
                <ul className="absolute top-full left-0 z-20 mt-1 max-h-64 w-full min-w-64 overflow-y-auto rounded-md border border-slate-200 bg-white py-1 shadow-lg">
                    <li className="px-3 py-1 text-xs font-semibold tracking-wide text-slate-500 uppercase">Products & services</li>
                    {matches.map((p, i) => (
                        <li key={p.id}>
                            <button
                                type="button"
                                onMouseDown={(e) => {
                                    e.preventDefault()
                                    onPick(p)
                                    setOpen(false)
                                }}
                                className={cn("flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-sm", i === active ? "bg-blue-50" : "hover:bg-slate-50")}
                            >
                                <span className="truncate">{p.name}</span>
                                <span className="shrink-0 tabular-nums text-slate-500">{parseFloat(p.default_price).toFixed(2)}</span>
                            </button>
                        </li>
                    ))}
                </ul>
            )}
        </div>
    )
}

// ---------------------------------------------------------------------------
// Multi-select tax picker
// ---------------------------------------------------------------------------

function TaxSelect({
    taxes,
    selected,
    onChange,
    onCreateNew,
}: {
    taxes: SalesTax[]
    selected: string[]
    onChange: (ids: string[]) => void
    onCreateNew: () => void
}) {
    const [open, setOpen] = useState(false)
    const ref = useRef<HTMLDivElement>(null)
    useEffect(() => {
        if (!open) return
        const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false)
        document.addEventListener("mousedown", close)
        return () => document.removeEventListener("mousedown", close)
    }, [open])

    // Archived taxes stay visible only on lines that already use them.
    const options = taxes.filter((t) => !t.archived || selected.includes(t.id))
    const chosen = options.filter((t) => selected.includes(t.id))
    const toggle = (id: string) => onChange(selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id])

    return (
        <div ref={ref} className="relative flex-1">
            <button
                type="button"
                onClick={() => setOpen((o) => !o)}
                className="flex min-h-11 w-full items-center justify-between gap-2 rounded-md border border-slate-300 bg-white px-3 text-left"
            >
                <span className={cn("truncate", chosen.length === 0 && "text-slate-400 italic")}>
                    {chosen.length === 0 ? "Select a tax" : chosen.map((t) => `${t.abbreviation} ${rateLabel(t.rate)}`).join(", ")}
                </span>
                <ChevronDown className="size-4 shrink-0 text-slate-600" />
            </button>
            {open && (
                <div className="absolute top-full right-0 z-20 mt-1 w-72 rounded-md border border-slate-200 bg-white py-1 shadow-lg">
                    {options.length === 0 && <p className="px-3 py-2 text-sm text-slate-500">No taxes yet.</p>}
                    {options.map((t) => (
                        <button
                            key={t.id}
                            type="button"
                            onClick={() => toggle(t.id)}
                            className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-slate-50"
                        >
                            <span className={cn("flex size-4 items-center justify-center rounded border", selected.includes(t.id) ? "border-blue-600 bg-blue-600 text-white" : "border-slate-400")}>
                                {selected.includes(t.id) && <Check className="size-3" strokeWidth={3} />}
                            </span>
                            <span className="flex-1">
                                {t.name} <span className="text-slate-500">({t.abbreviation} {rateLabel(t.rate)})</span>
                            </span>
                        </button>
                    ))}
                    <button
                        type="button"
                        onClick={() => {
                            setOpen(false)
                            onCreateNew()
                        }}
                        className="flex w-full items-center gap-2 border-t border-slate-200 px-3 py-2.5 text-sm font-semibold text-blue-700 hover:bg-blue-50"
                    >
                        <CirclePlus className="size-4" />
                        Create a new tax
                    </button>
                </div>
            )}
        </div>
    )
}

function NewTaxDialog({
    businessId,
    open,
    onOpenChange,
    onCreated,
}: {
    businessId: string
    open: boolean
    onOpenChange: (v: boolean) => void
    onCreated: (t: SalesTax) => void
}) {
    const empty = { name: "", abbreviation: "", rate: "", tax_number: "", description: "", show_tax_number: false }
    const [form, setForm] = useState(empty)
    const [saving, setSaving] = useState(false)
    const [error, setError] = useState<string | null>(null)

    useEffect(() => {
        if (open) {
            setForm(empty)
            setError(null)
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [open])

    async function save() {
        const rate = parseFloat(form.rate)
        if (!form.name.trim() || !form.abbreviation.trim()) return setError("Tax name and abbreviation are required.")
        if (!Number.isFinite(rate) || rate < 0 || rate > 100) return setError("Enter a tax rate between 0 and 100.")
        setSaving(true)
        try {
            const created = await apiSend<SalesTax>("POST", `/api/businesses/${businessId}/sales-taxes`, {
                name: form.name.trim(),
                abbreviation: form.abbreviation.trim(),
                rate: form.rate,
                tax_number: form.tax_number.trim() || null,
                description: form.description.trim() || null,
                show_tax_number: form.show_tax_number,
            })
            onCreated(created)
        } catch (e) {
            setError((e as Error).message)
        } finally {
            setSaving(false)
        }
    }

    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="sm:max-w-md">
                <DialogHeader>
                    <DialogTitle>Create a new tax</DialogTitle>
                </DialogHeader>
                <div className="flex flex-col gap-4">
                    <div className="grid grid-cols-[1fr_120px] gap-3">
                        <div className="flex flex-col gap-1.5">
                            <Label htmlFor="tax-name">Tax name *</Label>
                            <Input id="tax-name" placeholder="e.g. GST" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
                        </div>
                        <div className="flex flex-col gap-1.5">
                            <Label htmlFor="tax-abbr">Abbreviation *</Label>
                            <Input id="tax-abbr" placeholder="GST" maxLength={20} value={form.abbreviation} onChange={(e) => setForm({ ...form, abbreviation: e.target.value })} />
                        </div>
                    </div>
                    <div className="grid grid-cols-[120px_1fr] gap-3">
                        <div className="flex flex-col gap-1.5">
                            <Label htmlFor="tax-rate">Tax rate (%) *</Label>
                            <Input id="tax-rate" type="number" min="0" max="100" step="any" placeholder="18" value={form.rate} onChange={(e) => setForm({ ...form, rate: e.target.value })} />
                        </div>
                        <div className="flex flex-col gap-1.5">
                            <Label htmlFor="tax-number">Your tax number (e.g. GSTIN)</Label>
                            <Input id="tax-number" value={form.tax_number} onChange={(e) => setForm({ ...form, tax_number: e.target.value })} />
                        </div>
                    </div>
                    <label className="flex items-center gap-2 text-sm text-slate-700">
                        <input type="checkbox" checked={form.show_tax_number} onChange={(e) => setForm({ ...form, show_tax_number: e.target.checked })} />
                        Show tax number on invoices
                    </label>
                    {error && <p className="text-sm text-red-600">{error}</p>}
                </div>
                <DialogFooter>
                    <Button variant="outline" onClick={() => onOpenChange(false)}>
                        Cancel
                    </Button>
                    <Button onClick={save} disabled={saving}>
                        {saving ? "Saving..." : "Create tax"}
                    </Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    )
}

// ---------------------------------------------------------------------------
// Edit columns
// ---------------------------------------------------------------------------

const COLUMN_PRESETS: { field: "items_label" | "units_label" | "price_label" | "amount_label"; title: string; presets: string[] }[] = [
    { field: "items_label", title: "Items", presets: ["Items", "Products", "Services"] },
    { field: "units_label", title: "Units", presets: ["Quantity", "Hours"] },
    { field: "price_label", title: "Price", presets: ["Price", "Rate"] },
    { field: "amount_label", title: "Amount", presets: ["Amount"] },
]

export function EditColumnsDialog({
    open,
    onOpenChange,
    value,
    onSave,
    rememberFor,
}: {
    open: boolean
    onOpenChange: (v: boolean) => void
    value: ColumnSettings
    onSave: (v: ColumnSettings, remember: boolean) => void
    /** Customer name: offers "use these headings for all their invoices". */
    rememberFor?: string | null
}) {
    const [draft, setDraft] = useState(value)
    const [remember, setRemember] = useState(true)
    useEffect(() => {
        if (open) setDraft(value)
    }, [open, value])

    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="sm:max-w-lg">
                <DialogHeader>
                    <DialogTitle>Customize this invoice's columns</DialogTitle>
                </DialogHeader>
                <div className="flex flex-col gap-5">
                    {COLUMN_PRESETS.map(({ field, title, presets }) => {
                        const current = draft[field]
                        const isCustom = !presets.includes(current)
                        return (
                            <fieldset key={field}>
                                <legend className="mb-2 text-sm font-semibold text-slate-900">{title}</legend>
                                <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
                                    {presets.map((p) => (
                                        <label key={p} className="flex items-center gap-1.5">
                                            <input type="radio" name={field} checked={current === p} onChange={() => setDraft({ ...draft, [field]: p })} />
                                            {p}
                                        </label>
                                    ))}
                                    <label className="flex items-center gap-1.5">
                                        <input
                                            type="radio"
                                            name={field}
                                            checked={isCustom}
                                            onChange={() => setDraft({ ...draft, [field]: isCustom ? current : "" })}
                                        />
                                        Other
                                    </label>
                                    {isCustom && (
                                        <Input
                                            autoFocus
                                            maxLength={40}
                                            value={current}
                                            onChange={(e) => setDraft({ ...draft, [field]: e.target.value })}
                                            className="h-8 w-40"
                                            placeholder="Column name"
                                        />
                                    )}
                                </div>
                            </fieldset>
                        )
                    })}
                    <fieldset>
                        <legend className="mb-2 text-sm font-semibold text-slate-900">Hide columns</legend>
                        <div className="grid grid-cols-2 gap-2 text-sm">
                            {(
                                [
                                    ["hide_item_name", "Hide item name"],
                                    ["hide_item_description", "Hide item description"],
                                    ["hide_units", "Hide units"],
                                    ["hide_price", "Hide price"],
                                    ["hide_amount", "Hide amount"],
                                ] as const
                            ).map(([field, label]) => (
                                <label key={field} className="flex items-center gap-2">
                                    <input
                                        type="checkbox"
                                        checked={draft[field]}
                                        onChange={(e) => {
                                            const next = { ...draft, [field]: e.target.checked }
                                            // Always keep at least one of name/description visible.
                                            if (next.hide_item_name && next.hide_item_description) return
                                            setDraft(next)
                                        }}
                                    />
                                    {label}
                                </label>
                            ))}
                        </div>
                    </fieldset>
                    {rememberFor && (
                        <label className="flex items-start gap-2 rounded-md bg-slate-50 px-3 py-2 text-sm text-slate-700">
                            <input type="checkbox" className="mt-0.5" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
                            <span>
                                Use these headings for all of <span className="font-semibold">{rememberFor}</span>'s new invoices
                            </span>
                        </label>
                    )}
                </div>
                <DialogFooter>
                    <Button variant="outline" onClick={() => onOpenChange(false)}>
                        Cancel
                    </Button>
                    <Button
                        onClick={() => {
                            const clean = { ...draft }
                            for (const { field, presets } of COLUMN_PRESETS) {
                                if (!clean[field].trim()) clean[field] = presets[0]
                            }
                            onSave(clean, !!rememberFor && remember)
                            onOpenChange(false)
                        }}
                    >
                        Save
                    </Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    )
}
