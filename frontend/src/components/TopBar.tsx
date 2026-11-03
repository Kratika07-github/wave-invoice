import { useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { useQuery } from "@tanstack/react-query"
import { Bell, BookOpen, ChevronDown, LogOut } from "lucide-react"
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuLabel,
    DropdownMenuSeparator,
    DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { apiGet } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { useBusiness } from "@/lib/business-context"
import { APP_NAME } from "@/lib/config"
import { ConfirmDialog, ConfirmNote } from "@/components/ConfirmDialog"

type Notification = { id: string; event: string; message: string; created_at: string; invoice_id: string | null }

function timeAgo(iso: string): string {
    const seconds = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
    if (seconds < 60) return "just now"
    const minutes = Math.floor(seconds / 60)
    if (minutes < 60) return `${minutes}m ago`
    const hours = Math.floor(minutes / 60)
    if (hours < 24) return `${hours}h ago`
    const days = Math.floor(hours / 24)
    return days < 30 ? `${days}d ago` : new Date(iso).toLocaleDateString("en-IN")
}

function Notifications() {
    const { business } = useBusiness()
    const { data } = useQuery({
        queryKey: ["notifications", business?.id],
        queryFn: () => apiGet<Notification[]>(`/api/businesses/${business!.id}/notifications`),
        enabled: !!business,
        refetchInterval: 60_000,
    })
    const recent = (data ?? []).slice(0, 10)
    const hasNew = recent.some((n) => Date.now() - new Date(n.created_at).getTime() < 7 * 86_400_000)

    return (
        <DropdownMenu>
            <DropdownMenuTrigger asChild>
                <button
                    type="button"
                    className="relative flex size-10 items-center justify-center rounded-lg bg-blue-50 text-blue-800 hover:bg-blue-100"
                    aria-label="Notifications"
                >
                    <Bell className="size-5" />
                    {hasNew && <span className="absolute top-2 right-2 size-2 rounded-full bg-red-600 ring-2 ring-white" />}
                </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-80">
                <DropdownMenuLabel>Notifications</DropdownMenuLabel>
                <DropdownMenuSeparator />
                {recent.length === 0 && <p className="px-2 py-6 text-center text-sm text-slate-500">You're all caught up.</p>}
                {recent.map((n) => (
                    <DropdownMenuItem key={n.id} asChild={!!n.invoice_id}>
                        {n.invoice_id ? (
                            <Link to={`/sales/invoices/${n.invoice_id}`} className="flex flex-col items-start gap-0.5">
                                <span className="text-sm text-slate-800">{n.message}</span>
                                <span className="text-xs text-slate-500">{timeAgo(n.created_at)}</span>
                            </Link>
                        ) : (
                            <div className="flex flex-col items-start gap-0.5">
                                <span className="text-sm text-slate-800">{n.message}</span>
                                <span className="text-xs text-slate-500">{timeAgo(n.created_at)}</span>
                            </div>
                        )}
                    </DropdownMenuItem>
                ))}
            </DropdownMenuContent>
        </DropdownMenu>
    )
}

function UserMenu() {
    const { user, logout } = useAuth()
    const { business } = useBusiness()
    const navigate = useNavigate()
    const displayName = user?.full_name || user?.email?.split("@")[0] || "Account"
    const initials =
        displayName
            .split(/[\s._-]+/)
            .filter(Boolean)
            .slice(0, 2)
            .map((w) => w[0]!.toUpperCase())
            .join("") || "?"
    const [confirmOpen, setConfirmOpen] = useState(false)

    return (
        <>
        <DropdownMenu>
            <DropdownMenuTrigger asChild>
                <button
                    type="button"
                    className="flex h-10 items-center gap-3 rounded-lg bg-blue-50 px-4 text-sm font-semibold text-slate-900 hover:bg-blue-100"
                >
                    <span className="max-w-40 truncate">{displayName}</span>
                    <span className="hidden rounded bg-slate-200 px-1.5 py-0.5 text-[11px] font-bold tracking-wide text-slate-700 sm:inline">
                        STARTER
                    </span>
                    <ChevronDown className="size-4" />
                </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-64">
                <DropdownMenuLabel className="flex flex-col">
                    <span className="text-sm font-semibold text-slate-900">{displayName}</span>
                    <span className="text-xs font-normal text-slate-500">{user?.email}</span>
                </DropdownMenuLabel>
                <DropdownMenuSeparator />
                <DropdownMenuLabel className="text-xs font-normal text-slate-500">Business</DropdownMenuLabel>
                <div className="px-2 pb-2 text-sm font-medium text-slate-800">{business?.name ?? "—"}</div>
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={() => setTimeout(() => setConfirmOpen(true), 0)}>
                    <LogOut className="size-4" />
                    Sign Out
                </DropdownMenuItem>
            </DropdownMenuContent>
        </DropdownMenu>
        <ConfirmDialog
            open={confirmOpen}
            onOpenChange={setConfirmOpen}
            header={
                <div className="flex items-center gap-3.5 bg-gradient-to-br from-blue-900 to-blue-600 px-6 py-5 text-white sm:px-7">
                    <span className="flex size-12 shrink-0 items-center justify-center rounded-full bg-white/20 text-lg font-bold">{initials}</span>
                    <div className="min-w-0">
                        <div className="truncate font-semibold">{displayName}</div>
                        <div className="truncate text-sm text-white/85">{user?.email}</div>
                    </div>
                </div>
            }
            title={`Sign Out Of ${APP_NAME}?`}
            cancelLabel="Stay Signed In"
            confirmLabel="Sign Out"
            confirmIcon={<LogOut />}
            onConfirm={() => {
                logout()
                navigate("/login", { replace: true })
            }}
        >
            {business?.name && (
                <ConfirmNote>
                    <span className="block text-xs text-slate-500">Business</span>
                    <span className="font-semibold">{business.name}</span>
                </ConfirmNote>
            )}
            <p className="mt-3.5 text-sm text-slate-500">You'll need your email and password to sign in again.</p>
        </ConfirmDialog>
        </>
    )
}

export function TopBar() {
    return (
        <header className="sticky top-0 z-30 flex print:hidden h-16 shrink-0 items-center justify-between border-b border-slate-200 bg-white/95 px-4 backdrop-blur sm:px-5">
            <Link to="/" className="flex items-center gap-2 text-2xl font-bold tracking-tight text-blue-900">
                <span className="flex size-8 items-center justify-center rounded-lg bg-blue-600 text-white">
                    <BookOpen className="size-5" />
                </span>
                {APP_NAME}
            </Link>
            <div className="flex items-center gap-3">
                <Notifications />
                <UserMenu />
            </div>
        </header>
    )
}
