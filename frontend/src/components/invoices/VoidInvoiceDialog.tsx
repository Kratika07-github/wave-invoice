import { useEffect, useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Ban } from "lucide-react"
import { Dialog as DialogPrimitive } from "radix-ui"
import { apiSend } from "@/lib/api"
import { InvoiceSummaryCard } from "@/components/ConfirmDialog"

export const VOID_REASONS = [
    { value: "wrong_details", label: "Wrong amount or details" },
    { value: "duplicate", label: "Duplicate invoice" },
    { value: "customer_cancelled", label: "Customer cancelled the work" },
    { value: "other", label: "Other" },
]

/** Sent / viewed / overdue with nothing paid: taken back with Void (a draft is deleted instead). */
export function canVoid(inv: { status: string; amount_paid?: string | number | null }): boolean {
    return ["sent", "viewed", "overdue"].includes(inv.status) && Number(inv.amount_paid || 0) === 0
}

export type VoidTarget = { id: string; invoice_number: string; customer: string; amount: string; sub: string }

/** "Void This Invoice?": pick why (required), add a note, confirm. It can't be undone. */
export function VoidInvoiceDialog({
    target,
    onOpenChange,
    base,
    onVoided,
}: {
    target: VoidTarget | null
    onOpenChange: (open: boolean) => void
    base: string
    onVoided?: (invoiceId: string) => void
}) {
    const queryClient = useQueryClient()
    const [reason, setReason] = useState("")
    const [note, setNote] = useState("")

    useEffect(() => {
        if (target) {
            setReason("")
            setNote("")
            run.reset()
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [target?.id])

    const run = useMutation({
        mutationFn: () => apiSend("POST", `${base}/invoices/${target!.id}/void`, { reason, note: note.trim() || null }),
        onSuccess: () => {
            const id = target!.id
            void queryClient.invalidateQueries()
            onOpenChange(false)
            onVoided?.(id)
        },
    })

    const needsNote = reason === "other" && !note.trim()
    return (
        <DialogPrimitive.Root open={!!target} onOpenChange={onOpenChange}>
            <DialogPrimitive.Portal>
                <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-slate-900/35 backdrop-blur-[3px] data-open:animate-in data-open:fade-in-0" />
                <DialogPrimitive.Content className="fixed top-1/2 left-1/2 z-50 max-h-[calc(100vh-2rem)] w-[calc(100%-2rem)] max-w-[480px] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-2xl border-t-[5px] border-red-600 bg-white text-slate-900 shadow-2xl outline-none data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95">
                    <div className="p-6 sm:p-7">
                        <div className="flex items-center gap-3.5">
                            <span className="flex size-12 shrink-0 items-center justify-center rounded-full bg-red-100 text-red-600 [&_svg]:size-6">
                                <Ban />
                            </span>
                            <DialogPrimitive.Title className="text-xl font-semibold text-slate-900">Void This Invoice?</DialogPrimitive.Title>
                        </div>
                        <DialogPrimitive.Description asChild>
                            <div>
                                {target && <InvoiceSummaryCard number={target.invoice_number} customer={target.customer} amount={target.amount} sub={target.sub} />}
                                <fieldset className="mt-5">
                                    <legend className="mb-2 text-sm font-semibold text-slate-800">
                                        Why are you voiding it? <span className="text-red-600">*</span>
                                    </legend>
                                    <div className="flex flex-col gap-2">
                                        {VOID_REASONS.map((r) => (
                                            <label key={r.value} className="flex cursor-pointer items-center gap-2.5 text-sm text-slate-700">
                                                <input
                                                    type="radio"
                                                    name="void-reason"
                                                    value={r.value}
                                                    checked={reason === r.value}
                                                    onChange={() => setReason(r.value)}
                                                    className="size-4 accent-red-600"
                                                />
                                                {r.label}
                                            </label>
                                        ))}
                                    </div>
                                </fieldset>
                                <label htmlFor="void-note" className="mt-4 block text-sm font-semibold text-slate-800">
                                    Note {reason === "other" ? <span className="text-red-600">*</span> : <span className="font-normal text-slate-500">(optional)</span>}
                                </label>
                                <textarea
                                    id="void-note"
                                    rows={2}
                                    maxLength={500}
                                    value={note}
                                    onChange={(e) => setNote(e.target.value)}
                                    placeholder="e.g. Hours were 160, not 168. Re-issued as a new invoice."
                                    className="mt-1.5 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                                />
                                <div className="mt-3.5 rounded-xl bg-red-50 px-3.5 py-2.5 text-sm leading-relaxed text-red-800">
                                    ⚠ A void can't be undone. The invoice moves to the Archive and stays there for your records with its number
                                    {target ? ` (${target.invoice_number} won't be used again)` : ""}. Its reminders stop. To bill again, use{" "}
                                    <b>Duplicate</b>: it makes a new invoice with a new number.
                                </div>
                                {run.isError && <p className="mt-3 text-sm text-red-700">{(run.error as Error).message}</p>}
                            </div>
                        </DialogPrimitive.Description>
                        <div className="mt-6 flex flex-wrap justify-end gap-2.5">
                            <DialogPrimitive.Close asChild>
                                <button type="button" autoFocus className="rounded-full border-[1.5px] border-slate-300 bg-white px-5 py-2.5 font-semibold text-slate-700 hover:bg-slate-50">
                                    Cancel
                                </button>
                            </DialogPrimitive.Close>
                            <button
                                type="button"
                                disabled={!reason || needsNote || run.isPending}
                                onClick={() => run.mutate()}
                                className="inline-flex items-center gap-2 rounded-full bg-red-600 px-5 py-2.5 font-semibold text-white hover:bg-red-700 disabled:cursor-not-allowed disabled:opacity-50 [&_svg]:size-4"
                            >
                                <Ban />
                                {run.isPending ? "Voiding…" : "Void Invoice"}
                            </button>
                        </div>
                    </div>
                </DialogPrimitive.Content>
            </DialogPrimitive.Portal>
        </DialogPrimitive.Root>
    )
}
