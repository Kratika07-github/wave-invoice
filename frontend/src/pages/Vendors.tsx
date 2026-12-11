import { useState } from "react"
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query"
import { useForm } from "react-hook-form"
import { zodResolver } from "@hookform/resolvers/zod"
import { z } from "zod"
import { api } from "@/lib/api"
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
import { Plus } from "lucide-react"

const vendorSchema = z.object({
    name: z.string().min(1, "Name is required"),
    company: z.string().optional(),
    email: z.string().email("Invalid email").optional().or(z.literal("")),
    phone: z.string().optional(),
    billing_address: z.string().optional(),
})

type VendorFormValues = z.infer<typeof vendorSchema>

export default function Vendors() {
    const { business } = useBusiness()
    const queryClient = useQueryClient()
    const [dialogOpen, setDialogOpen] = useState(false)

    const {
        data: vendors,
        isLoading,
        isError,
    } = useQuery({
        queryKey: ["vendors", business?.id],
        queryFn: async () => {
            const { data, error } = await api.GET(
                "/api/businesses/{business_id}/vendors",
                { params: { path: { business_id: business!.id } } }
            )
            if (error) throw new Error("Failed to load vendors")
            return data
        },
        enabled: !!business,
    })

    const {
        register,
        handleSubmit,
        reset,
        formState: { errors, isSubmitting },
    } = useForm<VendorFormValues>({
        resolver: zodResolver(vendorSchema),
    })

    const createVendor = useMutation({
        mutationFn: async (values: VendorFormValues) => {
            const { data, error } = await api.POST(
                "/api/businesses/{business_id}/vendors",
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
            if (error) throw new Error("Failed to create vendor")
            return data
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ["vendors", business?.id] })
            setDialogOpen(false)
            reset()
        },
    })

    if (!business) return null

    return (
        <div>
            <div className="flex items-center justify-between mb-6">
                <h1 className="text-3xl font-bold tracking-tight text-slate-900">Vendors</h1>
                <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
                    <DialogTrigger asChild>
                        <Button>
                            <Plus className="w-4 h-4 mr-1" />
                            New Vendor
                        </Button>
                    </DialogTrigger>
                    <DialogContent>
                        <DialogHeader>
                            <DialogTitle>New Vendor</DialogTitle>
                        </DialogHeader>
                        <form
                            onSubmit={handleSubmit((values) => createVendor.mutate(values))}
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
                                <Label htmlFor="billing_address">Billing Address</Label>
                                <Input id="billing_address" {...register("billing_address")} />
                            </div>
                            {createVendor.isError && (
                                <p className="text-sm text-red-500">
                                    Something went wrong. Please try again.
                                </p>
                            )}
                            <Button type="submit" disabled={isSubmitting || createVendor.isPending}>
                                {createVendor.isPending ? "Creating..." : "Create Vendor"}
                            </Button>
                        </form>
                    </DialogContent>
                </Dialog>
            </div>

            {isLoading && <p className="text-slate-500">Loading vendors...</p>}
            {isError && <p className="text-red-500">Failed to load vendors.</p>}

            {vendors && vendors.length === 0 && (
                <p className="text-slate-500">
                    No vendors yet. Add your first one to get started.
                </p>
            )}

            {vendors && vendors.length > 0 && (
                <Table>
                    <TableHeader>
                        <TableRow>
                            <TableHead>Name</TableHead>
                            <TableHead>Company</TableHead>
                            <TableHead>Email</TableHead>
                            <TableHead>Phone</TableHead>
                        </TableRow>
                    </TableHeader>
                    <TableBody>
                        {vendors.map((vendor) => (
                            <TableRow key={vendor.id}>
                                <TableCell className="font-medium">{vendor.name}</TableCell>
                                <TableCell>{vendor.company ?? "—"}</TableCell>
                                <TableCell>{vendor.email ?? "—"}</TableCell>
                                <TableCell>{vendor.phone ?? "—"}</TableCell>
                            </TableRow>
                        ))}
                    </TableBody>
                </Table>
            )}
        </div>
    )
}