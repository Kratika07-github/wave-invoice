import { useEffect, useRef, useState, type ComponentType, type ReactNode } from "react"
import { useLocation, useNavigate } from "react-router-dom"
import {
    Archive,
    ArrowRight,
    ArrowUp,
    BookOpen,
    Bot,
    ChartColumn,
    ChevronRight,
    CircleAlert,
    CircleCheck,
    Clock,
    FileText,
    Mail,
    RotateCcw,
    Settings,
    Sparkles,
    Wallet,
    X,
} from "lucide-react"
import { apiDownload, apiSend, getToken } from "@/lib/api"
import { queryClient } from "@/lib/query-client"
import { AssistantAvatar, AssistantHi, AssistantStanding } from "@/components/assistant/AssistantPerson"
import { useAuth } from "@/lib/auth-context"
import { useBusiness } from "@/lib/business-context"
import { cn } from "@/lib/utils"

// Shapes of backend/app/api/assistant.py
type AskSpec = { intent: string; slots: Record<string, unknown> }
// style: Confirm ("primary", or "danger" for Reject) / Cancel ("quiet") of an action preview
// download: a file from the app's API (e.g. an invoice PDF), path relative to the business
type ReplyButton = {
    label: string
    ask?: AskSpec
    href?: string
    download?: { path: string; filename: string }
    style?: "primary" | "danger" | "quiet"
}
type Tone = "red" | "amber" | "green" | "blue" | "gray"
type ReplyItem = { title: string; subtitle: string; right: string; href: string | null; tag?: { text: string; tone: Tone } | null }
type Guide = { title: string; icon: string; ask: AskSpec }
type GuideGroup = { group: string; items: Guide[] }
// changed: an action was done from chat, so the app's pages reload their data
type Reply = { text: string; items: ReplyItem[]; buttons: ReplyButton[]; guides?: GuideGroup[]; changed?: boolean }
type AskResult = { reply: Reply; state: Record<string, unknown>; intent: string | null; level: number }

// settled: its Confirm / Cancel was answered (the buttons switch off)
type Message = { id: number; from: "user" | "bot"; text: string; reply?: Reply; error?: boolean; welcome?: boolean; settled?: boolean }

const ACTION_ANSWERS = ["action_confirm", "action_cancel"]

function isActionButton(b: ReplyButton) {
    return !!b.ask && ACTION_ANSWERS.includes(b.ask.intent)
}

// Skip / Cancel of a form question (add customer): only the latest question's buttons work
function isFormButton(b: ReplyButton) {
    return !!b.ask && (b.ask.intent === "form_skip" || b.ask.intent === "form_cancel")
}

let nextId = 1

const WELCOME: AskSpec = { intent: "small_talk", slots: {} }
const HELP_INDEX: AskSpec = { intent: "help", slots: {} }

const TONE: Record<Tone, string> = {
    red: "bg-red-50 text-red-700",
    amber: "bg-amber-50 text-amber-700",
    green: "bg-emerald-50 text-emerald-700",
    blue: "bg-blue-50 text-blue-700",
    gray: "bg-slate-100 text-slate-600",
}

/** Icon + colours for the quick-action tiles on the welcome screen. */
const TILE: Record<string, { icon: IconType; cls: string }> = {
    overdue_invoices: { icon: CircleAlert, cls: "bg-red-50 text-red-600" },
    approval_pending: { icon: CircleCheck, cls: "bg-blue-50 text-blue-600" },
    month_summary: { icon: ChartColumn, cls: "bg-emerald-50 text-emerald-600" },
    timesheets_missing: { icon: Clock, cls: "bg-amber-50 text-amber-600" },
    receivables: { icon: Wallet, cls: "bg-violet-50 text-violet-600" },
    email_intake: { icon: Mail, cls: "bg-sky-50 text-sky-600" },
}

type IconType = ComponentType<{ className?: string }>

/** Icons for the Guides list (names come from the server). */
const GUIDE_ICON: Record<string, IconType> = {
    file: FileText,
    check: CircleCheck,
    x: X,
    bot: Bot,
    wallet: Wallet,
    archive: Archive,
    mail: Mail,
    settings: Settings,
}

/** One colour per group in the Guides list, in order. */
const GROUP_CLS = ["bg-blue-50 text-blue-600", "bg-emerald-50 text-emerald-600", "bg-amber-50 text-amber-600", "bg-violet-50 text-violet-600"]

/** "this month's billing" -> "This Month's Billing". Words with their own capitals (eBay, INV-0004) stay as they are. */
function titleCase(s: string) {
    return s
        .split(" ")
        .map((w) => (w && w === w.toLowerCase() ? w.charAt(0).toUpperCase() + w.slice(1) : w))
        .join(" ")
}

/** **bold** and line breaks, nothing else (replies are plain text from the server). */
function RichText({ text }: { text: string }) {
    return (
        <>
            {text.split("\n").map((line, i) => (
                <p key={i} className={cn(i > 0 && "mt-1", line.startsWith("- ") || line.startsWith("• ") ? "pl-2" : "")}>
                    {line.split(/(\*\*[^*]+\*\*)/g).map((part, j) =>
                        part.startsWith("**") && part.endsWith("**") ? (
                            <strong key={j} className="font-semibold text-slate-900">
                                {part.slice(2, -2)}
                            </strong>
                        ) : (
                            <span key={j}>{part}</span>
                        )
                    )}
                </p>
            ))}
        </>
    )
}

function Avatar({ size = "sm" }: { size?: "sm" | "lg" }) {
    return <AssistantAvatar size={size === "lg" ? 40 : 28} />
}

// The greeting: once after every sign-in, ~2 s after the app opens, the
// assistant leans in from the right edge of the screen, waves, blinks and says
// "Hi there! How can I help you today?". A few seconds later he slides back out
// and the chat rises open by itself. × on the greeting = he just leaves (no chat).
// A page refresh in the same sign-in doesn't show it again.
const GREET_SEEN = "asst-greeted"
const GREET_DELAY = 2000
const GREET_SHOW = 3500 // how long "Hi …" stays before the chat opens itself
const WALK_FOR = 750 // matches .asst-lean-in (he leans in from the right edge)
const HOP_FOR = 500 // matches .asst-lean-out
// Opening/closing: the button turns into a small speech bubble (the round
// chat-bubble shape) that grows into the chat window, and back.
const MORPH_OPEN = 900 // matches .asst-morph-open
const MORPH_CLOSE = 450 // matches .asst-morph-close
type GreetPhase = "walk" | "wave" | "hop" | null

function calmMotion() {
    return typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
}

/** The bubble-shape opening is for wider screens; on phones the chat is full screen. */
function canMorph() {
    return !calmMotion() && typeof window !== "undefined" && !!window.matchMedia?.("(min-width: 640px)").matches
}

/** The speech-bubble tail at the bottom-right, pointing at the Ask SmartInvoice button. */
function BubbleTail({ className }: { className?: string }) {
    return (
        <svg viewBox="0 0 34 24" aria-hidden="true" className={cn("absolute right-[8%] -bottom-[21px] h-6 w-[34px] overflow-visible", className)}>
            <path d="M0 -3 L24 -3 Q25 13 34 23 Q14 19 0 -3 Z" fill="#fff" />
            <path d="M24 0.5 Q25 13 34 23 Q14 19 1 0.5" fill="none" stroke="currentColor" strokeWidth="1" />
        </svg>
    )
}

/** Something that changes with every sign-in (the end of the login token). */
function signInKey() {
    return (getToken() ?? "").slice(-16)
}

function greetAllowed() {
    try {
        return localStorage.getItem(GREET_SEEN) !== signInKey()
    } catch {
        return true
    }
}

function markGreeted() {
    try {
        localStorage.setItem(GREET_SEEN, signInKey())
    } catch {
        // blocked storage: the bubble may simply show again after a refresh
    }
}

/** The in-app assistant: a button in the corner that opens a chat. Read-only answers from the app's data. */
export function ChatWidget() {
    const { business } = useBusiness()
    const { user } = useAuth()
    const navigate = useNavigate()
    const [open, setOpen] = useState(false)
    useEffect(() => {
        const show = () => setOpen(true) // "chatbot" / "assistant" in the search box
        window.addEventListener("open-assistant", show)
        return () => window.removeEventListener("open-assistant", show)
    }, [])
    const [messages, setMessages] = useState<Message[]>([])
    const [state, setState] = useState<Record<string, unknown>>({})
    const location = useLocation()
    const [input, setInput] = useState("")
    const [busy, setBusy] = useState(false)
    const [greet, setGreet] = useState<GreetPhase>(null)
    const [opening, setOpening] = useState(false)
    const [closing, setClosing] = useState(false)
    const [morphClosing, setMorphClosing] = useState(false)
    const listRef = useRef<HTMLDivElement>(null)
    const inputRef = useRef<HTMLInputElement>(null)
    const businessId = business?.id
    const rawFirst = user?.full_name?.trim().split(/\s+/)[0] || ""
    const first = /^(your|my|name|user|test)$/i.test(rawFirst) ? "" : rawFirst  // a placeholder, not a real name
    const firstName = first.charAt(0).toUpperCase() + first.slice(1)

    // A different business (or signing out) starts a fresh chat.
    useEffect(() => {
        setMessages([])
        setState({})
    }, [businessId])

    // The latest greet phase and openChat, for the timers below.
    const greetRef = useRef<GreetPhase>(null)
    greetRef.current = greet
    const openRef = useRef<() => void>(() => {})

    // Say hi a moment after the app opens, then open the chat by itself.
    useEffect(() => {
        if (!businessId || !greetAllowed()) return
        const walk = calmMotion() ? 0 : WALK_FOR
        const timers = [
            setTimeout(() => {
                setGreet("walk")
                markGreeted()
            }, GREET_DELAY),
            setTimeout(() => setGreet((g) => (g === "walk" ? "wave" : g)), GREET_DELAY + walk),
            setTimeout(() => {
                if (greetRef.current !== "wave") return // closed with × or opened already
                leaveGreeting()
                timers.push(setTimeout(() => openRef.current(), HOP_FOR))
            }, GREET_DELAY + walk + GREET_SHOW),
        ]
        return () => timers.forEach(clearTimeout)
    }, [businessId])

    useEffect(() => {
        listRef.current?.scrollTo({ top: listRef.current.scrollHeight, behavior: "smooth" })
    }, [messages, busy])

    async function send(body: { message?: string; ask?: AskSpec }, shown?: string, keepState = state, welcome = false) {
        if (!businessId || busy) return
        if (shown) setMessages((m) => [...m, { id: nextId++, from: "user", text: shown }])
        setBusy(true)
        try {
            const res = await apiSend<AskResult>("POST", `/api/businesses/${businessId}/assistant/ask`, {
                ...body,
                state: keepState,
                page: location.pathname, // the open page: "isko approve karo" on an invoice's page means that invoice
            })
            setState(res.state ?? {})
            const answered = !!res.intent && ACTION_ANSWERS.includes(res.intent) // a preview was confirmed / cancelled
            setMessages((m) => [
                ...m.map((x) =>
                    x.reply?.buttons.some(isFormButton) || (answered && x.reply?.buttons.some(isActionButton)) ? { ...x, settled: true } : x
                ),
                { id: nextId++, from: "bot", text: res.reply.text, reply: res.reply, welcome },
            ])
            if (res.reply.changed) {
                try {
                    void queryClient.invalidateQueries() // pages show what was just done
                } catch {
                    // a page refresh shows it anyway; never turn a done action into an error message
                }
            }
        } catch {
            setMessages((m) => [
                ...m,
                { id: nextId++, from: "bot", text: "Sorry, I couldn't reach the server. Try again in a moment.", error: true },
            ])
        } finally {
            setBusy(false)
            inputRef.current?.focus()
        }
    }

    function openChat() {
        if (opening || open) return
        setGreet(null)
        setClosing(false)
        setMorphClosing(false)
        if (messages.length === 0) void send({ ask: WELCOME }, undefined, {}, true)
        const show = () => {
            setOpening(false)
            setOpen(true)
            setTimeout(() => inputRef.current?.focus(), 50)
        }
        if (!canMorph()) return show()
        setOpening(true) // the button becomes a small speech bubble that grows into the chat
        setTimeout(show, MORPH_OPEN)
    }
    openRef.current = openChat

    function closeChat() {
        if (!canMorph()) {
            setClosing(true)
            setTimeout(() => {
                setOpen(false)
                setClosing(false)
            }, 220)
            return
        }
        setOpen(false)
        setMorphClosing(true) // the chat shrinks back into a small bubble, then into the button
        setTimeout(() => setMorphClosing(false), MORPH_CLOSE)
    }

    /** The doll hops back into the button (if he's out). */
    function leaveGreeting() {
        setGreet((g) => (g === "walk" || g === "wave" ? "hop" : g))
        setTimeout(() => setGreet((g) => (g === "hop" ? null : g)), HOP_FOR + 50)
    }

    function closeGreeting() {
        leaveGreeting()
    }

    function newChat() {
        setMessages([])
        setState({})
        void send({ ask: WELCOME }, undefined, {}, true)
    }

    function submit() {
        const q = input.trim()
        if (!q) return
        setInput("")
        void send({ message: q }, q)
    }

    function onButton(b: ReplyButton) {
        if (b.download && businessId) {
            apiDownload(`/api/businesses/${businessId}${b.download.path}`, undefined, b.download.filename).catch(() =>
                setMessages((m) => [
                    ...m,
                    { id: nextId++, from: "bot", text: "Sorry, I couldn't download that file. Try again in a moment.", error: true },
                ])
            )
            return
        }
        if (b.href) {
            navigate(b.href)
            return
        }
        if (b.ask) void send({ ask: b.ask }, titleCase(b.label))
    }

    if (!businessId) return null

    return (
        <div className="print:hidden">
            {!open && !opening && greet && (
                <div
                    aria-hidden="true"
                    className={cn(
                        "pointer-events-none fixed right-[-34px] bottom-[92px] z-[39] h-[195px] w-[200px]",
                        greet === "hop" ? "asst-lean-out" : "asst-lean-in"
                    )}
                >
                    <AssistantStanding waving={greet === "wave"} className="size-full" />
                </div>
            )}

            {!open && !opening && (greet === "wave" || greet === "hop") && (
                <div
                    role="status"
                    className={cn(
                        "fixed right-5 bottom-[300px] z-40 w-[240px] rounded-[18px] rounded-br-[6px] border border-slate-200 bg-white shadow-[0_18px_40px_-14px_rgba(15,23,42,0.35)] sm:right-[176px] sm:bottom-[228px]",
                        greet === "hop" ? "asst-fade-out pointer-events-none" : "asst-bubble-pop"
                    )}
                >
                    <button type="button" onClick={openChat} className="block w-full px-4 py-3 pr-10 text-left text-[14px] text-slate-700">
                        <span className="block text-base font-bold text-slate-900">Hi there! 👋</span>
                        How can I help you today?
                    </button>
                    <button
                        type="button"
                        onClick={closeGreeting}
                        aria-label="Close Greeting"
                        title="Close"
                        className="absolute top-2.5 right-2.5 rounded-md p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-700"
                    >
                        <X className="size-4" />
                    </button>
                </div>
            )}

            {!open && !opening && !morphClosing && (
                <button
                    type="button"
                    onClick={openChat}
                    aria-label="Open Assistant"
                    className={cn(
                        "asst-fab group fixed right-5 bottom-5 z-40 size-[60px] rounded-full focus-visible:outline-3 focus-visible:outline-offset-4 focus-visible:outline-blue-300",
                        greet === "hop" && "asst-nudge"
                    )}
                >
                    {/* a colour ring that keeps turning around his face */}
                    <span aria-hidden="true" className="asst-fab-ring absolute inset-0 rounded-full" />
                    <AssistantAvatar size={52} className="absolute top-1 left-1 ring-2 ring-white" />
                    <span
                        aria-hidden="true"
                        className="pointer-events-none absolute top-1/2 right-[calc(100%+12px)] -translate-y-1/2 rounded-lg bg-slate-900 px-2.5 py-1 text-xs font-semibold whitespace-nowrap text-white opacity-0 transition group-hover:opacity-100 group-focus-visible:opacity-100"
                    >
                        Ask SmartInvoice
                    </span>
                </button>
            )}

            {(opening || morphClosing) && (
                <div
                    aria-hidden="true"
                    className={cn(
                        "fixed right-5 bottom-[38px] z-40 border-[2.5px] bg-white shadow-[0_24px_60px_-12px_rgba(15,23,42,0.3)]",
                        opening ? "asst-morph-open" : "asst-morph-close"
                    )}
                >
                    <BubbleTail className="asst-morph-tail" />
                </div>
            )}

            {open && (
                <div
                    className={cn(
                        "fixed right-0 bottom-0 z-40 w-full sm:right-5 sm:bottom-[38px] sm:w-[400px]",
                        closing ? "asst-bubble-close" : canMorph() ? "asst-panel-in" : "asst-bubble-open"
                    )}
                >
                    <section
                        aria-label="Assistant"
                        className="flex h-[min(640px,100dvh)] w-full flex-col overflow-hidden bg-white shadow-[0_24px_60px_-12px_rgba(15,23,42,0.3)] ring-1 ring-slate-900/5 sm:h-[min(640px,calc(100dvh-58px))] sm:rounded-[24px] sm:rounded-br-[6px]"
                    >
                        <header className="flex items-center gap-3 border-b border-slate-100 px-4 py-3">
                            <Avatar size="lg" />
                            <div className="min-w-0 flex-1">
                                <p className="font-semibold text-slate-900">SmartInvoice Assistant</p>
                                <p className="flex items-center gap-1.5 text-xs text-slate-500">
                                    <span className="size-1.5 rounded-full bg-emerald-500" /> Ready To Help
                                </p>
                            </div>
                            <button
                                type="button"
                                onClick={() => void send({ ask: HELP_INDEX }, "Guides")}
                                disabled={busy}
                                title="How-To Guides"
                                className="flex items-center gap-1.5 rounded-lg bg-blue-50 px-2.5 py-1.5 text-xs font-semibold text-blue-700 hover:bg-blue-100 disabled:opacity-50"
                            >
                                <BookOpen className="size-3.5" /> Guides
                            </button>
                            <button
                                type="button"
                                onClick={newChat}
                                title="New Chat"
                                aria-label="New Chat"
                                className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-700"
                            >
                                <RotateCcw className="size-4" />
                            </button>
                            <button
                                type="button"
                                onClick={closeChat}
                                title="Close"
                                aria-label="Close Assistant"
                                className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-700"
                            >
                                <X className="size-[18px]" />
                            </button>
                        </header>

                        <div ref={listRef} className="flex-1 space-y-4 overflow-y-auto px-4 py-4" aria-live="polite">
                            {messages.map((m) =>
                                m.from === "user" ? (
                                    <div key={m.id} className="asst-rise flex justify-end">
                                        <p className="max-w-[80%] rounded-[18px] rounded-br-md bg-blue-600 px-3.5 py-2 text-sm text-white">{m.text}</p>
                                    </div>
                                ) : m.welcome && m.reply ? (
                                    <Welcome
                                        key={m.id}
                                        name={firstName}
                                        reply={m.reply}
                                        disabled={busy}
                                        onButton={onButton}
                                    />
                                ) : (
                                    <BotMessage
                                        key={m.id}
                                        message={m}
                                        onButton={onButton}
                                        onGuide={(g) => void send({ ask: g.ask }, g.title)}
                                        onLink={(href) => navigate(href)}
                                        disabled={busy}
                                    />
                                )
                            )}
                            {busy && (
                                <div className="asst-rise flex items-center gap-2.5" aria-label="Looking it up">
                                    <Avatar />
                                    <span className="flex gap-1">
                                        {[0, 150, 300].map((d) => (
                                            <span
                                                key={d}
                                                className="size-1.5 animate-bounce rounded-full bg-slate-400"
                                                style={{ animationDelay: `${d}ms` }}
                                            />
                                        ))}
                                    </span>
                                </div>
                            )}
                        </div>

                        <div className="px-3.5 pt-2 pb-3">
                            <form
                                onSubmit={(e) => {
                                    e.preventDefault()
                                    submit()
                                }}
                                className="flex items-center gap-2 rounded-2xl border border-slate-300 py-1.5 pr-1.5 pl-3.5 shadow-sm focus-within:border-blue-600 focus-within:ring-4 focus-within:ring-blue-100"
                            >
                                <input
                                    ref={inputRef}
                                    value={input}
                                    onChange={(e) => setInput(e.target.value)}
                                    maxLength={500}
                                    placeholder="Ask a question…"
                                    aria-label="Your Question"
                                    className="h-9 min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-slate-400"
                                />
                                <button
                                    type="submit"
                                    disabled={busy || !input.trim()}
                                    aria-label="Send"
                                    className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-40"
                                >
                                    <ArrowUp className="size-[18px]" />
                                </button>
                            </form>
                            <p className="mt-2 text-center text-[11px] text-slate-400">Answers come from your SmartInvoice data</p>
                        </div>
                    </section>
                    <BubbleTail className="hidden text-slate-900/10 drop-shadow-[0_6px_6px_rgba(15,23,42,0.12)] sm:block" />
                </div>
            )}
        </div>
    )
}

function Welcome({
    name,
    reply,
    disabled,
    onButton,
}: {
    name: string
    reply: Reply
    disabled: boolean
    onButton: (b: ReplyButton) => void
}) {
    const tiles = reply.buttons.filter((b) => b.ask).slice(0, 4)
    return (
        <div className="px-1 pt-1">
            <div className="flex items-end gap-2">
                <AssistantHi className="asst-rise size-24 shrink-0" />
                <p className="asst-pop mb-12 rounded-2xl rounded-bl-md bg-blue-50 px-3.5 py-2 text-[15px] font-bold text-slate-900" style={{ animationDelay: "0.35s" }}>
                    Hi{name ? ` ${name}` : " there"}! 👋
                </p>
            </div>
            <div className="asst-rise mt-3 text-sm leading-relaxed text-slate-600" style={{ animationDelay: "0.55s" }}>
                <RichText text={reply.text.replace(/^Hi!\s*/, "")} />
            </div>
            <div className="mt-5 grid grid-cols-2 gap-2.5">
                {tiles.map((b, i) => {
                    const t = TILE[b.ask!.intent] ?? { icon: Sparkles, cls: "bg-slate-100 text-slate-600" }
                    const Icon = t.icon
                    return (
                        <button
                            key={i}
                            type="button"
                            disabled={disabled}
                            onClick={() => onButton(b)}
                            style={{ animationDelay: `${0.7 + i * 0.08}s` }}
                            className="asst-rise flex flex-col items-start gap-2.5 rounded-2xl border border-slate-200 bg-white p-3 text-left text-[13px] font-semibold text-slate-800 transition hover:border-blue-300 hover:bg-blue-50/40 disabled:opacity-50"
                        >
                            <span className={cn("flex size-8 items-center justify-center rounded-lg", t.cls)}>
                                <Icon className="size-4" />
                            </span>
                            {titleCase(b.label)}
                        </button>
                    )
                })}
            </div>
        </div>
    )
}

function BotMessage({
    message,
    onButton,
    onGuide,
    onLink,
    disabled,
}: {
    message: Message
    onButton: (b: ReplyButton) => void
    onGuide: (g: Guide) => void
    onLink: (href: string) => void
    disabled: boolean
}) {
    const r = message.reply
    return (
        <div className="asst-rise flex gap-2.5">
            <Avatar />
            <div className="min-w-0 flex-1">
                <div
                    className={cn(
                        "pt-1 text-sm leading-relaxed",
                        message.error ? "rounded-xl bg-red-50 px-3 py-2 text-red-800" : "text-slate-700"
                    )}
                >
                    <RichText text={message.text} />
                </div>
                {r && r.items.length > 0 && (
                    <ul className="mt-2.5 divide-y divide-slate-100 overflow-hidden rounded-2xl border border-slate-200">
                        {r.items.map((it, i) => (
                            <ItemRow key={i} item={it} onLink={onLink} />
                        ))}
                    </ul>
                )}
                {r?.guides?.map((grp, gi) => (
                    <div key={grp.group} className="mt-3">
                        <p className="mb-1.5 ml-0.5 text-[11px] font-bold tracking-wider text-slate-400 uppercase">{grp.group}</p>
                        <ul className="divide-y divide-slate-100 overflow-hidden rounded-2xl border border-slate-200">
                            {grp.items.map((g) => {
                                const Icon = GUIDE_ICON[g.icon] ?? BookOpen
                                return (
                                    <li key={g.title}>
                                        <button
                                            type="button"
                                            disabled={disabled}
                                            onClick={() => onGuide(g)}
                                            className="flex w-full items-center gap-2.5 bg-white px-3 py-2.5 text-left text-[13px] font-medium text-slate-800 hover:bg-blue-50/50 disabled:opacity-50"
                                        >
                                            <span
                                                className={cn(
                                                    "flex size-7 shrink-0 items-center justify-center rounded-lg",
                                                    GROUP_CLS[gi % GROUP_CLS.length]
                                                )}
                                            >
                                                <Icon className="size-3.5" />
                                            </span>
                                            <span className="flex-1">{g.title}</span>
                                            <ChevronRight className="size-4 text-slate-300" />
                                        </button>
                                    </li>
                                )
                            })}
                        </ul>
                    </div>
                ))}
                {r && r.buttons.length > 0 && (
                    <div className="mt-2.5 flex flex-wrap gap-1.5">
                        {r.buttons.map((b, i) => (
                            <button
                                key={i}
                                type="button"
                                disabled={disabled || (message.settled && (isActionButton(b) || isFormButton(b)))}
                                onClick={() => onButton(b)}
                                className={cn(
                                    "inline-flex items-center gap-1 rounded-full font-semibold disabled:opacity-50",
                                    b.style === "primary"
                                        ? "bg-blue-600 px-4 py-2 text-[13px] text-white shadow-sm hover:bg-blue-700"
                                        : b.style === "danger"
                                          ? "bg-red-600 px-4 py-2 text-[13px] text-white shadow-sm hover:bg-red-700"
                                          : b.style === "quiet"
                                            ? "bg-slate-100 px-4 py-2 text-[13px] text-slate-700 hover:bg-slate-200"
                                            : "bg-blue-50 px-3 py-1.5 text-xs text-blue-700 hover:bg-blue-100"
                                )}
                            >
                                {b.download && <FileText className="size-3.5" />}
                                {titleCase(b.label)}
                                {b.href && <ArrowRight className="size-3" />}
                            </button>
                        ))}
                    </div>
                )}
            </div>
        </div>
    )
}

function ItemRow({ item, onLink }: { item: ReplyItem; onLink: (href: string) => void }) {
    const body: ReactNode = (
        <>
            <span className="min-w-0 flex-1">
                <span className={cn("block truncate text-[13px] font-semibold", item.href ? "text-blue-700" : "text-slate-900")}>
                    {item.title}
                </span>
                {item.subtitle && <span className="mt-0.5 block text-xs text-slate-500">{item.subtitle}</span>}
            </span>
            {(item.right || item.tag) && (
                <span className="flex shrink-0 flex-col items-end gap-1 text-right">
                    {item.right && <span className="text-[13px] font-semibold text-slate-900 tabular-nums">{item.right}</span>}
                    {item.tag && (
                        <span className={cn("rounded-full px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap", TONE[item.tag.tone] ?? TONE.blue)}>
                            {item.tag.text}
                        </span>
                    )}
                </span>
            )}
        </>
    )
    return (
        <li>
            {item.href ? (
                <button
                    type="button"
                    onClick={() => onLink(item.href!)}
                    className="flex w-full items-start gap-3 bg-white px-3 py-2.5 text-left hover:bg-blue-50/50"
                >
                    {body}
                </button>
            ) : (
                <div className="flex items-start gap-3 bg-white px-3 py-2.5">{body}</div>
            )}
        </li>
    )
}
