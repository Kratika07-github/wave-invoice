import { useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from "react"
import { useNavigate } from "react-router-dom"
import { useQuery } from "@tanstack/react-query"
import {
    AlarmClock,
    ArrowRight,
    Bell,
    Bot,
    Building2,
    Clock,
    FilePen,
    SlidersHorizontal,
    FileSpreadsheet,
    FileText,
    LayoutDashboard,
    LoaderCircle,
    Mail,
    Plus,
    Receipt,
    Search,
    Users,
    Wallet,
    X,
} from "lucide-react"
import { apiGet } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { formatCurrency } from "@/lib/currency"
import { formatDate } from "@/lib/format"
import { cn } from "@/lib/utils"

/** The search box in the top bar (Ctrl/⌘ + K): customers, invoices,
 * estimates, documents and app pages, grouped; click or Enter opens it.
 * Shapes of backend/app/api/search.py. */

type SearchOut = {
    query: string
    customers: { id: string; name: string; sub: string; archived: boolean; url: string }[]
    invoices: {
        id: string
        number: string
        customer: string
        status: string
        due_date: string | null
        po_number: string | null
        void_reason: string | null
        /** the invoice line that matched ("Senior React Developer - Rohan Verma") */
        line?: string | null
        /** where the text was found on it: "Notes: …milestone 2…" */
        found?: string | null
        amount: string
        currency: string
        url: string
    }[]
    estimates: { id: string; number: string; customer: string; status: string; expiry_date: string | null; amount: string; currency: string; url: string }[]
    documents: { id: string; filename: string; doc_type: string; sub: string; url: string }[]
    consultants?: { id: string; name: string; sub: string; customer: string | null; url: string }[]
    payments?: {
        id: string
        amount: string
        currency: string
        date: string
        method: string
        reference: string | null
        invoice_number: string
        customer: string
        url: string
    }[]
    timesheets?: { id: string; filename: string; sub: string; url: string }[]
    notifications?: { id: string; message: string; at: string; read: boolean; url: string }[]
    /** invoice emails and payment reminders that went out */
    emails?: { id: string; title: string; at: string; status: string; kind: "email" | "reminder"; sub: string; url: string }[]
    /** AI billing runs */
    ai_runs?: { id: string; title: string; at: string; status: string; sub: string; url: string }[]
    /** the words search read differently ("novmber" -> "november") */
    corrected?: string | null
    /** set when "approval" / "pending" was typed: how many AI invoices wait for you */
    awaiting_approval?: number | null
    /** a status word was typed ("overdue", "north unpaid"): that list of invoices */
    invoice_filter?: {
        status: string
        label: string
        count: number
        customer: string | null
        totals: { currency: string; amount: string }[]
        owed: boolean
        url: string
        /** "Overdue invoices · November 2026 · Northstar (2)" */
        title?: string
        period?: string | null
    } | null
}

type Kind = "customer" | "invoice" | "estimate" | "document" | "page" | "action" | "consultant" | "payment" | "timesheet" | "approval" | "list" | "notification" | "email" | "ai_run"
type Item = { key: string; kind: Kind; title: string; sub?: string; url: string; right?: ReactNode; tag?: string }
type Group = { label: string; items: Item[] }

/** Not a page: opens the chat panel. */
const CHAT = "#chat"

/** App pages and quick actions, found by their name or a few other words. */
export const PAGES: { title: string; url: string; kind: "page" | "action"; words: string; sub?: string }[] = [
    // Sales: invoices
    { title: "Create An Invoice", url: "/sales/invoices/new", kind: "action", words: "new invoice add invoice bill banao create make" },
    { title: "Invoices", url: "/sales/invoices", kind: "page", words: "invoice invoices list sales pdf download print duplicate copy" },
    { title: "Unpaid Invoices", url: "/sales/invoices?tab=unpaid", kind: "page", words: "unpaid outstanding due receivable owed baaki record payment receive payment mark paid", sub: "Invoices → Unpaid (record a payment from here)" },
    { title: "Draft Invoices", url: "/sales/invoices?tab=draft", kind: "page", words: "draft drafts not sent send email invoice mark sent", sub: "Invoices → Draft (send them from here)" },
    { title: "Restored Invoices", url: "/sales/invoices?tab=restored", kind: "page", words: "restored restore wapas undelete", sub: "Invoices → Restored" },
    { title: "Invoice Archive", url: "/sales/invoices?tab=archive", kind: "page", words: "archive archived deleted delete trash bin void voided cancelled canceled", sub: "Invoices → Archive (deleted drafts and void invoices)" },
    { title: "AI Invoices To Approve", url: "/sales/invoices?tab=ai", kind: "page", words: "ai approval approve approvals pending waiting reject", sub: "Invoices → created by AI" },
    { title: "Payment Reminders", url: "/sales/invoices?reminders=1", kind: "page", words: "reminder reminders remind follow up overdue email automatic", sub: "Invoices → automatic reminder emails" },
    { title: "Create An Estimate", url: "/sales/estimates/new", kind: "action", words: "new estimate quote quotation create" },
    { title: "Estimates", url: "/sales/estimates", kind: "page", words: "estimate estimates quotes quotation convert" },
    { title: "Recurring Invoices", url: "/sales/recurring", kind: "page", words: "recurring repeat repeating monthly automatic" },
    // Customers
    { title: "New Customer", url: "/sales/customers?new=1", kind: "action", words: "add customer create client naya grahak" },
    { title: "Fill Customer From Documents", url: "/sales/customers?new=1", kind: "action", words: "fill from documents msa po sow auto fill customer read contract", sub: "New Customer → drop the MSA / PO / SOW" },
    { title: "Customers", url: "/sales/customers", kind: "page", words: "customer customers list clients grahak delete edit" },
    { title: "Archived Customers", url: "/sales/customers?archived=1", kind: "page", words: "archived archive inactive hidden customers clients restore customer", sub: "Customers → Show archived" },
    { title: "Customer Statements", url: "/sales/customer-statements", kind: "page", words: "statement statements soa account ledger balance" },
    // Documents
    { title: "Documents", url: "/sales/documents", kind: "page", words: "documents upload msa sow po contracts files rate card billing details" },
    { title: "Documents Needing Input", url: "/sales/documents?filter=needs", kind: "page", words: "needs input unfiled pick customer not filed couldn't read", sub: "Documents → Needs Your Input" },
    { title: "New Customers From Documents", url: "/sales/documents?filter=new", kind: "page", words: "new customers documents add customer unknown customer", sub: "Documents → New Customers" },
    { title: "All Activity", url: "/notifications?tab=activity", kind: "page", words: "all activity log history audit trail who changed what did track changes record", sub: "Notifications → All Activity" },
    { title: "Documents By Customer", url: "/sales/documents?view=customer", kind: "page", words: "filed documents assigned by customer grouped company msa po sow", sub: "Documents → By Customer" },
    { title: "Invoice Details With Sources", url: "/sales/documents?view=customer", kind: "page", words: "invoice details source reference where from verify check looks right extracted fields see invoice details", sub: "Documents → By Customer → See Invoice Details" },
    // Bill From Timesheets + mail
    { title: "Bill From Timesheets", url: "/sales/bill-from-timesheets", kind: "page", words: "timesheet timesheets hours upload timesheets ai billing exchange rates" },
    { title: "Mailbox Connection", url: "/sales/bill-from-timesheets?mail=settings", kind: "page", words: "mail email mailbox mailboxes connection connected gmail yahoo zoho imap inbox folder allowed senders settings check mail timesheets by email disconnect", sub: "Bill From Timesheets → Timesheets By Email" },
    { title: "Connect A Mailbox", url: "/sales/bill-from-timesheets?mail=connect", kind: "action", words: "connect mailbox add email gmail new mailbox mail connection link email", sub: "Bill From Timesheets → Timesheets By Email" },
    { title: "App Password Guide", url: "/sales/bill-from-timesheets?mail=guide", kind: "page", words: "app password apppassword gmail yahoo zoho 2-step verification guide how create password", sub: "How to make an app password for Gmail, Yahoo, Zoho" },
    // Other
    { title: "Products & Services", url: "/sales/products-services", kind: "page", words: "products services items product service" },
    { title: "Create A Bill", url: "/purchases/bills/new", kind: "action", words: "new bill purchase expense vendor bill create" },
    { title: "Bills", url: "/purchases/bills", kind: "page", words: "bills purchases expenses payable" },
    { title: "Vendors", url: "/purchases/vendors", kind: "page", words: "vendor vendors supplier suppliers" },
    { title: "Receipts", url: "/receipts", kind: "page", words: "receipt receipts expenses scan" },
    { title: "Notifications", url: "/notifications", kind: "page", words: "notifications notification alerts bell" },
    // Settings and more
    { title: "Business Info", url: "/sales/invoices/new?business=1", kind: "page", words: "business info details name address logo company profile my business edit business", sub: "Your business name, address, logo and home currency" },
    { title: "Home Currency", url: "/sales/invoices/new?business=1", kind: "page", words: "home currency base currency default currency inr usd", sub: "Business Info → Home Currency" },
    { title: "Exchange Rates", url: "/sales/bill-from-timesheets", kind: "page", words: "exchange rate rates conversion convert currency forex fx", sub: "Bill From Timesheets: asked when a timesheet is in another currency" },
    { title: "AI Billing", url: "/sales/invoices/new?mode=ai", kind: "page", words: "ai billing automatic invoices run now ai runs history auto bill", sub: "Create An Invoice → AI" },
    { title: "Create An Invoice From Documents", url: "/sales/invoices/new?mode=documents", kind: "action", words: "invoice from documents fill invoice timesheet po msa", sub: "Create An Invoice → From Documents" },
    { title: "Open The Chatbot", url: CHAT, kind: "action", words: "chatbot chat bot assistant ask question help support baat", sub: "Ask about your invoices, customers and timesheets" },
    // Dashboard
    { title: "Dashboard", url: "/", kind: "page", words: "dashboard home overview summary insights reports total customize" },
    { title: "Cash Flow", url: "/?card=cash-flow", kind: "page", words: "cash flow money in out inflow outflow bank", sub: "Dashboard" },
    { title: "Profit And Loss", url: "/?card=profit-loss", kind: "page", words: "profit loss p&l pnl income statement revenue", sub: "Dashboard" },
    { title: "Expenses Breakdown", url: "/?card=expenses", kind: "page", words: "expense expenses spending breakdown categories kharcha", sub: "Dashboard" },
    { title: "Net Income", url: "/?card=net-income", kind: "page", words: "net income earnings profit", sub: "Dashboard" },
    { title: "Payable And Owing", url: "/?card=payable-owing", kind: "page", words: "payable owing owe owed receivable who owes", sub: "Dashboard" },
    { title: "Overdue Invoices And Bills", url: "/?card=overdue", kind: "page", words: "overdue late bills invoices", sub: "Dashboard" },
]
const QUICK = ["Create An Invoice", "New Customer", "Payment Reminders"]

const RECENT_KEY = "books.search.recent"
const MAX_RECENT = 5

// Each business keeps its own recent list (a customer of one business means
// nothing in another). The older single list belongs to the first business.
const recentKey = (biz: string) => `${RECENT_KEY}:${biz}`

function readRecent(biz: string, first = false): Item[] {
    try {
        const v = JSON.parse(localStorage.getItem(recentKey(biz)) ?? (first ? localStorage.getItem(RECENT_KEY) : null) ?? "[]")
        return Array.isArray(v) ? v.filter((x) => x && typeof x.url === "string" && typeof x.title === "string").slice(0, MAX_RECENT) : []
    } catch {
        return []
    }
}

function saveRecent(biz: string, item: Item, first = false) {
    try {
        const keep = { key: item.key, kind: item.kind, title: item.title, sub: item.sub, url: item.url }
        const list = [keep, ...readRecent(biz, first).filter((x) => x.key !== item.key)].slice(0, MAX_RECENT)
        localStorage.setItem(recentKey(biz), JSON.stringify(list))
    } catch {
        /* private mode etc: no recent list */
    }
}

/** Edit distance, for spelling mistakes ("archieved", "reminder"). */
function distance(a: string, b: string): number {
    const row = Array.from({ length: b.length + 1 }, (_, i) => i)
    for (let i = 1; i <= a.length; i++) {
        let prev = row[0]
        row[0] = i
        for (let j = 1; j <= b.length; j++) {
            const cur = row[j]
            row[j] = Math.min(row[j] + 1, row[j - 1] + 1, prev + (a[i - 1] === b[j - 1] ? 0 : 1))
            prev = cur
        }
    }
    return row[b.length]
}

/** A typed word matches a word of the page: its start, or a typo away. */
function wordHit(typed: string, word: string): boolean {
    if (word.startsWith(typed)) return true
    if (typed.length < 4) return false
    const allowed = typed.length >= 7 ? 2 : 1
    return distance(typed, word) <= allowed || distance(typed, word.slice(0, typed.length)) <= allowed
}

/** App pages and actions for what's typed: every typed word must match (start of a word, or close to one). */
export function matchPages(q: string) {
    const t = q.trim().toLowerCase()
    if (t.length < 2) return []
    const typed = t.split(/\s+/).filter(Boolean)
    const hits = PAGES.filter((p) => {
        const words = `${p.title} ${p.words}`.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean)
        return `${p.title} ${p.words}`.toLowerCase().includes(t) || typed.every((w) => words.some((x) => wordHit(w, x)))
    })
    // titles that start with what's typed first
    return hits.sort((a, b) => Number(!a.title.toLowerCase().startsWith(t)) - Number(!b.title.toLowerCase().startsWith(t))).slice(0, 8)
}

const STATUS: Record<string, [string, string]> = {
    draft: ["Draft", "bg-slate-100 text-slate-700"],
    sent: ["Sent", "bg-blue-100 text-blue-700"],
    viewed: ["Viewed", "bg-indigo-100 text-indigo-700"],
    partially_paid: ["Partially paid", "bg-amber-100 text-amber-800"],
    paid: ["Paid", "bg-emerald-100 text-emerald-700"],
    overdue: ["Overdue", "bg-red-100 text-red-700"],
    void: ["Void", "bg-slate-200 text-slate-600"],
    archived: ["In Archive", "bg-slate-100 text-slate-600"],
    to_approve: ["To Approve", "bg-violet-100 text-violet-700"],
    accepted: ["Accepted", "bg-emerald-100 text-emerald-700"],
    declined: ["Declined", "bg-red-100 text-red-700"],
}

function Amount({ amount, currency, status }: { amount: string; currency: string; status: string }) {
    const [label, cls] = STATUS[status] ?? [status, "bg-slate-100 text-slate-700"]
    return (
        <span className="flex shrink-0 items-center gap-2 text-sm text-slate-700">
            <span className={status === "void" ? "text-slate-400 line-through" : ""}>{formatCurrency(amount, currency)}</span>
            <span className={cn("rounded-full px-2 py-0.5 text-[11px] font-semibold", cls)}>{label}</span>
        </span>
    )
}

function toGroups(q: string, data: SearchOut | undefined): Group[] {
    const groups: Group[] = []
    const pages: Item[] = matchPages(q).map((p) => ({ key: `p:${p.title}`, kind: p.kind, title: p.title, sub: p.sub, url: p.url }))
    if (data?.awaiting_approval != null)
        pages.unshift({
            key: "p:ai-approval",
            kind: "approval",
            title:
                data.awaiting_approval > 0
                    ? `${data.awaiting_approval} AI ${data.awaiting_approval === 1 ? "invoice is" : "invoices are"} waiting for your approval`
                    : "AI invoices waiting for approval (none right now)",
            sub: "Invoices → created by AI",
            url: "/sales/invoices?tab=ai",
        })
    const f = data?.invoice_filter
    if (f) {
        const money = f.totals.map((t) => formatCurrency(t.amount, t.currency)).join(" + ")
        groups.push({
            label: "Invoice list",
            items: [
                {
                    key: `f:${f.url}`,
                    kind: "list",
                    title: f.title ?? `${f.label} invoices${f.customer ? ` · ${f.customer}` : ""} (${f.count})`,
                    sub: f.count ? `${money}${f.owed ? " due" : ""} · open the list` : "None right now · open the list",
                    url: f.url,
                },
            ],
        })
    }
    if (data?.customers.length)
        groups.push({
            label: "Customers",
            items: data.customers.map((c) => ({ key: `c:${c.id}`, kind: "customer", title: c.name, sub: c.sub || "Customer", url: c.url, tag: c.archived ? "Archived" : undefined })),
        })
    if (data?.consultants?.length)
        groups.push({
            label: "Consultants",
            items: data.consultants.map((p) => ({ key: `k:${p.id}`, kind: "consultant", title: p.name, sub: p.sub, url: p.url })),
        })
    if (data?.invoices.length)
        groups.push({
            label: "Invoices",
            items: data.invoices.map((i) => {
                const when =
                    i.status === "void"
                        ? i.void_reason || "Void"
                        : i.status === "archived"
                          ? "Deleted draft · in the Archive"
                          : i.status === "to_approve"
                            ? "Made by AI · waiting for your approval"
                            : i.status === "paid"
                              ? "Paid"
                              : i.due_date
                                ? `Due ${formatDate(i.due_date)}`
                                : ""
                return {
                    key: `i:${i.id}`,
                    kind: "invoice",
                    title: `${i.number} · ${i.customer}`,
                    sub: [i.found ?? null, i.line ? `Line: ${i.line}` : null, when, i.po_number ? `PO ${i.po_number}` : null].filter(Boolean).join(" · "),
                    url: i.url,
                    right: <Amount amount={i.amount} currency={i.currency} status={i.status} />,
                }
            }),
        })
    if (data?.payments?.length)
        groups.push({
            label: "Payments",
            items: data.payments.map((m) => ({
                key: `m:${m.id}`,
                kind: "payment",
                title: `${formatCurrency(m.amount, m.currency)} · ${m.invoice_number} · ${m.customer}`,
                sub: [formatDate(m.date), METHOD[m.method] ?? m.method, m.reference].filter(Boolean).join(" · "),
                url: m.url,
            })),
        })
    if (data?.estimates.length)
        groups.push({
            label: "Estimates",
            items: data.estimates.map((e) => ({
                key: `e:${e.id}`,
                kind: "estimate",
                title: `${e.number} · ${e.customer}`,
                sub: e.expiry_date ? `Expires ${formatDate(e.expiry_date)}` : "Estimate",
                url: e.url,
                right: <Amount amount={e.amount} currency={e.currency} status={e.status} />,
            })),
        })
    if (data?.documents.length)
        groups.push({
            label: "Documents",
            items: data.documents.map((d) => ({ key: `d:${d.id}`, kind: "document", title: d.filename, sub: d.sub, url: d.url })),
        })
    if (data?.timesheets?.length)
        groups.push({
            label: "Timesheets",
            items: data.timesheets.map((t) => ({ key: `t:${t.id}`, kind: "timesheet", title: t.filename, sub: t.sub, url: t.url })),
        })
    if (data?.emails?.length)
        groups.push({
            label: "Emails & reminders sent",
            items: data.emails.map((e) => ({
                key: `m:${e.id}`,
                kind: "email",
                title: e.title,
                sub: [formatDate(e.at.slice(0, 10)), e.status === "sent" ? null : e.status, e.sub].filter(Boolean).join(" · "),
                url: e.url,
            })),
        })
    if (data?.ai_runs?.length)
        groups.push({
            label: "AI billing runs",
            items: data.ai_runs.map((r) => ({
                key: `a:${r.id}`,
                kind: "ai_run",
                title: r.title,
                sub: [formatDate(r.at.slice(0, 10)), r.sub].filter(Boolean).join(" · "),
                url: r.url,
            })),
        })
    if (data?.notifications?.length)
        groups.push({
            label: "Notifications",
            items: data.notifications.map((n) => ({
                key: `n:${n.id}`,
                kind: "notification",
                title: n.message,
                sub: formatDate(n.at.slice(0, 10)),
                url: n.url,
            })),
        })
    if (pages.length) groups.push({ label: "Pages & actions", items: pages })
    return groups
}

const METHOD: Record<string, string> = { cash: "Cash", bank_transfer: "Bank transfer", card: "Card", upi: "UPI", other: "Other" }

const ICON: Record<Kind, ReactNode> = {
    consultant: <Users />,
    payment: <Wallet />,
    timesheet: <FileSpreadsheet />,
    approval: <Bot />,
    list: <SlidersHorizontal />,
    notification: <Bell />,
    email: <Mail />,
    ai_run: <Bot />,
    customer: <Building2 />,
    invoice: <FileText />,
    estimate: <Receipt />,
    document: <FilePen />,
    page: <LayoutDashboard />,
    action: <Plus />,
}

/** The typed text in blue where it appears in a title. */
function Highlight({ text, q }: { text: string; q: string }) {
    const t = q.trim()
    const at = t ? text.toLowerCase().indexOf(t.toLowerCase()) : -1
    if (at < 0) return <>{text}</>
    return (
        <>
            {text.slice(0, at)}
            <b className="font-semibold text-blue-700">{text.slice(at, at + t.length)}</b>
            {text.slice(at + t.length)}
        </>
    )
}

export function GlobalSearch() {
    const { business, businesses } = useBusiness()
    const firstBiz = !!business && businesses[0]?.id === business.id
    const navigate = useNavigate()
    const inputRef = useRef<HTMLInputElement>(null)
    const boxRef = useRef<HTMLDivElement>(null)
    const [q, setQ] = useState("")
    const [debounced, setDebounced] = useState("")
    const [open, setOpen] = useState(false)
    const [active, setActive] = useState(0)
    const [recent, setRecent] = useState<Item[]>([])

    useEffect(() => {
        const t = setTimeout(() => setDebounced(q.trim()), 200)
        return () => clearTimeout(t)
    }, [q])

    // Ctrl + K / ⌘ + K from anywhere
    useEffect(() => {
        function onKey(e: KeyboardEvent) {
            if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
                e.preventDefault()
                inputRef.current?.focus()
                setOpen(true)
            }
        }
        window.addEventListener("keydown", onKey)
        return () => window.removeEventListener("keydown", onKey)
    }, [])

    // click outside closes
    useEffect(() => {
        if (!open) return
        function onDown(e: MouseEvent) {
            if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false)
        }
        document.addEventListener("mousedown", onDown)
        return () => document.removeEventListener("mousedown", onDown)
    }, [open])

    useEffect(() => {
        if (open && business) setRecent(readRecent(business.id, firstBiz))
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [open])

    const searchQ = useQuery({
        queryKey: ["global-search", business?.id, debounced],
        queryFn: () => apiGet<SearchOut>(`/api/businesses/${business!.id}/search`, { q: debounced }),
        enabled: !!business && open && debounced.length >= 2,
        staleTime: 15_000,
    })

    const typed = q.trim().length >= 2
    const settled = typed && debounced === q.trim() && !searchQ.isFetching
    const groups: Group[] = useMemo(() => {
        if (!typed) {
            const quick = PAGES.filter((p) => QUICK.includes(p.title)).map((p) => ({
                key: `p:${p.title}`,
                kind: p.kind,
                title: p.title,
                url: p.url,
            })) as Item[]
            return [...(recent.length ? [{ label: "Recent", items: recent }] : []), { label: "Quick actions", items: quick }]
        }
        return toGroups(q, debounced === q.trim() ? searchQ.data : undefined)
    }, [typed, recent, q, debounced, searchQ.data])
    const flat = groups.flatMap((g) => g.items)

    useEffect(() => setActive(0), [debounced, typed])

    function go(item: Item) {
        if (item.kind !== "action" && business) saveRecent(business.id, item, firstBiz)
        setOpen(false)
        setQ("")
        inputRef.current?.blur()
        if (item.url === CHAT) window.dispatchEvent(new Event("open-assistant")) // the chat panel, on any page
        else navigate(item.url)
    }

    function onKeyDown(e: ReactKeyboardEvent<HTMLInputElement>) {
        if (e.key === "Escape") {
            if (q) setQ("")
            else {
                setOpen(false)
                inputRef.current?.blur()
            }
        } else if (e.key === "ArrowDown") {
            e.preventDefault()
            setOpen(true)
            setActive((a) => Math.min(a + 1, Math.max(flat.length - 1, 0)))
        } else if (e.key === "ArrowUp") {
            e.preventDefault()
            setActive((a) => Math.max(a - 1, 0))
        } else if (e.key === "Enter" && flat[active]) {
            e.preventDefault()
            go(flat[active])
        }
    }

    if (!business) return null
    const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || "")
    let index = -1

    return (
        <div ref={boxRef} className="relative min-w-0 flex-1 sm:max-w-xl">
            <div
                className={cn(
                    "flex h-10 items-center gap-2 rounded-lg border bg-white px-3 transition-colors",
                    open ? "border-blue-500 ring-2 ring-blue-100" : "border-slate-300 hover:border-slate-400"
                )}
            >
                <Search className="size-4 shrink-0 text-slate-400" />
                <input
                    ref={inputRef}
                    type="text"
                    role="combobox"
                    aria-expanded={open}
                    aria-controls="global-search-results"
                    aria-label="Search"
                    value={q}
                    onChange={(e) => {
                        setQ(e.target.value)
                        setOpen(true)
                    }}
                    onFocus={() => setOpen(true)}
                    onKeyDown={onKeyDown}
                    placeholder="Search customers, invoices, consultants, payments…"
                    className="min-w-0 flex-1 bg-transparent text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none"
                />
                {typed && searchQ.isFetching && <LoaderCircle className="size-4 shrink-0 animate-spin text-slate-400" />}
                {q ? (
                    <button type="button" aria-label="Clear search" onClick={() => { setQ(""); inputRef.current?.focus() }} className="text-slate-400 hover:text-slate-700">
                        <X className="size-4" />
                    </button>
                ) : (
                    <kbd className="hidden shrink-0 rounded border border-slate-300 px-1.5 text-[11px] font-semibold text-slate-500 sm:inline">
                        {isMac ? "⌘ K" : "Ctrl K"}
                    </kbd>
                )}
            </div>

            {open && (
                <div
                    id="global-search-results"
                    role="listbox"
                    className="absolute top-12 right-0 left-0 z-50 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xl sm:min-w-[28rem]"
                >
                    <div className="max-h-[min(70vh,34rem)] overflow-y-auto">
                        {typed && searchQ.data?.corrected && debounced === q.trim() && (
                            <p className="border-b border-slate-100 bg-amber-50 px-4 py-2 text-xs text-amber-900">
                                Showing results for <b>{searchQ.data.corrected}</b>
                            </p>
                        )}
                        {groups.map((g) => (
                            <div key={g.label} className="py-1.5">
                                <p className="px-4 pt-1 pb-1 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">{g.label}</p>
                                {g.items.map((item) => {
                                    index += 1
                                    const i = index
                                    const on = i === active
                                    return (
                                        <button
                                            key={item.key}
                                            type="button"
                                            role="option"
                                            aria-selected={on}
                                            onMouseEnter={() => setActive(i)}
                                            onMouseDown={(e) => e.preventDefault()}
                                            onClick={() => go(item)}
                                            className={cn("flex w-full items-center gap-3 px-4 py-2 text-left", on && "bg-blue-50")}
                                        >
                                            <span
                                                className={cn(
                                                    "flex size-8 shrink-0 items-center justify-center rounded-md [&_svg]:size-4",
                                                    on ? "bg-blue-600 text-white" : "bg-slate-100 text-slate-600"
                                                )}
                                            >
                                                {g.label === "Recent" ? <Clock /> : item.title === "Payment Reminders" ? <AlarmClock /> : ICON[item.kind]}
                                            </span>
                                            <span className="min-w-0 flex-1">
                                                <span className="block truncate text-sm text-slate-900">
                                                    {typed ? <Highlight text={item.title} q={q} /> : item.title}
                                                    {item.tag && (
                                                        <span className="ml-2 rounded-full bg-slate-200 px-2 py-0.5 text-[10px] font-semibold text-slate-600">{item.tag}</span>
                                                    )}
                                                </span>
                                                {item.sub && <span className="block truncate text-xs text-slate-500">{item.sub}</span>}
                                            </span>
                                            {item.right}
                                            {on && <ArrowRight className="size-4 shrink-0 text-blue-600" />}
                                        </button>
                                    )
                                })}
                            </div>
                        ))}
                        {typed && settled && flat.length === 0 && (
                            <div className="px-4 py-8 text-center text-sm text-slate-600">
                                <LayoutDashboard className="mx-auto mb-2 size-6 text-slate-300" />
                                Nothing matches “{q.trim()}”.
                                <p className="mt-1 text-xs text-slate-500">
                                    Search looks in customers (name, email, phone, address), invoices and estimates (number, PO, amount, notes, dates), consultants, payments, documents, timesheets and notifications.
                                </p>
                            </div>
                        )}
                        {typed && !settled && flat.length === 0 && (
                            <p className="flex items-center justify-center gap-2 px-4 py-6 text-sm text-slate-500">
                                <LoaderCircle className="size-4 animate-spin" /> Searching…
                            </p>
                        )}
                        {searchQ.isError && <p className="px-4 py-3 text-sm text-red-700">{(searchQ.error as Error).message}</p>}
                    </div>
                    <div className="flex gap-4 border-t border-slate-100 bg-slate-50 px-4 py-2 text-[11px] text-slate-500">
                        <span>
                            <kbd className="font-semibold">↑ ↓</kbd> move
                        </span>
                        <span>
                            <kbd className="font-semibold">Enter</kbd> open
                        </span>
                        <span>
                            <kbd className="font-semibold">Esc</kbd> close
                        </span>
                    </div>
                </div>
            )}
        </div>
    )
}
