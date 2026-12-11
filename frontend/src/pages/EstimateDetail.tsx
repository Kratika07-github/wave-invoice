import { Link, useNavigate, useParams } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowLeft, ArrowRightLeft, Copy, Download, FileText, Pencil, Trash2 } from "lucide-react"
import { apiDownload, apiGet, apiSend } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { formatCurrency } from "@/lib/currency"
import { estimateDisplayStatus, type EstimateFull } from "@/lib/estimate-types"
import { formatDate } from "@/lib/format"
import { VALIDITY_TERMS } from "@/lib/invoice-math"
import type { Attachment, CustomerLite } from "@/lib/invoice-types"
import { DocumentView, viewFromEstimate } from "@/components/invoice-editor/DocumentView"
import { StatusBadge } from "@/components/StatusBadge"
import { Button } from "@/components/ui/button"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"

// Mirrors _ALLOWED_TRANSITIONS in backend/app/api/estimates.py.
const NEXT_STATUS: Record<string, { value: string; label: string }[]> = {
    draft: [{ value: "sent", label: "Mark As Sent" }],
    sent: [
        { value: "accepted", label: "Mark As Accepted" },
        { value: "declined", label: "Mark As Declined" },
    ],
    accepted: [{ value: "declined", label: "Mark As Declined" }],
    declined: [{ value: "accepted", label: "Mark As Accepted" }],
}

export default function EstimateDetail() {
    const { id } = useParams<{ id: string }>()
    const { business, logoVersion } = useBusiness()
    const queryClient = useQueryClient()
    const navigate = useNavigate()

    const base = business ? `/api/businesses/${business.id}` : ""
    const estimateQ = useQuery({
        queryKey: ["estimate-full", business?.id, id],
        queryFn: () => apiGet<EstimateFull>(`${base}/estimates/${id}`),
        enabled: !!business && !!id,
        staleTime: 0,
    })
    const estimate = estimateQ.data
    const customerQ = useQuery({
        queryKey: ["customer", business?.id, estimate?.customer_id],
        queryFn: () => apiGet<CustomerLite>(`${base}/customers/${estimate!.customer_id}`),
        enabled: !!business && !!estimate,
    })
    const attachmentsQ = useQuery({
        queryKey: ["estimate-attachments", business?.id, id],
        queryFn: () => apiGet<Attachment[]>(`${base}/estimates/${id}/attachments`),
        enabled: !!business && !!id,
    })

    const refresh = () => {
        for (const key of ["estimate-full", "estimates", "invoices", "invoice-summary", "estimate-next-number", "invoice-next-number"]) {
            queryClient.invalidateQueries({ queryKey: [key] })
        }
    }
    const onError = (e: unknown) => alert((e as Error).message)

    const updateStatus = useMutation({
        mutationFn: (status: string) => apiSend("POST", `${base}/estimates/${id}/status`, { status }),
        onSuccess: refresh,
        onError,
    })
    const convert = useMutation({
        mutationFn: () => apiSend<EstimateFull>("POST", `${base}/estimates/${id}/convert-to-invoice`),
        onSuccess: (updated) => {
            refresh()
            if (updated.converted_invoice_id) navigate(`/sales/invoices/${updated.converted_invoice_id}`)
        },
        onError,
    })
    const duplicate = useMutation({
        mutationFn: () => apiSend<EstimateFull>("POST", `${base}/estimates/${id}/duplicate`),
        onSuccess: (copy) => {
            refresh()
            navigate(`/sales/estimates/${copy.id}/edit`)
        },
        onError,
    })
    const remove = useMutation({
        mutationFn: () => apiSend("DELETE", `${base}/estimates/${id}`),
        onSuccess: () => {
            refresh()
            navigate("/sales/estimates")
        },
        onError,
    })

    if (!business) return null
    if (estimateQ.isLoading) return <div className="h-96 animate-pulse rounded-lg bg-slate-100" />
    if (estimateQ.isError || !estimate) return <p className="text-red-600">Estimate not found.</p>

    const cur = estimate.currency
    const converted = !!estimate.converted_invoice_id
    const shown = estimateDisplayStatus(estimate)
    const nextStatuses = converted ? [] : NEXT_STATUS[estimate.status] ?? []
    const customer = customerQ.data
    const termsLabel =
        estimate.validity_terms && estimate.validity_terms !== "custom"
            ? VALIDITY_TERMS.find((t) => t.value === estimate.validity_terms)?.label ?? null
            : null

    return (
        <div className="mx-auto max-w-5xl pb-16">
            <Link to="/sales/estimates" className="mb-4 inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800">
                <ArrowLeft className="size-4" />
                Back To Estimates
            </Link>

            <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
                <div className="flex items-center gap-3">
                    <h1 className="text-3xl font-bold tracking-tight text-slate-900">Estimate #{estimate.estimate_number}</h1>
                    <StatusBadge status={shown} />
                </div>
                <div className="flex flex-wrap gap-2">
                    {!converted && (
                        <Button variant="outline" onClick={() => navigate(`/sales/estimates/${estimate.id}/edit`)}>
                            <Pencil /> Edit
                        </Button>
                    )}
                    <Button
                        variant="outline"
                        onClick={() =>
                            apiDownload(`${base}/estimates/${estimate.id}/pdf`, undefined, `${estimate.estimate_number}.pdf`).catch(() =>
                                alert("Couldn't download the PDF.")
                            )
                        }
                    >
                        <Download /> PDF
                    </Button>
                    <Button variant="outline" onClick={() => duplicate.mutate()} disabled={duplicate.isPending}>
                        <Copy /> Duplicate
                    </Button>
                    {nextStatuses.length > 0 && (
                        <Select onValueChange={(v) => updateStatus.mutate(v)}>
                            <SelectTrigger className="w-48">
                                <SelectValue placeholder="Change Status" />
                            </SelectTrigger>
                            <SelectContent>
                                {nextStatuses.map((s) => (
                                    <SelectItem key={s.value} value={s.value}>
                                        {s.label}
                                    </SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                    )}
                    {!converted && (
                        <Button
                            variant="outline"
                            className="text-red-600"
                            onClick={() => window.confirm(`Delete estimate ${estimate.estimate_number}? This can't be undone.`) && remove.mutate()}
                        >
                            <Trash2 /> Delete
                        </Button>
                    )}
                    {converted ? (
                        <Button asChild>
                            <Link to={`/sales/invoices/${estimate.converted_invoice_id}`}>View Invoice</Link>
                        </Button>
                    ) : (
                        <Button onClick={() => convert.mutate()} disabled={convert.isPending}>
                            <ArrowRightLeft /> {convert.isPending ? "Converting..." : "Convert To Invoice"}
                        </Button>
                    )}
                </div>
            </div>

            {converted && (
                <p className="mb-6 rounded-lg border border-green-200 bg-green-50 px-4 py-3 text-sm text-green-800">
                    This estimate was converted to an invoice.{" "}
                    <Link to={`/sales/invoices/${estimate.converted_invoice_id}`} className="font-semibold underline">
                        Open The Invoice
                    </Link>
                </p>
            )}

            <div className="mb-8 grid grid-cols-2 gap-4 rounded-lg border border-slate-200 bg-white p-5 sm:grid-cols-4">
                <Fact label="Customer" value={customer ? customer.company || customer.name : "—"} />
                <Fact label="Total" value={formatCurrency(estimate.total, cur)} />
                <Fact label="Date" value={formatDate(estimate.issue_date)} />
                <Fact label="Valid Until" value={estimate.expiry_date ? formatDate(estimate.expiry_date) : "—"} />
            </div>

            <div className="mb-8">
                <DocumentView doc={viewFromEstimate(estimate, customer ?? null, termsLabel)} business={business} logoVersion={logoVersion} />
            </div>

            {(estimate.tags.length > 0 || (attachmentsQ.data?.length ?? 0) > 0) && (
                <div className="grid gap-6 sm:grid-cols-2">
                    {estimate.tags.length > 0 && (
                        <div>
                            <h3 className="mb-2 font-semibold text-slate-900">Tags</h3>
                            <div className="flex flex-wrap gap-2">
                                {estimate.tags.map((t) => (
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
                                                apiDownload(`${base}/estimates/${estimate.id}/attachments/${a.id}/file`, undefined, a.original_filename).catch(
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
