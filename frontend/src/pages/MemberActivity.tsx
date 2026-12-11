import { Link, Navigate, useParams } from "react-router-dom"
import { useQuery } from "@tanstack/react-query"
import { apiGet } from "@/lib/api"
import { useBusiness, type Role } from "@/lib/business-context"
import { AllActivity } from "@/components/AllActivity"
import { ROLE_INFO, avatarColor, initials } from "@/pages/Team"
import { cn } from "@/lib/utils"

// Settings -> Team -> a person: who they are and everything they did here.

type MemberInfo = {
    user_id: string
    name: string
    email: string
    role: Role
    role_label: string
    is_you: boolean
    joined_at: string | null
    week: { changes: number; by_area: Record<string, number>; signins: number; failed_signins: number }
}

const AREA_WORD: Record<string, string> = {
    invoices: "invoice changes",
    payments: "payment changes",
    customers: "customer changes",
    documents: "document changes",
    ai: "AI billing actions",
    settings: "settings changes",
    estimates: "estimate changes",
    products: "product changes",
    purchases: "purchase changes",
}

export default function MemberActivity() {
    const { userId = "" } = useParams()
    const { business } = useBusiness()
    const q = useQuery({
        queryKey: ["team-member", business?.id, userId],
        queryFn: () => apiGet<MemberInfo>(`/api/businesses/${business?.id}/team/members/${userId}`),
        enabled: !!business && !!userId,
    })
    const m = q.data

    if (business && business.my_role !== "owner" && business.my_role !== "admin") return <Navigate to="/" replace />
    if (q.isError) {
        return (
            <div className="flex flex-col gap-3">
                <Link to="/settings/team" className="text-sm font-semibold text-blue-700 hover:underline">
                    ← Team
                </Link>
                <p className="text-red-700">Couldn’t load this person. They may have left the team.</p>
            </div>
        )
    }

    // The biggest kinds of change this week, then sign-ins.
    const top = Object.entries(m?.week.by_area ?? {})
        .sort((a, b) => b[1] - a[1])
        .slice(0, 2)
        .map(([area, n]) => ({ v: n, l: AREA_WORD[area] ?? `${area} changes`, cls: "bg-blue-50 text-blue-700" }))
    const stats = m
        ? [
              { v: m.week.changes, l: "changes this week", cls: "bg-slate-50 text-slate-900" },
              ...top,
              { v: m.week.signins, l: "sign-ins", cls: "bg-green-50 text-green-700" },
              { v: m.week.failed_signins, l: "wrong passwords", cls: m.week.failed_signins ? "bg-red-50 text-red-700" : "bg-slate-50 text-slate-900" },
          ]
        : []

    return (
        <div className="flex flex-col gap-5">
            <div className="text-[13px] text-slate-500">
                <Link to="/settings/team" className="font-medium text-blue-700 hover:underline">
                    Team
                </Link>{" "}
                / {m ? m.name || m.email : "…"}
            </div>

            <section className="flex flex-wrap items-center gap-5 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
                <span className={cn("flex size-[60px] shrink-0 items-center justify-center rounded-full text-xl font-bold text-slate-800", avatarColor(userId))}>
                    {m ? initials(m.name, m.email) : ""}
                </span>
                <div className="min-w-[200px] flex-1">
                    <h1 className="text-2xl font-bold tracking-tight text-slate-900">
                        {m ? m.name || m.email : "Loading…"}
                        {m?.is_you && <span className="ml-2 text-sm font-medium text-slate-500">(you)</span>}
                    </h1>
                    {m && (
                        <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-slate-500">
                            <span className={cn("rounded-full px-2.5 py-0.5 text-xs font-semibold", ROLE_INFO[m.role]?.pill)}>{m.role_label}</span>
                            <span>{m.email}</span>
                            {m.joined_at && <span>· joined {new Date(m.joined_at).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })}</span>}
                        </div>
                    )}
                </div>
                <div className="flex flex-wrap gap-2.5">
                    {stats.map((s) => (
                        <div key={s.l} className={cn("min-w-[96px] rounded-xl px-3.5 py-2.5", s.cls)}>
                            <div className="text-xl font-bold">{s.v}</div>
                            <div className="text-xs text-slate-600">{s.l}</div>
                        </div>
                    ))}
                </div>
            </section>
            <p className="-mt-2 text-xs text-slate-500">Counts are for the last 7 days.</p>

            <AllActivity userId={userId} />
        </div>
    )
}
