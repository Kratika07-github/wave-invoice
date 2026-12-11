import { useNavigate, useParams, Link } from "react-router-dom"
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query"
import { api } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { Button } from "@/components/ui/button"
import { StatusBadge } from "@/components/StatusBadge"
import { formatMoney, formatDate } from "@/lib/format"
import { ArrowLeft } from "lucide-react"

// Mirrors _ALLOWED_TRANSITIONS in api/recurring_invoices.py exactly.
const NEXT_STATUS_OPTIONS: Record<string, string[]> = {
    active: ["paused", "cancelled"],
    paused: ["active", "cancelled"],
    cancelled: [],
}

export default function RecurringInvoiceDetail() {
    const { id } = useParams<{ id: string }>()
    const { business } = useBusiness()
    const navigate = useNavigate()
    const queryClient = useQueryClient()

    const {
        data: template,
        isLoading,
        isError,
    } = useQuery({
        queryKey: ["recurring-invoice", business?.id, id],
        queryFn: async () => {
            const { data, error } = await api.GET(
                "/api/businesses/{business_id}/recurring-invoices/{recurring_id}",
                { params: { path: { business_id: business!.id, recurring_id: id! } } }
            )
            if (error) throw new Error("Failed to load recurring invoice")
            return data
        },
        enabled: !!business && !!id,
    })

    const updateStatus = useMutation({
        mutationFn: async (status: string) => {
            const { data, error } = await api.POST(
                "/api/businesses/{business_id}/recurring-invoices/{recurring_id}/status",
                {
                    params: { path: { business_id: business!.id, recurring_id: id! } },
                    body: { status: status as never },
                }
            )
            if (error) throw new Error("Failed to update status")
            return data
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ["recurring-invoice", business?.id, id] })
            queryClient.invalidateQueries({ queryKey: ["recurring-invoices", business?.id] })
        },
    })

    const generateNow = useMutation({
        mutationFn: async () => {
            const { data, error } = await api.POST(
                "/api/businesses/{business_id}/recurring-invoices/{recurring_id}/generate-now",
                { params: { path: { business_id: business!.id, recurring_id: id! } } }
            )
            if (error) throw new Error("Failed to generate invoice")
            return data
        },
        onSuccess: (result) => {
            queryClient.invalidateQueries({ queryKey: ["recurring-invoice", business?.id, id] })
            queryClient.invalidateQueries({ queryKey: ["invoices", business?.id] })
            if (result.generated_invoice_ids.length > 0) {
                navigate(`/sales/invoices/${result.generated_invoice_ids[0]}`)
            }
        },
    })

    if (!business) return null
    if (isLoading) return <p className="text-slate-500">Loading...</p>
    if (isError || !template) return <p className="text-red-500">Not found.</p>

    const nextStatuses = NEXT_STATUS_OPTIONS[template.status] ?? []
    const totalPerInvoice = template.line_items.reduce(
        (sum, li) => sum + parseFloat(li.quantity) * parseFloat(li.unit_price),
        0
    )

    return (
        <div className="max-w-3xl">
            <Link
                to="/sales/recurring"
                className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800 mb-4"
            >
                <ArrowLeft className="w-4 h-4" />
                Back To Recurring Invoices
            </Link>

            <div className="flex items-start justify-between mb-6">
                <div>
                    <h1 className="text-3xl font-bold tracking-tight text-slate-900 mb-2 capitalize">
                        {template.frequency} recurring invoice
                    </h1>
                    <StatusBadge status={template.status} />
                </div>
                <div className="flex gap-2">
                    {template.status === "active" && (
                        <Button
                            onClick={() => generateNow.mutate()}
                            disabled={generateNow.isPending}
                        >
                            {generateNow.isPending ? "Generating..." : "Generate Now"}
                        </Button>
                    )}
                    {nextStatuses.map((s) => (
                        <Button
                            key={s}
                            variant="outline"
                            onClick={() => updateStatus.mutate(s)}
                            disabled={updateStatus.isPending}
                        >
                            {s === "active" ? "Resume" : s === "paused" ? "Pause" : "Cancel"}
                        </Button>
                    ))}
                </div>
            </div>

            <div className="grid grid-cols-3 gap-6 mb-8 text-sm">
                <div>
                    <p className="text-slate-400">Next Run Date</p>
                    <p className="font-medium">{formatDate(template.next_run_date)}</p>
                </div>
                <div>
                    <p className="text-slate-400">Start Date</p>
                    <p>{formatDate(template.start_date)}</p>
                </div>
                <div>
                    <p className="text-slate-400">End Date</p>
                    <p>{template.end_date ? formatDate(template.end_date) : "None"}</p>
                </div>
            </div>

            <div className="border border-slate-200 rounded-lg overflow-hidden mb-6">
                <table className="w-full text-sm">
                    <thead className="bg-slate-50 border-b border-slate-200">
                        <tr>
                            <th className="text-left p-3 font-medium">Description</th>
                            <th className="text-right p-3 font-medium">Qty</th>
                            <th className="text-right p-3 font-medium">Unit Price</th>
                        </tr>
                    </thead>
                    <tbody>
                        {template.line_items.map((item) => (
                            <tr key={item.id} className="border-b border-slate-100 last:border-0">
                                <td className="p-3">{item.description}</td>
                                <td className="p-3 text-right">{item.quantity}</td>
                                <td className="p-3 text-right">{formatMoney(item.unit_price)}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>

            <div className="flex justify-end text-sm font-medium">
                <span className="mr-8">Amount Per Invoice</span>
                <span>{formatMoney(totalPerInvoice)}</span>
            </div>
        </div>
    )
}