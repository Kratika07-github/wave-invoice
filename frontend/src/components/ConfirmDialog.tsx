import type { ReactNode } from "react"
import { Dialog as DialogPrimitive } from "radix-ui"
import { cn } from "@/lib/utils"

/**
 * Themed confirmation pop-up (replaces the browser's grey confirm box).
 * tone "blue" for actions you can undo, "red" for ones you can't.
 */
export function ConfirmDialog({
    open,
    onOpenChange,
    tone = "blue",
    icon,
    header,
    title,
    children,
    cancelLabel = "Cancel",
    confirmLabel,
    confirmIcon,
    onConfirm,
}: {
    open: boolean
    onOpenChange: (open: boolean) => void
    tone?: "blue" | "red"
    icon?: ReactNode
    header?: ReactNode
    title: string
    children?: ReactNode
    cancelLabel?: string
    confirmLabel: string
    confirmIcon?: ReactNode
    onConfirm: () => void
}) {
    const red = tone === "red"
    return (
        <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
            <DialogPrimitive.Portal>
                <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-slate-900/35 backdrop-blur-[3px] data-open:animate-in data-open:fade-in-0" />
                <DialogPrimitive.Content
                    className={cn(
                        "fixed top-1/2 left-1/2 z-50 w-[calc(100%-2rem)] max-w-[460px] -translate-x-1/2 -translate-y-1/2 overflow-hidden rounded-2xl bg-white text-slate-900 shadow-2xl outline-none data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95",
                        red && !header && "border-t-[5px] border-red-600"
                    )}
                >
                    {header}
                    <div className="p-6 sm:p-7">
                        <div className="flex items-center gap-3.5">
                            {icon && (
                                <span
                                    className={cn(
                                        "flex size-12 shrink-0 items-center justify-center rounded-full [&_svg]:size-6",
                                        red ? "bg-red-100 text-red-600" : "bg-blue-100 text-blue-600"
                                    )}
                                >
                                    {icon}
                                </span>
                            )}
                            <DialogPrimitive.Title className="text-xl font-semibold text-slate-900">{title}</DialogPrimitive.Title>
                        </div>
                        <DialogPrimitive.Description asChild>
                            <div>{children}</div>
                        </DialogPrimitive.Description>
                        <div className="mt-6 flex flex-wrap justify-end gap-2.5">
                            <DialogPrimitive.Close asChild>
                                <button
                                    type="button"
                                    autoFocus={red}
                                    className={cn(
                                        "rounded-full border-[1.5px] bg-white px-5 py-2.5 font-semibold",
                                        red ? "border-slate-300 text-slate-700 hover:bg-slate-50" : "border-blue-300 text-blue-700 hover:bg-blue-50"
                                    )}
                                >
                                    {cancelLabel}
                                </button>
                            </DialogPrimitive.Close>
                            <button
                                type="button"
                                autoFocus={!red}
                                onClick={() => {
                                    onOpenChange(false)
                                    onConfirm()
                                }}
                                className={cn(
                                    "inline-flex items-center gap-2 rounded-full px-5 py-2.5 font-semibold text-white [&_svg]:size-4",
                                    red ? "bg-red-600 hover:bg-red-700" : "bg-blue-600 hover:bg-blue-700"
                                )}
                            >
                                {confirmIcon}
                                {confirmLabel}
                            </button>
                        </div>
                    </div>
                </DialogPrimitive.Content>
            </DialogPrimitive.Portal>
        </DialogPrimitive.Root>
    )
}

/** Small card naming the invoice, so you can see it's the right one. */
export function InvoiceSummaryCard({ number, customer, amount, sub }: { number: string; customer: string; amount: string; sub: string }) {
    return (
        <div className="mt-4 flex justify-between gap-4 rounded-xl border border-slate-200 px-4 py-3 text-sm">
            <div className="min-w-0">
                <div className="font-semibold text-slate-900">{number}</div>
                <div className="mt-0.5 truncate text-slate-500">{customer}</div>
            </div>
            <div className="shrink-0 text-right">
                <div className="font-semibold text-slate-900 tabular-nums">{amount}</div>
                <div className="mt-0.5 text-slate-500">{sub}</div>
            </div>
        </div>
    )
}

export function ConfirmNote({ tone = "blue", children }: { tone?: "blue" | "red"; children: ReactNode }) {
    return (
        <div
            className={cn(
                "mt-3.5 rounded-xl px-3.5 py-2.5 text-sm leading-relaxed",
                tone === "red" ? "bg-red-50 text-red-800" : "bg-blue-50 text-blue-900"
            )}
        >
            {children}
        </div>
    )
}
