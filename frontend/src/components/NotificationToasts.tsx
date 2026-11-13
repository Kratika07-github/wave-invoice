import { useEffect, useRef, useState } from "react"
import { X } from "lucide-react"
import { Link } from "react-router-dom"
import { NotificationIcon, targetOf, useOpenNotification, type AppNotification } from "@/components/notifications"
import { useAuth } from "@/lib/auth"

const SHOW_MS = 7000
const MAX_AT_ONCE = 3
// what you did yourself ("INV-0004 approved by you") doesn't need a pop-up
const OWN_ACTIONS = new Set(["invoice_approved", "invoice_rejected", "invoice_sent", "invoice_cancelled", "invoice_voided", "invoice_emailed"])

type Toast = { key: string; n?: AppNotification; count?: number }

/**
 * Small pop-ups (top right) for notifications that arrive while the app is open.
 * Fed by the bell's own list (refreshed every 30 s): what was there when the app
 * opened is never popped up, only what's new after that.
 */
export function NotificationToasts({ items }: { items: AppNotification[] | undefined }) {
    const { user } = useAuth()
    const seen = useRef<Set<string> | null>(null)
    const [toasts, setToasts] = useState<Toast[]>([])

    useEffect(() => {
        if (!items) return
        if (seen.current === null) {
            seen.current = new Set(items.map((n) => n.id)) // the starting point: nothing pops up
            return
        }
        const fresh = items.filter(
            (n) =>
                !seen.current!.has(n.id) &&
                !n.read_at &&
                !(OWN_ACTIONS.has(n.event) && user?.email && n.message.includes(user.email))
        )
        items.forEach((n) => seen.current!.add(n.id))
        if (!fresh.length) return
        const add: Toast[] =
            fresh.length > MAX_AT_ONCE
                ? [{ key: `many-${fresh[0].id}`, count: fresh.length }]
                : fresh.map((n) => ({ key: n.id, n }))
        setToasts((t) => [...add, ...t].slice(0, MAX_AT_ONCE))
    }, [items, user?.email])

    const close = (key: string) => setToasts((t) => t.filter((x) => x.key !== key))

    return (
        <div
            className="pointer-events-none fixed top-[76px] right-4 z-50 flex w-[min(24rem,calc(100vw-2rem))] flex-col gap-2"
            role="status"
            aria-live="polite"
        >
            {toasts.map((t) => (
                <ToastCard key={t.key} toast={t} onClose={() => close(t.key)} />
            ))}
        </div>
    )
}

function ToastCard({ toast, onClose }: { toast: Toast; onClose: () => void }) {
    const { open } = useOpenNotification()
    const [paused, setPaused] = useState(false)
    const closeRef = useRef(onClose)
    closeRef.current = onClose
    useEffect(() => {
        if (paused) return // hovering keeps it open
        const timer = setTimeout(() => closeRef.current(), SHOW_MS)
        return () => clearTimeout(timer)
    }, [paused])

    const n = toast.n
    return (
        <div
            onMouseEnter={() => setPaused(true)}
            onMouseLeave={() => setPaused(false)}
            className="notif-toast pointer-events-auto flex items-start gap-3 rounded-xl border border-slate-200 bg-white p-3 pr-2 shadow-[0_16px_34px_-14px_rgba(15,23,42,0.45)]"
        >
            {n ? <NotificationIcon event={n.event} /> : <NotificationIcon event="many" />}
            <div className="min-w-0 flex-1">
                <p className="line-clamp-3 text-sm leading-snug [overflow-wrap:anywhere] text-slate-800">
                    {n ? n.message : `${toast.count} new notifications`}
                </p>
                <div className="mt-1.5 flex items-center gap-3 text-xs">
                    <span className="text-slate-500">just now</span>
                    {n && targetOf(n) && (
                        <button
                            type="button"
                            onClick={() => {
                                open(n)
                                onClose()
                            }}
                            className="font-semibold text-blue-700 hover:text-blue-900"
                        >
                            Open
                        </button>
                    )}
                    {!n && (
                        <Link to="/notifications" onClick={onClose} className="font-semibold text-blue-700 hover:text-blue-900">
                            View all
                        </Link>
                    )}
                </div>
            </div>
            <button
                type="button"
                onClick={onClose}
                aria-label="Close"
                className="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
            >
                <X className="size-4" />
            </button>
        </div>
    )
}
