import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { AlarmClock, CircleCheck, TriangleAlert } from "lucide-react"
import { apiGet, apiSend } from "@/lib/api"
import { formatDate } from "@/lib/format"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"

type Rule = { offset_days: number; label: string; enabled: boolean }
type ReminderSettings = {
    enabled: boolean
    senders: { id: string; address: string }[]
    from_id: string | null
    cc: string
    rules: Rule[]
    started_on: string | null
    last_run: string | null
    send_hour: number
}

export function useReminderSettings(base: string) {
    return useQuery({
        queryKey: ["payment-reminders", base],
        queryFn: () => apiGet<ReminderSettings>(`${base}/payment-reminders`),
        enabled: !!base,
    })
}

/** Button for the Invoices page header: shows On / Off and opens the settings. */
export function PaymentRemindersButton({ base, onClick }: { base: string; onClick: () => void }) {
    const q = useReminderSettings(base)
    const on = q.data?.enabled
    return (
        <button
            type="button"
            onClick={onClick}
            className="flex items-center gap-2 rounded-full border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-800 hover:bg-slate-50"
        >
            <AlarmClock className="size-4 text-blue-700" />
            Payment Reminders
            {q.data && (
                <span
                    className={cn(
                        "rounded-full px-2 py-0.5 text-[11px] font-bold tracking-wide",
                        on ? "bg-emerald-100 text-emerald-800" : "bg-slate-100 text-slate-600"
                    )}
                >
                    {on ? "ON" : "OFF"}
                </span>
            )}
        </button>
    )
}

/** Settings: switch on, when they go, which mailbox. They're emailed by themselves once a day. */
export function PaymentRemindersDialog({ open, onOpenChange, base }: { open: boolean; onOpenChange: (o: boolean) => void; base: string }) {
    const queryClient = useQueryClient()
    const q = useReminderSettings(base)
    const s = q.data
    const [enabled, setEnabled] = useState(false)
    const [rules, setRules] = useState<Record<number, boolean>>({})
    const [fromId, setFromId] = useState("")
    const [cc, setCc] = useState("")
    const [saved, setSaved] = useState(false)

    useEffect(() => {
        if (!open) return
        setSaved(false)
        save.reset()
        runNow.reset()
        void q.refetch().then(({ data }) => {
            if (!data) return
            setEnabled(data.enabled)
            setRules(Object.fromEntries(data.rules.map((r) => [r.offset_days, r.enabled])))
            setFromId(data.from_id ?? "")
            setCc(data.cc ?? "")
        })
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [open])

    const save = useMutation({
        mutationFn: () => apiSend<ReminderSettings>("PATCH", `${base}/payment-reminders`, { enabled, from_id: fromId || null, cc, rules }),
        onSuccess: () => {
            setSaved(true)
            void queryClient.invalidateQueries()
        },
    })
    const runNow = useMutation({
        mutationFn: () => apiSend<{ sent: number; failed: number }>("POST", `${base}/payment-reminders/run`),
        onSuccess: () => void queryClient.invalidateQueries(),
    })

    const noMailbox = s && s.senders.length === 0
    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="sm:max-w-lg">
                <DialogHeader>
                    <DialogTitle>Payment Reminders</DialogTitle>
                </DialogHeader>
                {!s && <p className="py-6 text-center text-sm text-slate-500">Loading…</p>}
                {s && (
                    <div className="flex flex-col gap-5">
                        <p className="text-sm text-slate-600">
                            Emailed by themselves every day after {s.send_hour}:00 to customers with money due, from your mailbox,
                            invoice attached. No drafts to check.
                        </p>

                        <label className="flex items-center justify-between gap-4 rounded-lg border border-slate-200 p-3">
                            <span className="font-semibold text-slate-900">Send payment reminders</span>
                            <button
                                type="button"
                                role="switch"
                                aria-checked={enabled}
                                onClick={() => setEnabled((v) => !v)}
                                className={cn(
                                    "relative h-6 w-11 shrink-0 rounded-full transition-colors",
                                    enabled ? "bg-blue-600" : "bg-slate-300"
                                )}
                            >
                                <span
                                    className={cn(
                                        "absolute top-0.5 left-0.5 size-5 rounded-full bg-white shadow transition-transform",
                                        enabled && "translate-x-5"
                                    )}
                                />
                            </button>
                        </label>

                        <fieldset className={cn("flex flex-col gap-2", !enabled && "opacity-50")} disabled={!enabled}>
                            <legend className="mb-1 text-sm font-semibold text-slate-800">When</legend>
                            {s.rules.map((r) => (
                                <label key={r.offset_days} className="flex items-center gap-2.5 text-sm text-slate-700">
                                    <input
                                        type="checkbox"
                                        className="size-4 accent-blue-600"
                                        checked={!!rules[r.offset_days]}
                                        onChange={(e) => setRules((x) => ({ ...x, [r.offset_days]: e.target.checked }))}
                                    />
                                    {r.label}
                                </label>
                            ))}
                        </fieldset>

                        {noMailbox ? (
                            <p className="flex items-start gap-2 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-900">
                                <TriangleAlert className="mt-0.5 size-4 shrink-0" />
                                <span>
                                    Connect a mailbox first: reminders are sent from it.{" "}
                                    <Link to="/sales/bill-from-timesheets" className="font-semibold text-blue-700 hover:underline" onClick={() => onOpenChange(false)}>
                                        Timesheets By Email
                                    </Link>
                                </span>
                            </p>
                        ) : (
                            <div className={cn("grid gap-4", !enabled && "opacity-50")}>
                                <div className="flex flex-col gap-2">
                                    <Label>From</Label>
                                    <Select value={fromId} onValueChange={setFromId}>
                                        <SelectTrigger className="w-full">
                                            <SelectValue placeholder="Pick a mailbox" />
                                        </SelectTrigger>
                                        <SelectContent>
                                            {s.senders.map((m) => (
                                                <SelectItem key={m.id} value={m.id}>
                                                    {m.address}
                                                </SelectItem>
                                            ))}
                                        </SelectContent>
                                    </Select>
                                </div>
                                <div className="flex flex-col gap-2">
                                    <Label htmlFor="rem-cc">CC a copy to (optional)</Label>
                                    <Input id="rem-cc" placeholder="you@company.com" value={cc} onChange={(e) => setCc(e.target.value)} disabled={!enabled} />
                                </div>
                            </div>
                        )}

                        <p className="text-xs text-slate-500">
                            Each reminder goes once per invoice. Reminders dated before you switch them on aren't sent. They stop when the
                            invoice is paid, cancelled or archived; pause one invoice from its page.
                            {s.last_run && ` Last run: ${formatDate(s.last_run.slice(0, 10))}.`}
                        </p>

                        {save.isError && (
                            <p className="flex items-start gap-2 rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">
                                <TriangleAlert className="mt-0.5 size-4 shrink-0" />
                                {(save.error as Error).message}
                            </p>
                        )}
                        {saved && !save.isPending && (
                            <p className="flex items-center gap-2 text-sm font-medium text-emerald-700">
                                <CircleCheck className="size-4" />
                                {enabled ? "Saved. Reminders will go by themselves." : "Saved. Reminders are off."}
                            </p>
                        )}
                        {runNow.isSuccess && (
                            <p className="text-sm text-slate-700">
                                {runNow.data.sent} reminder{runNow.data.sent === 1 ? "" : "s"} sent
                                {runNow.data.failed ? `, ${runNow.data.failed} couldn't go (see the bell)` : ""}.
                            </p>
                        )}
                        {runNow.isError && <p className="text-sm text-red-700">{(runNow.error as Error).message}</p>}

                        <div className="flex flex-wrap items-center justify-between gap-2">
                            {s.enabled ? (
                                <button
                                    type="button"
                                    onClick={() => runNow.mutate()}
                                    disabled={runNow.isPending}
                                    className="text-sm font-semibold text-blue-700 hover:underline disabled:opacity-50"
                                >
                                    {runNow.isPending ? "Sending…" : "Send today's reminders now"}
                                </button>
                            ) : (
                                <span />
                            )}
                            <div className="flex gap-2">
                                <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
                                    Close
                                </Button>
                                <Button type="button" onClick={() => save.mutate()} disabled={save.isPending || (enabled && !fromId)}>
                                    {save.isPending ? "Saving…" : "Save"}
                                </Button>
                            </div>
                        </div>
                    </div>
                )}
            </DialogContent>
        </Dialog>
    )
}

type InvoiceReminders = {
    enabled: boolean
    paused: boolean
    next: { date: string; label: string } | null
    history: { label: string; status: string; at: string }[]
    /** the customer is archived: no reminders go */
    customer_archived?: boolean
}

/** Under the invoice title: the next reminder and Pause / Resume. */
export function InvoiceReminderLine({ base, invoiceId }: { base: string; invoiceId: string }) {
    const queryClient = useQueryClient()
    const q = useQuery({
        queryKey: ["invoice-reminders", base, invoiceId],
        queryFn: () => apiGet<InvoiceReminders>(`${base}/invoices/${invoiceId}/reminders`),
        enabled: !!base,
    })
    const pause = useMutation({
        mutationFn: (paused: boolean) => apiSend<InvoiceReminders>("POST", `${base}/invoices/${invoiceId}/reminders`, { paused }),
        onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["invoice-reminders"] }),
    })
    const r = q.data
    if (!r || !r.enabled) return null
    const lastSent = [...r.history].reverse().find((h) => h.status === "sent")
    if (r.customer_archived && !r.paused) {
        return (
            <p className="mt-1 flex items-center gap-1.5 text-sm text-slate-500">
                <AlarmClock className="size-4 text-slate-400" />
                No reminders: the customer is archived (restore it to start them again)
            </p>
        )
    }
    if (r.paused) {
        return (
            <p className="mt-1 flex items-center gap-1.5 text-sm text-slate-500">
                <AlarmClock className="size-4 text-slate-400" />
                Reminders paused for this invoice ·
                <button type="button" onClick={() => pause.mutate(false)} className="font-semibold text-blue-700 hover:underline">
                    Resume
                </button>
            </p>
        )
    }
    if (!r.next && !lastSent) return null
    return (
        <p className="mt-1 flex flex-wrap items-center gap-1.5 text-sm text-slate-500">
            <AlarmClock className="size-4 text-blue-600" />
            {r.next ? `Next reminder: ${formatDate(r.next.date)} (${r.next.label.toLowerCase()})` : "No more reminders due"}
            {lastSent && ` · last sent ${formatDate(lastSent.at.slice(0, 10))}`}
            {r.next && (
                <>
                    {" ·"}
                    <button type="button" onClick={() => pause.mutate(true)} className="font-semibold text-blue-700 hover:underline">
                        Pause Reminders
                    </button>
                </>
            )}
        </p>
    )
}
