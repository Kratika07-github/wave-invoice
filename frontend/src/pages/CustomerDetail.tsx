import { useEffect, useState, type ReactNode } from "react"
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowLeft, Pencil, Plus, Trash2 } from "lucide-react"
import { apiGet, apiSend } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import type { CustomerLite } from "@/lib/invoice-types"
import { cn } from "@/lib/utils"
import { DocumentsTab } from "@/components/customers/DocumentsTab"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"

type Tab = "details" | "documents"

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

    if (!business || !id) return null
    if (customerQ.isLoading) return <div className="h-96 animate-pulse rounded-lg bg-slate-100" />
    if (customerQ.isError || !customerQ.data) return <p className="text-red-600">Customer not found.</p>

    const c = customerQ.data
    const title = c.company || c.name
    const contact = [c.company && c.company !== c.name ? c.name : null, c.email, c.phone].filter(Boolean).join(" · ")
    const docCount = countsQ.data?.[c.id] ?? 0

    return (
        <div className="mx-auto max-w-5xl pb-16">
            <Link to="/sales/customers" className="mb-4 inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800">
                <ArrowLeft className="size-4" />
                Back To Customers
            </Link>

            <div className="mb-8 flex flex-wrap items-start justify-between gap-4">
                <div className="min-w-0">
                    <h1 className="truncate text-3xl font-semibold text-slate-900 sm:text-4xl">{title}</h1>
                    {contact && <p className="mt-1 text-slate-600">{contact}</p>}
                </div>
                <Button onClick={() => navigate(`/sales/invoices/new?customer=${c.id}`)}>
                    <Plus /> New Invoice
                </Button>
            </div>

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
                <DetailsTab businessId={business.id} customer={c} />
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
    const remove = useMutation({
        mutationFn: () => apiSend("DELETE", url),
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ["customers"] })
            queryClient.invalidateQueries({ queryKey: ["customer-document-counts"] })
            navigate("/sales/customers")
        },
        onError: (e) => alert((e as Error).message),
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
                <dl className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white">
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
                    <Button
                        variant="outline"
                        className="text-red-600"
                        onClick={() =>
                            window.confirm(`Delete ${customer.company || customer.name}? Their uploaded documents are deleted too.`) &&
                            remove.mutate()
                        }
                    >
                        <Trash2 /> Delete Customer
                    </Button>
                </div>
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
