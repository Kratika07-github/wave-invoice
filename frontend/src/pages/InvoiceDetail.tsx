import { useState } from "react"
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowLeft, Copy, Download, FileText, Mail, Pencil } from "lucide-react"
import { api, apiDownload, apiGet, apiSend } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { formatCurrency } from "@/lib/currency"
import { formatDate } from "@/lib/format"
import { PAYMENT_TERMS } from "@/lib/invoice-math"
import type { Attachment, CustomerLite, InvoiceFull } from "@/lib/invoice-types"
import { DocumentView, viewFromInvoice } from "@/components/invoice-editor/DocumentView"
import { StatusBadge } from "@/components/StatusBadge"
import { AiApprovalPanel, isAwaitingApproval } from "@/components/invoices/AiApproval"
import { EmailInvoiceDialog, EmailedLine, useInvoiceEmails } from "@/components/invoices/EmailInvoiceDialog"
import { InvoiceReminderLine } from "@/components/invoices/PaymentReminders"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"

// Mirrors _ALLOWED_TRANSITIONS in backend/app/api/invoices.py.
const NEXT_STATUS_OPTIONS: Record<string, string[]> = {
    draft: ["sent", "cancelled"],
    sent: ["viewed", "overdue", "cancelled"],
    viewed: ["overdue", "cancelled"],
    partially_paid: ["overdue", "cancelled"],
    overdue: ["cancelled"],
    paid: [],
    cancelled: [],
}
const EDITABLE = ["draft", "sent", "viewed", "partially_paid", "overdue"]
const OPEN = ["sent", "viewed", "partially_paid", "overdue"]

type Payment = { id: string; amount: string; payment_date: string; method: string; reference: string | null }

export default function InvoiceDetail() {
    const { id } = useParams<{ id: string }>()
    const { business, logoVersion } = useBusiness()
    const queryClient = useQueryClient()
    const navigate = useNavigate()
    const [searchParams] = useSearchParams()

    const [paymentDialogOpen, setPaymentDialogOpen] = useState(() => searchParams.get("pay") === "1")
    const [paymentAmount, setPaymentAmount] = useState("")
    const [paymentMethod, setPaymentMethod] = useState("upi")
    const [paymentDate, setPaymentDate] = useState(() => new Date().toISOString().slice(0, 10))
    const [paymentRef, setPaymentRef] = useState("")
    const [emailOpen, setEmailOpen] = useState(false)

    const base = business ? `/api/businesses/${business.id}` : ""
    const invoiceQ = useQuery({
        queryKey: ["invoice-full", business?.id, id],
        queryFn: () => apiGet<InvoiceFull>(`${base}/invoices/${id}`),
        enabled: !!business && !!id,
        staleTime: 0,
    })
    const invoice = invoiceQ.data
    const emailsQ = useInvoiceEmails(base, id)
    const customerQ = useQuery({
        queryKey: ["customer", business?.id, invoice?.customer_id],
        queryFn: () => apiGet<CustomerLite>(`${base}/customers/${invoice!.customer_id}`),
        enabled: !!business && !!invoice,
    })
    const paymentsQ = useQuery({
        queryKey: ["invoice-payments", business?.id, id],
        queryFn: () => apiGet<Payment[]>(`${base}/invoices/${id}/payments`),
        enabled: !!business && !!id,
    })
    const attachmentsQ = useQuery({
        queryKey: ["invoice-attachments", business?.id, id],
        queryFn: () => apiGet<Attachment[]>(`${base}/invoices/${id}/attachments`),
        enabled: !!business && !!id,
    })

    const refreshAll = () => {
        for (const key of ["invoice-full", "invoices", "invoice-summary", "invoice-payments", "dashboard"]) {
            queryClient.invalidateQueries({ queryKey: [key] })
        }
    }

    const updateStatus = useMutation({
        mutationFn: (status: string) => apiSend("POST", `${base}/invoices/${id}/status`, { status }),
        onSuccess: refreshAll,
        onError: (e) => alert((e as Error).message),
    })

    const recordPayment = useMutation({
        mutationFn: async () => {
            const { error } = await api.POST("/api/businesses/{business_id}/invoices/{invoice_id}/payments", {
                params: { path: { business_id: business!.id, invoice_id: id! } },
                body: {
                    amount: paymentAmount,
                    method: paymentMethod as never,
                    payment_date: paymentDate,
                    reference: paymentRef.trim() || null,
                },
            })
            if (error) throw new Error((error as unknown as { detail?: string }).detail ?? "Failed to record payment")
        },
        onSuccess: () => {
            refreshAll()
            setPaymentAmount("")
            setPaymentRef("")
            setPaymentDialogOpen(false)
        },
    })

    const duplicate = useMutation({
        mutationFn: () => apiSend<InvoiceFull>("POST", `${base}/invoices/${id}/duplicate`),
        onSuccess: (copy) => {
            refreshAll()
            navigate(`/sales/invoices/${copy.id}/edit`)
        },
        onError: (e) => alert((e as Error).message),
    })

    if (!business) return null
    if (invoiceQ.isLoading) return <div className="h-96 animate-pulse rounded-lg bg-slate-100" />
    if (invoiceQ.isError || !invoice) return <p className="text-red-600">Invoice not found.</p>

    const cur = invoice.currency
    // An AI invoice can't be sent before it's approved.
    const nextStatuses = (NEXT_STATUS_OPTIONS[invoice.status] ?? []).filter((s) => !(s === "sent" && isAwaitingApproval(invoice)))
    const canPay = OPEN.includes(invoice.status) && parseFloat(invoice.amount_due) > 0
    const customer = customerQ.data

    function openPayment(open: boolean) {
        if (open && invoice) setPaymentAmount(parseFloat(invoice.amount_due).toFixed(2))
        setPaymentDialogOpen(open)
    }

    return (
        <div className="mx-auto max-w-5xl pb-16">
            <Link to="/sales/invoices" className="mb-4 inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800">
                <ArrowLeft className="size-4" />
                Back To Invoices
            </Link>

            <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
                <div>
                    <div className="flex items-center gap-3">
                        <h1 className="text-3xl font-semibold text-slate-900">Invoice #{invoice.invoice_number}</h1>
                        <StatusBadge status={invoice.status} />
                    </div>
                    <EmailedLine history={emailsQ.data?.history} />
                    <InvoiceReminderLine base={base} invoiceId={invoice.id} />
                </div>
                <div className="flex flex-wrap gap-2">
                    {EDITABLE.includes(invoice.status) && (
                        <Button variant="outline" onClick={() => navigate(`/sales/invoices/${invoice.id}/edit`)}>
                            <Pencil /> Edit
                        </Button>
                    )}
                    <Button
                        variant="outline"
                        onClick={() =>
                            apiDownload(`${base}/invoices/${invoice.id}/pdf`, undefined, `${invoice.invoice_number}.pdf`).catch(() =>
                                alert("Couldn't download the PDF.")
                            )
                        }
                    >
                        <Download /> PDF
                    </Button>
                    {invoice.status !== "cancelled" && !isAwaitingApproval(invoice) && (
                        <Button variant="outline" onClick={() => setEmailOpen(true)}>
                            <Mail /> Send By Email
                        </Button>
                    )}
                    <Button variant="outline" onClick={() => duplicate.mutate()} disabled={duplicate.isPending}>
                        <Copy /> Duplicate
                    </Button>
                    {nextStatuses.length > 0 && (
                        <Select onValueChange={(v) => updateStatus.mutate(v)}>
                            <SelectTrigger className="w-44">
                                <SelectValue placeholder="Change Status" />
                            </SelectTrigger>
                            <SelectContent>
                                {nextStatuses.map((s) => (
                                    <SelectItem key={s} value={s}>
                                        Mark As {s.replace("_", " ")}
                                    </SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                    )}
                    {canPay && <Button onClick={() => openPayment(true)}>Record A Payment</Button>}
                </div>
            </div>

            <AiApprovalPanel businessId={business.id} invoiceId={invoice.id} status={invoice.status} fill={invoice.fill_source} reviewCount={invoice.review_fields?.length ?? 0} onApproved={() => setEmailOpen(true)} />

            <div className="mb-8 grid grid-cols-2 gap-4 rounded-lg border border-slate-200 bg-white p-5 sm:grid-cols-4">
                <Fact label="Customer" value={customer ? customer.company || customer.name : "—"} />
                <Fact label="Amount Due" value={formatCurrency(invoice.amount_due, cur)} />
                <Fact label="Due On" value={formatDate(invoice.due_date)} />
                <Fact label="Total" value={formatCurrency(invoice.total, cur)} />
            </div>

            {/* The invoice as the customer sees it (same component as the editor's Preview) */}
            <div className="mb-8">
                <DocumentView
                    doc={viewFromInvoice(
                        invoice,
                        customer ?? null,
                        invoice.payment_terms && invoice.payment_terms !== "custom"
                            ? PAYMENT_TERMS.find((t) => t.value === invoice.payment_terms)?.label ?? null
                            : null
                    )}
                    business={business}
                    logoVersion={logoVersion}
                />
            </div>

            {(invoice.tags.length > 0 || (attachmentsQ.data?.length ?? 0) > 0) && (
                <div className="mb-8 grid gap-6 sm:grid-cols-2">
                    {invoice.tags.length > 0 && (
                        <div>
                            <h3 className="mb-2 font-semibold text-slate-900">Tags</h3>
                            <div className="flex flex-wrap gap-2">
                                {invoice.tags.map((t) => (
                                    <span key={t} className="rounded-full bg-blue-100 px-3 py-0.5 text-sm text-blue-900">
                                        {t}
                                    </span>
                                ))}
                            </div>
                        </div>
                    )}
                    {(attachmentsQ.data?.length ?? 0) > 0 && (
                        <div>
                            <h3 className="mb-2 font-semibold text-slate-900">Attachments</h3>
                            <ul className="flex flex-col gap-1">
                                {attachmentsQ.data!.map((a) => (
                                    <li key={a.id}>
                                        <button
                                            type="button"
                                            onClick={() =>
                                                apiDownload(`${base}/invoices/${invoice.id}/attachments/${a.id}/file`, undefined, a.original_filename).catch(
                                                    () => alert("Couldn't download that file.")
                                                )
                                            }
                                            className="inline-flex items-center gap-2 text-sm text-blue-700 hover:underline"
                                        >
                                            <FileText className="size-4" />
                                            {a.original_filename}
                                        </button>
                                    </li>
                                ))}
                            </ul>
                        </div>
                    )}
                </div>
            )}

            {paymentsQ.data && paymentsQ.data.length > 0 && (
                <div>
                    <h2 className="mb-3 text-lg font-semibold">Payment History</h2>
                    <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200">
                        {paymentsQ.data.map((p) => (
                            <li key={p.id} className="flex justify-between px-4 py-3 text-sm">
                                <span>
                                    {formatDate(p.payment_date)} — {p.method.replace("_", " ")}
                                    {p.reference ? ` (${p.reference})` : ""}
                                </span>
                                <span className="font-medium tabular-nums">{formatCurrency(p.amount, cur)}</span>
                            </li>
                        ))}
                    </ul>
                </div>
            )}

            <EmailInvoiceDialog open={emailOpen} onOpenChange={setEmailOpen} base={base} invoiceId={invoice.id} />

            <Dialog open={paymentDialogOpen && canPay} onOpenChange={openPayment}>
                <DialogContent>
                    <DialogHeader>
                        <DialogTitle>Record A Payment</DialogTitle>
                    </DialogHeader>
                    <div className="flex flex-col gap-4">
                        <div className="grid gap-4 sm:grid-cols-2">
                            <div className="flex flex-col gap-2">
                                <Label htmlFor="pay-date">Payment Date</Label>
                                <Input id="pay-date" type="date" value={paymentDate} onChange={(e) => setPaymentDate(e.target.value)} />
                            </div>
                            <div className="flex flex-col gap-2">
                                <Label htmlFor="pay-amount">Amount ({cur})</Label>
                                <Input id="pay-amount" type="number" step="0.01" min="0" value={paymentAmount} onChange={(e) => setPaymentAmount(e.target.value)} />
                            </div>
                        </div>
                        <div className="flex flex-col gap-2">
                            <Label>Payment Method</Label>
                            <Select value={paymentMethod} onValueChange={setPaymentMethod}>
                                <SelectTrigger className="w-full">
                                    <SelectValue />
                                </SelectTrigger>
                                <SelectContent>
                                    <SelectItem value="bank_transfer">Bank Transfer</SelectItem>
                                    <SelectItem value="upi">UPI</SelectItem>
                                    <SelectItem value="card">Card</SelectItem>
                                    <SelectItem value="cash">Cash</SelectItem>
                                    <SelectItem value="other">Other</SelectItem>
                                </SelectContent>
                            </Select>
                        </div>
                        <div className="flex flex-col gap-2">
                            <Label htmlFor="pay-ref">Reference (optional)</Label>
                            <Input id="pay-ref" placeholder="e.g. UPI transaction ID" value={paymentRef} onChange={(e) => setPaymentRef(e.target.value)} />
                        </div>
                        {recordPayment.isError && <p className="text-sm text-red-600">{(recordPayment.error as Error).message}</p>}
                        <Button onClick={() => recordPayment.mutate()} disabled={!paymentAmount || recordPayment.isPending}>
                            {recordPayment.isPending ? "Recording..." : "Record Payment"}
                        </Button>
                    </div>
                </DialogContent>
            </Dialog>
        </div>
    )
}

function Fact({ label, value }: { label: string; value: string }) {
    return (
        <div>
            <p className="text-xs font-semibold tracking-wide text-slate-500 uppercase">{label}</p>
            <p className="mt-1 truncate text-lg font-medium text-slate-900">{value}</p>
        </div>
    )
}
