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

export default function RecurringInvoices() {
  const { business } = useBusiness()

  const {
    data: templates,
    isLoading,
    isError,
  } = useQuery({
    queryKey: ["recurring-invoices", business?.id],
    queryFn: async () => {
      const { data, error } = await api.GET(
        "/api/businesses/{business_id}/recurring-invoices",
        { params: { path: { business_id: business!.id } } }
      )
      if (error) throw new Error("Failed to load recurring invoices")
      return data
    },
    enabled: !!business,
  })

  if (!business) return null

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-3xl font-bold tracking-tight text-slate-900">Recurring Invoices</h1>
        <Button asChild>
          <Link to="/sales/recurring/new">
            <Plus className="w-4 h-4 mr-1" />
            New Recurring Invoice
          </Link>
        </Button>
      </div>

      {isLoading && <p className="text-slate-500">Loading...</p>}
      {isError && <p className="text-red-500">Failed to load recurring invoices.</p>}

      {templates && templates.length === 0 && (
        <p className="text-slate-500">
          No recurring invoices yet. Set one up for repeat billing.
        </p>
      )}

      {templates && templates.length > 0 && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Frequency</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Next Run</TableHead>
              <TableHead>Start Date</TableHead>
              <TableHead className="text-right">Amount</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {templates.map((t) => {
              const total = t.line_items.reduce(
                (sum, li) => sum + parseFloat(li.quantity) * parseFloat(li.unit_price),
                0
              )
              return (
                <TableRow key={t.id} className="cursor-pointer hover:bg-slate-50">
                  <TableCell>
                    <Link
                      to={`/sales/recurring/${t.id}`}
                      className="font-medium text-blue-700 capitalize"
                    >
                      {t.frequency}
                    </Link>
                  </TableCell>
                  <TableCell>
                    <StatusBadge status={t.status} />
                  </TableCell>
                  <TableCell>{formatDate(t.next_run_date)}</TableCell>
                  <TableCell>{formatDate(t.start_date)}</TableCell>
                  <TableCell className="text-right">{formatMoney(total)}</TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      )}
    </div>
  )
}
