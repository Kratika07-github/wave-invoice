import { useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowLeft, Bot, ChevronDown, CirclePlus, PenLine, Pencil, Sparkles, X } from "lucide-react"
import { apiDownload, apiGet, apiSend, apiUpload } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { defaultInvoiceNotes } from "@/lib/invoice-defaults"
import { CURRENCIES, currencyLabel, formatCurrency } from "@/lib/currency"
import type { EstimateFull } from "@/lib/estimate-types"
import type { FillProposal, FillResult, FillSnapshot } from "@/lib/invoice-fill"
import { PAYMENT_TERMS, VALIDITY_TERMS, addDays, calculate, termsFor } from "@/lib/invoice-math"
import {
    DEFAULT_COLUMNS,
    autoHeadings,
    rateLabel,
    type Attachment,
    type ColumnSettings,
    type CustomerLite,
    type InvoiceFull,
    type InvoiceLine,
    type ProductLite,
    type SalesTax,
} from "@/lib/invoice-types"
import { cn } from "@/lib/utils"
import { formatDate } from "@/lib/format"

type FxInfo = { from: string; to: string; rate: string; rate_date: string; source: string }
import { BusinessSection } from "@/components/invoice-editor/BusinessSection"
import { CustomerCard } from "@/components/invoice-editor/CustomerCard"
import { DocumentView, type DocViewModel } from "@/components/invoice-editor/DocumentView"
import { AttachmentsBox, Collapsible, TagsInput } from "@/components/invoice-editor/Extras"
import { EditColumnsDialog, LineItems, newLine, type DraftLine } from "@/components/invoice-editor/LineItems"
import { FromDocumentsPanel } from "@/components/invoice-editor/FromDocumentsPanel"
import { AiBillingPanel } from "@/components/invoice-editor/AiBillingPanel"
import { ReviewHint, reviewCls } from "@/components/invoice-editor/ReviewHint"
import { FieldSourcesContext, SourceTag, type FilledSource } from "@/components/invoice-editor/FieldSources"
import { SourcePanel } from "@/components/documents/SourcePanel"
import { BillingDetailsDialog } from "@/components/documents/BillingDetailsDialog"
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"

// ---------------------------------------------------------------------------
// What differs between the invoice and estimate editors
// ---------------------------------------------------------------------------

export type DocKind = "invoice" | "estimate"

type KindConfig = {
    segment: "invoices" | "estimates"
    listPath: string
    listLabel: string
    noun: string
    defaultTitle: string
    numberField: "invoice_number" | "estimate_number"
    numberLabel: string
    refField: "po_number" | "customer_ref"
    refLabel: string
    dateLabel: string
    endField: "due_date" | "expiry_date"
    endLabel: string
    termsField: "payment_terms" | "validity_terms"
    terms: { value: string; label: string; days: number | null }[]
    defaultTerms: string
    summaryPlaceholder: string
    addItemLabel: string
    startWithEmptyRow: boolean
}

const CONFIG: Record<DocKind, KindConfig> = {
    invoice: {
        segment: "invoices",
        listPath: "/sales/invoices",
        listLabel: "Invoices",
        noun: "invoice",
        defaultTitle: "Invoice",
        numberField: "invoice_number",
        numberLabel: "Invoice Number",
        refField: "po_number",
        refLabel: "P.O./S.O. Number",
        dateLabel: "Invoice Date",
        endField: "due_date",
        endLabel: "Payment Due",
        termsField: "payment_terms",
        terms: PAYMENT_TERMS,
        defaultTerms: "on_receipt",
        summaryPlaceholder: "Summary (e.g. project name, description of invoice)",
        addItemLabel: "Add An Item",
        startWithEmptyRow: true,
    },
    estimate: {
        segment: "estimates",
        listPath: "/sales/estimates",
        listLabel: "Estimates",
        noun: "estimate",
        defaultTitle: "Estimate",
        numberField: "estimate_number",
        numberLabel: "Estimate Number",
        refField: "customer_ref",
        refLabel: "Customer Ref",
        dateLabel: "Date",
        endField: "expiry_date",
        endLabel: "Valid Until",
        termsField: "validity_terms",
        terms: VALIDITY_TERMS,
        defaultTerms: "net_30",
        summaryPlaceholder: "Summary (e.g. project name, description of estimate)",
        addItemLabel: "Add Item",
        startWithEmptyRow: false,
    },
}

// ---------------------------------------------------------------------------
// Draft state (field names are generic; CONFIG maps them to the API)
// ---------------------------------------------------------------------------

type Draft = {
    customer_id: string
    number: string
    reference: string
    title: string
    summary: string
    issue_date: string
    end_date: string
    terms: string
    currency: string
    exchange_rate: string
    discount_type: "amount" | "percent" | null
    discount_value: string
    notes: string
    footer: string
    tags: string[]
    column_settings: ColumnSettings
    lines: DraftLine[]
}

type ServerDoc = (InvoiceFull | EstimateFull) & { amount_paid?: string }

function today(): string {
    const d = new Date()
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`
}

function emptyDraft(cfg: KindConfig, currency: string, number: string, notes = ""): Draft {
    const t = today()
    const days = cfg.terms.find((x) => x.value === cfg.defaultTerms)?.days ?? 0
    return {
        customer_id: "",
        number,
        reference: "",
        title: cfg.defaultTitle,
        summary: "",
        issue_date: t,
        end_date: addDays(t, days),
        terms: cfg.defaultTerms,
        currency,
        exchange_rate: "",
        discount_type: null,
        discount_value: "",
        notes,
        footer: "",
        tags: [],
        column_settings: DEFAULT_COLUMNS,
        lines: cfg.startWithEmptyRow ? [newLine()] : [],
    }
}

function draftFromServer(cfg: KindConfig, doc: ServerDoc): Draft {
    const rec = doc as unknown as Record<string, string | null>
    const end = rec[cfg.endField] ?? ""
    return {
        customer_id: doc.customer_id,
        number: rec[cfg.numberField] ?? "",
        reference: rec[cfg.refField] ?? "",
        title: doc.title ?? cfg.defaultTitle,
        summary: doc.summary ?? "",
        issue_date: doc.issue_date,
        end_date: end,
        terms: rec[cfg.termsField] ?? (end ? termsFor(doc.issue_date, end, cfg.terms) : "custom"),
        currency: doc.currency,
        exchange_rate: parseFloat(doc.exchange_rate) === 1 ? "" : String(parseFloat(doc.exchange_rate)),
        discount_type: doc.discount_type,
        discount_value: doc.discount_type ? String(parseFloat(doc.discount_value)) : "",
        notes: doc.notes ?? "",
        footer: doc.footer ?? "",
        tags: doc.tags ?? [],
        column_settings: { ...DEFAULT_COLUMNS, ...(doc.column_settings ?? {}) },
        lines: doc.line_items.map((li: InvoiceLine) =>
            newLine({
                product_service_id: li.product_service_id,
                name: li.name ?? "",
                description: li.description,
                quantity: String(parseFloat(li.quantity)),
                unit: li.unit ?? "",
                unit_price: parseFloat(li.unit_price).toFixed(2),
                tax_ids: li.taxes.map((t) => t.sales_tax_id).filter((x): x is string => !!x),
            })
        ),
    }
}

// ---------------------------------------------------------------------------
// "Review It Once" keys. In the editor: "customer", "reference", "currency",
// "terms" and "<line key>.<name|quantity|unit_price>". Saved on the invoice
// with line positions instead of keys: "lines.0.quantity".
// ---------------------------------------------------------------------------

function reviewFromPaths(paths: string[] | null | undefined, lines: DraftLine[]): Set<string> {
    const out = new Set<string>()
    for (const p of paths ?? []) {
        const m = /^lines\.(\d+)\.(\w+)$/.exec(p)
        if (m) {
            const line = lines[Number(m[1])]
            if (line) out.add(`${line.key}.${m[2]}`)
        } else if (!p.includes(".") && p !== "lines") out.add(p)
    }
    return out
}

function reviewToPaths(review: Set<string>, lines: DraftLine[]): string[] {
    const out: string[] = []
    for (const k of review) {
        const dot = k.lastIndexOf(".")
        if (dot === -1) {
            out.push(k)
            continue
        }
        const idx = lines.findIndex((l) => l.key === k.slice(0, dot))
        if (idx >= 0) out.push(`lines.${idx}.${k.slice(dot + 1)}`)
    }
    return out.sort()
}

// "from PO / MSA / Timesheet" labels after a fill: the proposal's sources,
// keyed like the review set, with the value the fill put in each field.
const SOURCE_TITLES: Record<string, string> = { reference: "P.O./S.O. number", currency: "Currency", terms: "Payment terms", customer: "Customer" }
const LINE_TITLES: Record<string, string> = { name: "Item", quantity: "Quantity", unit_price: "Rate" }

function sourcesOf(p: FillProposal, d: Draft, lineFor: (i: number) => DraftLine | undefined): Record<string, FilledSource> {
    const out: Record<string, FilledSource> = {}
    for (const [path, refs] of Object.entries(p.sources ?? {})) {
        if (!refs?.length) continue
        const m = /^lines\.(\d+)\.(\w+)$/.exec(path)
        if (m) {
            const line = lineFor(Number(m[1]))
            const f = m[2] as "name" | "quantity" | "unit_price"
            if (line && f in LINE_TITLES)
                out[`${line.key}.${f}`] = { refs, filled: line[f], title: `${line.name || "Item"} · ${LINE_TITLES[f]}`, note: p.source_notes?.[path] }
        } else if (path in SOURCE_TITLES) {
            const filled = path === "reference" ? d.reference : path === "currency" ? d.currency : path === "terms" ? `${d.terms}|${d.end_date}` : d.customer_id
            out[path] = { refs, filled, title: SOURCE_TITLES[path], note: p.source_notes?.[path] }
        }
    }
    return out
}

function lineReviewKeys(paths: string[], i: number, line: DraftLine): string[] {
    return paths.filter((p) => p.startsWith(`lines.${i}.`)).map((p) => `${line.key}.${p.split(".")[2]}`)
}

// ---------------------------------------------------------------------------
// The editor
// ---------------------------------------------------------------------------

export function DocumentForm({ kind }: { kind: DocKind }) {
    const cfg = CONFIG[kind]
    const { id } = useParams<{ id: string }>()
    const isEdit = !!id
    // ?customer=<id> pre-selects the customer (e.g. "New invoice" on a customer page).
    const [searchParams] = useSearchParams()
    const presetCustomer = searchParams.get("customer") ?? ""
    const { business, logoVersion } = useBusiness()
    const navigate = useNavigate()
    const queryClient = useQueryClient()

    const [draft, setDraft] = useState<Draft | null>(null)
    const [extraCustomers, setExtraCustomers] = useState<CustomerLite[]>([])
    const [extraTaxes, setExtraTaxes] = useState<SalesTax[]>([])
    const [pendingFiles, setPendingFiles] = useState<File[]>([])
    const [columnsOpen, setColumnsOpen] = useState(false)
    const [previewOpen, setPreviewOpen] = useState(false)
    const [saving, setSaving] = useState(false)
    const [errors, setErrors] = useState<string[]>([])
    const [lineErrors, setLineErrors] = useState<Set<string>>(new Set())
    const topRef = useRef<HTMLDivElement>(null)
    // Fill from documents (invoices only)
    // ?mode=ai / documents: from the search box ("ai billing history", "fill from documents")
    const [fillMode, setFillMode] = useState<"manual" | "documents" | "ai">(() => {
        const m = searchParams.get("mode")
        return m === "ai" || m === "documents" ? m : "manual"
    })
    const [review, setReview] = useState<Set<string>>(new Set())
    const [fill, setFill] = useState<FillSnapshot | null>(null)
    const [customerNote, setCustomerNote] = useState<string | null>(null)
    // Customer whose documents filled this invoice, and (after switching to
    // another customer) that customer's name, to warn about leftover values.
    const [filledFor, setFilledFor] = useState<string | null>(null)
    // Headings follow the lines until someone sets them (Edit columns, the
    // client's documents or the customer's saved headings).
    const [columnsAuto, setColumnsAuto] = useState(true)
    const [staleFrom, setStaleFrom] = useState<string | null>(null)
    // Where each filled field came from (labels + the source panel).
    const [sources, setSources] = useState<Record<string, FilledSource>>({})
    const [sourceOpen, setSourceOpen] = useState<string | null>(null)
    const [sourceDoc, setSourceDoc] = useState<string | null>(null)

    const base = business ? `/api/businesses/${business.id}` : ""
    const docBase = `${base}/${cfg.segment}`

    const customersQ = useQuery({
        queryKey: ["customers", business?.id],
        queryFn: () => apiGet<CustomerLite[]>(`${base}/customers`),
        enabled: !!business,
    })
    const productsQ = useQuery({
        queryKey: ["products-services", business?.id],
        queryFn: () => apiGet<ProductLite[]>(`${base}/products-services`),
        enabled: !!business,
    })
    const taxesQ = useQuery({
        queryKey: ["sales-taxes", business?.id],
        queryFn: () => apiGet<SalesTax[]>(`${base}/sales-taxes`, { include_archived: "true" }),
        enabled: !!business,
    })
    const nextNumberQ = useQuery({
        queryKey: [`${kind}-next-number`, business?.id],
        queryFn: () => apiGet<Record<string, string>>(`${docBase}/next-number`),
        enabled: !!business && !isEdit,
        staleTime: 0,
    })
    const docQ = useQuery({
        queryKey: [`${kind}-full`, business?.id, id],
        queryFn: () => apiGet<ServerDoc>(`${docBase}/${id}`),
        enabled: !!business && isEdit,
        staleTime: 0,
    })
    const attachmentsQ = useQuery({
        queryKey: [`${kind}-attachments`, business?.id, id],
        queryFn: () => apiGet<Attachment[]>(`${docBase}/${id}/attachments`),
        enabled: !!business && isEdit,
    })

    // Initialise the draft once its data is available (and, for a new
    // document, only from a freshly fetched next number).
    useEffect(() => {
        if (draft || !business) return
        if (isEdit && docQ.data) {
            const d = draftFromServer(cfg, docQ.data)
            setDraft(d)
            const inv = docQ.data as InvoiceFull
            setReview(reviewFromPaths(inv.review_fields, d.lines))
            setFill(inv.fill_source ?? null)
            setColumnsAuto(false) // a saved invoice keeps its headings
            setFilledFor(inv.fill_source ? inv.customer_id : null)
            if (inv.fill_source) setFillMode("documents")
        }
        if (!isEdit && nextNumberQ.data && !nextNumberQ.isFetching) {
            setDraft({
                ...emptyDraft(cfg, business.currency, nextNumberQ.data[cfg.numberField] ?? "", kind === "invoice" ? defaultInvoiceNotes(business.email) : ""),
                customer_id: presetCustomer,
            })
        }
    }, [business, cfg, draft, isEdit, docQ.data, nextNumberQ.data, nextNumberQ.isFetching, presetCustomer])

    const customers = useMemo(() => {
        const list = [...(customersQ.data ?? [])]
        for (const c of extraCustomers) if (!list.some((x) => x.id === c.id)) list.push(c)
        return list
    }, [customersQ.data, extraCustomers])
    const taxes = useMemo(() => {
        const list = [...(taxesQ.data ?? [])]
        for (const t of extraTaxes) if (!list.some((x) => x.id === t.id)) list.push(t)
        return list
    }, [taxesQ.data, extraTaxes])

    const math = useMemo(() => {
        if (!draft) return null
        return calculate(
            draft.lines.map((l) => ({
                quantity: parseFloat(l.quantity) || 0,
                unitPrice: parseFloat(l.unit_price) || 0,
                taxRates: l.tax_ids
                    .map((tid) => taxes.find((t) => t.id === tid))
                    .filter((t): t is SalesTax => !!t)
                    .map((t) => ({ key: t.id, rate: parseFloat(t.rate) })),
            })),
            draft.discount_type,
            parseFloat(draft.discount_value) || 0
        )
    }, [draft, taxes])

    // Automatic headings (invoices): Items · Quantity · Price until a line gets
    // a unit, then Consultant / Service · Hours / Months… · Rate.
    const headingSig = draft ? draft.lines.map((l) => `${l.unit}:${l.kind}`).join(",") : ""
    useEffect(() => {
        if (!draft || kind !== "invoice" || !columnsAuto) return
        const h = autoHeadings(draft.lines)
        const c = draft.column_settings
        if (c.items_label === h.items_label && c.units_label === h.units_label && c.price_label === h.price_label) return
        setDraft((d) => (d ? { ...d, column_settings: { ...d.column_settings, ...h } } : d))
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [headingSig, columnsAuto, !!draft])

    // Exchange rate: fetched for the invoice date while the document is new or
    // a draft. Typing a rate yourself stops the auto-fill until "Refresh".
    // Sent / paid documents keep the rate they were saved with.
    const [fx, setFx] = useState<{ loading?: boolean; info?: FxInfo; error?: string }>({})
    const [rateTyped, setRateTyped] = useState(false)
    const [fxNonce, setFxNonce] = useState(0)
    const fxOpenKey = useRef<string | null | undefined>(undefined)
    const fxAllowed = !isEdit || docQ.data?.status === "draft"
    const fxKey =
        draft && business && draft.currency !== business.currency && draft.issue_date ? `${draft.currency}|${draft.issue_date}` : null
    useEffect(() => {
        if (!draft || !business) return
        if (fxOpenKey.current === undefined) {
            fxOpenKey.current = fxKey
            // Opening a saved draft: keep its rate until the currency or date changes.
            if (isEdit && parseFloat(draft.exchange_rate) > 0 && fxNonce === 0) return
        }
        if (!fxKey || !fxAllowed || rateTyped) {
            setFx({})
            return
        }
        let cancelled = false
        const [code, day] = fxKey.split("|")
        setFx({ loading: true })
        apiGet<FxInfo>(`/api/businesses/${business.id}/exchange-rate`, { currency: code, date: day })
            .then((r) => {
                if (cancelled) return
                setDraft((d) => (d && d.currency === r.from ? { ...d, exchange_rate: String(parseFloat(r.rate)) } : d))
                setFx({ info: r })
            })
            .catch(() => {
                if (!cancelled) setFx({ error: `Couldn't get the ${code} rate automatically. Enter it manually.` })
            })
        return () => {
            cancelled = true
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [fxKey, fxAllowed, rateTyped, fxNonce, business?.id, !!draft])

    if (!business) return null
    if (isEdit && docQ.isError) return <p className="text-red-600">This {cfg.noun} wasn't found.</p>
    if (isEdit && docQ.data && "converted_invoice_id" in docQ.data && docQ.data.converted_invoice_id) {
        return <p className="text-slate-700">This estimate was converted to an invoice and can no longer be edited.</p>
    }
    if (!draft || !math) return <div className="h-96 animate-pulse rounded-lg bg-slate-100" />

    const set = <K extends keyof Draft>(key: K, value: Draft[K]) => setDraft((d) => (d ? { ...d, [key]: value } : d))
    const seen = (k: string) =>
        setReview((r) => {
            if (!r.has(k)) return r
            const n = new Set(r)
            n.delete(k)
            return n
        })
    const openReview = reviewToPaths(review, draft.lines)
    const foreign = draft.currency !== business.currency
    const isInvoice = kind === "invoice"
    const amountPaid = isInvoice && isEdit ? parseFloat(docQ.data?.amount_paid ?? "0") : 0
    const cur = draft.currency

    function setIssueDate(v: string) {
        setDraft((d) => {
            if (!d) return d
            const term = cfg.terms.find((t) => t.value === d.terms)
            const end = term && term.days !== null && v ? addDays(v, term.days) : d.end_date
            return { ...d, issue_date: v, end_date: end }
        })
    }

    function setTerms(v: string) {
        setDraft((d) => {
            if (!d) return d
            const term = cfg.terms.find((t) => t.value === v)
            return { ...d, terms: v, end_date: term && term.days !== null ? addDays(d.issue_date, term.days) : d.end_date }
        })
    }

    function termsFromDays(issue: string, days: number): { terms: string; end_date: string } {
        const t = cfg.terms.find((x) => x.days === days)
        return { terms: t ? t.value : "custom", end_date: addDays(issue, days) }
    }

    function snapshotOf(result: FillResult, p: FillProposal, d: Draft): FillSnapshot {
        return {
            document_ids: result.document_ids,
            filled_at: new Date().toISOString(),
            proposal_label: p.label,
            period_start: p.period_start ?? result.period_start,
            period_end: p.period_end ?? result.period_end,
            values: {
                reference: d.reference,
                currency: d.currency,
                terms: d.terms,
                end_date: d.end_date,
                summary: d.summary,
                lines: d.lines.map((l) => ({ name: l.name, description: l.description, quantity: l.quantity, unit_price: l.unit_price })),
            },
        }
    }

    const knownCurrency = (code: string | null) => !!code && CURRENCIES.some((c) => c.code === code)

    // Headings after a fill: the customer's saved headings, else the ones the
    // client's documents name, else automatic (from the lines).
    function headingsAfterFill(p: FillProposal): ColumnSettings {
        const saved = customers.find((c) => c.id === draft?.customer_id)?.invoice_columns
        if (saved) {
            setColumnsAuto(false)
            return { ...DEFAULT_COLUMNS, ...draft!.column_settings, ...saved }
        }
        if (p.columns && p.columns_source === "document") {
            setColumnsAuto(false)
            return { ...draft!.column_settings, ...p.columns }
        }
        setColumnsAuto(true)
        return p.columns ? { ...draft!.column_settings, ...p.columns } : draft!.column_settings
    }

    function fillFrom(result: FillResult, p: FillProposal) {
        if (!draft) return
        const hasItems = draft.lines.some((l) => l.name.trim() || l.description.trim() || (parseFloat(l.unit_price) || 0) > 0)
        if (hasItems && p.lines.length > 0 && !window.confirm("Replace the items already in this invoice with the ones from the documents?")) return
        const lines = p.lines.length
            ? p.lines.map((l) =>
                  newLine({
                      name: l.name,
                      description: l.description,
                      quantity: l.quantity ?? "",
                      unit_price: l.unit_price ?? "0.00",
                      unit: l.unit ?? "",
                      kind: l.kind ?? "",
                  })
              )
            : draft.lines
        const t = p.payment_terms_days !== null ? termsFromDays(draft.issue_date, p.payment_terms_days) : { terms: draft.terms, end_date: draft.end_date }
        const next: Draft = {
            ...draft,
            reference: p.reference ?? draft.reference,
            currency: knownCurrency(p.currency) ? p.currency! : draft.currency,
            summary: p.summary ?? draft.summary,
            ...t,
            lines,
            column_settings: headingsAfterFill(p),
        }
        const r = reviewFromPaths(p.review_fields, lines)
        if (p.currency && !knownCurrency(p.currency)) r.add("currency")
        setDraft(next)
        setReview(r)
        setSources(sourcesOf(p, next, (i) => lines[i]))
        setFill(snapshotOf(result, p, next))
        setFilledFor(draft.customer_id)
        setStaleFrom(null)
        setCustomerNote(result.customer_match === "mismatch" && result.documents_named ? `The documents are addressed to ${result.documents_named}.` : null)
        setErrors([])
        setLineErrors(new Set())
    }

    // Customer switched after filling: drop what the old customer's
    // documents put in (items, PO number, currency, terms, summary).
    function clearFilled() {
        if (!draft || !business) return
        const terms = cfg.terms.find((t) => t.value === cfg.defaultTerms)
        setDraft({
            ...draft,
            reference: "",
            summary: "",
            currency: business.currency,
            exchange_rate: "",
            terms: cfg.defaultTerms,
            end_date: addDays(draft.issue_date, terms?.days ?? 0),
            lines: cfg.startWithEmptyRow ? [newLine()] : [],
            column_settings: DEFAULT_COLUMNS,
        })
        setColumnsAuto(true)
        setReview(new Set())
        setSources({})
        setFill(null)
        setFilledFor(null)
        setStaleFrom(null)
        setCustomerNote(null)
    }

    // Refill after the documents changed: only fields still holding what the
    // last fill put there are updated; anything the user edited is kept.
    function refillFrom(result: FillResult, p: FillProposal) {
        if (!draft) return
        if (!fill) return fillFrom(result, p)
        const old = fill.values
        const next: Draft = { ...draft, lines: [...draft.lines] }
        const r = new Set(review)
        const changed: string[] = []
        const flag = (key: string, on: boolean) => (on ? r.add(key) : r.delete(key))

        if (p.reference !== null && draft.reference === old.reference && p.reference !== draft.reference) {
            next.reference = p.reference
            flag("reference", p.review_fields.includes("reference"))
            changed.push(cfg.refLabel)
        }
        if (knownCurrency(p.currency) && draft.currency === old.currency && p.currency !== draft.currency) {
            next.currency = p.currency!
            flag("currency", p.review_fields.includes("currency"))
            changed.push("Currency")
        }
        if (p.summary !== null && draft.summary === old.summary && p.summary !== draft.summary) {
            next.summary = p.summary
            changed.push("Summary")
        }
        if (p.payment_terms_days !== null && draft.terms === old.terms && draft.end_date === old.end_date) {
            const t = termsFromDays(draft.issue_date, p.payment_terms_days)
            if (t.end_date !== draft.end_date) {
                Object.assign(next, t)
                flag("terms", p.review_fields.includes("terms"))
                changed.push(cfg.endLabel)
            }
        }
        p.lines.forEach((pl, i) => {
            const idx = next.lines.findIndex((l) => l.name === pl.name)
            const fresh = { description: pl.description, quantity: pl.quantity ?? "", unit_price: pl.unit_price ?? "0.00" }
            if (idx === -1) {
                const line = newLine({ name: pl.name, unit: pl.unit ?? "", ...fresh })
                next.lines.push(line)
                lineReviewKeys(p.review_fields, i, line).forEach((k) => r.add(k))
                changed.push(pl.name)
                return
            }
            const cur = next.lines[idx]
            const was = old.lines.find((o) => o.name === pl.name)
            const untouched = was && cur.quantity === was.quantity && cur.unit_price === was.unit_price && cur.description === was.description
            const differs = cur.quantity !== fresh.quantity || cur.unit_price !== fresh.unit_price || cur.description !== fresh.description
            if (untouched && differs) {
                next.lines[idx] = { ...cur, ...fresh }
                for (const f of ["name", "quantity", "unit_price"]) r.delete(`${cur.key}.${f}`)
                lineReviewKeys(p.review_fields, i, cur).forEach((k) => r.add(k))
                changed.push(pl.name)
            }
        })
        setDraft(next)
        setReview(r)
        setSources((old) => {
            const fresh = sourcesOf(p, next, (i) => next.lines.find((l) => l.name === p.lines[i]?.name))
            // A field the user had changed keeps its old label ("edited by you").
            const keep = Object.fromEntries(Object.entries(old).filter(([k]) => !(k in fresh)))
            return { ...keep, ...fresh }
        })
        setFill(snapshotOf(result, p, next))
        alert(changed.length ? `Updated from the documents: ${changed.join(", ")}.` : "Nothing to update: the fields that changed in the documents were edited by you, so they were kept.")
    }

    function validate(d: Draft): string[] {
        const problems: string[] = []
        const badLines = new Set<string>()
        if (!d.customer_id) problems.push(`Add a customer to this ${cfg.noun}.`)
        if (!d.number.trim()) problems.push(`Enter ${isInvoice ? "an invoice" : "an estimate"} number.`)
        if (!d.issue_date || !d.end_date) problems.push(`Enter the ${cfg.dateLabel.toLowerCase()} and ${cfg.endLabel.toLowerCase()} date.`)
        else if (d.end_date < d.issue_date) problems.push(`${cfg.endLabel} can't be before the ${cfg.dateLabel.toLowerCase()}.`)
        if (d.lines.length === 0) problems.push("Add at least one item.")
        d.lines.forEach((l) => {
            if (!l.name.trim() && !l.description.trim()) badLines.add(l.key)
        })
        if (badLines.size) problems.push("Every item needs a name or a description.")
        if (d.lines.some((l) => (parseFloat(l.quantity) || 0) < 0 || (parseFloat(l.unit_price) || 0) < 0))
            problems.push("Quantities and prices can't be negative.")
        if (d.discount_type === "percent" && parseFloat(d.discount_value) > 100) problems.push("A percentage discount can't be over 100%.")
        if (d.currency !== business!.currency && !(parseFloat(d.exchange_rate) > 0))
            problems.push(`Enter the exchange rate: how much 1 ${d.currency} is worth in ${business!.currency}.`)
        if (amountPaid > 0 && math!.total < amountPaid)
            problems.push(`The total can't be less than the ${formatCurrency(amountPaid, cur)} already paid.`)
        setLineErrors(badLines)
        return problems
    }

    async function save(after: "view" | "another") {
        if (!draft) return
        const problems = validate(draft)
        setErrors(problems)
        if (problems.length) {
            topRef.current?.scrollIntoView({ behavior: "smooth" })
            return
        }
        if (
            isInvoice &&
            openReview.length > 0 &&
            !window.confirm(
                `${openReview.length === 1 ? "1 field marked" : `${openReview.length} fields marked`} "Review It Once" ${
                    openReview.length === 1 ? "hasn't" : "haven't"
                } been checked. Save anyway?`
            )
        )
            return
        if (
            isInvoice &&
            staleFrom &&
            !window.confirm(`Some details on this invoice came from the documents of ${staleFrom}, not this customer. Save anyway?`)
        )
            return
        setSaving(true)
        try {
            const body = {
                customer_id: draft.customer_id,
                [cfg.numberField]: draft.number.trim(),
                [cfg.refField]: draft.reference.trim() || null,
                title: draft.title.trim() || cfg.defaultTitle,
                summary: draft.summary.trim() || null,
                issue_date: draft.issue_date,
                [cfg.endField]: draft.end_date,
                [cfg.termsField]: draft.terms,
                currency: draft.currency,
                exchange_rate: foreign ? draft.exchange_rate : null,
                discount_type: draft.discount_type,
                discount_value: draft.discount_type ? draft.discount_value || "0" : "0",
                notes: draft.notes.trim() || null,
                footer: draft.footer.trim() || null,
                tags: draft.tags,
                column_settings: draft.column_settings,
                ...(isInvoice ? { review_fields: openReview, fill_source: fill } : {}),
                line_items: draft.lines.map((l) => ({
                    product_service_id: l.product_service_id,
                    name: l.name.trim() || null,
                    description: l.description.trim(),
                    quantity: l.quantity || "0",
                    unit_price: l.unit_price || "0",
                    unit: l.unit || null,
                    tax_ids: l.tax_ids,
                })),
            }
            const saved = isEdit
                ? await apiSend<ServerDoc>("PATCH", `${docBase}/${id}`, body)
                : await apiSend<ServerDoc>("POST", docBase, body)

            const failed: string[] = []
            for (const file of pendingFiles) {
                try {
                    await apiUpload(`${docBase}/${saved.id}/attachments`, file)
                } catch (e) {
                    failed.push(`${file.name}: ${(e as Error).message}`)
                }
            }
            if (failed.length) alert(`The ${cfg.noun} was saved, but some attachments didn't upload:\n${failed.join("\n")}`)

            for (const key of [
                cfg.segment,
                `${kind}-full`,
                `${kind}-attachments`,
                `${kind}-next-number`,
                "invoice-summary",
                "dashboard",
                "estimate",
                "invoice",
            ]) {
                queryClient.invalidateQueries({ queryKey: [key] })
            }
            if (after === "another") {
                setPendingFiles([])
                setErrors([])
                setReview(new Set())
                setSources({})
                setFill(null)
                setFilledFor(null)
                setStaleFrom(null)
                setCustomerNote(null)
                setDraft(null)
                if (isEdit) navigate(`${cfg.listPath}/new`)
                topRef.current?.scrollIntoView()
            } else {
                navigate(`${cfg.listPath}/${saved.id}`)
            }
        } catch (e) {
            setErrors([(e as Error).message])
            topRef.current?.scrollIntoView({ behavior: "smooth" })
        } finally {
            setSaving(false)
        }
    }

    async function removeExisting(a: Attachment) {
        if (!window.confirm(`Remove ${a.original_filename}?`)) return
        try {
            await apiSend("DELETE", `${docBase}/${id}/attachments/${a.id}`)
            attachmentsQ.refetch()
        } catch (e) {
            alert((e as Error).message)
        }
    }

    const termsLabel = cfg.terms.find((t) => t.value === draft.terms)?.label ?? "Custom"
    const fieldCls =
        "h-11 w-full rounded-md border border-slate-300 bg-white px-3 text-base outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-200"

    // What Preview shows: the unsaved draft, rendered like the saved document.
    function previewModel(d: Draft): DocViewModel {
        return {
            kind,
            title: d.title.trim() || cfg.defaultTitle,
            summary: d.summary.trim() || null,
            number: d.number,
            reference: d.reference.trim() || null,
            issueDate: d.issue_date,
            endDate: d.end_date || null,
            termsLabel: d.terms !== "custom" ? termsLabel : null,
            currency: d.currency,
            exchangeRate: parseFloat(d.exchange_rate) || 0,
            columns: d.column_settings,
            lines: d.lines.map((l, i) => ({
                key: l.key,
                name: l.name.trim() || null,
                description: l.description,
                quantity: parseFloat(l.quantity) || 0,
                unit_price: parseFloat(l.unit_price) || 0,
                unit: l.unit || null,
                amount: math!.lines[i]?.amount ?? 0,
                taxLabels: l.tax_ids
                    .map((tid) => taxes.find((t) => t.id === tid))
                    .filter((t): t is SalesTax => !!t)
                    .map((t) => `${t.abbreviation} ${rateLabel(t.rate)}`),
            })),
            subtotal: math!.subtotal,
            discountLabel: d.discount_type ? (d.discount_type === "percent" ? `Discount (${parseFloat(d.discount_value) || 0}%)` : "Discount") : null,
            discountAmount: math!.discount,
            taxes: [...math!.taxByKey.entries()].map(([key, amount]) => {
                const t = taxes.find((x) => x.id === key)
                return { key, label: t ? `${t.abbreviation} ${rateLabel(t.rate)}` : "Tax", amount }
            }),
            total: math!.total,
            amountPaid,
            amountDue: Math.max(0, math!.total - amountPaid),
            notes: d.notes.trim() || null,
            footer: d.footer.trim() || null,
            customer: customers.find((c) => c.id === d.customer_id) ?? null,
        }
    }

    const Noun = cfg.noun.charAt(0).toUpperCase() + cfg.noun.slice(1)
    const backLink = (
        <Link to={cfg.listPath} className="mb-3 inline-flex items-center gap-1 text-[13px] font-medium text-slate-500 hover:text-slate-800">
            <ArrowLeft className="size-4" />
            {cfg.listLabel}
        </Link>
    )
    const heading = isEdit
        ? `Edit ${Noun} #${(docQ.data as unknown as Record<string, string> | undefined)?.[cfg.numberField] ?? ""}`
        : `New ${Noun}`

    // "AI" tab: invoices made by AI billing, not this form.
    if (isInvoice && !isEdit && fillMode === "ai") {
        return (
            <div ref={topRef} className="mx-auto max-w-5xl scroll-mt-24 pb-16">
                {backLink}
                <h1 className="mb-8 text-3xl font-bold tracking-tight text-slate-900">{heading}</h1>
                <div role="tablist" aria-label="How To Fill This Invoice" className="mb-6 inline-flex rounded-xl bg-slate-200/60 p-1">
                    <ModeTab active={false} onClick={() => setFillMode("manual")}>
                        <PenLine className="size-4" /> Manual
                    </ModeTab>
                    <ModeTab active={false} onClick={() => setFillMode("documents")}>
                        <Sparkles className="size-4" /> From Documents
                    </ModeTab>
                    <ModeTab active onClick={() => setFillMode("ai")}>
                        <Bot className="size-4" /> AI
                    </ModeTab>
                </div>
                <AiBillingPanel businessId={business.id} />
            </div>
        )
    }

    const openSource = sourceOpen ? sources[sourceOpen] : undefined
    return (
        <FieldSourcesContext.Provider value={{ sources, open: setSourceOpen }}>
        <div ref={topRef} className="mx-auto max-w-5xl scroll-mt-24 pb-16">
            {backLink}
            <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
                <div className="flex flex-wrap items-center gap-3">
                    <h1 className="text-3xl font-bold tracking-tight text-slate-900">{heading}</h1>
                    {isEdit && docQ.data?.status && (
                        <span className="inline-flex h-6.5 items-center rounded-full bg-slate-100 px-2.5 text-xs font-semibold text-slate-600 capitalize">
                            {String(docQ.data.status).replace(/_/g, " ")}
                        </span>
                    )}
                </div>
                <div className="flex items-center gap-2.5">
                    <button
                        type="button"
                        onClick={() => setPreviewOpen(true)}
                        className="h-11 rounded-xl border border-slate-300 bg-white px-5 text-sm font-semibold text-slate-800 hover:bg-slate-50"
                    >
                        Preview
                    </button>
                    <SaveButton saving={saving} onSave={save} isEdit={isEdit} />
                </div>
            </div>

            {errors.length > 0 && (
                <div role="alert" className="mb-6 rounded-lg border border-red-200 bg-red-50 px-5 py-4 text-sm text-red-800">
                    <p className="mb-1 font-semibold">Please fix the following:</p>
                    <ul className="list-disc pl-5">
                        {errors.map((e) => (
                            <li key={e}>{e}</li>
                        ))}
                    </ul>
                </div>
            )}

            {isInvoice && (
                <>
                    <div role="tablist" aria-label="How To Fill This Invoice" className="mb-6 inline-flex rounded-xl bg-blue-50 p-1">
                        <ModeTab active={fillMode === "manual"} onClick={() => setFillMode("manual")}>
                            <PenLine className="size-4" /> Manual
                        </ModeTab>
                        <ModeTab active={fillMode === "documents"} onClick={() => setFillMode("documents")}>
                            <Sparkles className="size-4" /> From Documents
                        </ModeTab>
                        {!isEdit && (
                            <ModeTab active={false} onClick={() => setFillMode("ai")}>
                                <Bot className="size-4" /> AI
                            </ModeTab>
                        )}
                    </div>
                    {fillMode === "documents" && (
                        <FromDocumentsPanel
                            businessId={business.id}
                            customerId={draft.customer_id}
                            invoiceId={isEdit ? id : undefined}
                            customerName={(() => {
                                const c = customers.find((x) => x.id === draft.customer_id)
                                return c ? c.company || c.name : null
                            })()}
                            filledLabel={fill?.proposal_label ?? null}
                            fillSource={fill}
                            canRefill={isEdit && docQ.data?.status === "draft"}
                            onFill={fillFrom}
                            onRefill={refillFrom}
                        />
                    )}
                    {openReview.length > 0 && (
                        <p className="mb-6 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
                            {openReview.length === 1 ? "1 field needs" : `${openReview.length} fields need`} a quick check — marked{" "}
                            <span className="font-semibold">Review It Once</span> below.
                        </p>
                    )}
                </>
            )}

            {isInvoice && staleFrom && (
                <div role="alert" className="mb-6 rounded-lg border border-amber-300 bg-amber-50 px-5 py-4 text-sm text-amber-900">
                    <p className="font-semibold">You changed the customer.</p>
                    <p className="mt-1">
                        The items, P.O. number, currency and payment terms below were filled from the documents of{" "}
                        <span className="font-semibold">{staleFrom}</span>. They probably don't belong on this customer's invoice.
                    </p>
                    <div className="mt-3 flex flex-wrap gap-2">
                        <button
                            type="button"
                            onClick={clearFilled}
                            className="rounded-full bg-amber-700 px-4 py-1.5 font-semibold text-white hover:bg-amber-800"
                        >
                            Remove Them
                        </button>
                        <button
                            type="button"
                            onClick={() => {
                                clearFilled()
                                setFillMode("documents")
                                topRef.current?.scrollIntoView({ behavior: "smooth" })
                            }}
                            className="rounded-full border border-amber-700 px-4 py-1.5 font-semibold text-amber-900 hover:bg-amber-100"
                        >
                            Remove and fill from this customer's documents
                        </button>
                        <button
                            type="button"
                            onClick={() => setStaleFrom(null)}
                            className="rounded-full px-4 py-1.5 font-semibold text-amber-900 hover:bg-amber-100"
                        >
                            Keep Them
                        </button>
                    </div>
                </div>
            )}

            <BusinessSection
                title={draft.title}
                summary={draft.summary}
                onTitle={(v) => set("title", v)}
                onSummary={(v) => set("summary", v)}
                summaryPlaceholder={cfg.summaryPlaceholder}
            />

            <section className="mb-8 rounded-2xl border border-slate-200 bg-white shadow-sm">
                {/* Customer + meta */}
                <div className="flex flex-col gap-8 p-6 md:flex-row md:justify-between">
                    <div className="w-full md:max-w-md">
                    <CustomerCard
                        businessId={business.id}
                        customers={customers.filter((c) => !c.archived_at || c.id === draft.customer_id)}
                        value={draft.customer_id}
                        onChange={(cid) => {
                            set("customer_id", cid)
                            seen("customer")
                            // New invoice: start with this customer's saved headings.
                            const saved = isInvoice && columnsAuto && !isEdit ? customers.find((c) => c.id === cid)?.invoice_columns : null
                            if (saved) {
                                set("column_settings", { ...draft.column_settings, ...saved })
                                setColumnsAuto(false)
                            }
                            setCustomerNote(null)
                            if (fill && filledFor && cid !== filledFor) {
                                const old = customers.find((c) => c.id === filledFor)
                                setStaleFrom(old ? old.company || old.name : "another customer")
                            } else {
                                setStaleFrom(null)
                            }
                        }}
                        onCreated={(c) => setExtraCustomers((x) => [...x, c])}
                        invalid={errors.length > 0 && !draft.customer_id}
                        addLabel={isInvoice ? "Add A Customer" : "Add Customer"}
                        flagged={review.has("customer")}
                        flaggedNote={customerNote}
                        onSeen={() => seen("customer")}
                    />
                    <SourceTag k="customer" value={draft.customer_id} />
                    </div>
                    <div className="grid w-full grid-cols-[minmax(110px,auto)_1fr] items-center gap-x-6 gap-y-4 md:max-w-md">
                        <label htmlFor="doc-number" className="text-right font-semibold text-slate-700">
                            {cfg.numberLabel}
                        </label>
                        <input id="doc-number" value={draft.number} maxLength={50} onChange={(e) => set("number", e.target.value)} className={fieldCls} />

                        <label htmlFor="doc-ref" className="text-right font-semibold text-slate-700">
                            {cfg.refLabel}
                        </label>
                        <div>
                            <input
                                id="doc-ref"
                                value={draft.reference}
                                maxLength={100}
                                onChange={(e) => set("reference", e.target.value)}
                                onFocus={() => seen("reference")}
                                className={cn(fieldCls, review.has("reference") && reviewCls)}
                            />
                            <ReviewHint show={review.has("reference")} />
                            <SourceTag k="reference" value={draft.reference} />
                        </div>

                        <label htmlFor="doc-date" className="text-right font-semibold text-slate-700">
                            {cfg.dateLabel}
                        </label>
                        <input id="doc-date" type="date" value={draft.issue_date} onChange={(e) => setIssueDate(e.target.value)} className={fieldCls} />

                        <label htmlFor="doc-end" className="self-start pt-2.5 text-right font-semibold text-slate-700">
                            {cfg.endLabel}
                        </label>
                        <div>
                            <input
                                id="doc-end"
                                type="date"
                                value={draft.end_date}
                                min={draft.issue_date || undefined}
                                onChange={(e) => {
                                    const v = e.target.value
                                    setDraft((d) => (d ? { ...d, end_date: v, terms: v && d.issue_date ? termsFor(d.issue_date, v, cfg.terms) : "custom" } : d))
                                }}
                                onFocus={() => seen("terms")}
                                className={cn(fieldCls, review.has("terms") && reviewCls)}
                            />
                            <div className="relative mt-1 inline-flex items-center text-sm text-slate-600">
                                <select
                                    aria-label={isInvoice ? "Payment terms" : "Valid for"}
                                    value={draft.terms}
                                    onChange={(e) => {
                                        setTerms(e.target.value)
                                        seen("terms")
                                    }}
                                    onFocus={() => seen("terms")}
                                    className="cursor-pointer appearance-none bg-transparent pr-5 outline-none hover:text-slate-900"
                                >
                                    {cfg.terms.map((t) => (
                                        <option key={t.value} value={t.value}>
                                            {t.label}
                                        </option>
                                    ))}
                                </select>
                                <ChevronDown className="pointer-events-none absolute right-0 size-3.5" />
                            </div>
                            <ReviewHint show={review.has("terms")} />
                            <SourceTag k="terms" value={`${draft.terms}|${draft.end_date}`} className="mt-1 block" />
                        </div>
                    </div>
                </div>

                {/* Items */}
                <div className="px-6">
                    <button
                        type="button"
                        onClick={() => setColumnsOpen(true)}
                        className="flex items-center gap-2 rounded-t-md bg-slate-100 px-5 py-3 text-lg font-semibold text-blue-700 hover:bg-slate-200"
                    >
                        <Pencil className="size-5" />
                        Edit Columns
                    </button>
                </div>
                <LineItems
                    lines={draft.lines}
                    onChange={(lines) => set("lines", lines)}
                    columns={draft.column_settings}
                    products={productsQ.data ?? []}
                    taxes={taxes}
                    currency={cur}
                    computed={math.lines}
                    businessId={business.id}
                    onTaxCreated={(t) => setExtraTaxes((x) => [...x, t])}
                    errorKeys={lineErrors}
                    addLabel={cfg.addItemLabel}
                    allowEmpty={!cfg.startWithEmptyRow}
                    onColumnsChange={isInvoice ? (c) => set("column_settings", c) : undefined}
                    review={review}
                    onReviewed={seen}
                />

                {/* Totals */}
                <div className={cn("flex flex-col items-end gap-4 px-6 py-6 text-base", isInvoice && "border-b border-slate-200")}>
                    <TotalRow label="Subtotal" value={formatCurrency(math.subtotal, cur)} />

                    {draft.discount_type ? (
                        <div className="flex w-full flex-wrap items-center justify-end gap-3">
                            <span className="text-slate-700">Discount</span>
                            <select
                                aria-label="Discount Type"
                                value={draft.discount_type}
                                onChange={(e) => set("discount_type", e.target.value as "amount" | "percent")}
                                className="h-10 rounded-md border border-slate-300 bg-white px-2"
                            >
                                <option value="percent">%</option>
                                <option value="amount">{CURRENCIES.find((c) => c.code === cur)?.symbol ?? cur}</option>
                            </select>
                            <input
                                type="number"
                                min="0"
                                step="any"
                                aria-label="Discount Value"
                                value={draft.discount_value}
                                onChange={(e) => set("discount_value", e.target.value)}
                                className="h-10 w-28 rounded-md border border-slate-300 px-3 text-right"
                            />
                            <span className="w-36 text-right tabular-nums text-slate-900">-{formatCurrency(math.discount, cur)}</span>
                            <button
                                type="button"
                                aria-label="Remove Discount"
                                onClick={() => setDraft((d) => (d ? { ...d, discount_type: null, discount_value: "" } : d))}
                                className="text-slate-500 hover:text-red-600"
                            >
                                <X className="size-4" />
                            </button>
                        </div>
                    ) : (
                        <button
                            type="button"
                            onClick={() => setDraft((d) => (d ? { ...d, discount_type: "percent", discount_value: "" } : d))}
                            className="mr-44 flex items-center gap-2 font-semibold text-blue-700 hover:underline"
                        >
                            <CirclePlus className="size-5" />
                            Add A Discount
                        </button>
                    )}

                    {[...math.taxByKey.entries()].map(([key, amount]) => {
                        const tax = taxes.find((t) => t.id === key)
                        return <TotalRow key={key} label={tax ? `${tax.abbreviation} ${rateLabel(tax.rate)}` : "Tax"} value={formatCurrency(amount, cur)} />
                    })}

                    <div className="flex w-full flex-wrap items-center justify-end gap-3">
                        <span className="font-semibold text-slate-900">Total</span>
                        <select
                            aria-label="Currency"
                            value={draft.currency}
                            onChange={(e) => {
                                set("currency", e.target.value)
                                seen("currency")
                            }}
                            onFocus={() => seen("currency")}
                            disabled={amountPaid > 0}
                            title={amountPaid > 0 ? "Currency can't be changed after a payment is recorded" : undefined}
                            className={cn(
                                "h-11 max-w-[min(100%,22rem)] rounded-md border border-slate-300 bg-white px-3 disabled:bg-slate-100",
                                review.has("currency") && reviewCls
                            )}
                        >
                            {CURRENCIES.map((c) => (
                                <option key={c.code} value={c.code}>
                                    {currencyLabel(c.code)}
                                </option>
                            ))}
                        </select>
                        <span className="w-36 text-right font-semibold tabular-nums text-slate-900">{formatCurrency(math.total, cur)}</span>
                    </div>
                    {review.has("currency") && <ReviewHint show className="mr-40" />}
                    {sources.currency && <SourceTag k="currency" value={draft.currency} className="mr-40" />}

                    {foreign && (
                        <div className="flex w-full flex-wrap items-center justify-end gap-2 text-sm text-slate-700">
                            <label htmlFor="doc-rate">Exchange rate: 1 {cur} =</label>
                            <input
                                id="doc-rate"
                                type="number"
                                min="0"
                                step="any"
                                value={draft.exchange_rate}
                                onChange={(e) => {
                                    set("exchange_rate", e.target.value)
                                    setRateTyped(true)
                                }}
                                placeholder="0.00"
                                className={cn(
                                    "h-9 w-32 rounded-md border px-3 text-right",
                                    errors.length > 0 && !(parseFloat(draft.exchange_rate) > 0) ? "border-red-400" : "border-slate-300"
                                )}
                            />
                            <span>{business.currency}</span>
                            {parseFloat(draft.exchange_rate) > 0 && (
                                <span className="w-36 text-right text-slate-500">
                                    ≈ {formatCurrency(math.total * parseFloat(draft.exchange_rate), business.currency)}
                                </span>
                            )}
                        </div>
                    )}
                    {foreign && (
                        <div className="flex w-full flex-wrap items-center justify-end gap-x-3 gap-y-1 text-xs text-slate-500">
                            {!fxAllowed ? (
                                <span>Rate locked: this {cfg.noun} has been sent.</span>
                            ) : fx.loading ? (
                                <span>Getting the rate for {formatDate(draft.issue_date)}…</span>
                            ) : fx.error ? (
                                <span className="text-amber-700">{fx.error}</span>
                            ) : fx.info ? (
                                <span>
                                    {fx.info.source}, {formatDate(fx.info.rate_date)}
                                </span>
                            ) : rateTyped ? (
                                <span>Rate Entered By You</span>
                            ) : null}
                            {fxAllowed && !fx.loading && (
                                <button
                                    type="button"
                                    onClick={() => {
                                        setRateTyped(false)
                                        setFxNonce((n) => n + 1)
                                    }}
                                    className="font-semibold text-blue-700 hover:underline"
                                >
                                    {fx.info ? "Refresh Rate" : "Get The Rate"}
                                </button>
                            )}
                        </div>
                    )}
                </div>

                {isInvoice && (
                    <>
                        {amountPaid > 0 && (
                            <div className="flex justify-end border-b border-slate-200 px-6 py-4">
                                <TotalRow label="Paid" value={`-${formatCurrency(amountPaid, cur)}`} />
                            </div>
                        )}
                        <div className="flex justify-end border-b border-slate-200 px-6 py-6">
                            <TotalRow label="Amount Due" value={formatCurrency(Math.max(0, math.total - amountPaid), cur)} strong />
                        </div>
                    </>
                )}

                {/* Notes */}
                <div className={cn("px-6 pt-6 pb-8", !isInvoice && "border-t border-slate-200")}>
                    <label htmlFor="doc-notes" className="mb-2 block font-semibold text-slate-600">
                        Notes / Terms
                    </label>
                    <textarea
                        id="doc-notes"
                        rows={4}
                        value={draft.notes}
                        onChange={(e) => set("notes", e.target.value)}
                        placeholder="Enter notes or terms of service that are visible to your customer"
                        className="w-full resize-y rounded-md border border-transparent px-1 py-1 text-base outline-none placeholder:text-slate-400 placeholder:italic hover:border-slate-200 focus:border-blue-500"
                    />
                </div>
            </section>

            <Collapsible title="Footer" defaultOpen={!!draft.footer}>
                <textarea
                    rows={3}
                    value={draft.footer}
                    onChange={(e) => set("footer", e.target.value)}
                    placeholder={`Enter a footer for this ${cfg.noun} (e.g. tax information, thank you note)`}
                    aria-label="Footer"
                    className="w-full rounded-md border border-slate-300 px-3 py-2 text-base outline-none placeholder:text-slate-400 placeholder:italic focus:border-blue-500 focus:ring-2 focus:ring-blue-200"
                />
            </Collapsible>

            <TagsInput tags={draft.tags} onChange={(t) => set("tags", t)} />

            <AttachmentsBox
                existing={attachmentsQ.data ?? []}
                pending={pendingFiles}
                onAdd={(files) => setPendingFiles((p) => [...p, ...files])}
                onRemovePending={(i) => setPendingFiles((p) => p.filter((_, idx) => idx !== i))}
                onRemoveExisting={removeExisting}
                onOpenExisting={(a) =>
                    apiDownload(`${docBase}/${id}/attachments/${a.id}/file`, undefined, a.original_filename).catch(() =>
                        alert("Couldn't download that file.")
                    )
                }
            />

            <div className="sticky bottom-4 z-20 flex justify-end gap-2.5 rounded-2xl border border-slate-200 bg-white/90 p-3 shadow-lg backdrop-blur print:hidden">
                <button
                    type="button"
                    onClick={() => setPreviewOpen(true)}
                    className="h-11 rounded-xl border border-slate-300 bg-white px-5 text-sm font-semibold text-slate-800 hover:bg-slate-50"
                >
                    Preview
                </button>
                <SaveButton saving={saving} onSave={save} isEdit={isEdit} />
            </div>

            <EditColumnsDialog
                open={columnsOpen}
                onOpenChange={setColumnsOpen}
                value={draft.column_settings}
                rememberFor={isInvoice ? (customers.find((c) => c.id === draft.customer_id)?.company || customers.find((c) => c.id === draft.customer_id)?.name) ?? null : null}
                onSave={(v, remember) => {
                    set("column_settings", v)
                    setColumnsAuto(false)
                    if (remember && draft.customer_id) {
                        const invoice_columns = {
                            items_label: v.items_label,
                            units_label: v.units_label,
                            price_label: v.price_label,
                            amount_label: v.amount_label,
                        }
                        apiSend("PATCH", `${base}/customers/${draft.customer_id}`, { invoice_columns })
                            .then(() => queryClient.invalidateQueries({ queryKey: ["customers"] }))
                            .catch(() => alert("The headings were changed on this invoice, but couldn't be saved for the customer."))
                    }
                }}
            />

            <Dialog open={previewOpen} onOpenChange={setPreviewOpen}>
                <DialogContent className="max-h-[90vh] overflow-y-auto bg-slate-100 sm:max-w-4xl">
                    <DialogHeader>
                        <DialogTitle>Preview — this is how your customer will see it</DialogTitle>
                    </DialogHeader>
                    <DocumentView doc={previewModel(draft)} business={business} logoVersion={logoVersion} />
                </DialogContent>
            </Dialog>

            {/* Where a filled field came from (click "from PO" etc.) */}
            <Dialog open={!!openSource} onOpenChange={(v) => !v && setSourceOpen(null)}>
                <DialogContent showCloseButton={false} className="max-h-[90vh] overflow-y-auto p-0 sm:max-w-md">
                    <DialogHeader className="sr-only">
                        <DialogTitle>Where this came from</DialogTitle>
                    </DialogHeader>
                    {openSource && (
                        <SourcePanel
                            businessId={business.id}
                            title={openSource.title}
                            refs={openSource.refs}
                            onClose={() => setSourceOpen(null)}
                            onChange={(docId) => setSourceDoc(docId)}
                            onConfirmed={(ref) => {
                                const key = sourceOpen!
                                seen(key)
                                setSources((all) => {
                                    const cur = all[key]
                                    if (!cur) return all
                                    const refs = cur.refs.map((r) => (r.doc_id === ref.doc_id && r.path === ref.path ? ref : r))
                                    return { ...all, [key]: { ...cur, refs } }
                                })
                            }}
                        />
                    )}
                </DialogContent>
            </Dialog>
            <BillingDetailsDialog businessId={business.id} docId={sourceDoc} onClose={() => setSourceDoc(null)} />
        </div>
        </FieldSourcesContext.Provider>
    )
}

function TotalRow({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
    return (
        <div className={cn("flex items-center justify-end gap-6", strong && "text-lg font-semibold text-slate-900")}>
            <span className={strong ? "" : "text-slate-700"}>{label}</span>
            <span className="w-36 text-right tabular-nums">{value}</span>
        </div>
    )
}

function SaveButton({ saving, onSave, isEdit }: { saving: boolean; onSave: (after: "view" | "another") => void; isEdit: boolean }) {
    return (
        <div className="inline-flex h-11 overflow-hidden rounded-xl bg-blue-600 text-white shadow-sm">
            <button
                type="button"
                disabled={saving}
                onClick={() => onSave("view")}
                className="px-5 text-sm font-semibold transition-colors hover:bg-blue-700 disabled:opacity-60"
            >
                {saving ? "Saving..." : isEdit ? "Save" : "Save And Continue"}
            </button>
            <DropdownMenu>
                <DropdownMenuTrigger asChild>
                    <button type="button" disabled={saving} aria-label="More Save Options" className="border-l border-blue-400 px-3 hover:bg-blue-700">
                        <ChevronDown className="size-5" />
                    </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-56">
                    <DropdownMenuItem onSelect={() => onSave("view")}>{isEdit ? "Save" : "Save And Continue"}</DropdownMenuItem>
                    <DropdownMenuItem onSelect={() => onSave("another")}>Save And Create Another</DropdownMenuItem>
                </DropdownMenuContent>
            </DropdownMenu>
        </div>
    )
}

function ModeTab({ active, onClick, children }: { active: boolean; onClick: () => void; children: ReactNode }) {
    return (
        <button
            type="button"
            role="tab"
            aria-selected={active}
            onClick={onClick}
            className={cn(
                "flex items-center gap-2 rounded-lg px-4 py-2 text-sm transition-colors",
                active ? "bg-white font-semibold text-slate-900 shadow-sm" : "font-medium text-slate-600 hover:bg-white/60 hover:text-slate-900"
            )}
        >
            {children}
        </button>
    )
}
