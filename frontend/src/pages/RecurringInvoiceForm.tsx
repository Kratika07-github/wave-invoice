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
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from "@/components/ui/select"

const recurringFormSchema = z.object({
    customer_id: z.string().min(1, "Customer is required"),
    frequency: z.enum(["daily", "weekly", "monthly", "yearly"]),
    start_date: z.string().min(1, "Start date is required"),
    end_date: z.string().optional(),
    due_days: z.string(),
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

type RecurringFormValues = z.infer<typeof recurringFormSchema>

export default function RecurringInvoiceForm() {
    const { business } = useBusiness()
    const navigate = useNavigate()
    const queryClient = useQueryClient()

    const { data: customers } = useQuery({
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

    const form = useForm<RecurringFormValues>({
        resolver: zodResolver(recurringFormSchema),
        defaultValues: {
            customer_id: "",
            frequency: "monthly",
            start_date: "",
            end_date: "",
            due_days: "15",
            discount_amount: "0",
            notes: "",
            line_items: [{ description: "", quantity: "1", unit_price: "0" }],
        },
    })

    const createRecurring = useMutation({
        mutationFn: async (values: RecurringFormValues) => {
            const { data, error } = await api.POST(
                "/api/businesses/{business_id}/recurring-invoices",
                {
                    params: { path: { business_id: business!.id } },
                    body: {
                        customer_id: values.customer_id,
                        frequency: values.frequency,
                        start_date: values.start_date,
                        end_date: values.end_date || null,
                        due_days: parseInt(values.due_days, 10),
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
            if (error) throw new Error("Failed to create recurring invoice")
            return data
        },
        onSuccess: (template) => {
            queryClient.invalidateQueries({ queryKey: ["recurring-invoices", business?.id] })
            navigate(`/sales/recurring/${template.id}`)
        },
    })

    if (!business) return null

    const discountAmount = parseFloat(form.watch("discount_amount") || "0")

    return (
        <div>
            <h1 className="text-3xl font-bold tracking-tight text-slate-900 mb-6">New Recurring Invoice</h1>

            <FormProvider {...form}>
                <form
                    onSubmit={form.handleSubmit((values) => createRecurring.mutate(values))}
                    className="flex flex-col gap-6 max-w-3xl"
                >
                    <div className="grid grid-cols-2 gap-4">
                        <div className="flex flex-col gap-2">
                            <Label>Customer</Label>
                            <EntityPicker
                                entities={customers ?? []}
                                value={form.watch("customer_id")}
                                onChange={(id) => form.setValue("customer_id", id, { shouldValidate: true })}
                                placeholder="Select A Customer"
                            />
                            {form.formState.errors.customer_id && (
                                <p className="text-sm text-red-500">
                                    {form.formState.errors.customer_id.message}
                                </p>
                            )}
                        </div>

                        <div className="flex flex-col gap-2">
                            <Label>Frequency</Label>
                            <Select
                                value={form.watch("frequency")}
                                onValueChange={(v) =>
                                    form.setValue("frequency", v as RecurringFormValues["frequency"])
                                }
                            >
                                <SelectTrigger>
                                    <SelectValue />
                                </SelectTrigger>
                                <SelectContent>
                                    <SelectItem value="daily">Daily</SelectItem>
                                    <SelectItem value="weekly">Weekly</SelectItem>
                                    <SelectItem value="monthly">Monthly</SelectItem>
                                    <SelectItem value="yearly">Yearly</SelectItem>
                                </SelectContent>
                            </Select>
                        </div>
                    </div>

                    <div className="grid grid-cols-3 gap-4">
                        <div className="flex flex-col gap-2">
                            <Label htmlFor="start_date">Start Date</Label>
                            <Input id="start_date" type="date" {...form.register("start_date")} />
                            {form.formState.errors.start_date && (
                                <p className="text-sm text-red-500">
                                    {form.formState.errors.start_date.message}
                                </p>
                            )}
                        </div>
                        <div className="flex flex-col gap-2">
                            <Label htmlFor="end_date">End date (optional)</Label>
                            <Input id="end_date" type="date" {...form.register("end_date")} />
                        </div>
                        <div className="flex flex-col gap-2">
                            <Label htmlFor="due_days">Due Days After Issue</Label>
                            <Input id="due_days" type="number" {...form.register("due_days")} />
                        </div>
                    </div>

                    <div>
                        <Label className="mb-2 block">Line Items</Label>
                        <LineItemsEditor<RecurringFormValues>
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

                    {createRecurring.isError && (
                        <p className="text-sm text-red-500">
                            Something went wrong. Please try again.
                        </p>
                    )}

                    <div className="flex gap-3">
                        <Button type="submit" disabled={createRecurring.isPending}>
                            {createRecurring.isPending ? "Creating..." : "Create Recurring Invoice"}
                        </Button>
                        <Button
                            type="button"
                            variant="outline"
                            onClick={() => navigate("/sales/recurring")}
                        >
                            Cancel
                        </Button>
                    </div>
                </form>
            </FormProvider>
        </div>
    )
}