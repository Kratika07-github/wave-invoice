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
import { formatMoney } from "@/lib/format"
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
import { Plus, Pencil, Trash2 } from "lucide-react"

const itemSchema = z.object({
    name: z.string().min(1, "Name is required"),
    description: z.string().optional(),
    default_price: z.string().min(1, "Price is required"),
    income_category: z.string().optional(),
})

type ItemFormValues = z.infer<typeof itemSchema>

type ProductServiceItem = {
    id: string
    name: string
    description?: string | null
    default_price: string
    income_category?: string | null
}

export default function ProductsServices() {
    const { business } = useBusiness()
    const queryClient = useQueryClient()
    const [dialogOpen, setDialogOpen] = useState(false)
    const [editingItem, setEditingItem] = useState<ProductServiceItem | null>(null)

    const {
        data: items,
        isLoading,
        isError,
    } = useQuery({
        queryKey: ["products-services", business?.id],
        queryFn: async () => {
            const { data, error } = await api.GET(
                "/api/businesses/{business_id}/products-services",
                { params: { path: { business_id: business!.id } } }
            )
            if (error) throw new Error("Failed to load products & services")
            return data
        },
        enabled: !!business,
    })

    const {
        register,
        handleSubmit,
        reset,
        formState: { errors, isSubmitting },
    } = useForm<ItemFormValues>({
        resolver: zodResolver(itemSchema),
    })

    function openCreateDialog() {
        setEditingItem(null)
        reset({ name: "", description: "", default_price: "", income_category: "" })
        setDialogOpen(true)
    }

    function openEditDialog(item: ProductServiceItem) {
        setEditingItem(item)
        reset({
            name: item.name,
            description: item.description ?? "",
            default_price: item.default_price,
            income_category: item.income_category ?? "",
        })
        setDialogOpen(true)
    }

    const saveItem = useMutation({
        mutationFn: async (values: ItemFormValues) => {
            const body = {
                name: values.name,
                description: values.description || null,
                default_price: values.default_price,
                income_category: values.income_category || null,
            }
            if (editingItem) {
                const { data, error } = await api.PATCH(
                    "/api/businesses/{business_id}/products-services/{item_id}",
                    {
                        params: {
                            path: { business_id: business!.id, item_id: editingItem.id },
                        },
                        body,
                    }
                )
                if (error) throw new Error("Failed to update item")
                return data
            } else {
                const { data, error } = await api.POST(
                    "/api/businesses/{business_id}/products-services",
                    {
                        params: { path: { business_id: business!.id } },
                        body,
                    }
                )
                if (error) throw new Error("Failed to create item")
                return data
            }
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ["products-services", business?.id] })
            setDialogOpen(false)
            reset()
        },
    })

    const deleteItem = useMutation({
        mutationFn: async (itemId: string) => {
            const { error } = await api.DELETE(
                "/api/businesses/{business_id}/products-services/{item_id}",
                { params: { path: { business_id: business!.id, item_id: itemId } } }
            )
            if (error) throw new Error("Failed to delete item")
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ["products-services", business?.id] })
        },
    })

    if (!business) return null

    return (
        <div>
            <div className="flex items-center justify-between mb-6">
                <h1 className="text-3xl font-bold tracking-tight text-slate-900">Products & Services</h1>
                <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
                    <DialogTrigger asChild>
                        <Button onClick={openCreateDialog}>
                            <Plus className="w-4 h-4 mr-1" />
                            New Item
                        </Button>
                    </DialogTrigger>
                    <DialogContent>
                        <DialogHeader>
                            <DialogTitle>{editingItem ? "Edit Item" : "New Item"}</DialogTitle>
                        </DialogHeader>
                        <form
                            onSubmit={handleSubmit((values) => saveItem.mutate(values))}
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
                                <Label htmlFor="description">Description</Label>
                                <Input id="description" {...register("description")} />
                            </div>
                            <div className="flex flex-col gap-2">
                                <Label htmlFor="default_price">Default Price</Label>
                                <Input
                                    id="default_price"
                                    type="number"
                                    step="0.01"
                                    {...register("default_price")}
                                />
                                {errors.default_price && (
                                    <p className="text-sm text-red-500">{errors.default_price.message}</p>
                                )}
                            </div>
                            <div className="flex flex-col gap-2">
                                <Label htmlFor="income_category">Income Category</Label>
                                <Input id="income_category" {...register("income_category")} />
                            </div>
                            {saveItem.isError && (
                                <p className="text-sm text-red-500">
                                    Something went wrong. Please try again.
                                </p>
                            )}
                            <Button type="submit" disabled={isSubmitting || saveItem.isPending}>
                                {saveItem.isPending
                                    ? "Saving..."
                                    : editingItem
                                        ? "Save Changes"
                                        : "Create Item"}
                            </Button>
                        </form>
                    </DialogContent>
                </Dialog>
            </div>

            {isLoading && <p className="text-slate-500">Loading...</p>}
            {isError && <p className="text-red-500">Failed to load items.</p>}

            {items && items.length === 0 && (
                <p className="text-slate-500">
                    No products or services yet. Add one to speed up invoice creation.
                </p>
            )}

            {items && items.length > 0 && (
                <Table>
                    <TableHeader>
                        <TableRow>
                            <TableHead>Name</TableHead>
                            <TableHead>Description</TableHead>
                            <TableHead>Category</TableHead>
                            <TableHead className="text-right">Default Price</TableHead>
                            <TableHead className="w-20" />
                        </TableRow>
                    </TableHeader>
                    <TableBody>
                        {items.map((item) => (
                            <TableRow key={item.id}>
                                <TableCell className="font-medium">{item.name}</TableCell>
                                <TableCell>{item.description ?? "—"}</TableCell>
                                <TableCell>{item.income_category ?? "—"}</TableCell>
                                <TableCell className="text-right">
                                    {formatMoney(item.default_price)}
                                </TableCell>
                                <TableCell>
                                    <div className="flex gap-1 justify-end">
                                        <Button
                                            variant="ghost"
                                            size="icon"
                                            onClick={() => openEditDialog(item)}
                                        >
                                            <Pencil className="w-4 h-4 text-slate-400" />
                                        </Button>
                                        <Button
                                            variant="ghost"
                                            size="icon"
                                            onClick={() => deleteItem.mutate(item.id)}
                                        >
                                            <Trash2 className="w-4 h-4 text-slate-400" />
                                        </Button>
                                    </div>
                                </TableCell>
                            </TableRow>
                        ))}
                    </TableBody>
                </Table>
            )}
        </div>
    )
}