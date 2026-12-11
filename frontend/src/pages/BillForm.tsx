import { useNavigate } from "react-router-dom"
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query"
import { useForm, FormProvider } from "react-hook-form"
import { zodResolver } from "@hookform/resolvers/zod"
import { z } from "zod"
import { api } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { EntityPicker } from "@/components/EntityPicker"
import { LineItemsEditor } from "@/components/LineItemsEditor"

const billFormSchema = z.object({
    vendor_id: z.string().min(1, "Vendor is required"),
    due_date: z.string().min(1, "Due date is required"),
    discount_amount: z.string(),
    notes: z.string().optional(),
    line_items: z
        .array(
            z.object({
                description: z.string().min(1, "Description required"),
                quantity: z.string().min(1),
                unit_price: z.string().min(1),
            })
        )
        .min(1, "Add at least one line item"),
})

type BillFormValues = z.infer<typeof billFormSchema>

export default function BillForm() {
    const { business } = useBusiness()
    const navigate = useNavigate()
    const queryClient = useQueryClient()

    const { data: vendors } = useQuery({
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

    const form = useForm<BillFormValues>({
        resolver: zodResolver(billFormSchema),
        defaultValues: {
            vendor_id: "",
            due_date: "",
            discount_amount: "0",
            notes: "",
            line_items: [{ description: "", quantity: "1", unit_price: "0" }],
        },
    })

    const createBill = useMutation({
        mutationFn: async (values: BillFormValues) => {
            const { data, error } = await api.POST(
                "/api/businesses/{business_id}/bills",
                {
                    params: { path: { business_id: business!.id } },
                    body: {
                        vendor_id: values.vendor_id,
                        due_date: values.due_date,
                        discount_amount: values.discount_amount,
                        notes: values.notes || null,
                        line_items: values.line_items.map((li) => ({
                            description: li.description,
                            quantity: li.quantity,
                            unit_price: li.unit_price,
                        })),
                    },
                }
            )
            if (error) throw new Error("Failed to create bill")
            return data
        },
        onSuccess: (bill) => {
            queryClient.invalidateQueries({ queryKey: ["bills", business?.id] })
            navigate(`/purchases/bills/${bill.id}`)
        },
    })

    if (!business) return null

    const discountAmount = parseFloat(form.watch("discount_amount") || "0")

    return (
        <div>
            <h1 className="text-3xl font-bold tracking-tight text-slate-900 mb-6">New Bill</h1>

            <FormProvider {...form}>
                <form
                    onSubmit={form.handleSubmit((values) => createBill.mutate(values))}
                    className="flex flex-col gap-6 max-w-3xl"
                >
                    <div className="grid grid-cols-2 gap-4">
                        <div className="flex flex-col gap-2">
                            <Label>Vendor</Label>
                            <EntityPicker
                                entities={vendors ?? []}
                                value={form.watch("vendor_id")}
                                onChange={(id) => form.setValue("vendor_id", id, { shouldValidate: true })}
                                placeholder="Select A Vendor"
                            />
                            {form.formState.errors.vendor_id && (
                                <p className="text-sm text-red-500">
                                    {form.formState.errors.vendor_id.message}
                                </p>
                            )}
                        </div>

                        <div className="flex flex-col gap-2">
                            <Label htmlFor="due_date">Due Date</Label>
                            <Input id="due_date" type="date" {...form.register("due_date")} />
                            {form.formState.errors.due_date && (
                                <p className="text-sm text-red-500">
                                    {form.formState.errors.due_date.message}
                                </p>
                            )}
                        </div>
                    </div>

                    <div>
                        <Label className="mb-2 block">Line Items</Label>
                        <LineItemsEditor<BillFormValues>
                            name="line_items"
                            discountAmount={discountAmount}
                        />
                        {form.formState.errors.line_items && (
                            <p className="text-sm text-red-500 mt-1">
                                {form.formState.errors.line_items.message}
                            </p>
                        )}
                    </div>

                    <div className="grid grid-cols-2 gap-4">
                        <div className="flex flex-col gap-2">
                            <Label htmlFor="discount_amount">Discount Amount</Label>
                            <Input
                                id="discount_amount"
                                type="number"
                                step="0.01"
                                {...form.register("discount_amount")}
                            />
                        </div>
                    </div>

                    <div className="flex flex-col gap-2">
                        <Label htmlFor="notes">Notes</Label>
                        <Textarea id="notes" {...form.register("notes")} rows={3} />
                    </div>

                    {createBill.isError && (
                        <p className="text-sm text-red-500">
                            Something went wrong creating the bill. Please try again.
                        </p>
                    )}

                    <div className="flex gap-3">
                        <Button type="submit" disabled={createBill.isPending}>
                            {createBill.isPending ? "Creating..." : "Save As Draft"}
                        </Button>
                        <Button
                            type="button"
                            variant="outline"
                            onClick={() => navigate("/purchases/bills")}
                        >
                            Cancel
                        </Button>
                    </div>
                </form>
            </FormProvider>
        </div>
    )
}