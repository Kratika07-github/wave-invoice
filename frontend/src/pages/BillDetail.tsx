import { useState } from "react"
import { useParams, Link } from "react-router-dom"
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query"
import { api } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { StatusBadge } from "@/components/StatusBadge"
import { formatMoney, formatDate } from "@/lib/format"
import {
    Dialog,
    DialogContent,
    DialogHeader,
    DialogTitle,
    DialogTrigger,
} from "@/components/ui/dialog"
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from "@/components/ui/select"
import { ArrowLeft } from "lucide-react"

// Mirrors _ALLOWED_TRANSITIONS in api/bills.py exactly.
const NEXT_STATUS_OPTIONS: Record<string, string[]> = {
    draft: ["unpaid", "cancelled"],
    unpaid: ["overdue", "cancelled"],
    partially_paid: ["overdue", "cancelled"],
    overdue: ["cancelled"],
    paid: [],
    cancelled: [],
}

export default function BillDetail() {
    const { id } = useParams<{ id: string }>()
    const { business } = useBusiness()
    const queryClient = useQueryClient()

    const [paymentAmount, setPaymentAmount] = useState("")
    const [paymentMethod, setPaymentMethod] = useState("upi")
    const [paymentDialogOpen, setPaymentDialogOpen] = useState(false)

    const {
        data: bill,
        isLoading,
        isError,
    } = useQuery({
        queryKey: ["bill", business?.id, id],
        queryFn: async () => {
            const { data, error } = await api.GET(
                "/api/businesses/{business_id}/bills/{bill_id}",
                { params: { path: { business_id: business!.id, bill_id: id! } } }
            )
            if (error) throw new Error("Failed to load bill")
            return data
        },
        enabled: !!business && !!id,
    })

    const { data: payments } = useQuery({
        queryKey: ["bill-payments", business?.id, id],
        queryFn: async () => {
            const { data, error } = await api.GET(
                "/api/businesses/{business_id}/bills/{bill_id}/payments",
                { params: { path: { business_id: business!.id, bill_id: id! } } }
            )
            if (error) throw new Error("Failed to load payments")
            return data
        },
        enabled: !!business && !!id,
    })

    const updateStatus = useMutation({
        mutationFn: async (status: string) => {
            const { data, error } = await api.POST(
                "/api/businesses/{business_id}/bills/{bill_id}/status",
                {
                    params: { path: { business_id: business!.id, bill_id: id! } },
                    body: { status: status as never },
                }
            )
            if (error) throw new Error("Failed to update status")
            return data
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ["bill", business?.id, id] })
            queryClient.invalidateQueries({ queryKey: ["bills", business?.id] })
        },
    })

    const recordPayment = useMutation({
        mutationFn: async () => {
            const { data, error } = await api.POST(
                "/api/businesses/{business_id}/bills/{bill_id}/payments",
                {
                    params: { path: { business_id: business!.id, bill_id: id! } },
                    body: {
                        amount: paymentAmount,
                        method: paymentMethod as never,
                    },
                }
            )
            if (error) throw new Error("Failed to record payment")
            return data
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ["bill", business?.id, id] })
            queryClient.invalidateQueries({ queryKey: ["bills", business?.id] })
            queryClient.invalidateQueries({ queryKey: ["bill-payments", business?.id, id] })
            setPaymentAmount("")
            setPaymentDialogOpen(false)
        },
    })

    if (!business) return null
    if (isLoading) return <p className="text-slate-500">Loading bill...</p>
    if (isError || !bill) return <p className="text-red-500">Bill not found.</p>

    const nextStatuses = NEXT_STATUS_OPTIONS[bill.status] ?? []
    const canRecordPayment = ["unpaid", "partially_paid", "overdue"].includes(bill.status)

    return (
        <div className="max-w-3xl">
            <Link
                to="/purchases/bills"
                className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800 mb-4"
            >
                <ArrowLeft className="w-4 h-4" />
                Back To Bills
            </Link>

            <div className="flex items-start justify-between mb-6">
                <div>
                    <h1 className="text-3xl font-bold tracking-tight text-slate-900 mb-2">{bill.bill_number}</h1>
                    <StatusBadge status={bill.status} />
                </div>
                {nextStatuses.length > 0 && (
                    <Select onValueChange={(v) => updateStatus.mutate(v)}>
                        <SelectTrigger className="w-40">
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
            </div>

            <div className="grid grid-cols-2 gap-6 mb-8 text-sm">
                <div>
                    <p className="text-slate-400">Issue Date</p>
                    <p>{formatDate(bill.issue_date)}</p>
                </div>
                <div>
                    <p className="text-slate-400">Due Date</p>
                    <p>{formatDate(bill.due_date)}</p>
                </div>
            </div>

            <div className="border border-slate-200 rounded-lg overflow-hidden mb-6">
                <table className="w-full text-sm">
                    <thead className="bg-slate-50 border-b border-slate-200">
                        <tr>
                            <th className="text-left p-3 font-medium">Description</th>
                            <th className="text-right p-3 font-medium">Qty</th>
                            <th className="text-right p-3 font-medium">Unit Price</th>
                            <th className="text-right p-3 font-medium">Line Total</th>
                        </tr>
                    </thead>
                    <tbody>
                        {bill.line_items.map((item) => (
                            <tr key={item.id} className="border-b border-slate-100 last:border-0">
                                <td className="p-3">{item.description}</td>
                                <td className="p-3 text-right">{item.quantity}</td>
                                <td className="p-3 text-right">{formatMoney(item.unit_price)}</td>
                                <td className="p-3 text-right">{formatMoney(item.line_total)}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>

            <div className="flex flex-col items-end gap-1 text-sm mb-8">
                <div className="flex gap-8">
                    <span className="text-slate-500">Subtotal</span>
                    <span className="w-32 text-right">{formatMoney(bill.subtotal)}</span>
                </div>
                {parseFloat(bill.discount_amount) > 0 && (
                    <div className="flex gap-8">
                        <span className="text-slate-500">Discount</span>
                        <span className="w-32 text-right">-{formatMoney(bill.discount_amount)}</span>
                    </div>
                )}
                <div className="flex gap-8 font-medium text-base border-t border-slate-200 pt-1">
                    <span>Total</span>
                    <span className="w-32 text-right">{formatMoney(bill.total)}</span>
                </div>
                <div className="flex gap-8 text-green-700">
                    <span>Amount Paid</span>
                    <span className="w-32 text-right">{formatMoney(bill.amount_paid)}</span>
                </div>
                <div className="flex gap-8 font-medium">
                    <span>Balance Due</span>
                    <span className="w-32 text-right">{formatMoney(bill.amount_due)}</span>
                </div>
            </div>

            {canRecordPayment && (
                <Dialog open={paymentDialogOpen} onOpenChange={setPaymentDialogOpen}>
                    <DialogTrigger asChild>
                        <Button className="mb-6">Record A Payment</Button>
                    </DialogTrigger>
                    <DialogContent>
                        <DialogHeader>
                            <DialogTitle>Record A Payment</DialogTitle>
                        </DialogHeader>
                        <div className="flex flex-col gap-4">
                            <div className="flex flex-col gap-2">
                                <Label htmlFor="amount">Amount</Label>
                                <Input
                                    id="amount"
                                    type="number"
                                    step="0.01"
                                    value={paymentAmount}
                                    onChange={(e) => setPaymentAmount(e.target.value)}
                                />
                            </div>
                            <div className="flex flex-col gap-2">
                                <Label>Method</Label>
                                <Select value={paymentMethod} onValueChange={setPaymentMethod}>
                                    <SelectTrigger>
                                        <SelectValue />
                                    </SelectTrigger>
                                    <SelectContent>
                                        <SelectItem value="cash">Cash</SelectItem>
                                        <SelectItem value="bank_transfer">Bank Transfer</SelectItem>
                                        <SelectItem value="card">Card</SelectItem>
                                        <SelectItem value="upi">UPI</SelectItem>
                                        <SelectItem value="other">Other</SelectItem>
                                    </SelectContent>
                                </Select>
                            </div>
                            {recordPayment.isError && (
                                <p className="text-sm text-red-500">
                                    {(recordPayment.error as Error).message}
                                </p>
                            )}
                            <Button
                                onClick={() => recordPayment.mutate()}
                                disabled={!paymentAmount || recordPayment.isPending}
                            >
                                {recordPayment.isPending ? "Recording..." : "Record Payment"}
                            </Button>
                        </div>
                    </DialogContent>
                </Dialog>
            )}

            {payments && payments.length > 0 && (
                <div>
                    <h2 className="text-lg font-medium mb-3">Payment History</h2>
                    <div className="flex flex-col gap-2">
                        {payments.map((p) => (
                            <div
                                key={p.id}
                                className="flex justify-between text-sm border-b border-slate-100 pb-2"
                            >
                                <span>
                                    {formatDate(p.payment_date)} — {p.method.replace("_", " ")}
                                    {p.reference ? ` (${p.reference})` : ""}
                                </span>
                                <span className="font-medium">{formatMoney(p.amount)}</span>
                            </div>
                        ))}
                    </div>
                </div>
            )}
        </div>
    )
}