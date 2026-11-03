import { useState } from "react"
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query"
import { useForm } from "react-hook-form"
import { zodResolver } from "@hookform/resolvers/zod"
import { z } from "zod"
import { Link, useNavigate } from "react-router-dom"
import { api, apiGet } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from "@/components/ui/table"
import {
    Dialog,
    DialogContent,
    DialogHeader,
    DialogTitle,
    DialogTrigger,
} from "@/components/ui/dialog"
import { FileText, Plus } from "lucide-react"

const customerSchema = z.object({
    name: z.string().min(1, "Name is required"),
    company: z.string().optional(),
    email: z.string().email("Invalid email").optional().or(z.literal("")),
    phone: z.string().optional(),
    billing_address: z.string().optional(),
})

type CustomerFormValues = z.infer<typeof customerSchema>

export default function Customers() {
    const { business } = useBusiness()
    const queryClient = useQueryClient()
    const [dialogOpen, setDialogOpen] = useState(false)
    const navigate = useNavigate()

    const countsQ = useQuery({
        queryKey: ["customer-document-counts", business?.id],
        queryFn: () => apiGet<Record<string, number>>(`/api/businesses/${business!.id}/customer-document-counts`),
        enabled: !!business,
    })

    const {
        data: customers,
        isLoading,
        isError,
    } = useQuery({
        queryKey: ["customers", business?.id],
        queryFn: async () => {
            const { data, error } = await api.GET(
                "/api/businesses/{business_id}/customers",
                { params: { path: { business_id: business!.id } } }
            )
            if (error) throw new Error("Failed to load customers")
            return data
        },
        enabled: !!business,
    })

    const {
        register,
        handleSubmit,
        reset,
        formState: { errors, isSubmitting },
    } = useForm<CustomerFormValues>({
        resolver: zodResolver(customerSchema),
    })

    const createCustomer = useMutation({
        mutationFn: async (values: CustomerFormValues) => {
            const { data, error } = await api.POST(
                "/api/businesses/{business_id}/customers",
                {
                    params: { path: { business_id: business!.id } },
                    body: {
                        name: values.name,
                        company: values.company || null,
                        email: values.email || null,
                        phone: values.phone || null,
                        billing_address: values.billing_address || null,
                    },
                }
            )
            if (error) throw new Error("Failed to create customer")
            return data
        },
        onSuccess: (created) => {
            queryClient.invalidateQueries({ queryKey: ["customers", business?.id] })
            setDialogOpen(false)
            reset()
            if (created) navigate(`/sales/customers/${created.id}`)
        },
    })

    if (!business) return null

    return (
        <div>
            <div className="flex items-center justify-between mb-6">
                <h1 className="text-3xl font-serif">Customers</h1>
                <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
                    <DialogTrigger asChild>
                        <Button>
                            <Plus className="w-4 h-4 mr-1" />
                            New customer
                        </Button>
                    </DialogTrigger>
                    <DialogContent>
                        <DialogHeader>
                            <DialogTitle>New customer</DialogTitle>
                        </DialogHeader>
                        <form
                            onSubmit={handleSubmit((values) => createCustomer.mutate(values))}
                            className="flex flex-col gap-4"
                        >
                            <div className="flex flex-col gap-2">
                                <Label htmlFor="name">Name</Label>
                                <Input id="name" {...register("name")} />
                                {errors.name && (
                                    <p className="text-sm text-red-500">{errors.name.message}</p>
                                )}
                            </div>
                            <div className="flex flex-col gap-2">
                                <Label htmlFor="company">Company</Label>
                                <Input id="company" {...register("company")} />
                            </div>
                            <div className="flex flex-col gap-2">
                                <Label htmlFor="email">Email</Label>
                                <Input id="email" type="email" {...register("email")} />
                                {errors.email && (
                                    <p className="text-sm text-red-500">{errors.email.message}</p>
                                )}
                            </div>
                            <div className="flex flex-col gap-2">
                                <Label htmlFor="phone">Phone</Label>
                                <Input id="phone" {...register("phone")} />
                            </div>
                            <div className="flex flex-col gap-2">
                                <Label htmlFor="billing_address">Billing address</Label>
                                <Input id="billing_address" {...register("billing_address")} />
                            </div>
                            {createCustomer.isError && (
                                <p className="text-sm text-red-500">
                                    Something went wrong. Please try again.
                                </p>
                            )}
                            <Button type="submit" disabled={isSubmitting || createCustomer.isPending}>
                                {createCustomer.isPending ? "Creating..." : "Create customer"}
                            </Button>
                        </form>
                    </DialogContent>
                </Dialog>
            </div>

            {isLoading && <p className="text-slate-500">Loading customers...</p>}
            {isError && <p className="text-red-500">Failed to load customers.</p>}

            {customers && customers.length === 0 && (
                <p className="text-slate-500">
                    No customers yet. Add your first one to get started.
                </p>
            )}

            {customers && customers.length > 0 && (
                <Table>
                    <TableHeader>
                        <TableRow>
                            <TableHead>Name</TableHead>
                            <TableHead>Company</TableHead>
                            <TableHead>Email</TableHead>
                            <TableHead>Phone</TableHead>
                            <TableHead>Documents</TableHead>
                        </TableRow>
                    </TableHeader>
                    <TableBody>
                        {customers.map((customer) => (
                            <TableRow
                                key={customer.id}
                                className="cursor-pointer"
                                onClick={() => navigate(`/sales/customers/${customer.id}`)}
                            >
                                <TableCell className="font-medium">
                                    <Link
                                        to={`/sales/customers/${customer.id}`}
                                        className="text-blue-700 hover:underline"
                                        onClick={(e) => e.stopPropagation()}
                                    >
                                        {customer.name}
                                    </Link>
                                </TableCell>
                                <TableCell>{customer.company ?? "—"}</TableCell>
                                <TableCell>{customer.email ?? "—"}</TableCell>
                                <TableCell>{customer.phone ?? "—"}</TableCell>
                                <TableCell>
                                    <DocCount
                                        count={countsQ.data?.[customer.id] ?? 0}
                                        to={`/sales/customers/${customer.id}?tab=documents`}
                                    />
                                </TableCell>
                            </TableRow>
                        ))}
                    </TableBody>
                </Table>
            )}
        </div>
    )
}

function DocCount({ count, to }: { count: number; to: string }) {
    if (!count) return <span className="text-slate-400">—</span>
    return (
        <Link
            to={to}
            onClick={(e) => e.stopPropagation()}
            className="inline-flex items-center gap-1.5 text-slate-700 hover:text-blue-700 hover:underline"
        >
            <FileText className="size-4" />
            {count} {count === 1 ? "file" : "files"}
        </Link>
    )
}
