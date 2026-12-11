import { useState, type FormEvent } from "react"
import { Link, Navigate } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Check, Copy, History, LoaderCircle, RefreshCw, Send, Trash2, TriangleAlert, X } from "lucide-react"
import { apiGet, apiSend } from "@/lib/api"
import { useBusiness, type Role } from "@/lib/business-context"
import { ConfirmDialog } from "@/components/ConfirmDialog"
import { cn } from "@/lib/utils"

// Settings -> Team (Owners and Admins): who is in this business, with what
// role, and invites. No email server is needed: an invite is a link the
// Owner / Admin copies and sends however they like (WhatsApp, email…).

export type Member = {
    user_id: string
    name: string
    email: string
    role: Role
    role_label: string
    is_you: boolean
    active: boolean
    joined_at: string | null
    last_active_at: string | null
}
type Invite = {
    id: string
    email: string
    role: Role
    role_label: string
    token: string
    created_at: string
    expires_at: string
    expired: boolean
}
type TeamData = { my_role: Role; members: Member[]; invites: Invite[] }

export const ROLE_INFO: Record<string, { label: string; desc: string; pill: string }> = {
    owner: { label: "Owner", desc: "Everything, including the team. There is one Owner.", pill: "bg-slate-900 text-white" },
    admin: { label: "Admin", desc: "Everything, including the team, except changing the Owner", pill: "bg-blue-100 text-blue-700" },
    accountant: { label: "Accountant", desc: "Create and send invoices, record payments, use AI billing", pill: "bg-green-100 text-green-700" },
    viewer: { label: "Viewer", desc: "Can look at everything, can’t change anything", pill: "bg-slate-100 text-slate-600" },
}
const AVATAR = ["bg-amber-200", "bg-blue-200", "bg-green-200", "bg-pink-200", "bg-violet-200", "bg-cyan-200"]

export function initials(name: string, email: string): string {
    const src = name.trim() || email.split("@")[0]
    const parts = src.split(/[\s._-]+/).filter(Boolean)
    return ((parts[0]?.[0] ?? "") + (parts[1]?.[0] ?? "")).toUpperCase() || "?"
}

export function avatarColor(id: string): string {
    let h = 0
    for (const ch of id) h = (h * 31 + ch.charCodeAt(0)) >>> 0
    return AVATAR[h % AVATAR.length]
}

export function ago(iso: string | null | undefined): string {
    if (!iso) return "—"
    const d = new Date(iso)
    const mins = Math.round((Date.now() - d.getTime()) / 60000)
    if (mins < 2) return "Just now"
    if (mins < 60) return `${mins} min ago`
    const hrs = Math.round(mins / 60)
    if (hrs < 24) return `${hrs} hour${hrs === 1 ? "" : "s"} ago`
    const days = Math.round(hrs / 24)
    if (days === 1) return `Yesterday, ${d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })}`
    if (days < 30) return `${days} days ago`
    return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })
}

const inviteLink = (token: string) => `${window.location.origin}/join/${token}`

function CopyButton({ text, label = "Copy link" }: { text: string; label?: string }) {
    const [done, setDone] = useState(false)
    return (
        <button
            type="button"
            onClick={async () => {
                try {
                    await navigator.clipboard.writeText(text)
                } catch {
                    window.prompt("Copy this link:", text)
                }
                setDone(true)
                setTimeout(() => setDone(false), 1800)
            }}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
        >
            {done ? <Check className="size-3.5 text-green-600" /> : <Copy className="size-3.5" />}
            {done ? "Copied" : label}
        </button>
    )
}

export default function Team() {
    const { business } = useBusiness()
    const qc = useQueryClient()
    const base = `/api/businesses/${business?.id}/team`
    const key = ["team", business?.id]
    const q = useQuery({ queryKey: key, queryFn: () => apiGet<TeamData>(base), enabled: !!business })
    const reload = () => qc.invalidateQueries({ queryKey: key })
    const [rowError, setRowError] = useState<string | null>(null)
    const [removing, setRemoving] = useState<Member | null>(null)

    const changeRole = useMutation({
        mutationFn: ({ id, role }: { id: string; role: Role }) => apiSend("PATCH", `${base}/members/${id}`, { role }),
        onSuccess: () => {
            setRowError(null)
            reload()
        },
        onError: (e) => setRowError((e as Error).message),
    })
    const remove = useMutation({
        mutationFn: (id: string) => apiSend("DELETE", `${base}/members/${id}`),
        onSuccess: () => {
            setRowError(null)
            reload()
        },
        onError: (e) => setRowError((e as Error).message),
    })
    const renew = useMutation({ mutationFn: (id: string) => apiSend("POST", `${base}/invites/${id}/renew`), onSuccess: reload })
    const cancel = useMutation({ mutationFn: (id: string) => apiSend("DELETE", `${base}/invites/${id}`), onSuccess: reload })

    const myRole = q.data?.my_role ?? business?.my_role ?? "viewer"
    // Accountants and Viewers don't manage the team: their home is the dashboard.
    if (business && myRole !== "owner" && myRole !== "admin") return <Navigate to="/" replace />
    if (q.isError) {
        return <p className="text-red-700">{(q.error as Error).message || "Couldn't load the team."}</p>
    }

    const members = q.data?.members ?? []
    const invites = q.data?.invites ?? []
    const canChange = (m: Member) => !m.is_you && m.role !== "owner" && (m.role !== "admin" || myRole === "owner")
    const choices: Role[] = myRole === "owner" ? ["admin", "accountant", "viewer"] : ["accountant", "viewer"]

    return (
        <div className="flex flex-col gap-5">
            <div className="text-[13px] text-slate-500">Settings / Team</div>
            <header className="flex flex-wrap items-end justify-between gap-4">
                <div>
                    <h1 className="text-3xl font-bold tracking-tight text-slate-900">Team</h1>
                    <p className="mt-1.5 text-sm text-slate-500">
                        {members.length} {members.length === 1 ? "person" : "people"} in {business?.name} · only Owners and Admins can see this page
                    </p>
                </div>
                <Link
                    to="/notifications?tab=activity"
                    className="flex h-11 items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 text-sm font-semibold text-slate-900 hover:bg-slate-50"
                >
                    <History className="size-4" />
                    See all team activity
                </Link>
            </header>

            {rowError && (
                <p className="flex items-center gap-2 rounded-xl bg-red-50 px-4 py-3 text-sm text-red-800" role="alert">
                    <TriangleAlert className="size-4 shrink-0" />
                    {rowError}
                </p>
            )}

            <div className="flex flex-wrap items-start gap-5">
                <section className="min-w-0 flex-[3_1_560px] overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
                    <div className="overflow-x-auto">
                        <table className="w-full min-w-[640px] text-sm">
                            <thead>
                                <tr className="bg-slate-50 text-left text-[11px] tracking-wider text-slate-500 uppercase">
                                    <th className="px-5 py-3 font-semibold">Member</th>
                                    <th className="px-3 py-3 font-semibold">Role</th>
                                    <th className="px-3 py-3 font-semibold">Last active</th>
                                    <th className="px-5 py-3 text-right font-semibold">Activity</th>
                                </tr>
                            </thead>
                            <tbody>
                                {q.isLoading && (
                                    <tr>
                                        <td colSpan={4} className="px-5 py-10 text-center text-slate-500">
                                            Loading…
                                        </td>
                                    </tr>
                                )}
                                {members.map((m) => (
                                    <tr key={m.user_id} className="border-t border-slate-100">
                                        <td className="px-5 py-3.5">
                                            <div className="flex items-center gap-3">
                                                <span className={cn("flex size-9 shrink-0 items-center justify-center rounded-full text-xs font-bold text-slate-800", avatarColor(m.user_id))}>
                                                    {initials(m.name, m.email)}
                                                </span>
                                                <div className="min-w-0">
                                                    <div className="truncate font-semibold text-slate-900">
                                                        {m.name || m.email}
                                                        {m.is_you && <span className="ml-1.5 text-xs font-medium text-slate-500">(you)</span>}
                                                        {!m.active && <span className="ml-1.5 rounded bg-orange-100 px-1.5 text-[11px] font-semibold text-orange-800">Paused</span>}
                                                    </div>
                                                    <div className="truncate text-xs text-slate-500">{m.email}</div>
                                                </div>
                                            </div>
                                        </td>
                                        <td className="px-3 py-3.5">
                                            {canChange(m) ? (
                                                <select
                                                    aria-label={`Role of ${m.name || m.email}`}
                                                    value={m.role}
                                                    disabled={changeRole.isPending}
                                                    onChange={(e) => changeRole.mutate({ id: m.user_id, role: e.target.value as Role })}
                                                    className={cn("h-8 rounded-full border-0 px-3 text-[13px] font-semibold", ROLE_INFO[m.role]?.pill)}
                                                >
                                                    {(choices.includes(m.role) ? choices : [m.role, ...choices]).map((r) => (
                                                        <option key={r} value={r} className="bg-white text-slate-900">
                                                            {ROLE_INFO[r].label}
                                                        </option>
                                                    ))}
                                                </select>
                                            ) : (
                                                <span className={cn("inline-flex h-8 items-center rounded-full px-3 text-[13px] font-semibold", ROLE_INFO[m.role]?.pill)}>
                                                    {m.role_label}
                                                </span>
                                            )}
                                        </td>
                                        <td className={cn("px-3 py-3.5", m.is_you ? "font-semibold text-green-700" : "text-slate-600")}>
                                            {m.is_you ? "Online now" : ago(m.last_active_at)}
                                        </td>
                                        <td className="px-5 py-3.5 text-right whitespace-nowrap">
                                            <Link to={`/settings/team/${m.user_id}`} className="text-[13px] font-semibold text-blue-700 hover:underline">
                                                View activity
                                            </Link>
                                            {canChange(m) && (
                                                <button
                                                    type="button"
                                                    onClick={() => setRemoving(m)}
                                                    title="Remove from team"
                                                    aria-label={`Remove ${m.name || m.email} from the team`}
                                                    className="ml-3 inline-flex size-8 items-center justify-center rounded-lg text-slate-400 align-middle hover:bg-red-50 hover:text-red-600"
                                                >
                                                    <Trash2 className="size-4" />
                                                </button>
                                            )}
                                        </td>
                                    </tr>
                                ))}
                                {invites.map((i) => (
                                    <tr key={i.id} className="border-t border-slate-100 bg-amber-50/40">
                                        <td className="px-5 py-3.5">
                                            <div className="flex items-center gap-3">
                                                <span className="flex size-9 shrink-0 items-center justify-center rounded-full border-2 border-dashed border-slate-300 text-xs font-bold text-slate-400">
                                                    {initials("", i.email)}
                                                </span>
                                                <div className="min-w-0">
                                                    <div className="truncate font-semibold text-slate-700">{i.email}</div>
                                                    <div className="text-xs text-slate-500">Invited · not joined yet</div>
                                                </div>
                                            </div>
                                        </td>
                                        <td className="px-3 py-3.5">
                                            <span className={cn("inline-flex h-8 items-center rounded-full px-3 text-[13px] font-semibold", ROLE_INFO[i.role]?.pill)}>{i.role_label}</span>
                                        </td>
                                        <td className={cn("px-3 py-3.5", i.expired ? "font-semibold text-red-700" : "text-amber-700")}>
                                            {i.expired ? "Link expired" : `Invite sent · ${ago(i.created_at).toLowerCase()}`}
                                        </td>
                                        <td className="px-5 py-3.5 text-right whitespace-nowrap">
                                            <span className="inline-flex items-center gap-1.5">
                                                {i.expired ? (
                                                    <button
                                                        type="button"
                                                        onClick={() => renew.mutate(i.id)}
                                                        className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                                                    >
                                                        <RefreshCw className="size-3.5" /> New link
                                                    </button>
                                                ) : (
                                                    <CopyButton text={inviteLink(i.token)} />
                                                )}
                                                <button
                                                    type="button"
                                                    onClick={() => cancel.mutate(i.id)}
                                                    title="Cancel invite"
                                                    aria-label={`Cancel the invite for ${i.email}`}
                                                    className="inline-flex size-8 items-center justify-center rounded-lg text-slate-400 hover:bg-red-50 hover:text-red-600"
                                                >
                                                    <X className="size-4" />
                                                </button>
                                            </span>
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                </section>

                <InviteForm base={base} choices={choices} onDone={reload} />
            </div>

            <ConfirmDialog
                open={!!removing}
                onOpenChange={(o) => !o && setRemoving(null)}
                tone="red"
                icon={<Trash2 className="size-5" />}
                title={`Remove ${removing?.name || removing?.email} from ${business?.name}?`}
                confirmLabel="Remove"
                confirmIcon={<Trash2 />}
                onConfirm={() => {
                    if (removing) remove.mutate(removing.user_id)
                    setRemoving(null)
                }}
            >
                <p className="text-sm text-slate-600">
                    They won’t be able to open this business any more. Everything they did stays in the activity log. You can invite them again later.
                </p>
            </ConfirmDialog>
        </div>
    )
}

function InviteForm({ base, choices, onDone }: { base: string; choices: Role[]; onDone: () => void }) {
    const [email, setEmail] = useState("")
    const [role, setRole] = useState<Role>("accountant")
    const [busy, setBusy] = useState(false)
    const [error, setError] = useState<string | null>(null)
    const [result, setResult] = useState<{ email: string; link: string | null } | null>(null)

    async function submit(e: FormEvent) {
        e.preventDefault()
        const em = email.trim()
        if (!/^\S+@\S+\.\S+$/.test(em)) return setError("Enter a valid email, e.g. name@company.com")
        setBusy(true)
        setError(null)
        try {
            const r = await apiSend<{ added: boolean; invite: Invite | null }>("POST", `${base}/invites`, { email: em, role })
            setResult({ email: em, link: r.invite ? inviteLink(r.invite.token) : null })
            setEmail("")
            onDone()
        } catch (err) {
            setError((err as Error).message)
        } finally {
            setBusy(false)
        }
    }

    return (
        <aside className="flex min-w-0 flex-[2_1_320px] flex-col gap-3.5 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="text-[17px] font-bold text-slate-900">Invite a member</h2>
            <form onSubmit={submit} noValidate className="flex flex-col gap-3.5">
                <label className="flex flex-col gap-1.5 text-[13px] font-semibold text-slate-800">
                    Email
                    <input
                        type="email"
                        value={email}
                        onChange={(e) => {
                            setEmail(e.target.value)
                            setError(null)
                        }}
                        placeholder="name@company.com"
                        className="h-11 rounded-xl border border-slate-300 px-3 text-sm font-normal outline-none focus:border-blue-600 focus:ring-4 focus:ring-blue-100"
                    />
                </label>
                <fieldset className="flex flex-col gap-2">
                    <legend className="mb-2 text-[13px] font-semibold text-slate-800">Role</legend>
                    {choices.map((r) => (
                        <label
                            key={r}
                            className={cn(
                                "flex cursor-pointer gap-2.5 rounded-xl p-3",
                                role === r ? "border-2 border-blue-600 bg-blue-50" : "border border-slate-200 bg-white hover:bg-slate-50"
                            )}
                        >
                            <input type="radio" name="role" value={r} checked={role === r} onChange={() => setRole(r)} className="mt-1 accent-blue-600" />
                            <span>
                                <strong className="block text-sm text-slate-900">{ROLE_INFO[r].label}</strong>
                                <span className="text-[13px] text-slate-600">{ROLE_INFO[r].desc}</span>
                            </span>
                        </label>
                    ))}
                </fieldset>
                {error && <p className="text-sm text-red-700">{error}</p>}
                <button
                    type="submit"
                    disabled={busy}
                    className="flex h-11 items-center justify-center gap-2 rounded-xl bg-blue-600 font-bold text-white hover:bg-blue-700 disabled:opacity-60"
                >
                    {busy ? <LoaderCircle className="size-4 animate-spin" /> : <Send className="size-4" />}
                    Send invite
                </button>
            </form>

            {result && (
                <div className="rounded-xl border border-green-200 bg-green-50 p-3.5 text-sm text-green-900" role="status">
                    {result.link ? (
                        <>
                            <p className="font-semibold">Invite ready for {result.email}</p>
                            <p className="mt-1 text-green-800">Send them this link. It works for 7 days.</p>
                            <div className="mt-2.5 flex items-center gap-2">
                                <input readOnly value={result.link} onFocus={(e) => e.target.select()} className="h-8 min-w-0 flex-1 rounded-lg border border-green-200 bg-white px-2 text-xs text-slate-700" />
                                <CopyButton text={result.link} label="Copy" />
                            </div>
                        </>
                    ) : (
                        <p>
                            <strong>{result.email}</strong> already had an account, so they’re in the team now. They’ll see this business in their business switcher.
                        </p>
                    )}
                </div>
            )}
            <p className="text-xs text-slate-500">
                No email is sent yet: copy the link and share it. Someone who signs up with the invited email joins by themselves.
            </p>
        </aside>
    )
}
