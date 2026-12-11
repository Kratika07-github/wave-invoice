import { useFieldArray, useFormContext, type FieldValues, type ArrayPath, type Path } from "react-hook-form"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Trash2, Plus } from "lucide-react"
import { formatMoney, calculateLineTotal, calculateTotals } from "@/lib/format"

// Shape every line item form must have, regardless of whether it belongs to
// an Invoice, Estimate, Bill, or RecurringInvoice. product_service_id is
// optional since Bills don't use the catalog (per your backend's BillLineItem).
export type LineItemFormValues = {
    description: string
    quantity: string
    unit_price: string
}

type LineItemsEditorProps<T extends FieldValues> = {
    name: ArrayPath<T>
    discountAmount: number
}

// Generic over the parent form's full value shape T, so this one component
// works inside the Invoice form, Estimate form, Bill form, etc. without
// duplicating the add/remove/total logic in each.
export function LineItemsEditor<T extends FieldValues>({
    name,
    discountAmount,
}: LineItemsEditorProps<T>) {
    const { control, register, watch } = useFormContext<T>()
    const { fields, append, remove } = useFieldArray({ control, name: name as never })

    const watchedItems = watch(name as unknown as Path<T>) as unknown as LineItemFormValues[] | undefined

    const lineTotals = (watchedItems ?? []).map((item) =>
        calculateLineTotal(parseFloat(item?.quantity || "0"), parseFloat(item?.unit_price || "0"))
    )
    const { subtotal, total } = calculateTotals(lineTotals, discountAmount)

    return (
        <div className="flex flex-col gap-3">
            <Table framed={false}>
                <TableHeader>
                    <TableRow>
                        <TableHead>Description</TableHead>
                        <TableHead className="w-24">Qty</TableHead>
                        <TableHead className="w-32">Unit Price</TableHead>
                        <TableHead className="w-32 text-right">Line Total</TableHead>
                        <TableHead className="w-10" />
                    </TableRow>
                </TableHeader>
                <TableBody>
                    {fields.map((field, index) => {
                        const qty = parseFloat(watchedItems?.[index]?.quantity || "0")
                        const price = parseFloat(watchedItems?.[index]?.unit_price || "0")
                        const lineTotal = calculateLineTotal(qty, price)

                        return (
                            <TableRow key={field.id}>
                                <TableCell>
                                    <Input
                                        {...register(`${name}.${index}.description` as never)}
                                        placeholder="Item Description"
                                    />
                                </TableCell>
                                <TableCell>
                                    <Input
                                        type="number"
                                        step="0.01"
                                        {...register(`${name}.${index}.quantity` as never)}
                                    />
                                </TableCell>
                                <TableCell>
                                    <Input
                                        type="number"
                                        step="0.01"
                                        {...register(`${name}.${index}.unit_price` as never)}
                                    />
                                </TableCell>
                                <TableCell className="text-right text-sm text-slate-600">
                                    {formatMoney(lineTotal)}
                                </TableCell>
                                <TableCell>
                                    <Button
                                        type="button"
                                        variant="ghost"
                                        size="icon"
                                        onClick={() => remove(index)}
                                        aria-label="Remove Line Item"
                                    >
                                        <Trash2 className="w-4 h-4 text-slate-400" />
                                    </Button>
                                </TableCell>
                            </TableRow>
                        )
                    })}
                </TableBody>
            </Table>

            <Button
                type="button"
                variant="outline"
                size="sm"
                className="w-fit"
                onClick={() =>
                    append({ description: "", quantity: "1", unit_price: "0" } as never)
                }
            >
                <Plus className="w-4 h-4 mr-1" />
                Add Line Item
            </Button>

            <div className="flex flex-col items-end gap-1 mt-2 text-sm">
                <div className="flex gap-8">
                    <span className="text-slate-500">Subtotal</span>
                    <span className="w-28 text-right">{formatMoney(subtotal)}</span>
                </div>
                {discountAmount > 0 && (
                    <div className="flex gap-8">
                        <span className="text-slate-500">Discount</span>
                        <span className="w-28 text-right">-{formatMoney(discountAmount)}</span>
                    </div>
                )}
                <div className="flex gap-8 font-medium text-base border-t border-slate-200 pt-1 mt-1">
                    <span>Total</span>
                    <span className="w-28 text-right">{formatMoney(total)}</span>
                </div>
            </div>
        </div>
    )
}