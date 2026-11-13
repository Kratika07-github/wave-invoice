import type { ReactNode } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Archive, ArchiveRestore, CircleAlert, LoaderCircle, Trash2 } from "lucide-react"
import { Link } from "react-router-dom"
import { Dialog as DialogPrimitive } from "radix-ui"
import { apiGet, apiSend } from "@/lib/api"

/** Archived customers: kept for the records (they have invoices), hidden
 * from lists and pickers, restorable. Like QuickBooks "Make inactive". */

export type ArchivableCustomer = { id: string; name: string; company?: string | null; archived_at?: string | null }

type DeleteCheck = {
    invoices: number
    void: number
    estimates: number
    unpaid: { id: string; number: string; amount_due: string; currency: string }[]
    unpaid_totals: { currency: string; amount: string }[]
    can_delete: boolean
    can_archive: boolean
    archived: boolean
}

export const isArchived = (c: { archived_at?: string | null } | null | undefined) => !!c?.archived_at

const money = (t: { currency: string; amount: string }[]) =>
    t.map((x) => `${x.currency} ${Number(x.amount).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`).join(" + ")

const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`

function refresh(qc: ReturnType<typeof useQueryClient>) {
    void qc.invalidateQueries({ queryKey: ["customers"] })
    void qc.invalidateQueries({ queryKey: ["customer"] })
    void qc.invalidateQueries({ queryKey: ["document-inbox"] })
    void qc.invalidateQueries({ queryKey: ["customer-document-counts"] })
}

export function useRestoreCustomer(businessId: string) {
    const qc = useQueryClient()
    return useMutation({
        mutationFn: (customerId: string) => apiSend("POST", `/api/businesses/${businessId}/customers/${customerId}/restore`),
        onSuccess: () => refresh(qc),
    })
}

/** Delete Customer: deletes when it has no invoices; otherwise offers Archive
 * (or, while it still owes money, says what to do first). */
export function DeleteCustomerDialog({
    open,
    onOpenChange,
    businessId,
    customer,
    onDeleted,
}: {
    open: boolean
    onOpenChange: (open: boolean) => void
    businessId: string
    customer: ArchivableCustomer
    onDeleted: () => void
}) {
    const qc = useQueryClient()
    const url = `/api/businesses/${businessId}/customers/${customer.id}`
    const name = customer.company || customer.name
    const check = useQuery({
        queryKey: ["customer-delete-check", customer.id],
        queryFn: () => apiGet<DeleteCheck>(`${url}/delete-check`),
        enabled: open,
        staleTime: 0,
    })
    const remove = useMutation({
        mutationFn: () => apiSend("DELETE", url),
        onSuccess: () => {
            refresh(qc)
            onOpenChange(false)
            onDeleted()
        },
    })
    const archive = useMutation({
        mutationFn: () => apiSend("POST", `${url}/archive`),
        onSuccess: () => {
            refresh(qc)
            onOpenChange(false)
        },
    })
    const c = check.data
    const error = (remove.error || archive.error || check.error) as Error | null
    const records = c ? [plural(c.invoices, "invoice") + (c.void ? ` (${c.void} void)` : ""), c.estimates ? plural(c.estimates, "estimate") : null]
        .filter((x) => x && !x.startsWith("0 "))
        .join(" and ") : ""

    const title = `Delete ${name}?`
    let body: ReactNode = (
        <p className="flex items-center gap-2 text-sm text-slate-600">
            <LoaderCircle className="size-4 animate-spin" /> Checking…
        </p>
    )
    let actions: ReactNode = null
    if (c?.can_delete) {
        body = <p className="text-sm text-slate-700">This can't be undone. Their uploaded documents are deleted too.</p>
        actions = (
            <button
                type="button"
                disabled={remove.isPending}
                onClick={() => remove.mutate()}
                className="inline-flex items-center gap-2 rounded-md bg-red-600 px-4 py-2 text-sm font-semibold text-white hover:bg-red-700 disabled:opacity-50 [&_svg]:size-4"
            >
                <Trash2 /> {remove.isPending ? "Deleting…" : "Delete Customer"}
            </button>
        )
    } else if (c && c.archived) {
        body = (
            <div className="flex items-start gap-2 rounded-md bg-slate-50 px-3 py-3 text-sm text-slate-700">
                <Archive className="mt-0.5 size-4 shrink-0" />
                <span>
                    This customer has <b>{records}</b>, so it's kept for your records and can't be deleted. It's already archived
                    (hidden from your lists).
                </span>
            </div>
        )
    } else if (c) {
        const n = c.unpaid.length
        body = (
            <div className="flex flex-col gap-3">
                <div className="flex items-start gap-2 rounded-md bg-blue-50 px-3 py-3 text-sm text-blue-950">
                    <Archive className="mt-0.5 size-4 shrink-0" />
                    <span>
                        This customer has <b>{records}</b>, so it's kept for your records and can't be deleted.
                        <br />
                        <br />
                        <b>Archive it instead?</b> It disappears from your lists and the New Invoice customer list. Its invoices, documents and
                        statements stay, and you can restore it any time.
                    </span>
                </div>
                {n > 0 && (
                    <div className="flex items-start gap-2 rounded-md bg-amber-50 px-3 py-3 text-sm text-amber-900">
                        <CircleAlert className="mt-0.5 size-4 shrink-0" />
                        <span>
                            {name} still owes <b>{money(c.unpaid_totals)}</b> on <b>{plural(n, "unpaid invoice")}</b> (
                            {c.unpaid.slice(0, 5).map((u, i) => (
                                <span key={u.id}>
                                    {i > 0 && ", "}
                                    <Link to={`/sales/invoices/${u.id}`} className="font-semibold text-blue-700 hover:underline" onClick={() => onOpenChange(false)}>
                                        {u.number}
                                    </Link>
                                </span>
                            ))}
                            {n > 5 ? "…" : ""}). {n === 1 ? "It stays" : "They stay"} unpaid in your Invoices list and you can still record
                            payments, but <b>payment reminders for {n === 1 ? "it" : "them"} stop</b> while the customer is archived.
                        </span>
                    </div>
                )}
            </div>
        )
        actions = (
            <button
                type="button"
                disabled={archive.isPending}
                onClick={() => archive.mutate()}
                className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50 [&_svg]:size-4"
            >
                <Archive /> {archive.isPending ? "Archiving…" : n > 0 ? "Archive Anyway" : "Archive Customer"}
            </button>
        )
    }

    return (
        <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
            <DialogPrimitive.Portal>
                <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-slate-900/35 backdrop-blur-[3px]" />
                <DialogPrimitive.Content className="fixed top-1/2 left-1/2 z-50 w-[calc(100%-2rem)] max-w-[460px] -translate-x-1/2 -translate-y-1/2 rounded-xl bg-white p-6 text-slate-900 shadow-2xl outline-none">
                    <DialogPrimitive.Title className="mb-3 text-lg font-semibold">{title}</DialogPrimitive.Title>
                    <DialogPrimitive.Description asChild>
                        <div>
                            {body}
                            {error && <p className="mt-3 text-sm text-red-700">{error.message}</p>}
                        </div>
                    </DialogPrimitive.Description>
                    <div className="mt-5 flex flex-wrap justify-end gap-2">
                        <DialogPrimitive.Close asChild>
                            <button type="button" className="rounded-md border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-800 hover:bg-slate-50">
                                {actions ? "Cancel" : "Close"}
                            </button>
                        </DialogPrimitive.Close>
                        {actions}
                    </div>
                </DialogPrimitive.Content>
            </DialogPrimitive.Portal>
        </DialogPrimitive.Root>
    )
}

/** On an archived customer's page. */
export function ArchivedBanner({ businessId, customer }: { businessId: string; customer: ArchivableCustomer }) {
    const restore = useRestoreCustomer(businessId)
    if (!customer.archived_at) return null
    const on = new Date(customer.archived_at).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })
    return (
        <div className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-md border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-700">
            <span className="flex items-center gap-2">
                <Archive className="size-4 shrink-0 text-slate-500" />
                Archived on {on}. Hidden from your lists; its invoices, documents and statements are kept.
            </span>
            <button
                type="button"
                disabled={restore.isPending}
                onClick={() => restore.mutate(customer.id)}
                className="inline-flex items-center gap-1.5 rounded-md bg-blue-600 px-4 py-2 font-semibold text-white hover:bg-blue-700 disabled:opacity-50 [&_svg]:size-4"
            >
                <ArchiveRestore /> {restore.isPending ? "Restoring…" : "Restore Customer"}
            </button>
            {restore.isError && <p className="w-full text-red-700">{(restore.error as Error).message}</p>}
        </div>
    )
}
