import { useEffect, useRef, useState, type FormEvent } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useSearchParams } from "react-router-dom"
import { ChevronDown, CircleAlert, CircleCheck, LoaderCircle, Mail, RefreshCw, X } from "lucide-react"
import { apiGet, apiSend } from "@/lib/api"
import { cn } from "@/lib/utils"

// Shapes of backend/app/api/email_intake.py
type MailFile = { filename: string; result: "taken" | "skipped"; reason: string | null; can_take?: boolean }
type MailLog = {
    id: string
    mailbox?: string | null
    sender: string | null
    subject: string | null
    received_at: string | null
    status: "taken" | "not_taken" | "no_files" | "ignored" | "failed"
    reason: string | null
    files: MailFile[]
}
type Mailbox = {
    id: string
    source: "app" | "env"
    address: string
    server: string | null
    folder: string
    last_checked_at: string | null
    last_error: string | null
    connected_at: string | null
}
type IntakeStatus = {
    configured: boolean
    source: "app" | "env" | null
    server: string | null
    connected_at: string | null
    mailboxes?: Mailbox[]
    max_mailboxes?: number
    mailbox: string | null
    folder: string
    poll_minutes: number
    poll_choices?: number[]
    enabled: boolean
    allowed_senders: string[]
    include_documents: boolean
    last_checked_at: string | null
    last_error: string | null
    recent: MailLog[]
    new_files?: number
    label_created?: boolean
}

function ago(iso: string | null): string {
    if (!iso) return "never"
    const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000)
    if (mins < 1) return "just now"
    if (mins < 60) return `${mins} min ago`
    return new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })
}

/** "Timesheets By Email" on Bill from Timesheets: on/off, allowed senders,
 *  "Check now" and what happened to recent emails. */
export function EmailIntakeCard({ businessId }: { businessId: string }) {
    const queryClient = useQueryClient()
    const base = `/api/businesses/${businessId}/email-intake`
    const [open, setOpen] = useState(false)
    const [draft, setDraft] = useState("")
    const [error, setError] = useState<string | null>(null)
    const [note, setNote] = useState<string | null>(null)
    const [form, setForm] = useState<{ email: string; password: string; folder: string; server: string } | null>(null)
    const [guideOpen, setGuideOpen] = useState(false)
    const sectionRef = useRef<HTMLElement>(null)
    // ?mail=settings | connect | guide: opened from the search box
    const [params] = useSearchParams()
    const mailLink = params.get("mail")

    const q = useQuery({
        queryKey: ["email-intake", businessId],
        queryFn: () => apiGet<IntakeStatus>(base),
        refetchInterval: (query) => (query.state.data?.enabled ? 30000 : false),
    })
    const s = q.data

    useEffect(() => {
        if (!mailLink || !s) return
        setOpen(true)
        if (mailLink === "connect") setForm({ email: "", password: "", folder: "INBOX", server: "" })
        if (mailLink === "guide") setGuideOpen(true)
        const t = setTimeout(() => sectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 50)
        return () => clearTimeout(t)
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [mailLink, !!s])

    // A background check brought new files: show them in the list.
    const lastChecked = useRef<string | null>(null)
    useEffect(() => {
        if (!s?.last_checked_at) return
        if (lastChecked.current && lastChecked.current !== s.last_checked_at) {
            queryClient.invalidateQueries({ queryKey: ["billing-run-docs"] })
        }
        lastChecked.current = s.last_checked_at
    }, [s?.last_checked_at, queryClient])

    const saved = (res: IntakeStatus) => {
        setError(null)
        queryClient.setQueryData(["email-intake", businessId], res)
    }
    const save = useMutation({
        mutationFn: (body: Partial<Pick<IntakeStatus, "enabled" | "allowed_senders" | "include_documents" | "poll_minutes">>) =>
            apiSend<IntakeStatus>("PATCH", base, body),
        onSuccess: saved,
        onError: (e) => setError((e as Error).message),
    })
    const check = useMutation({
        mutationFn: () => apiSend<IntakeStatus>("POST", `${base}/check`),
        onSuccess: (res) => {
            saved(res)
            const n = res.new_files ?? 0
            setNote(n === 0 ? "No new timesheets." : `${n} new ${n === 1 ? "file" : "files"} taken from email.`)
            queryClient.invalidateQueries({ queryKey: ["billing-run-docs"] })
        },
        onError: (e) => setError((e as Error).message),
    })

    const connect = useMutation({
        mutationFn: (f: { email: string; password: string; folder: string; server: string }) =>
            apiSend<IntakeStatus>("POST", `${base}/connect`, {
                email: f.email.trim(),
                password: f.password,
                folder: f.folder.trim() || undefined,
                server: f.server.trim() || undefined,
            }),
        onSuccess: (res, vars) => {
            saved(res)
            setForm(null)
            const f = vars.folder.trim() || "INBOX"
            const who = vars.email.trim().toLowerCase()
            setNote(
                res.label_created
                    ? `Connected to ${who}. The label "${f}" didn't exist, so it was created in that mailbox. Put timesheet mails under it (or add a Gmail filter that does).`
                    : `Connected to ${who}. New mails in "${f}" are checked every ${res.poll_minutes} min.`
            )
        },
        onError: (e) => setError((e as Error).message),
    })
    const disconnect = useMutation({
        mutationFn: (m: Mailbox) => apiSend<IntakeStatus>("DELETE", `${base}/mailboxes/${m.id}`),
        onSuccess: (res, m) => {
            saved(res)
            setNote(`${m.address} disconnected. Its saved password was deleted.`)
        },
        onError: (e) => setError((e as Error).message),
    })

    const take = useMutation({
        mutationFn: (t: { id: string; index: number; filename: string }) =>
            apiSend<IntakeStatus>("POST", `${base}/messages/${t.id}/files/${t.index}/take`),
        onSuccess: (res, t) => {
            saved(res)
            setNote(`${t.filename} was taken: it is on its way to the list below.`)
            queryClient.invalidateQueries({ queryKey: ["billing-run-docs"] })
        },
        onError: (e) => setError((e as Error).message),
    })

    if (q.isError)
        return (
            <section className="mt-6 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
                Couldn't load "Timesheets By Email": {(q.error as Error).message}
            </section>
        )
    if (q.isLoading || !s) return <section className="mt-6 h-16 animate-pulse rounded-lg bg-slate-100" />

    const mailboxes = s.mailboxes ?? []
    const appBoxes = mailboxes.filter((m) => m.source === "app")
    const canAdd = appBoxes.length < (s.max_mailboxes ?? 10)
    // Empty form = add a mailbox; with a mailbox = change its password / folder.
    const openForm = (m?: Mailbox) => {
        setError(null)
        setOpen(true)
        setForm({
            email: m?.source === "app" ? m.address : m?.source === "env" ? m.address : "",
            password: "",
            folder: m?.source === "app" ? m.folder : "INBOX",
            server: m?.source === "app" && m.server ? m.server : "",
        })
    }
    const summary =
        mailboxes.length > 1
            ? `Reads ${mailboxes.length} mailboxes every ${s.poll_minutes} min · checked ${ago(s.last_checked_at)}`
            : `Reads the "${s.folder}" folder of ${s.mailbox} every ${s.poll_minutes} min · checked ${ago(s.last_checked_at)}`
    const knownProvider = (email: string) =>
        /@(gmail|googlemail|yahoo|ymail|zoho|zohomail|icloud|me|mac|aol|gmx|rediffmail)\./i.test(email) || !email.includes("@")

    const senders = s.allowed_senders
    function addSender(e: FormEvent) {
        e.preventDefault()
        const v = draft.trim()
        if (!v) return
        if (senders.some((x) => x === v.toLowerCase() || x === `@${v.toLowerCase().replace(/^@/, "")}`)) return setDraft("")
        save.mutate({ allowed_senders: [...senders, v] }, { onSuccess: () => setDraft("") })
    }

    return (
        <section ref={sectionRef} className="mt-6 scroll-mt-20 rounded-lg border border-slate-200 bg-white">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
                <div className="flex min-w-0 flex-1 basis-full items-start gap-3 sm:basis-0">
                    <Mail className="mt-0.5 size-5 shrink-0 text-blue-700" />
                    <div className="min-w-0">
                    <p className="font-semibold text-slate-900">Timesheets By Email</p>
                    <p className="text-sm text-slate-600 sm:truncate">
                        {!s.configured
                            ? "Connect the mailbox where timesheets arrive."
                            : s.enabled
                              ? summary
                              : `Off · ${mailboxes.length > 1 ? `${mailboxes.length} mailboxes` : `mailbox ${s.mailbox}`}`}
                    </p>
                    </div>
                </div>
                {s.enabled && (
                    <button
                        type="button"
                        onClick={() => {
                            setNote(null)
                            check.mutate()
                        }}
                        disabled={check.isPending}
                        className="inline-flex items-center gap-1 text-sm font-semibold text-blue-700 hover:underline disabled:opacity-60"
                    >
                        {check.isPending ? <LoaderCircle className="size-3.5 animate-spin" /> : <RefreshCw className="size-3.5" />} Check now
                    </button>
                )}
                {!s.configured && !form && (
                    <button
                        type="button"
                        onClick={() => openForm()}
                        className="rounded-full bg-blue-700 px-4 py-1.5 text-sm font-semibold text-white hover:bg-blue-800"
                    >
                        Connect Mailbox
                    </button>
                )}
                {s.configured && (
                <button
                    type="button"
                    role="switch"
                    aria-checked={s.enabled}
                    aria-label="Timesheets By Email"
                    disabled={!s.configured || save.isPending}
                    onClick={() => save.mutate({ enabled: !s.enabled })}
                    className={cn(
                        "relative inline-flex h-7 w-12 shrink-0 items-center rounded-full transition-colors disabled:opacity-50",
                        s.enabled ? "bg-blue-700" : "bg-slate-300"
                    )}
                >
                    <span className={cn("inline-block size-5 rounded-full bg-white shadow transition-transform", s.enabled ? "translate-x-6" : "translate-x-1")} />
                </button>
                )}
                <button
                    type="button"
                    onClick={() => {
                        if (open) setForm(null) // closing Settings also closes the connect form
                        setOpen(!open)
                    }}
                    aria-expanded={open}
                    className="inline-flex items-center gap-1 text-sm font-semibold text-slate-700 hover:underline"
                >
                    Settings <ChevronDown className={cn("size-4 transition-transform", open && "rotate-180")} />
                </button>
            </div>

            {(error || s.last_error || note) && (
                <div className="border-t border-slate-100 px-4 py-2 text-sm">
                    {error && <p className="text-red-700">{error}</p>}
                    {!error && s.last_error && (
                        <p className="flex items-start gap-1.5 text-red-700">
                            <CircleAlert className="mt-0.5 size-4 shrink-0" /> {s.last_error}
                        </p>
                    )}
                    {note && !error && <p className="text-slate-700">{note}</p>}
                </div>
            )}

            {open && (
                // Shown whenever Settings is open; closes with it.
                <div className="border-t border-slate-100 px-4 pt-3 text-sm">
                    <details
                        open={guideOpen}
                        onToggle={(e) => setGuideOpen((e.currentTarget as HTMLDetailsElement).open)}
                        className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-slate-700"
                    >
                        <summary className="cursor-pointer font-semibold text-blue-700">Guide To Create An App Password</summary>
                        <div className="mt-2 flex flex-col gap-3">
                            <div>
                                <p className="font-semibold text-slate-900">Gmail</p>
                                <ol className="mt-1 list-decimal space-y-1 pl-5">
                                    <li>
                                        Open{" "}
                                        <a href="https://myaccount.google.com/security" target="_blank" rel="noreferrer" className="font-semibold text-blue-700 hover:underline">
                                            myaccount.google.com/security
                                        </a>{" "}
                                        signed in to the Gmail you want to connect. (On a phone: Gmail app → your photo → Manage your Google Account →
                                        Security.)
                                    </li>
                                    <li>
                                        Under "How you sign in to Google", open <span className="font-semibold">2-Step Verification</span> and turn it on (add
                                        your phone number). Skip this if it's already on.
                                    </li>
                                    <li>
                                        Open{" "}
                                        <a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noreferrer" className="font-semibold text-blue-700 hover:underline">
                                            myaccount.google.com/apppasswords
                                        </a>{" "}
                                        (or type "App passwords" in the search bar at the top of your Google Account). Google may ask for your password again.
                                    </li>
                                    <li>
                                        Type a name, e.g. <span className="font-semibold">Invoice App</span>, and click <span className="font-semibold">Create</span>.
                                    </li>
                                    <li>
                                        Copy the 16-letter password shown (spaces don't matter) and paste it in the <span className="font-semibold">App Password</span>{" "}
                                        box here. Google shows it only once, so if you lose it just create a new one.
                                    </li>
                                </ol>
                                <p className="mt-1 text-xs text-slate-500">
                                    "App passwords" not showing? 2-Step Verification is still off, or it's a work / school account where the admin has turned app
                                    passwords off.
                                </p>
                            </div>
                            <div>
                                <p className="font-semibold text-slate-900">Yahoo</p>
                                <p>
                                    Account Info → Account Security → <span className="font-semibold">Generate app password</span> → type a name → Generate → copy
                                    it here.
                                </p>
                            </div>
                            <div>
                                <p className="font-semibold text-slate-900">Zoho Mail</p>
                                <p>
                                    accounts.zoho.com → Security → <span className="font-semibold">App Passwords</span> → Generate New Password → copy it here.
                                    Also check IMAP Access is on in Zoho Mail settings → Mail Accounts.
                                </p>
                            </div>
                        </div>
                    </details>
                </div>
            )}

            {open && form && (
                <form
                    onSubmit={(e) => {
                        e.preventDefault()
                        setError(null)
                        connect.mutate(form)
                    }}
                    className="flex flex-col gap-3 border-t border-slate-100 px-4 py-4 text-sm"
                    autoComplete="off"
                >
                    <p className="font-semibold text-slate-900">
                        {appBoxes.some((m) => m.address === form.email.trim().toLowerCase()) ? `Change ${form.email}` : "Connect A Mailbox"}
                    </p>
                    <p className="text-slate-600">
                        Use an <span className="font-semibold">app password</span>, not your normal password. For Gmail: turn on 2-Step Verification, then
                        create one at{" "}
                        <a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noreferrer" className="font-semibold text-blue-700 hover:underline">
                            myaccount.google.com/apppasswords
                        </a>
                        . It's saved encrypted and never shown again.
                    </p>
                    <div className="grid gap-3 sm:grid-cols-2">
                        <label className="flex flex-col gap-1">
                            <span className="font-medium text-slate-800">Email Address</span>
                            <input
                                type="email"
                                required
                                value={form.email}
                                onChange={(e) => setForm({ ...form, email: e.target.value })}
                                placeholder="timesheets@gmail.com"
                                className="h-9 rounded-md border border-slate-300 px-2"
                            />
                        </label>
                        <label className="flex flex-col gap-1">
                            <span className="font-medium text-slate-800">App Password</span>
                            <input
                                type="password"
                                required
                                autoComplete="new-password"
                                value={form.password}
                                onChange={(e) => setForm({ ...form, password: e.target.value })}
                                placeholder="abcd efgh ijkl mnop"
                                className="h-9 rounded-md border border-slate-300 px-2"
                            />
                        </label>
                        <label className="flex flex-col gap-1">
                            <span className="font-medium text-slate-800">Folder To Read</span>
                            <input
                                value={form.folder}
                                onChange={(e) => setForm({ ...form, folder: e.target.value })}
                                placeholder="INBOX"
                                className="h-9 rounded-md border border-slate-300 px-2"
                            />
                            <span className="text-xs text-slate-500">
                                INBOX: the whole inbox, only attachments that look like timesheets are taken. Or a Gmail label, e.g. Timesheets.
                            </span>
                        </label>
                        {!knownProvider(form.email) && (
                            <label className="flex flex-col gap-1">
                                <span className="font-medium text-slate-800">Mail server (IMAP)</span>
                                <input
                                    value={form.server}
                                    onChange={(e) => setForm({ ...form, server: e.target.value })}
                                    placeholder="imap.gmail.com for Google Workspace"
                                    className="h-9 rounded-md border border-slate-300 px-2"
                                />
                            </label>
                        )}
                    </div>
                    <div className="flex flex-wrap items-center gap-3">
                        <button
                            type="submit"
                            disabled={connect.isPending}
                            className="inline-flex items-center gap-1.5 rounded-full bg-blue-700 px-4 py-1.5 font-semibold text-white hover:bg-blue-800 disabled:bg-slate-300"
                        >
                            {connect.isPending && <LoaderCircle className="size-4 animate-spin" />}
                            {connect.isPending ? "Checking the login…" : "Connect"}
                        </button>
                        <button type="button" onClick={() => setForm(null)} className="font-semibold text-slate-600 hover:underline">
                            Cancel
                        </button>
                    </div>
                </form>
            )}

            {open && (
                <div className="flex flex-col gap-5 border-t border-slate-100 px-4 py-4 text-sm">
                    <div>
                        <p className="font-semibold text-slate-900">Mailboxes</p>
                        <p className="text-slate-600">Timesheets are taken from every mailbox here.</p>
                        {mailboxes.length === 0 ? (
                            <p className="mt-1 text-slate-700">None yet.</p>
                        ) : (
                            <ul className="mt-2 divide-y divide-slate-100 rounded-md border border-slate-200">
                                {mailboxes.map((m) => (
                                    <li key={m.id} className="flex flex-col gap-0.5 px-3 py-2">
                                        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                                            <span className="font-medium break-all text-slate-900">{m.address}</span>
                                            <span className="text-slate-500">
                                                {m.server} · folder "{m.folder}"
                                                {m.source === "env" ? " · set in the backend .env" : ""}
                                            </span>
                                            <span className="ml-auto flex gap-3">
                                                <button type="button" onClick={() => openForm(m)} className="font-semibold text-blue-700 hover:underline">
                                                    {m.source === "env" ? "Connect Here Instead" : "Change"}
                                                </button>
                                                {m.source === "app" && (
                                                    <button
                                                        type="button"
                                                        disabled={disconnect.isPending}
                                                        onClick={() => {
                                                            if (
                                                                window.confirm(
                                                                    `Disconnect ${m.address}? Its saved app password is deleted and its mails are no longer read.`
                                                                )
                                                            )
                                                                disconnect.mutate(m)
                                                        }}
                                                        className="font-semibold text-red-700 hover:underline"
                                                    >
                                                        Disconnect
                                                    </button>
                                                )}
                                            </span>
                                        </div>
                                        {m.last_error ? (
                                            <p className="flex items-start gap-1.5 text-red-700">
                                                <CircleAlert className="mt-0.5 size-4 shrink-0" /> {m.last_error}
                                            </p>
                                        ) : (
                                            m.source === "app" && <p className="text-xs text-slate-500">Checked {ago(m.last_checked_at)}</p>
                                        )}
                                    </li>
                                ))}
                            </ul>
                        )}
                        {canAdd ? (
                            <button
                                type="button"
                                onClick={() => openForm()}
                                className="mt-2 inline-flex items-center gap-1 font-semibold text-blue-700 hover:underline"
                            >
                                + Add Mailbox
                            </button>
                        ) : (
                            <p className="mt-2 text-slate-500">You can connect up to {s.max_mailboxes} mailboxes.</p>
                        )}
                    </div>

                    <label className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-slate-900">Check for new mail every</span>
                        <select
                            value={s.poll_minutes}
                            disabled={save.isPending}
                            onChange={(e) => save.mutate({ poll_minutes: Number(e.target.value) })}
                            className="h-8 rounded-md border border-slate-300 bg-white px-2"
                        >
                            {(s.poll_choices ?? [1, 3, 5, 10, 15, 30]).map((m) => (
                                <option key={m} value={m}>
                                    {m} {m === 1 ? "minute" : "minutes"}
                                </option>
                            ))}
                        </select>
                        <span className="text-slate-500">"Check now" reads it straight away.</span>
                    </label>

                    <div>
                        <p className="font-semibold text-slate-900">Allowed Senders</p>
                        <p className="text-slate-600">
                            {senders.length === 0
                                ? "Empty: emails from anyone are read (only timesheets are taken). Add addresses or domains to read only theirs."
                                : "Only emails from these are read. Use a full address, or a domain like client.com for anyone there."}
                        </p>
                        <div className="mt-2 flex flex-wrap items-center gap-2">
                            {senders.map((x) => (
                                <span key={x} className="inline-flex items-center gap-1 rounded-full bg-slate-100 py-1 pr-1.5 pl-3 text-slate-800">
                                    {x.startsWith("@") ? `anyone ${x}` : x}
                                    <button
                                        type="button"
                                        aria-label={`Remove ${x}`}
                                        onClick={() => save.mutate({ allowed_senders: senders.filter((y) => y !== x) })}
                                        className="rounded-full p-0.5 text-slate-500 hover:bg-slate-200 hover:text-slate-800"
                                    >
                                        <X className="size-3.5" />
                                    </button>
                                </span>
                            ))}
                            <form onSubmit={addSender} className="flex items-center gap-1">
                                <input
                                    value={draft}
                                    onChange={(e) => setDraft(e.target.value)}
                                    placeholder="name@client.com or client.com"
                                    aria-label="Add An Allowed Sender"
                                    maxLength={320}
                                    className="h-8 w-60 max-w-full rounded-md border border-slate-300 px-2"
                                />
                                <button type="submit" className="h-8 rounded-md bg-slate-800 px-3 font-semibold text-white hover:bg-slate-900">
                                    Add
                                </button>
                            </form>
                        </div>
                    </div>

                    <label className="flex cursor-pointer items-start gap-2">
                        <input
                            type="checkbox"
                            checked={s.include_documents}
                            onChange={(e) => save.mutate({ include_documents: e.target.checked })}
                            className="mt-0.5 size-4"
                        />
                        <span>
                            <span className="font-semibold text-slate-900">Also take MSA / SOW / PO</span>
                            <span className="block text-slate-600">They're filed on the Documents page. Off: only timesheets are taken.</span>
                        </span>
                    </label>

                    <div>
                        <p className="font-semibold text-slate-900">Recent Emails</p>
                        <p className="text-slate-600">
                            A file that didn't look like a timesheet stays listed for 15 days: use "Take This File" if it was one.
                        </p>
                        {s.recent.length === 0 ? (
                            <p className="text-slate-600">None yet.</p>
                        ) : (
                            <ul className="mt-2 divide-y divide-slate-100 rounded-md border border-slate-200">
                                {s.recent.map((m) => (
                                    <li key={m.id} className="px-3 py-2">
                                        <div className="flex flex-wrap items-baseline gap-x-2">
                                            <span className="font-medium text-slate-900">{m.sender || "Unknown sender"}</span>
                                            {m.mailbox && mailboxes.length > 1 && <span className="text-xs text-slate-500">to {m.mailbox}</span>}
                                            <span className="min-w-0 flex-1 truncate text-slate-600">{m.subject}</span>
                                            <span className="text-xs text-slate-500">{ago(m.received_at)}</span>
                                        </div>
                                        {m.reason && <p className="text-amber-800">{m.reason}</p>}
                                        {m.files.length > 0 && (
                                            <ul className="mt-1 flex flex-col gap-0.5">
                                                {m.files.map((f, i) => (
                                                    <li key={`${m.id}-${i}`} className="flex items-start gap-1.5">
                                                        {f.result === "taken" ? (
                                                            <CircleCheck className="mt-0.5 size-3.5 shrink-0 text-green-700" />
                                                        ) : (
                                                            <X className="mt-0.5 size-3.5 shrink-0 text-slate-400" />
                                                        )}
                                                        <span className="min-w-0 break-words">
                                                            <span className="text-slate-800">{f.filename}</span>
                                                            {f.reason && <span className="text-slate-500"> · {f.reason}</span>}
                                                            {f.can_take && (
                                                                <button
                                                                    type="button"
                                                                    disabled={take.isPending}
                                                                    onClick={() => take.mutate({ id: m.id, index: i, filename: f.filename })}
                                                                    className="ml-2 font-semibold text-blue-700 hover:underline disabled:opacity-60"
                                                                >
                                                                    Take This File
                                                                </button>
                                                            )}
                                                        </span>
                                                    </li>
                                                ))}
                                            </ul>
                                        )}
                                    </li>
                                ))}
                            </ul>
                        )}
                    </div>
                </div>
            )}
        </section>
    )
}
