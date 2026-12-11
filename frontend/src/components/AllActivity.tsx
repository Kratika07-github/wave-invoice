import { useEffect, useMemo, useState } from "react"
import { Link } from "react-router-dom"
import { useQuery } from "@tanstack/react-query"
import { Bot, Clock, Eye, LoaderCircle, Mail, Search } from "lucide-react"
import { UserAvatar } from "@/components/UserAvatar"
import { apiGet } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { cn } from "@/lib/utils"

// Notifications -> All Activity: everything done in this business
// (backend/app/api/activity.py). Read only.

export type ActivityItem = {
    id: string
    at: string
    actor: "you" | "ai" | "mail" | "system" | "customer"
    actor_name: string
    text: string
    /** the item's name inside `text`, shown as a link */
    label: string | null
    link: string | null
    area: string
    /** [[field, old, new], ...] */
    changes: [string, string, string][]
}
type Page = { items: ActivityItem[]; has_more: boolean }

const WHO = [
    ["", "Anyone"],
    ["you", "You"],
    ["ai", "AI"],
    ["mail", "Mailbox"],
    ["system", "System"],
    ["customer", "Customers"],
] as const
const AREAS = [
    ["", "Everything"],
    ["invoices", "Invoices"],
    ["payments", "Payments"],
    ["customers", "Customers"],
    ["documents", "Documents & timesheets"],
    ["estimates", "Estimates"],
    ["ai", "AI billing"],
    ["products", "Products & taxes"],
    ["purchases", "Bills & vendors"],
    ["settings", "Settings"],
    ["account", "Sign-ins"],
] as const
const AREA_TAG: Record<string, string> = {
    invoices: "Invoice", payments: "Payment", customers: "Customer", documents: "Document", estimates: "Estimate",
    ai: "AI billing", products: "Product", purchases: "Purchase", settings: "Settings", account: "Account",
}
const PERIODS = [
    ["7", "Last 7 days"],
    ["30", "Last 30 days"],
    ["90", "Last 90 days"],
    ["all", "All time"],
    ["custom", "Pick dates…"],
] as const
const PAGE = 30

const ymd = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`

function dayLabel(d: Date): string {
    const today = new Date()
    const y = new Date()
    y.setDate(today.getDate() - 1)
    const short = d.toLocaleDateString("en-GB", { day: "numeric", month: "short" })
    if (ymd(d) === ymd(today)) return `Today · ${short}`
    if (ymd(d) === ymd(y)) return `Yesterday · ${short}`
    return d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" })
}

/** `userId`: only what that team member did (Settings -> Team -> a person). */
export function AllActivity({ userId }: { userId?: string } = {}) {
    const { business } = useBusiness()
    const [who, setWho] = useState("")
    const [area, setArea] = useState("")
    const [period, setPeriod] = useState(userId ? "7" : "30")
    const [from, setFrom] = useState("")
    const [to, setTo] = useState("")
    const [typed, setTyped] = useState("")
    const [q, setQ] = useState("")
    useEffect(() => {
        const t = setTimeout(() => setQ(typed.trim()), 300)
        return () => clearTimeout(t)
    }, [typed])

    const params = useMemo(() => {
        const p: Record<string, string> = {}
        if (userId) p.user = userId
        else if (who) p.who = who
        if (area) p.area = area
        if (q) p.q = q
        if (period === "custom") {
            if (from) p.since = from
            if (to) p.until = to
        } else if (period !== "all") {
            const d = new Date()
            d.setDate(d.getDate() - Number(period) + 1)
            p.since = ymd(d)
        }
        return p
    }, [userId, who, area, q, period, from, to])

    const base = `/api/businesses/${business?.id}/activity`
    const url = (offset: number) => `${base}?${new URLSearchParams({ ...params, offset: String(offset), limit: String(PAGE) })}`
    const first = useQuery({
        queryKey: ["activity", business?.id, params],
        queryFn: () => apiGet<Page>(url(0)),
        enabled: !!business,
    })
    // "Show more": the next pages, kept until the filters change.
    const [more, setMore] = useState<Page[]>([])
    const [loadingMore, setLoadingMore] = useState(false)
    const [moreError, setMoreError] = useState<string | null>(null)
    useEffect(() => setMore([]), [params, first.dataUpdatedAt])
    const items = [...(first.data?.items ?? []), ...more.flatMap((p) => p.items)]
    const hasMore = more.length ? more[more.length - 1].has_more : !!first.data?.has_more

    async function loadMore() {
        setLoadingMore(true)
        setMoreError(null)
        try {
            const page = await apiGet<Page>(url(items.length))
            setMore((m) => [...m, page])
        } catch (e) {
            setMoreError((e as Error).message)
        } finally {
            setLoadingMore(false)
        }
    }

    const days: { day: string; items: ActivityItem[] }[] = []
    for (const it of items) {
        const d = dayLabel(new Date(it.at))
        if (!days.length || days[days.length - 1].day !== d) days.push({ day: d, items: [] })
        days[days.length - 1].items.push(it)
    }
    const filtered = !!(who || area || q || period === "custom")
    const select = "h-9 rounded-lg border border-slate-300 bg-white px-2.5 text-sm text-slate-700"

    return (
        <div>
            <div className="mb-3 flex flex-wrap items-center gap-2">
                <label className="flex h-9 min-w-0 flex-1 items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 text-sm sm:max-w-64">
                    <Search className="size-4 shrink-0 text-slate-400" />
                    <input
                        value={typed}
                        onChange={(e) => setTyped(e.target.value)}
                        placeholder="Search activity…"
                        aria-label="Search activity"
                        className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-slate-400"
                    />
                </label>
                {!userId && (
                    <select aria-label="Who did it" value={who} onChange={(e) => setWho(e.target.value)} className={select}>
                        {WHO.map(([v, l]) => (
                            <option key={v} value={v}>
                                {l}
                            </option>
                        ))}
                    </select>
                )}
                <select aria-label="What" value={area} onChange={(e) => setArea(e.target.value)} className={select}>
                    {AREAS.map(([v, l]) => (
                        <option key={v} value={v}>
                            {l}
                        </option>
                    ))}
                </select>
                <select aria-label="When" value={period} onChange={(e) => setPeriod(e.target.value)} className={select}>
                    {PERIODS.map(([v, l]) => (
                        <option key={v} value={v}>
                            {l}
                        </option>
                    ))}
                </select>
                {period === "custom" && (
                    <span className="flex items-center gap-1.5 text-sm text-slate-600">
                        <input type="date" aria-label="From" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} className={select} />
                        to
                        <input type="date" aria-label="To" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} className={select} />
                    </span>
                )}
            </div>

            <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                {first.isLoading && <p className="px-4 py-10 text-center text-sm text-slate-500">Loading…</p>}
                {first.isError && <p className="px-4 py-10 text-center text-sm text-red-600">Couldn't load the activity. Try again.</p>}
                {!first.isLoading && !first.isError && items.length === 0 && (
                    <p className="px-4 py-12 text-center text-sm text-slate-500">
                        {filtered ? "Nothing matches these filters." : "Nothing done here yet in this period."}
                    </p>
                )}
                {days.map((g) => (
                    <section key={g.day}>
                        <h3 className="bg-slate-50 px-4 py-1.5 text-xs font-semibold tracking-wide text-slate-500 uppercase">{g.day}</h3>
                        <ul className="divide-y divide-slate-100">
                            {g.items.map((it) => (
                                <Row key={it.id} it={it} />
                            ))}
                        </ul>
                    </section>
                ))}
            </div>
            {moreError && <p className="mt-2 text-center text-sm text-red-600">{moreError}</p>}
            {hasMore && (
                <div className="mt-2 text-center">
                    <button
                        type="button"
                        onClick={loadMore}
                        disabled={loadingMore}
                        className="inline-flex items-center gap-2 rounded-full px-4 py-2 text-sm font-semibold text-blue-700 hover:bg-blue-50 disabled:opacity-50"
                    >
                        {loadingMore && <LoaderCircle className="size-4 animate-spin" />}
                        Show more
                    </button>
                </div>
            )}
            <p className="mt-3 text-center text-xs text-slate-400">Activity is recorded from the day this was turned on. It can't be edited or deleted.</p>
        </div>
    )
}

const ICON: Record<ActivityItem["actor"], { cls: string; el: React.ReactNode }> = {
    you: { cls: "", el: null },
    ai: { cls: "bg-violet-100 text-violet-700", el: <Bot className="size-4" /> },
    mail: { cls: "bg-sky-100 text-sky-700", el: <Mail className="size-4" /> },
    system: { cls: "bg-slate-100 text-slate-600", el: <Clock className="size-4" /> },
    customer: { cls: "bg-emerald-100 text-emerald-700", el: <Eye className="size-4" /> },
}

function Row({ it }: { it: ActivityItem }) {
    const [open, setOpen] = useState(false)
    const icon = ICON[it.actor] ?? ICON.system
    const time = new Date(it.at).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })
    // The item's name in the sentence links to it.
    const at = it.label && it.link ? it.text.lastIndexOf(it.label) : -1
    const text =
        at >= 0 ? (
            <>
                {it.text.slice(0, at)}
                <Link to={it.link!} className="font-medium text-blue-700 underline-offset-2 hover:underline">
                    {it.label}
                </Link>
                {it.text.slice(at + it.label!.length)}
            </>
        ) : it.link ? (
            <Link to={it.link} className="hover:text-blue-700 hover:underline">
                {it.text}
            </Link>
        ) : (
            it.text
        )

    return (
        <li className="px-4 py-3">
            <div className="flex items-start gap-3">
                {it.actor === "you" && it.actor_name === "You" ? (
                    <UserAvatar size={32} className="shrink-0" />
                ) : (
                    <span className={cn("flex size-8 shrink-0 items-center justify-center rounded-full", it.actor === "you" ? "bg-slate-200 text-slate-700" : icon.cls)} aria-hidden>
                        {it.actor === "you" ? <span className="text-[11px] font-bold">{it.actor_name.slice(0, 2).toUpperCase()}</span> : icon.el}
                    </span>
                )}
                <div className="min-w-0 flex-1">
                    <p className="text-sm break-words text-slate-800">{text}</p>
                    <p className="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-xs text-slate-500">
                        <span>{it.actor_name}</span>·<time dateTime={it.at}>{time}</time>·
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 font-medium text-slate-600">{AREA_TAG[it.area] ?? it.area}</span>
                        {it.changes.length > 0 && (
                            <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} className="ml-1 font-semibold text-blue-700 hover:underline">
                                {open ? "Hide changes" : `Changes (${it.changes.length})`}
                            </button>
                        )}
                    </p>
                    {open && (
                        <div className="mt-2 overflow-x-auto rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
                            {it.changes.map(([f, a, b], i) => (
                                <div key={i} className="grid grid-cols-1 gap-x-3 py-0.5 sm:grid-cols-[180px_1fr]">
                                    <span className="font-semibold text-slate-600">{f}</span>
                                    <span className="break-words">
                                        {a && <span className="text-red-700 line-through">{a}</span>}
                                        {a && b && <span className="mx-1.5 text-slate-400">→</span>}
                                        {b && <span className="font-semibold text-emerald-700">{b}</span>}
                                    </span>
                                </div>
                            ))}
                        </div>
                    )}
                </div>
            </div>
        </li>
    )
}
