import { cn } from "@/lib/utils"

/** SmartInvoice logo: an invoice with a spark (the assistant) on a blue tile.
 * Same drawing as public/favicon.svg. Size it with a size-* class. */
export function LogoMark({ className }: { className?: string }) {
    return (
        <svg viewBox="0 0 32 32" className={cn("size-8 shrink-0", className)} aria-hidden="true">
            <rect width="32" height="32" rx="8" fill="#2563eb" />
            <path d="M9.5 6.5h9l4.5 4.5v13.5a1.5 1.5 0 0 1-1.5 1.5h-12A1.5 1.5 0 0 1 8 24.5V8a1.5 1.5 0 0 1 1.5-1.5z" fill="#fff" />
            <path d="M18.5 6.5V11H23" fill="#bfdbfe" />
            <rect x="11" y="14" width="8" height="1.8" rx=".9" fill="#2563eb" />
            <rect x="11" y="17.6" width="8" height="1.8" rx=".9" fill="#2563eb" />
            <rect x="11" y="21.2" width="5" height="1.8" rx=".9" fill="#93c5fd" />
            <path d="M24.5 17.5l1.1 2.9 2.9 1.1-2.9 1.1-1.1 2.9-1.1-2.9-2.9-1.1 2.9-1.1z" fill="#fbbf24" stroke="#2563eb" strokeWidth=".8" strokeLinejoin="round" />
        </svg>
    )
}
