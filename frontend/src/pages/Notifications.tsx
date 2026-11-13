import { useEffect, useState } from "react"
import { CheckCheck } from "lucide-react"
import {
    GROUPS,
    NotificationRow,
    targetOf,
    useMarkAllRead,
    useNotificationFeed,
    useOpenNotification,
} from "@/components/notifications"
import { cn } from "@/lib/utils"
import { useSearchParams } from "react-router-dom"
import { AllActivity } from "@/components/AllActivity"

const PAGE = 20

/** Notifications | All Activity (?tab=activity). */
export default function Notifications() {
    const [params, setParams] = useSearchParams()
    const tab = params.get("tab") === "activity" ? "activity" : "notifications"
    const feedQ = useNotificationFeed({ group: "", limit: 1 })
    const unread = feedQ.data?.unread ?? 0
    const pick = (t: string) => {
        const next = new URLSearchParams(params)
        if (t === "activity") next.set("tab", "activity")
        else next.delete("tab")
        setParams(next, { replace: true })
    }
    return (
        <div className="mx-auto max-w-3xl">
            <h1 className="text-3xl font-semibold text-slate-900 sm:text-4xl">Notifications</h1>
            <div role="tablist" aria-label="Notifications or all activity" className="mt-4 mb-5 flex gap-6 border-b border-slate-200 text-sm">
                {(
                    [
                        ["notifications", "Notifications"],
                        ["activity", "All Activity"],
                    ] as const
                ).map(([k, l]) => (
                    <button
                        key={k}
                        type="button"
                        role="tab"
                        aria-selected={tab === k}
                        onClick={() => pick(k)}
                        className={cn(
                            "-mb-px flex items-center gap-1.5 border-b-2 pb-2 font-medium",
                            tab === k ? "border-blue-700 font-semibold text-blue-700" : "border-transparent text-slate-500 hover:text-slate-800"
                        )}
                    >
                        {l}
                        {k === "notifications" && unread > 0 && (
                            <span className="rounded-full bg-red-600 px-1.5 text-xs font-semibold text-white">{unread > 99 ? "99+" : unread}</span>
                        )}
                    </button>
                ))}
            </div>
            {tab === "activity" ? <AllActivity /> : <NotificationList />}
        </div>
    )
}

/** Every notification, newest first: filter by kind, open one, mark read. */
function NotificationList() {
    const [group, setGroup] = useState("")
    const [shown, setShown] = useState(PAGE)
    useEffect(() => setShown(PAGE), [group])
    const feedQ = useNotificationFeed({ group, limit: shown })
    const { open, markRead } = useOpenNotification()
    const markAll = useMarkAllRead()
    const items = feedQ.data?.items ?? []
    const unread = feedQ.data?.unread ?? 0
    const total = feedQ.data?.total ?? 0

    return (
        <div>
            <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
                <div>
                    <p className="text-sm text-slate-500">
                        {unread ? `${unread} unread` : "All read"} · Checked for due dates, contracts and missing timesheets once a day.
                    </p>
                </div>
                {unread > 0 && (
                    <button
                        type="button"
                        onClick={() => markAll.mutate()}
                        disabled={markAll.isPending}
                        className="flex items-center gap-2 rounded-full border border-blue-200 bg-white px-4 py-2 text-sm font-semibold text-blue-700 hover:bg-blue-50 disabled:opacity-50"
                    >
                        <CheckCheck className="size-4" />
                        Mark all read
                    </button>
                )}
            </div>

            <div className="mb-4 flex flex-wrap gap-2" role="tablist" aria-label="Show">
                {GROUPS.map((g) => (
                    <button
                        key={g.id || "all"}
                        type="button"
                        role="tab"
                        aria-selected={group === g.id}
                        onClick={() => setGroup(g.id)}
                        className={cn(
                            "rounded-full px-3.5 py-1.5 text-sm font-medium transition-colors",
                            group === g.id ? "bg-blue-600 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                        )}
                    >
                        {g.label}
                        {g.id === "unread" && unread > 0 ? ` (${unread})` : ""}
                    </button>
                ))}
            </div>

            <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                {feedQ.isLoading && <p className="px-4 py-10 text-center text-sm text-slate-500">Loading…</p>}
                {feedQ.isError && (
                    <p className="px-4 py-10 text-center text-sm text-red-600">Couldn't load notifications. Try again.</p>
                )}
                {!feedQ.isLoading && !feedQ.isError && items.length === 0 && (
                    <p className="px-4 py-12 text-center text-sm text-slate-500">
                        {group === "unread" ? "You're all caught up." : "Nothing here yet."}
                    </p>
                )}
                <ul className="divide-y divide-slate-100">
                    {items.map((n) => (
                        <li key={n.id} className={cn("flex items-center gap-2 pr-3", !n.read_at && "bg-blue-50/50")}>
                            <button
                                type="button"
                                onClick={() => open(n)}
                                disabled={!targetOf(n) && !!n.read_at}
                                className="min-w-0 flex-1 px-4 py-3 text-left hover:bg-slate-50 disabled:cursor-default disabled:hover:bg-transparent"
                            >
                                <NotificationRow n={n} />
                            </button>
                            {!n.read_at && (
                                <button
                                    type="button"
                                    onClick={() => markRead.mutate(n.id)}
                                    className="shrink-0 rounded-md px-2 py-1 text-xs font-medium text-slate-500 hover:bg-slate-100 hover:text-slate-800"
                                >
                                    Mark read
                                </button>
                            )}
                        </li>
                    ))}
                </ul>
                {items.length < total && (
                    <div className="border-t border-slate-100 p-3 text-center">
                        <button
                            type="button"
                            onClick={() => setShown((s) => s + PAGE)}
                            disabled={feedQ.isFetching}
                            className="rounded-full px-4 py-2 text-sm font-semibold text-blue-700 hover:bg-blue-50 disabled:opacity-50"
                        >
                            {feedQ.isFetching ? "Loading…" : `Show more (${total - items.length} more)`}
                        </button>
                    </div>
                )}
            </div>
        </div>
    )
}
