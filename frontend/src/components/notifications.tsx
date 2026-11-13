import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "react-router-dom"
import {
    Ban,
    Bell,
    Bot,
    CalendarClock,
    FileSpreadsheet,
    FileText,
    Mail,
    TriangleAlert,
    Wallet,
    type LucideIcon,
} from "lucide-react"
import { apiGet, apiSend } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { cn } from "@/lib/utils"

export type AppNotification = {
    id: string
    event: string
    message: string
    created_at: string
    invoice_id: string | null
    link: string | null
    read_at: string | null
}

export type NotificationFeed = { items: AppNotification[]; unread: number; total: number }

/** Filters on the Notifications page (same groups as the backend). */
export const GROUPS: { id: string; label: string }[] = [
    { id: "", label: "All" },
    { id: "unread", label: "Unread" },
    { id: "ai", label: "AI Billing" },
    { id: "timesheets", label: "Timesheets & Email" },
    { id: "invoices", label: "Invoices" },
    { id: "payments", label: "Payments" },
    { id: "contracts", label: "Contracts" },
]

type Look = { icon: LucideIcon; tone: string }
const BLUE = "bg-blue-50 text-blue-700"
const GREEN = "bg-emerald-50 text-emerald-700"
const AMBER = "bg-amber-50 text-amber-700"
const RED = "bg-red-50 text-red-600"
const VIOLET = "bg-violet-50 text-violet-700"

const LOOKS: Record<string, Look> = {
    ai_invoice_ready: { icon: Bot, tone: VIOLET },
    ai_needs_you: { icon: TriangleAlert, tone: AMBER },
    ai_billing_failed: { icon: TriangleAlert, tone: RED },
    timesheet_received: { icon: FileSpreadsheet, tone: GREEN },
    timesheet_needs_input: { icon: FileSpreadsheet, tone: AMBER },
    timesheets_missing: { icon: FileSpreadsheet, tone: AMBER },
    email_file_not_taken: { icon: Mail, tone: AMBER },
    mailbox_error: { icon: Mail, tone: RED },
    invoice_overdue: { icon: FileText, tone: RED },
    invoice_due_soon: { icon: CalendarClock, tone: AMBER },
    invoice_paid: { icon: Wallet, tone: GREEN },
    invoice_partially_paid: { icon: Wallet, tone: GREEN },
    contract_expiring: { icon: CalendarClock, tone: AMBER },
    reminder_sent: { icon: Mail, tone: BLUE },
    invoice_emailed: { icon: Mail, tone: GREEN },
    invoice_email_failed: { icon: Mail, tone: RED },
    invoice_voided: { icon: Ban, tone: RED },
    many: { icon: Bell, tone: BLUE },
}

export function NotificationIcon({ event, className }: { event: string; className?: string }) {
    const look = LOOKS[event] ?? { icon: FileText, tone: BLUE }
    const Icon = look.icon
    return (
        <span className={cn("flex size-8 shrink-0 items-center justify-center rounded-full", look.tone, className)}>
            <Icon className="size-4" />
        </span>
    )
}

export function timeAgo(iso: string): string {
    const seconds = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
    if (seconds < 60) return "just now"
    const minutes = Math.floor(seconds / 60)
    if (minutes < 60) return `${minutes}m ago`
    const hours = Math.floor(minutes / 60)
    if (hours < 24) return `${hours}h ago`
    const days = Math.floor(hours / 24)
    return days < 30 ? `${days}d ago` : new Date(iso).toLocaleDateString("en-IN")
}

/** Where clicking a notification goes. */
export function targetOf(n: AppNotification): string | null {
    if (n.invoice_id) return `/sales/invoices/${n.invoice_id}`
    return n.link
}

export function useNotificationFeed(params: { group?: string; limit?: number; offset?: number }) {
    const { business } = useBusiness()
    const unreadOnly = params.group === "unread"
    const group = unreadOnly ? "" : params.group ?? ""
    const qs = new URLSearchParams({ limit: String(params.limit ?? 8), offset: String(params.offset ?? 0) })
    if (group) qs.set("group", group)
    if (unreadOnly) qs.set("unread_only", "true")
    return useQuery({
        queryKey: ["notifications", business?.id, group, unreadOnly, params.limit ?? 8, params.offset ?? 0],
        queryFn: () => apiGet<NotificationFeed>(`/api/businesses/${business!.id}/notifications/feed?${qs}`),
        enabled: !!business,
        refetchInterval: 15_000,
        refetchOnWindowFocus: true,
    })
}

/** Mark read, then go where it points. */
export function useOpenNotification() {
    const { business } = useBusiness()
    const queryClient = useQueryClient()
    const navigate = useNavigate()
    const markRead = useMutation({
        mutationFn: (id: string) => apiSend("POST", `/api/businesses/${business!.id}/notifications/${id}/read`),
        onSuccess: () => queryClient.invalidateQueries({ queryKey: ["notifications"] }),
    })
    return {
        markRead,
        open(n: AppNotification) {
            if (!n.read_at) markRead.mutate(n.id)
            const to = targetOf(n)
            if (to) navigate(to)
        },
    }
}

export function useMarkAllRead() {
    const { business } = useBusiness()
    const queryClient = useQueryClient()
    return useMutation({
        mutationFn: () => apiSend("POST", `/api/businesses/${business!.id}/notifications/read-all`),
        onSuccess: () => queryClient.invalidateQueries({ queryKey: ["notifications"] }),
    })
}

/** One row: icon, message, time; unread ones are tinted with a blue dot. */
export function NotificationRow({ n, compact = false }: { n: AppNotification; compact?: boolean }) {
    const unread = !n.read_at
    return (
        <span className={cn("flex w-full items-start gap-3 text-left", compact ? "py-0.5" : "")}>
            <NotificationIcon event={n.event} />
            <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                <span className={cn("text-sm leading-snug [overflow-wrap:anywhere]", unread ? "font-medium text-slate-900" : "text-slate-600")}>
                    {n.message}
                </span>
                <span className="text-xs text-slate-500">{timeAgo(n.created_at)}</span>
            </span>
            {unread && <span className="mt-1.5 size-2 shrink-0 rounded-full bg-blue-600" aria-label="Unread" />}
        </span>
    )
}
