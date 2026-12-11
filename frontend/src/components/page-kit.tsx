import type { ReactNode } from "react"
import { Sparkles } from "lucide-react"
import { cn } from "@/lib/utils"

// Shared look of the inner pages (the "Inner pages" designs): page header,
// stat cards with a tinted icon, initials avatars and the violet AI banner.
// Display only: no data fetching or actions live here.

export function PageHeader({
    title,
    subtitle,
    crumbs,
    actions,
    badge,
}: {
    title: ReactNode
    subtitle?: ReactNode
    crumbs?: ReactNode
    actions?: ReactNode
    badge?: ReactNode
}) {
    return (
        <div className="mb-6 flex flex-col gap-1.5">
            {crumbs && <div className="text-[13px] text-slate-500">{crumbs}</div>}
            <div className="flex flex-wrap items-end justify-between gap-4">
                <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-3">
                        <h1 className="text-3xl font-bold tracking-tight text-slate-900">{title}</h1>
                        {badge}
                    </div>
                    {subtitle && <p className="mt-1.5 text-sm text-slate-500">{subtitle}</p>}
                </div>
                {actions && <div className="flex flex-wrap items-center gap-2.5">{actions}</div>}
            </div>
        </div>
    )
}

export const TONES = {
    red: { tile: "bg-red-100 text-red-700", value: "text-red-700" },
    blue: { tile: "bg-blue-100 text-blue-700", value: "text-slate-900" },
    amber: { tile: "bg-amber-100 text-amber-700", value: "text-slate-900" },
    green: { tile: "bg-green-100 text-green-700", value: "text-green-700" },
    violet: { tile: "bg-violet-100 text-violet-700", value: "text-violet-700" },
    slate: { tile: "bg-slate-100 text-slate-600", value: "text-slate-900" },
} as const
export type Tone = keyof typeof TONES

export function StatCard({
    icon,
    label,
    value,
    hint,
    tone = "slate",
    title,
}: {
    icon: ReactNode
    label: ReactNode
    value: ReactNode
    hint?: ReactNode
    tone?: Tone
    title?: string
}) {
    return (
        <div className="flex items-center gap-3.5 rounded-2xl border border-slate-200 bg-white px-4.5 py-4 shadow-sm" title={title}>
            <span className={cn("flex size-11 shrink-0 items-center justify-center rounded-xl [&_svg]:size-5", TONES[tone].tile)}>{icon}</span>
            <div className="min-w-0">
                <div className="text-[13px] text-slate-500">{label}</div>
                <div className={cn("truncate text-[21px] font-bold tracking-tight tabular-nums", TONES[tone].value)}>{value}</div>
                {hint && <div className="text-xs text-slate-500">{hint}</div>}
            </div>
        </div>
    )
}

const AVATAR = ["bg-blue-200", "bg-amber-200", "bg-green-200", "bg-pink-200", "bg-violet-200", "bg-cyan-200", "bg-orange-200"]

export function initialsOf(name: string): string {
    const parts = (name || "?").replace(/[^\p{L}\p{N}\s]/gu, " ").split(/\s+/).filter(Boolean)
    return ((parts[0]?.[0] ?? "?") + (parts[1]?.[0] ?? "")).toUpperCase()
}

export function Avatar({ name, className }: { name: string; className?: string }) {
    let h = 0
    for (const ch of name || "?") h = (h * 31 + ch.charCodeAt(0)) >>> 0
    return (
        <span
            aria-hidden
            className={cn("flex size-9 shrink-0 items-center justify-center rounded-full text-xs font-bold text-slate-800", AVATAR[h % AVATAR.length], className)}
        >
            {initialsOf(name)}
        </span>
    )
}

/** The violet "AI made something for you" strip. Renders a button or a plain box. */
export function AiBanner({
    children,
    action,
    onClick,
    pressed,
    className,
}: {
    children: ReactNode
    action?: ReactNode
    onClick?: () => void
    pressed?: boolean
    className?: string
}) {
    const inner = (
        <>
            <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-violet-600 text-white">
                <Sparkles className="size-4" />
            </span>
            <span className="min-w-0 flex-[1_1_240px]">{children}</span>
            {action && <span className="font-bold whitespace-nowrap">{action}</span>}
        </>
    )
    const cls = cn(
        "flex w-full flex-wrap items-center gap-3 rounded-2xl border px-4 py-3 text-left text-sm text-violet-950 transition-colors",
        pressed ? "border-violet-300 bg-violet-100" : "border-violet-200 bg-violet-50",
        onClick && "hover:bg-violet-100",
        className
    )
    return onClick ? (
        <button type="button" onClick={onClick} aria-pressed={pressed} className={cls}>
            {inner}
        </button>
    ) : (
        <div className={cls}>{inner}</div>
    )
}

/** A white card section with an optional title row. */
export function Panel({ title, actions, children, className, bodyClassName }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; bodyClassName?: string }) {
    return (
        <section className={cn("rounded-2xl border border-slate-200 bg-white shadow-sm", className)}>
            {(title || actions) && (
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-5 py-3.5">
                    {title && <h2 className="text-base font-bold text-slate-900">{title}</h2>}
                    {actions}
                </div>
            )}
            <div className={bodyClassName ?? "p-5"}>{children}</div>
        </section>
    )
}
