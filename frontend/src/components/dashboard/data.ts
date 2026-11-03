import { useQuery } from "@tanstack/react-query"
import { apiGet } from "@/lib/api"
import { useBusiness } from "@/lib/business-context"

// Response types for /api/businesses/{id}/dashboard/* (see
// backend/app/schemas/dashboard.py). Money arrives as decimal strings.
type Money = string

export type OverdueItem = {
    id: string
    kind: "invoice" | "bill"
    number: string
    contact_name: string
    due_date: string
    days_overdue: number
    amount_due: Money
}
export type OverdueResponse = {
    invoices: OverdueItem[]
    bills: OverdueItem[]
    invoice_count: number
    bill_count: number
    invoice_total: Money
    bill_total: Money
}
export type CashFlowResponse = {
    period: string
    months: { month: string; inflow: Money; outflow: Money; net: Money }[]
    total_inflow: Money
    total_outflow: Money
    has_data: boolean
}
export type ProfitLossResponse = {
    period: string
    months: { month: string; income: Money; expenses: Money }[]
    total_income: Money
    total_expenses: Money
    has_data: boolean
}
export type ExpensesBreakdownResponse = {
    period: string
    group_by: string
    slices: { label: string; amount: Money; percent: Money }[]
    total: Money
    has_data: boolean
}
export type NetIncomePeriod = { start: string; end: string; income: Money; expenses: Money; net_income: Money }
export type NetIncomeResponse = {
    compare_by: string
    previous: NetIncomePeriod
    current: NetIncomePeriod
    has_data: boolean
}
export type Aging = {
    coming_due: Money
    overdue_1_30: Money
    overdue_31_60: Money
    overdue_61_90: Money
    overdue_over_90: Money
}
export type PayableOwingResponse = { invoices_payable_to_you: Aging; bills_you_owe: Aging }

export function useDashboard<T>(endpoint: string, query?: Record<string, string>) {
    const { business } = useBusiness()
    return useQuery({
        queryKey: ["dashboard", business?.id, endpoint, query],
        queryFn: () => apiGet<T>(`/api/businesses/${business!.id}/dashboard/${endpoint}`, query),
        enabled: !!business,
    })
}

export const num = (v: Money | number) => (typeof v === "number" ? v : parseFloat(v) || 0)

export const PERIOD_OPTIONS = [
    { value: "last_12_months", label: "Last 12 Months" },
    { value: "current_fiscal_year", label: "Current Fiscal Year" },
    { value: "previous_fiscal_year", label: "Previous Fiscal Year" },
]

export const COMPARE_OPTIONS = [
    { value: "fiscal_year", label: "fiscal year" },
    { value: "fiscal_quarter", label: "fiscal quarter" },
    { value: "month", label: "month" },
]

// ---------------------------------------------------------------------------
// Sample data — shown (with a "Sample" badge) while a card has no real data
// yet, so a new business sees what each insight will look like.
// ---------------------------------------------------------------------------

const SAMPLE_INFLOW = [370, 240, 390, 280, 380, 300, 260, 340, 240, 390, 300, 280]
const SAMPLE_OUTFLOW = [280, 120, 200, 150, 200, 150, 200, 280, 180, 280, 200, 180]
const SAMPLE_INCOME = [340, 175, 155, 340, 395, 340, 420, 185, 145, 340, 395, 335]
const SAMPLE_EXPENSES = [265, 118, 136, 250, 295, 215, 312, 185, 145, 248, 295, 238]

export function sampleCashFlow(months: string[]) {
    return months.map((month, i) => {
        const inflow = SAMPLE_INFLOW[i % 12] * 100
        const outflow = SAMPLE_OUTFLOW[i % 12] * 100
        return { month, inflow, outflow, net: inflow - outflow }
    })
}

export function sampleProfitLoss(months: string[]) {
    return months.map((month, i) => ({
        month,
        income: SAMPLE_INCOME[i % 12] * 100,
        expenses: SAMPLE_EXPENSES[i % 12] * 100,
    }))
}

export const SAMPLE_EXPENSE_SLICES = [
    { label: "Payroll", amount: 270000, percent: 27 },
    { label: "Office materials", amount: 230000, percent: 23 },
    { label: "Marketing", amount: 160000, percent: 16 },
    { label: "Rent", amount: 140000, percent: 14 },
    { label: "Uncategorized", amount: 120000, percent: 12 },
    { label: "Other", amount: 80000, percent: 8 },
]

export const SAMPLE_NET_INCOME = {
    previous: { income: 450000, expenses: 300000 },
    current: { income: 500000, expenses: 300000 },
}

/** Fallback month list if the API hasn't answered yet. */
export function lastTwelveMonths(): string[] {
    const now = new Date()
    const out: string[] = []
    for (let i = 11; i >= 0; i--) {
        const d = new Date(now.getFullYear(), now.getMonth() - i, 1)
        out.push(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-01`)
    }
    return out
}
