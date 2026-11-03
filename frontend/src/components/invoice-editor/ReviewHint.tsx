import { TriangleAlert } from "lucide-react"
import { cn } from "@/lib/utils"

/** Amber outline for a field filled from documents with low confidence. */
export const reviewCls = "border-amber-400 bg-amber-50/50 ring-2 ring-amber-100"

/** "Review it once" under a field. It goes away when the user focuses or
 *  edits the field (the editor drops the key from its review set). */
export function ReviewHint({ show, className }: { show: boolean; className?: string }) {
    if (!show) return null
    return (
        <span className={cn("mt-1 flex items-center gap-1 text-xs font-medium whitespace-nowrap text-amber-700", className)}>
            <TriangleAlert className="size-3.5 shrink-0" />
            Review it once
        </span>
    )
}
