import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { CircleCheck, Paperclip, TriangleAlert } from "lucide-react"
import { apiDownload, apiGet, apiSend } from "@/lib/api"
import { formatDate } from "@/lib/format"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"

type Sent = { id: string; to: string[]; status: "sent" | "failed"; error: string | null; sent_at: string; sent_by: string | null }
type EmailForm = {
    senders: { id: string; address: string }[]
    from_id: string | null
    to: string | null
    cc: string[]
    subject: string
    message: string
    attachment: string
    reminder: boolean
    history: Sent[]
}

/** The last email sent for this invoice, for the line under the title ("Emailed to … on …"). */
export function useInvoiceEmails(base: string, invoiceId: string | undefined) {
    return useQuery({
        queryKey: ["invoice-email", base, invoiceId],
        queryFn: () => apiGet<EmailForm>(`${base}/invoices/${invoiceId}/email`),
        enabled: !!base && !!invoiceId,
    })
}

export function EmailedLine({ history }: { history: Sent[] | undefined }) {
    const last = history?.find((h) => h.status === "sent")
    if (!last) return null
    return (
        <p className="mt-1 flex items-center gap-1.5 text-sm text-slate-500">
            <CircleCheck className="size-4 text-emerald-600" />
            Emailed to {last.to.join(", ")} on {formatDate(last.sent_at.slice(0, 10))}
        </p>
    )
}

/** "Send by email": from a connected mailbox, filled in from the invoice; PDF attached. */
export function EmailInvoiceDialog({
    open,
    onOpenChange,
    base,
    invoiceId,
}: {
    open: boolean
    onOpenChange: (open: boolean) => void
    base: string
    invoiceId: string
}) {
    const queryClient = useQueryClient()
    const formQ = useInvoiceEmails(base, invoiceId)
    const form = formQ.data
    const [fromId, setFromId] = useState("")
    const [to, setTo] = useState("")
    const [cc, setCc] = useState("")
    const [subject, setSubject] = useState("")
    const [message, setMessage] = useState("")
    const [done, setDone] = useState<string | null>(null)

    // fill the fields each time the dialog opens
    useEffect(() => {
        if (!open) return
        setDone(null)
        send.reset()
        void formQ.refetch().then(({ data }) => {
            if (!data) return
            setFromId(data.from_id ?? "")
            setTo(data.to ?? "")
            setCc((data.cc ?? []).join(", "))
            setSubject(data.subject)
            setMessage(data.message)
        })
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [open])

    const split = (v: string) => v.split(/[\s,;]+/).filter(Boolean)
    const send = useMutation({
        mutationFn: () =>
            apiSend<{ email: Sent; invoice_status: string }>("POST", `${base}/invoices/${invoiceId}/email`, {
                from_id: fromId,
                to: split(to),
                cc: split(cc),
                subject,
                message,
            }),
        onSuccess: (r) => {
            setDone(r.email.to.join(", "))
            void queryClient.invalidateQueries()
        },
        onError: () => void formQ.refetch(), // the failed try shows in the history
    })

    const noMailbox = form && form.senders.length === 0
    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="sm:max-w-xl">
                <DialogHeader>
                    <DialogTitle>{form?.reminder ? "Send A Reminder By Email" : "Send Invoice By Email"}</DialogTitle>
                </DialogHeader>

                {formQ.isLoading && <p className="py-6 text-center text-sm text-slate-500">Loading…</p>}

                {noMailbox && (
                    <div className="flex flex-col gap-3 rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
                        <p className="flex items-start gap-2">
                            <TriangleAlert className="mt-0.5 size-4 shrink-0" />
                            Connect a mailbox first. Invoices are sent from it with its app password (the same one that reads timesheets).
                        </p>
                        <Link to="/sales/bill-from-timesheets" className="font-semibold text-blue-700 hover:underline" onClick={() => onOpenChange(false)}>
                            Open Timesheets By Email
                        </Link>
                    </div>
                )}

                {done && (
                    <div className="flex flex-col items-center gap-3 py-6 text-center">
                        <CircleCheck className="size-10 text-emerald-600" />
                        <p className="text-base font-semibold text-slate-900">Sent to {done}</p>
                        <p className="text-sm text-slate-500">It's in your mailbox's Sent folder too. Replies come to that mailbox.</p>
                        <Button variant="outline" onClick={() => onOpenChange(false)}>
                            Done
                        </Button>
                    </div>
                )}

                {form && !noMailbox && !done && (
                    <form
                        className="flex flex-col gap-4"
                        onSubmit={(e) => {
                            e.preventDefault()
                            send.mutate()
                        }}
                    >
                        <div className="flex flex-col gap-2">
                            <Label>From</Label>
                            <Select value={fromId} onValueChange={setFromId}>
                                <SelectTrigger className="w-full">
                                    <SelectValue placeholder="Pick a mailbox" />
                                </SelectTrigger>
                                <SelectContent>
                                    {form.senders.map((s) => (
                                        <SelectItem key={s.id} value={s.id}>
                                            {s.address}
                                        </SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                        </div>
                        <div className="flex flex-col gap-4">
                            <div className="flex flex-col gap-2">
                                <Label htmlFor="em-to">To</Label>
                                <Input id="em-to" type="text" inputMode="email" placeholder="customer@company.com" value={to} onChange={(e) => setTo(e.target.value)} />
                            </div>
                            <div className="flex flex-col gap-2">
                                <Label htmlFor="em-cc">CC (optional)</Label>
                                <Input id="em-cc" type="text" inputMode="email" placeholder="Separate with commas" value={cc} onChange={(e) => setCc(e.target.value)} />
                            </div>
                        </div>
                        {!form.to && !to && (
                            <p className="-mt-2 text-xs text-amber-700">
                                No email found for this customer (in their details or documents). Type it in.
                            </p>
                        )}
                        <div className="flex flex-col gap-2">
                            <Label htmlFor="em-subject">Subject</Label>
                            <Input id="em-subject" value={subject} onChange={(e) => setSubject(e.target.value)} />
                        </div>
                        <div className="flex flex-col gap-2">
                            <Label htmlFor="em-message">Message</Label>
                            <Textarea id="em-message" rows={9} value={message} onChange={(e) => setMessage(e.target.value)} />
                        </div>
                        <p className="flex items-center gap-2 rounded-md bg-slate-50 px-3 py-2 text-sm text-slate-700">
                            <Paperclip className="size-4 text-slate-500" />
                            {form.attachment}
                        </p>
                        {send.isError && (
                            <div className="flex flex-col gap-2 rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">
                                <p className="flex items-start gap-2">
                                    <TriangleAlert className="mt-0.5 size-4 shrink-0" />
                                    {(send.error as Error).message}
                                </p>
                                <button
                                    type="button"
                                    onClick={() =>
                                        apiDownload(`${base}/invoices/${invoiceId}/pdf`, undefined, form.attachment).catch(() =>
                                            alert("Couldn't download the PDF.")
                                        )
                                    }
                                    className="self-start font-semibold text-blue-700 hover:underline"
                                >
                                    Download the PDF to send it yourself
                                </button>
                            </div>
                        )}
                        <div className="flex justify-end gap-2">
                            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
                                Cancel
                            </Button>
                            <Button type="submit" disabled={!fromId || !to.trim() || !subject.trim() || send.isPending}>
                                {send.isPending ? "Sending…" : "Send"}
                            </Button>
                        </div>
                    </form>
                )}
            </DialogContent>
        </Dialog>
    )
}
