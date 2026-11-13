import { Badge } from "@/components/ui/badge"
import { cn } from "@/lib/utils"

// One color map covering every status string used across Invoice, Bill, and
// RecurringInvoice statuses. Add new statuses here only — never re-implement
// badge styling in a page component.
const STATUS_STYLES: Record<string, string> = {
    draft: "bg-slate-100 text-slate-600 border-slate-200",
    sent: "bg-blue-50 text-blue-700 border-blue-200",
    viewed: "bg-indigo-50 text-indigo-700 border-indigo-200",
    partially_paid: "bg-amber-50 text-amber-700 border-amber-200",
    paid: "bg-green-50 text-green-700 border-green-200",
    overdue: "bg-red-50 text-red-700 border-red-200",
    cancelled: "bg-slate-100 text-slate-400 border-slate-200 line-through",
    void: "bg-red-50 text-red-700 border-red-200",
    unpaid: "bg-blue-50 text-blue-700 border-blue-200",
    accepted: "bg-green-50 text-green-700 border-green-200",
    declined: "bg-red-50 text-red-700 border-red-200",
    active: "bg-green-50 text-green-700 border-green-200",
    paused: "bg-amber-50 text-amber-700 border-amber-200",
    converted: "bg-violet-50 text-violet-700 border-violet-200",
    expired: "bg-slate-100 text-slate-500 border-slate-300",
}

function toLabel(status: string): string {
    return status
        .split("_")
        .map((w) => w[0].toUpperCase() + w.slice(1))
        .join(" ")
}

export function StatusBadge({ status }: { status: string }) {
    const style = STATUS_STYLES[status] ?? "bg-slate-100 text-slate-600 border-slate-200"
    return (
        <Badge variant="outline" className={cn("font-normal", style)}>
            {toLabel(status)}
        </Badge>
    )
}