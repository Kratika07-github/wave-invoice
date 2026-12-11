import { Link } from "react-router-dom"
import { useQuery } from "@tanstack/react-query"
import { api } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"
import { Button } from "@/components/ui/button"
import { StatusBadge } from "@/components/StatusBadge"
import { formatMoney, formatDate } from "@/lib/format"
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from "@/components/ui/table"
import { Plus } from "lucide-react"

export default function Bills() {
    const { business } = useBusiness()

    const {
        data: bills,
        isLoading,
        isError,
    } = useQuery({
        queryKey: ["bills", business?.id],
        queryFn: async () => {
            const { data, error } = await api.GET(
                "/api/businesses/{business_id}/bills",
                { params: { path: { business_id: business!.id } } }
            )
            if (error) throw new Error("Failed to load bills")
            return data
        },
        enabled: !!business,
    })

    if (!business) return null

    return (
        <div>
            <div className="flex items-center justify-between mb-6">
                <h1 className="text-3xl font-bold tracking-tight text-slate-900">Bills</h1>
                <Button asChild>
                    <Link to="/purchases/bills/new">
                        <Plus className="w-4 h-4 mr-1" />
                        New Bill
                    </Link>
                </Button>
            </div>

            {isLoading && <p className="text-slate-500">Loading bills...</p>}
            {isError && <p className="text-red-500">Failed to load bills.</p>}

            {bills && bills.length === 0 && (
                <p className="text-slate-500">
                    No bills yet. Add your first one to track what you owe.
                </p>
            )}

            {bills && bills.length > 0 && (
                <Table>
                    <TableHeader>
                        <TableRow>
                            <TableHead>Bill #</TableHead>
                            <TableHead>Status</TableHead>
                            <TableHead>Issue Date</TableHead>
                            <TableHead>Due Date</TableHead>
                            <TableHead className="text-right">Total</TableHead>
                            <TableHead className="text-right">Balance Due</TableHead>
                        </TableRow>
                    </TableHeader>
                    <TableBody>
                        {bills.map((bill) => (
                            <TableRow key={bill.id} className="cursor-pointer hover:bg-slate-50">
                                <TableCell>
                                    <Link
                                        to={`/purchases/bills/${bill.id}`}
                                        className="font-medium text-blue-700"
                                    >
                                        {bill.bill_number}
                                    </Link>
                                </TableCell>
                                <TableCell>
                                    <StatusBadge status={bill.status} />
                                </TableCell>
                                <TableCell>{formatDate(bill.issue_date)}</TableCell>
                                <TableCell>{formatDate(bill.due_date)}</TableCell>
                                <TableCell className="text-right">{formatMoney(bill.total)}</TableCell>
                                <TableCell className="text-right">
                                    {formatMoney(bill.amount_due)}
                                </TableCell>
                            </TableRow>
                        ))}
                    </TableBody>
                </Table>
            )}
        </div>
    )
}