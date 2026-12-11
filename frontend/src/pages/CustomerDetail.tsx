import { useEffect, useState, type ReactNode } from "react"
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowLeft, CircleCheck, FileText, IndianRupee, Pencil, Plus, Trash2, TriangleAlert } from "lucide-react"
import { api, apiGet, apiSend } from "@/lib/api"
import { formatCurrency } from "@/lib/currency"
import { formatDate } from "@/lib/format"
import { StatusBadge } from "@/components/StatusBadge"
import { Avatar, StatCard } from "@/components/page-kit"
import { useBusiness } from "@/lib/business-context"
import type { CustomerLite } from "@/lib/invoice-types"
import { cn } from "@/lib/utils"
import { DocumentsTab } from "@/components/customers/DocumentsTab"
import { ArchivedBanner, DeleteCustomerDialog } from "@/components/customers/ArchiveCustomer"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"

type Tab = "details" | "documents"
type CustInvoice = {
    id: string
    customer_id: string
    invoice_number: string
    status: string
    issue_date: string
    due_date: string
    total: string
    amount_due: string
    currency?: string | null
}
const OPEN = ["sent", "viewed", "partially_paid", "overdue"]

export default function CustomerDetail() {
    const { id } = useParams<{ id: string }>()
    const { business } = useBusiness()
    const navigate = useNavigate()
    const [params, setParams] = useSearchParams()
    const tab: Tab = params.get("tab") === "documents" ? "documents" : "details"
    const setTab = (t: Tab) => setParams(t === "details" ? {} : { tab: t }, { replace: true })

    const base = business ? `/api/businesses/${business.id}` : ""
    const customerQ = useQuery({
        queryKey: ["customer", business?.id, id],
        queryFn: () => apiGet<CustomerLite>(`${base}/customers/${id}`),
        enabled: !!business && !!id,
    })
    const countsQ = useQuery({
        queryKey: ["customer-document-counts", business?.id],
        queryFn: () => apiGet<Record<string, number>>(`${base}/customer-document-counts`),
        enabled: !!business,
    })

    // Same list (and cache) as the Invoices page; only read here.
    const invoicesQ = useQuery({
        queryKey: ["invoices", business?.id],
        queryFn: async () => {
            const { data, error } = await api.GET("/api/businesses/{business_id}/invoices", {
                params: { path: { business_id: business!.id } },
            })
            if (error) throw new Error("Failed to load invoices")
            return data as unknown as CustInvoice[]
        },
        enabled: !!business,
    })

    if (!business || !id) return null
    if (customerQ.isLoading) return <div className="h-96 animate-pulse rounded-lg bg-slate-100" />
    if (customerQ.isError || !customerQ.data) return <p className="text-red-600">Customer not found.</p>

    const c = customerQ.data
    const title = c.company || c.name
    const contact = [c.company && c.company !== c.name ? c.name : null, c.email, c.phone].filter(Boolean).join(" · ")
    const docCount = countsQ.data?.[c.id] ?? 0
    const today = new Date().toISOString().slice(0, 10)
    const mine = (invoicesQ.data ?? []).filter((i) => i.customer_id === c.id).sort((a, b) => b.issue_date.localeCompare(a.issue_date))
    const open = mine.filter((i) => OPEN.includes(i.status) && Number(i.amount_due) > 0)
    const late = open.filter((i) => i.status === "overdue" || i.due_date < today)
    const sumBy = (list: CustInvoice[], pick: (i: CustInvoice) => number) => {
        const m = new Map<string, number>()
        for (const i of list) m.set(i.currency ?? business.currency, (m.get(i.currency ?? business.currency) ?? 0) + pick(i))
        if (m.size === 0) return formatCurrency("0", business.currency)
        return [...m].map(([cur, v]) => formatCurrency(v.toFixed(2), cur)).join(" + ")
    }

    return (
        <div className="mx-auto max-w-5xl pb-16">
            <Link to="/sales/customers" className="mb-3 inline-flex items-center gap-1 text-[13px] font-medium text-slate-500 hover:text-slate-800">
                <ArrowLeft className="size-4" />
                Customers
            </Link>

            <div className="mb-5 flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
                <div className="flex min-w-0 items-center gap-4">
                    <Avatar name={title} className="size-14 text-lg" />
                    <div className="min-w-0">
                        <h1 className="truncate text-3xl font-bold tracking-tight text-slate-900">{title}</h1>
                        {contact && <p className="mt-1 text-slate-600">{contact}</p>}
                    </div>
                </div>
                {!c.archived_at && (
                    <Button onClick={() => navigate(`/sales/invoices/new?customer=${c.id}`)} className="h-11 rounded-xl px-5">
                        <Plus /> New Invoice
                    </Button>
                )}
            </div>

            {invoicesQ.data && (
                <div className="mb-6 grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
                    <StatCard icon={<IndianRupee />} tone="blue" label="Owes you" value={sumBy(open, (i) => Number(i.amount_due))} hint={`${open.length} open ${open.length === 1 ? "invoice" : "invoices"}`} />
                    <StatCard
                        icon={<TriangleAlert />}
                        tone={late.length ? "red" : "slate"}
                        label="Overdue"
                        value={sumBy(late, (i) => Number(i.amount_due))}
                        hint={`${late.length} ${late.length === 1 ? "invoice" : "invoices"} past due`}
                    />
                    <StatCard
                        icon={<CircleCheck />}
                        tone="green"
                        label="Paid so far"
                        value={sumBy(mine.filter((i) => i.status !== "draft" && i.status !== "void"), (i) => Math.max(0, Number(i.total) - Number(i.amount_due)))}
                        hint="across all invoices"
                    />
                    <StatCard icon={<FileText />} tone="slate" label="Invoices" value={mine.length} hint={`${docCount} ${docCount === 1 ? "document" : "documents"} on file`} />
                </div>
            )}

            <ArchivedBanner businessId={business.id} customer={c} />

            <div role="tablist" className="mb-8 flex gap-6 border-b border-slate-200">
                <TabButton active={tab === "details"} onClick={() => setTab("details")}>
                    Details
                </TabButton>
                <TabButton active={tab === "documents"} onClick={() => setTab("documents")}>
                    Documents
                    {docCount > 0 && (
                        <span className="ml-2 rounded-full bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-700">{docCount}</span>
                    )}
                </TabButton>
            </div>

            {tab === "details" ? (
                <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
                    <DetailsTab businessId={business.id} customer={c} />
                    <section className="rounded-2xl border border-slate-200 bg-white shadow-sm">
                        <div className="flex items-center justify-between border-b border-slate-100 px-5 py-3.5">
                            <h2 className="text-base font-bold text-slate-900">Invoices</h2>
                            {mine.length > 0 && <span className="text-xs text-slate-500">{mine.length} total</span>}
                        </div>
                        {mine.length === 0 ? (
                            <p className="px-5 py-6 text-sm text-slate-500">No invoices for this customer yet.</p>
                        ) : (
                            <ul className="divide-y divide-slate-100">
                                {mine.slice(0, 8).map((i) => (
                                    <li key={i.id}>
                                        <Link to={`/sales/invoices/${i.id}`} className="flex items-center gap-3 px-5 py-3 text-sm hover:bg-slate-50">
                                            <span className="min-w-0 flex-1">
                                                <span className="block font-semibold text-slate-900">{i.invoice_number}</span>
                                                <span className="text-xs text-slate-500">{formatDate(i.issue_date)}</span>
                                            </span>
                                            <StatusBadge status={i.status === "sent" && i.due_date < today ? "overdue" : i.status} />
                                            <span className="w-28 text-right font-semibold tabular-nums">{formatCurrency(i.total, i.currency ?? business.currency)}</span>
                                        </Link>
                                    </li>
                                ))}
                            </ul>
                        )}
                    </section>
                </div>
            ) : (
                <DocumentsTab businessId={business.id} customerId={c.id} />
            )}
        </div>
    )
}

function TabButton({ active, onClick, children }: { active: boolean; onClick: () => void; children: ReactNode }) {
    return (
        <button
            type="button"
            role="tab"
            aria-selected={active}
            onClick={onClick}
            className={cn(
                "-mb-px flex items-center border-b-2 px-1 pb-3 text-base transition-colors",
                active ? "border-blue-700 font-semibold text-blue-900" : "border-transparent text-slate-600 hover:text-slate-900"
            )}
        >
            {children}
        </button>
    )
}

const FIELDS = ["name", "company", "email", "phone", "billing_address"] as const
type Form = Record<(typeof FIELDS)[number], string>

function toForm(c: CustomerLite): Form {
    return {
        name: c.name ?? "",
        company: c.company ?? "",
        email: c.email ?? "",
        phone: c.phone ?? "",
        billing_address: c.billing_address ?? "",
    }
}

function DetailsTab({ businessId, customer }: { businessId: string; customer: CustomerLite }) {
    const queryClient = useQueryClient()
    const navigate = useNavigate()
    const [editing, setEditing] = useState(false)
    const [deleting, setDeleting] = useState(false)
    const [form, setForm] = useState<Form>(toForm(customer))
    const [error, setError] = useState<string | null>(null)
    const url = `/api/businesses/${businessId}/customers/${customer.id}`

    useEffect(() => {
        if (!editing) setForm(toForm(customer))
    }, [customer, editing])

    const save = useMutation({
        mutationFn: () => {
            if (!form.name.trim()) throw new Error("Contact name is required.")
            return apiSend<CustomerLite>("PATCH", url, Object.fromEntries(FIELDS.map((k) => [k, form[k].trim() || null])))
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ["customer"] })
            queryClient.invalidateQueries({ queryKey: ["customers"] })
            setEditing(false)
            setError(null)
        },
        onError: (e) => setError((e as Error).message),
    })

    if (!editing) {
        const rows: [string, string | null | undefined][] = [
            ["Contact Name", customer.name],
            ["Company", customer.company],
            ["Email", customer.email],
            ["Phone", customer.phone],
            ["Billing Address", customer.billing_address],
        ]
        return (
            <div className="max-w-2xl">
                <dl className="divide-y divide-slate-100 rounded-2xl border border-slate-200 bg-white shadow-sm">
                    {rows.map(([label, value]) => (
                        <div key={label} className="grid gap-1 px-5 py-3 sm:grid-cols-3">
                            <dt className="text-sm font-medium text-slate-500">{label}</dt>
                            <dd className="text-sm whitespace-pre-line text-slate-900 sm:col-span-2">{value || "—"}</dd>
                        </div>
                    ))}
                </dl>
                <div className="mt-6 flex flex-wrap justify-between gap-3">
                    <Button variant="outline" onClick={() => setEditing(true)}>
                        <Pencil /> Edit Details
                    </Button>
                    <Button variant="outline" className="text-red-600" onClick={() => setDeleting(true)}>
                        <Trash2 /> Delete Customer
                    </Button>
                </div>
                <DeleteCustomerDialog
                    open={deleting}
                    onOpenChange={setDeleting}
                    businessId={businessId}
                    customer={customer}
                    onDeleted={() => navigate("/sales/customers")}
                />
            </div>
        )
    }

    const set = (k: keyof Form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))
    return (
        <form
            className="flex max-w-2xl flex-col gap-4"
            onSubmit={(e) => {
                e.preventDefault()
                save.mutate()
            }}
        >
            <div className="grid gap-4 sm:grid-cols-2">
                <Field id="c-name" label="Contact Name *">
                    <Input id="c-name" value={form.name} onChange={set("name")} />
                </Field>
                <Field id="c-company" label="Company">
                    <Input id="c-company" value={form.company} onChange={set("company")} />
                </Field>
                <Field id="c-email" label="Email">
                    <Input id="c-email" type="email" value={form.email} onChange={set("email")} />
                </Field>
                <Field id="c-phone" label="Phone">
                    <Input id="c-phone" value={form.phone} onChange={set("phone")} />
                </Field>
            </div>
            <Field id="c-address" label="Billing Address">
                <Textarea id="c-address" rows={3} value={form.billing_address} onChange={set("billing_address")} />
            </Field>
            {error && <p className="text-sm text-red-600">{error}</p>}
            <div className="flex gap-2">
                <Button type="submit" disabled={save.isPending}>
                    {save.isPending ? "Saving..." : "Save"}
                </Button>
                <Button
                    type="button"
                    variant="outline"
                    onClick={() => {
                        setEditing(false)
                        setError(null)
                    }}
                >
                    Cancel
                </Button>
            </div>
        </form>
    )
}

function Field({ id, label, children }: { id: string; label: string; children: ReactNode }) {
    return (
        <div className="flex flex-col gap-1.5">
            <Label htmlFor={id}>{label}</Label>
            {children}
        </div>
    )
}
