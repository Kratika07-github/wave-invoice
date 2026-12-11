import { useRef, useState, type ChangeEvent } from "react"
import { Link, useNavigate } from "react-router-dom"
import { Bell, Camera, CheckCheck, ChevronDown, LoaderCircle, LogOut, ShieldCheck, Trash2, UserCog } from "lucide-react"
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuLabel,
    DropdownMenuSeparator,
    DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { apiSend, apiUpload } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { useBusiness } from "@/lib/business-context"
import { API_URL, APP_NAME } from "@/lib/config"
import { LogoMark } from "@/components/LogoMark"
import { ConfirmDialog, ConfirmNote } from "@/components/ConfirmDialog"
import { UserAvatar, displayNameOf, initialsOf, squarePhoto } from "@/components/UserAvatar"
import { NotificationRow, useMarkAllRead, useNotificationFeed, useOpenNotification } from "@/components/notifications"
import { NotificationToasts } from "@/components/NotificationToasts"
import { GlobalSearch } from "@/components/GlobalSearch"
import { BusinessSwitcher } from "@/components/BusinessSwitcher"

function Notifications() {
    const feedQ = useNotificationFeed({ limit: 8 })
    const data = feedQ.data
    const { open } = useOpenNotification()
    const markAll = useMarkAllRead()
    const items = data?.items ?? []
    const unread = data?.unread ?? 0

    return (
        <>
        <NotificationToasts items={data?.items} />
        {/* opening the bell always loads the latest (it also refreshes every 30 s by itself) */}
        <DropdownMenu onOpenChange={(open: boolean) => open && void feedQ.refetch()}>
            <DropdownMenuTrigger asChild>
                <button
                    type="button"
                    className="relative flex size-10 items-center justify-center rounded-lg bg-blue-50 text-blue-800 hover:bg-blue-100"
                    aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"}
                >
                    <Bell className="size-5" />
                    {unread > 0 && (
                        <span className="absolute -top-1 -right-1 flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-red-600 px-1 text-[10px] leading-none font-bold text-white ring-2 ring-white">
                            {unread > 9 ? "9+" : unread}
                        </span>
                    )}
                </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-[22rem] p-0">
                <div className="flex items-center justify-between px-3 py-2.5">
                    <DropdownMenuLabel className="p-0 text-sm font-semibold text-slate-900">
                        Notifications{unread > 0 ? ` (${unread})` : ""}
                    </DropdownMenuLabel>
                    {unread > 0 && (
                        <button
                            type="button"
                            onClick={() => markAll.mutate()}
                            disabled={markAll.isPending}
                            className="flex items-center gap-1 text-xs font-semibold text-blue-700 hover:text-blue-900 disabled:opacity-50"
                        >
                            <CheckCheck className="size-3.5" />
                            Mark all read
                        </button>
                    )}
                </div>
                <DropdownMenuSeparator className="my-0" />
                {items.length === 0 && <p className="px-2 py-8 text-center text-sm text-slate-500">You're all caught up.</p>}
                <div className="max-h-[26rem] overflow-y-auto p-1">
                    {items.map((n) => (
                        <DropdownMenuItem
                            key={n.id}
                            onSelect={() => open(n)}
                            className={!n.read_at ? "bg-blue-50/60 focus:bg-blue-50" : undefined}
                        >
                            <NotificationRow n={n} compact />
                        </DropdownMenuItem>
                    ))}
                </div>
                <DropdownMenuSeparator className="my-0" />
                <DropdownMenuItem asChild className="justify-center rounded-none py-2.5 text-sm font-semibold text-blue-700">
                    <Link to="/notifications">View all notifications</Link>
                </DropdownMenuItem>
            </DropdownMenuContent>
        </DropdownMenu>
        </>
    )
}

/** The business's logo, or its initials on a small blue square. */
function BusinessMark({ name, id, hasLogo, version }: { name: string; id: string; hasLogo: boolean; version: number }) {
    const [broken, setBroken] = useState(false)
    if (hasLogo && !broken) {
        return (
            <img
                src={`${API_URL}/api/businesses/${id}/logo?v=${version}`}
                alt=""
                onError={() => setBroken(true)}
                className="size-6 shrink-0 rounded-md border border-slate-200 bg-white object-contain"
            />
        )
    }
    return (
        <span className="flex size-6 shrink-0 items-center justify-center rounded-md bg-blue-600 text-[10px] font-bold text-white">
            {initialsOf(name)}
        </span>
    )
}

function UserMenu() {
    const { user, logout, refreshUser } = useAuth()
    const { business, logoVersion } = useBusiness()
    const navigate = useNavigate()
    const displayName = displayNameOf(user)
    const [confirmOpen, setConfirmOpen] = useState(false)
    const [busy, setBusy] = useState(false)
    const fileRef = useRef<HTMLInputElement>(null)

    function pickPhoto() {
        setTimeout(() => fileRef.current?.click(), 0) // after the menu closes
    }

    async function onPhoto(e: ChangeEvent<HTMLInputElement>) {
        const file = e.target.files?.[0]
        e.target.value = "" // picking the same file again still works
        if (!file) return
        if (!file.type.startsWith("image/")) {
            window.alert("Pick an image (JPG, PNG, GIF or WebP).")
            return
        }
        setBusy(true)
        try {
            await apiUpload("/api/auth/me/photo", await squarePhoto(file))
            await refreshUser()
        } catch (err) {
            window.alert(err instanceof Error ? err.message : "Couldn't upload the photo.")
        } finally {
            setBusy(false)
        }
    }

    async function removePhoto() {
        setBusy(true)
        try {
            await apiSend("DELETE", "/api/auth/me/photo")
            await refreshUser()
        } catch (err) {
            window.alert(err instanceof Error ? err.message : "Couldn't remove the photo.")
        } finally {
            setBusy(false)
        }
    }

    return (
        <>
        <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/gif,image/webp" className="hidden" onChange={onPhoto} />
        <DropdownMenu>
            <DropdownMenuTrigger asChild>
                <button
                    type="button"
                    className="flex h-10 items-center gap-2.5 rounded-lg bg-blue-50 pr-4 pl-1.5 text-sm font-semibold text-slate-900 hover:bg-blue-100"
                >
                    {busy ? (
                        <span className="flex size-7 items-center justify-center">
                            <LoaderCircle className="size-4 animate-spin text-blue-700" />
                        </span>
                    ) : (
                        <UserAvatar size={28} />
                    )}
                    <span className="max-w-40 truncate">{displayName}</span>
                    {business?.my_role && (
                        <span className="hidden rounded bg-slate-200 px-1.5 py-0.5 text-[11px] font-bold tracking-wide text-slate-700 uppercase sm:inline">
                            {business.my_role}
                        </span>
                    )}
                    <ChevronDown className="size-4" />
                </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-64">
                <DropdownMenuLabel className="flex items-center gap-3 py-2.5">
                    <button
                        type="button"
                        onClick={pickPhoto}
                        className="group relative shrink-0 rounded-full focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:outline-none"
                        aria-label={user?.has_photo ? "Change Photo" : "Add Photo"}
                        title={user?.has_photo ? "Change Photo" : "Add Photo"}
                    >
                        <UserAvatar size={44} />
                        <span className="absolute -right-0.5 -bottom-0.5 flex size-[18px] items-center justify-center rounded-full bg-blue-600 text-white ring-2 ring-white group-hover:bg-blue-700">
                            <Camera className="size-2.5" strokeWidth={2.6} />
                        </span>
                    </button>
                    <span className="flex min-w-0 flex-col">
                        <span className="truncate text-sm font-semibold text-slate-900">{displayName}</span>
                        <span className="truncate text-xs font-normal text-slate-500">{user?.email}</span>
                    </span>
                </DropdownMenuLabel>
                <DropdownMenuSeparator />
                <DropdownMenuLabel className="text-xs font-normal text-slate-500">Business</DropdownMenuLabel>
                <div className="flex items-center gap-2 px-2 pb-2 text-sm font-medium text-slate-800">
                    {business ? (
                        <BusinessMark name={business.name} id={business.id} hasLogo={!!business.has_logo} version={logoVersion} />
                    ) : null}
                    <span className="truncate">{business?.name ?? "—"}</span>
                </div>
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={pickPhoto} disabled={busy}>
                    <Camera className="size-4" />
                    {user?.has_photo ? "Change Photo" : "Add Photo"}
                </DropdownMenuItem>
                {user?.has_photo && (
                    <DropdownMenuItem onSelect={() => void removePhoto()} disabled={busy}>
                        <Trash2 className="size-4" />
                        Remove Photo
                    </DropdownMenuItem>
                )}
                {(business?.my_role === "owner" || business?.my_role === "admin") && (
                    <DropdownMenuItem onSelect={() => navigate("/settings/team")}>
                        <UserCog className="size-4" />
                        Team
                    </DropdownMenuItem>
                )}
                {user?.is_platform_admin && (
                    <DropdownMenuItem onSelect={() => navigate("/admin")}>
                        <ShieldCheck className="size-4" />
                        Platform Admin
                    </DropdownMenuItem>
                )}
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
                    <UserAvatar size={48} onDark />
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
        <header className="sticky top-0 z-30 flex print:hidden h-16 shrink-0 items-center justify-between gap-3 border-b border-slate-200 bg-white/95 px-4 backdrop-blur sm:gap-4 sm:px-5">
            <Link to="/" className="flex items-center gap-2 text-2xl font-bold tracking-tight text-blue-900">
                <LogoMark className="size-8" />
                {APP_NAME}
            </Link>
            <div className="flex min-w-0 flex-1 justify-center">
                <GlobalSearch />
            </div>
            <div className="flex items-center gap-3">
                <BusinessSwitcher />
                <Notifications />
                <UserMenu />
            </div>
        </header>
    )
}
