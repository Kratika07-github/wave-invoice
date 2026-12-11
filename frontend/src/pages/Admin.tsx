import { useMemo, useState } from "react"
import { Link, useSearchParams } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowLeft, Building2, LayoutDashboard, ScrollText, Search, ShieldAlert, Users } from "lucide-react"
import { apiGet, apiSend } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { ConfirmDialog } from "@/components/ConfirmDialog"
import { ago } from "@/pages/Team"
import { cn } from "@/lib/utils"
import { LogoMark } from "@/components/LogoMark"

// Platform admin (/admin), for the emails in PLATFORM_ADMIN_EMAILS (backend .env).
// Same look as the app, with an orange ADMIN tag. Counts and status only:
// no invoice amounts, customer names or documents of any business.

type Overview = {
    accounts: number
    accounts_this_month: number
    businesses: number
    team_businesses: number
    active_week: number
    ai_drafts_month: number
    mailbox_errors: number
    signups_by_week: { week_of: string; count: number }[]
}
type Biz = {
    id: string
    name: string
    owner_email: string | null
    owner_name: string | null
    created_at: string
    members: number
    invoices: number
    ai_drafts: number
    mailbox: string
    mailbox_state: "error" | "connected" | "off" | "none"
    last_active_at: string | null
    status: "active" | "new" | "suspended"
}
type Account = {
    id: string
    email: string
    name: string
    created_at: string
    last_login_at: string | null
    businesses: number
    active: boolean
    is_platform_admin: boolean
    is_you: boolean
}
type Event = { id: string; at: string; kind: string; text: string }

const VIEWS = [
    { key: "overview", label: "Overview", icon: LayoutDashboard },
    { key: "businesses", label: "Businesses", icon: Building2 },
    { key: "users", label: "Users", icon: Users },
    { key: "log", label: "System log", icon: ScrollText },
] as const
type View = (typeof VIEWS)[number]["key"]

const STATUS = {
    active: { label: "Active", cls: "bg-green-100 text-green-700" },
    new: { label: "New", cls: "bg-blue-100 text-blue-700" },
    suspended: { label: "Paused", cls: "bg-red-100 text-red-700" },
}
const MAILBOX_CLS = { error: "text-orange-700", connected: "text-green-700", off: "text-slate-500", none: "text-slate-500" }
const EVENT_DOT: Record<string, string> = {
    signup: "bg-blue-500",
    business: "bg-violet-500",
    invite: "bg-green-500",
    signin_blocked: "bg-red-500",
    admin: "bg-slate-500",
}

const when = (iso: string) => new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })

export default function Admin() {
    const { user } = useAuth()
    const [params, setParams] = useSearchParams()
    const view = (VIEWS.find((v) => v.key === params.get("view"))?.key ?? "overview") as View
    const go = (v: View) => setParams(v === "overview" ? {} : { view: v })

    if (!user) return <div className="flex min-h-screen items-center justify-center bg-[#F5F7FB] text-slate-500">Loading…</div>
    if (!user.is_platform_admin) {
        return (
            <div className="flex min-h-screen flex-col items-center justify-center gap-3 bg-[#F5F7FB] px-6 text-center text-slate-700">
                <ShieldAlert className="size-8 text-slate-400" />
                <p>This page is only for platform admins.</p>
                <Link to="/" className="font-semibold text-blue-700 hover:underline">
                    Back to the app
                </Link>
            </div>
        )
    }

    return (
        <div className="flex min-h-screen bg-[#F5F7FB] text-slate-900">
            <nav aria-label="Admin" className="sticky top-0 flex h-screen w-[92px] shrink-0 flex-col items-center gap-1.5 bg-[#101828] px-2.5 py-4">
                <LogoMark className="size-12" />
                <span className="mt-1 mb-3 rounded-full bg-orange-500 px-2 py-0.5 text-[10px] font-extrabold tracking-wider text-[#101828]">ADMIN</span>
                {VIEWS.map((v) => {
                    const Icon = v.icon
                    return (
                        <button
                            key={v.key}
                            type="button"
                            onClick={() => go(v.key)}
                            aria-current={view === v.key ? "page" : undefined}
                            className={cn(
                                "flex w-full flex-col items-center gap-1 rounded-xl px-1 py-2.5 text-[11px] font-semibold transition-colors",
                                view === v.key ? "bg-white/12 text-white" : "text-slate-300 hover:bg-white/6 hover:text-white"
                            )}
                        >
                            <Icon className="size-5" />
                            <span className="w-full truncate text-center">{v.label}</span>
                        </button>
                    )
                })}
                <Link
                    to="/"
                    className="mt-auto flex w-full flex-col items-center gap-1 rounded-xl px-1 py-2.5 text-[11px] font-semibold text-slate-300 hover:bg-white/6 hover:text-white"
                >
                    <ArrowLeft className="size-5" />
                    Back to app
                </Link>
            </nav>

            <main className="min-w-0 flex-1">
                <div className="mx-auto flex max-w-[1320px] flex-col gap-5 px-5 py-7 sm:px-8">
                    <header className="flex flex-wrap items-end justify-between gap-3">
                        <div>
                            <h1 className="text-3xl font-bold tracking-tight">{view === "overview" ? "Platform overview" : VIEWS.find((v) => v.key === view)?.label}</h1>
                            <p className="mt-1.5 text-sm text-slate-500">Only platform admins see this · every admin action is logged</p>
                        </div>
                        <span className="inline-flex h-[34px] items-center gap-2 rounded-full border border-orange-200 bg-orange-50 px-3 text-[13px] font-semibold text-orange-800">
                            Signed in as platform admin · {user.email}
                        </span>
                    </header>
                    <p className="rounded-xl border border-orange-200 bg-orange-50 px-4 py-3 text-[13px] text-orange-950">
                        <strong>Privacy:</strong> you see counts and status only. Invoice amounts, customer names and documents of each business stay hidden here.
                    </p>
                    {view === "overview" && <OverviewView onMore={go} />}
                    {view === "businesses" && <BusinessTable />}
                    {view === "users" && <UserTable />}
                    {view === "log" && <EventList limit={200} />}
                </div>
            </main>
        </div>
    )
}

function OverviewView({ onMore }: { onMore: (v: View) => void }) {
    const q = useQuery({ queryKey: ["admin", "overview"], queryFn: () => apiGet<Overview>("/api/admin/overview") })
    const o = q.data
    type Kpi = { l: string; v: number | string; h: string; c: string }
    const kpis: Kpi[] = o
        ? [
              { l: "Accounts", v: o.accounts, h: `+${o.accounts_this_month} this month`, c: "text-slate-900" },
              { l: "Businesses", v: o.businesses, h: `${o.team_businesses} with 2+ members`, c: "text-slate-900" },
              { l: "Active this week", v: o.active_week, h: "signed in last 7 days", c: "text-green-700" },
              { l: "AI drafts made", v: o.ai_drafts_month, h: "this month", c: "text-violet-700" },
              { l: "Mailbox errors", v: o.mailbox_errors, h: o.mailbox_errors ? "need the owner to fix" : "all fine", c: o.mailbox_errors ? "text-orange-700" : "text-slate-900" },
          ]
        : Array.from({ length: 5 }, () => ({ l: "…", v: "–", h: "", c: "text-slate-300" }))
    const max = Math.max(1, ...(o?.signups_by_week.map((w) => w.count) ?? [1]))

    return (
        <>
            {q.isError && <p className="text-red-700">Couldn’t load the overview.</p>}
            <div className="grid grid-cols-[repeat(auto-fit,minmax(180px,1fr))] gap-3.5">
                {kpis.map((k, i) => (
                    <div key={i} className="rounded-2xl border border-slate-200 bg-white px-4.5 py-4 shadow-sm">
                        <div className="text-[13px] text-slate-500">{k.l}</div>
                        <div className={cn("mt-1.5 text-[26px] font-extrabold", k.c)}>{k.v}</div>
                        <div className="text-xs text-slate-500">{k.h}</div>
                    </div>
                ))}
            </div>

            <div className="flex flex-wrap items-start gap-5">
                <div className="flex min-w-0 flex-[3_1_600px] flex-col gap-5">
                    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                        <div className="flex items-center justify-between">
                            <h2 className="text-base font-bold">New sign-ups per week</h2>
                            <span className="text-xs text-slate-500">Last 10 weeks</span>
                        </div>
                        <div className="mt-4 flex h-[150px] items-end gap-2.5 border-b border-slate-200">
                            {(o?.signups_by_week ?? []).map((w, i, all) => (
                                <div key={w.week_of} className="flex h-full flex-1 flex-col items-center justify-end gap-1" title={`Week of ${w.week_of}: ${w.count}`}>
                                    <span className="text-[11px] text-slate-600">{w.count}</span>
                                    <div
                                        className={cn("auth-grow w-full max-w-9 rounded-t-md", i === all.length - 1 ? "bg-blue-600" : "bg-blue-200")}
                                        style={{ height: `${Math.max(2, (w.count / max) * 100)}%`, animationDelay: `${i * 0.05}s` }}
                                    />
                                </div>
                            ))}
                        </div>
                        <div className="mt-1.5 flex gap-2.5 text-[10px] text-slate-400">
                            {(o?.signups_by_week ?? []).map((w) => (
                                <span key={w.week_of} className="flex-1 text-center">
                                    {new Date(w.week_of).toLocaleDateString("en-GB", { day: "numeric", month: "short" })}
                                </span>
                            ))}
                        </div>
                    </section>
                    <BusinessTable limit={6} onMore={() => onMore("businesses")} />
                </div>
                <aside className="min-w-0 flex-[2_1_340px] rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                    <div className="flex items-center justify-between">
                        <h2 className="text-base font-bold">System events</h2>
                        <button type="button" onClick={() => onMore("log")} className="text-[13px] font-semibold text-blue-700 hover:underline">
                            Full log
                        </button>
                    </div>
                    <div className="mt-3.5">
                        <EventList limit={8} bare />
                    </div>
                </aside>
            </div>
        </>
    )
}

function usePause(kind: "businesses" | "users") {
    const qc = useQueryClient()
    return useMutation({
        mutationFn: ({ id, pause }: { id: string; pause: boolean }) => apiSend("POST", `/api/admin/${kind}/${id}/${pause ? "suspend" : "restore"}`),
        onSuccess: () => qc.invalidateQueries({ queryKey: ["admin"] }),
    })
}

function BusinessTable({ limit, onMore }: { limit?: number; onMore?: () => void }) {
    const q = useQuery({ queryKey: ["admin", "businesses"], queryFn: () => apiGet<Biz[]>("/api/admin/businesses") })
    const pause = usePause("businesses")
    const [term, setTerm] = useState("")
    const [confirm, setConfirm] = useState<Biz | null>(null)
    const rows = useMemo(() => {
        const t = term.trim().toLowerCase()
        const all = (q.data ?? []).filter((b) => !t || b.name.toLowerCase().includes(t) || (b.owner_email ?? "").toLowerCase().includes(t))
        return limit ? all.slice(0, limit) : all
    }, [q.data, term, limit])

    return (
        <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2.5 px-5 py-4">
                <h2 className="text-base font-bold">
                    Businesses {q.data && <span className="font-normal text-slate-500">({q.data.length})</span>}
                </h2>
                <label className="flex h-9 w-60 items-center gap-2 rounded-lg border border-slate-300 px-3 text-sm">
                    <Search className="size-4 text-slate-400" />
                    <input
                        value={term}
                        onChange={(e) => setTerm(e.target.value)}
                        placeholder="Search business or owner…"
                        aria-label="Search businesses"
                        className="min-w-0 flex-1 outline-none placeholder:text-slate-400"
                    />
                </label>
            </div>
            <div className="overflow-x-auto">
                <table className="w-full min-w-[760px] text-sm">
                    <thead>
                        <tr className="bg-slate-50 text-left text-[11px] tracking-wider text-slate-500 uppercase">
                            <th className="px-5 py-2.5 font-semibold">Business</th>
                            <th className="px-2.5 py-2.5 font-semibold">Members</th>
                            <th className="px-2.5 py-2.5 font-semibold">Invoices</th>
                            <th className="px-2.5 py-2.5 font-semibold">AI drafts</th>
                            <th className="px-2.5 py-2.5 font-semibold">Mailbox</th>
                            <th className="px-2.5 py-2.5 font-semibold">Last active</th>
                            <th className="px-5 py-2.5 text-right font-semibold">Status</th>
                        </tr>
                    </thead>
                    <tbody>
                        {q.isLoading && (
                            <tr>
                                <td colSpan={7} className="px-5 py-8 text-center text-slate-500">
                                    Loading…
                                </td>
                            </tr>
                        )}
                        {!q.isLoading && rows.length === 0 && (
                            <tr>
                                <td colSpan={7} className="px-5 py-8 text-center text-slate-500">
                                    {term ? "No business matches." : "No businesses yet."}
                                </td>
                            </tr>
                        )}
                        {rows.map((b) => (
                            <tr key={b.id} className="border-t border-slate-100">
                                <td className="px-5 py-3">
                                    <div className="font-semibold">{b.name}</div>
                                    <div className="text-xs text-slate-500">{b.owner_email ?? "no owner"}</div>
                                </td>
                                <td className="px-2.5 py-3">{b.members}</td>
                                <td className="px-2.5 py-3">{b.invoices}</td>
                                <td className="px-2.5 py-3">{b.ai_drafts}</td>
                                <td className={cn("px-2.5 py-3 text-xs font-semibold", MAILBOX_CLS[b.mailbox_state])}>{b.mailbox}</td>
                                <td className="px-2.5 py-3 text-slate-600">{ago(b.last_active_at)}</td>
                                <td className="px-5 py-3 text-right whitespace-nowrap">
                                    <span className={cn("inline-flex h-6.5 items-center rounded-full px-2.5 text-xs font-semibold", STATUS[b.status].cls)}>{STATUS[b.status].label}</span>
                                    <button
                                        type="button"
                                        onClick={() => (b.status === "suspended" ? pause.mutate({ id: b.id, pause: false }) : setConfirm(b))}
                                        disabled={pause.isPending}
                                        className="ml-2 h-7.5 rounded-lg border border-slate-300 bg-white px-2.5 text-xs font-medium hover:bg-slate-50 disabled:opacity-50"
                                    >
                                        {b.status === "suspended" ? "Restore" : "Pause"}
                                    </button>
                                </td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>
            {onMore && q.data && q.data.length > rows.length && (
                <button type="button" onClick={onMore} className="w-full border-t border-slate-100 py-3 text-sm font-semibold text-blue-700 hover:bg-slate-50">
                    See all {q.data.length} businesses
                </button>
            )}
            <ConfirmDialog
                open={!!confirm}
                onOpenChange={(o) => !o && setConfirm(null)}
                tone="red"
                title={`Pause ${confirm?.name}?`}
                confirmLabel="Pause business"
                onConfirm={() => {
                    if (confirm) pause.mutate({ id: confirm.id, pause: true })
                    setConfirm(null)
                }}
            >
                <p className="text-sm text-slate-600">
                    Nobody in this business can open it until you restore it. Nothing is deleted. This is written to the system log.
                </p>
            </ConfirmDialog>
        </section>
    )
}

function UserTable() {
    const q = useQuery({ queryKey: ["admin", "users"], queryFn: () => apiGet<Account[]>("/api/admin/users") })
    const pause = usePause("users")
    const [term, setTerm] = useState("")
    const [confirm, setConfirm] = useState<Account | null>(null)
    const rows = (q.data ?? []).filter((u) => {
        const t = term.trim().toLowerCase()
        return !t || u.email.toLowerCase().includes(t) || u.name.toLowerCase().includes(t)
    })

    return (
        <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2.5 px-5 py-4">
                <h2 className="text-base font-bold">
                    Accounts {q.data && <span className="font-normal text-slate-500">({q.data.length})</span>}
                </h2>
                <label className="flex h-9 w-60 items-center gap-2 rounded-lg border border-slate-300 px-3 text-sm">
                    <Search className="size-4 text-slate-400" />
                    <input value={term} onChange={(e) => setTerm(e.target.value)} placeholder="Search name or email…" aria-label="Search accounts" className="min-w-0 flex-1 outline-none placeholder:text-slate-400" />
                </label>
            </div>
            <div className="overflow-x-auto">
                <table className="w-full min-w-[720px] text-sm">
                    <thead>
                        <tr className="bg-slate-50 text-left text-[11px] tracking-wider text-slate-500 uppercase">
                            <th className="px-5 py-2.5 font-semibold">Account</th>
                            <th className="px-2.5 py-2.5 font-semibold">Businesses</th>
                            <th className="px-2.5 py-2.5 font-semibold">Signed up</th>
                            <th className="px-2.5 py-2.5 font-semibold">Last sign-in</th>
                            <th className="px-5 py-2.5 text-right font-semibold">Status</th>
                        </tr>
                    </thead>
                    <tbody>
                        {q.isLoading && (
                            <tr>
                                <td colSpan={5} className="px-5 py-8 text-center text-slate-500">
                                    Loading…
                                </td>
                            </tr>
                        )}
                        {rows.map((u) => (
                            <tr key={u.id} className="border-t border-slate-100">
                                <td className="px-5 py-3">
                                    <div className="font-semibold">
                                        {u.name || u.email}
                                        {u.is_platform_admin && <span className="ml-2 rounded-full bg-orange-100 px-2 py-0.5 text-[10px] font-bold text-orange-800">ADMIN</span>}
                                    </div>
                                    <div className="text-xs text-slate-500">{u.email}</div>
                                </td>
                                <td className="px-2.5 py-3">{u.businesses}</td>
                                <td className="px-2.5 py-3 text-slate-600">{new Date(u.created_at).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })}</td>
                                <td className="px-2.5 py-3 text-slate-600">{u.last_login_at ? ago(u.last_login_at) : "—"}</td>
                                <td className="px-5 py-3 text-right whitespace-nowrap">
                                    <span className={cn("inline-flex h-6.5 items-center rounded-full px-2.5 text-xs font-semibold", u.active ? "bg-green-100 text-green-700" : "bg-red-100 text-red-700")}>
                                        {u.active ? "Active" : "Paused"}
                                    </span>
                                    {!u.is_platform_admin && (
                                        <button
                                            type="button"
                                            onClick={() => (u.active ? setConfirm(u) : pause.mutate({ id: u.id, pause: false }))}
                                            disabled={pause.isPending}
                                            className="ml-2 h-7.5 rounded-lg border border-slate-300 bg-white px-2.5 text-xs font-medium hover:bg-slate-50 disabled:opacity-50"
                                        >
                                            {u.active ? "Pause" : "Restore"}
                                        </button>
                                    )}
                                </td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>
            <ConfirmDialog
                open={!!confirm}
                onOpenChange={(o) => !o && setConfirm(null)}
                tone="red"
                title={`Pause ${confirm?.email}?`}
                confirmLabel="Pause account"
                onConfirm={() => {
                    if (confirm) pause.mutate({ id: confirm.id, pause: true })
                    setConfirm(null)
                }}
            >
                <p className="text-sm text-slate-600">They’re signed out and can’t sign in until you restore the account. Their businesses and data stay as they are.</p>
            </ConfirmDialog>
        </section>
    )
}

function EventList({ limit, bare = false }: { limit: number; bare?: boolean }) {
    const q = useQuery({ queryKey: ["admin", "events", limit], queryFn: () => apiGet<Event[]>(`/api/admin/events?limit=${limit}`) })
    const list = (
        <div className="flex flex-col gap-3.5">
            {q.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
            {q.data?.length === 0 && <p className="text-sm text-slate-500">Nothing yet. Sign-ups, new businesses and admin actions show here.</p>}
            {q.data?.map((e) => (
                <div key={e.id} className="flex gap-3">
                    <span className={cn("mt-1.5 size-2.5 shrink-0 rounded-full", EVENT_DOT[e.kind] ?? "bg-slate-400")} />
                    <div className="min-w-0 flex-1">
                        <div className="text-sm break-words">{e.text}</div>
                        <div className="text-xs text-slate-500">{when(e.at)}</div>
                    </div>
                </div>
            ))}
        </div>
    )
    if (bare) return list
    return <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">{list}</section>
}
