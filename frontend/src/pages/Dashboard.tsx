import { useEffect, useRef, useState, type ElementType } from "react"
import { Link, useSearchParams } from "react-router-dom"
import { ArrowLeftRight, FilePen, FileText, IndianRupee, SlidersHorizontal } from "lucide-react"
import {
    DropdownMenu,
    DropdownMenuCheckboxItem,
    DropdownMenuContent,
    DropdownMenuLabel,
    DropdownMenuSeparator,
    DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { useBusiness } from "@/lib/business-context"
import { cn } from "@/lib/utils"
import {
    CashFlowCard,
    ExpensesBreakdownCard,
    NetIncomeCard,
    OverdueCard,
    PayableOwingCard,
    ProfitLossCard,
} from "@/components/dashboard/cards"

function greeting(date = new Date()): string {
    const h = date.getHours()
    if (h < 12) return "Good Morning"
    if (h < 17) return "Good Afternoon"
    return "Good Evening"
}

type QuickAction = { label: string; icon: ElementType; to?: string; className: string; hint?: string }

const QUICK_ACTIONS: QuickAction[] = [
    { label: "Create Estimate", icon: FilePen, to: "/sales/estimates/new", className: "bg-emerald-50 hover:bg-emerald-100" },
    { label: "Create Invoice", icon: FileText, to: "/sales/invoices/new", className: "bg-sky-100 hover:bg-sky-200" },
    {
        label: "Add Transaction",
        icon: ArrowLeftRight,
        className: "bg-violet-100",
        hint: "Transactions arrive with the Accounting module",
    },
    { label: "Add Bill", icon: IndianRupee, to: "/purchases/bills/new", className: "bg-orange-50 hover:bg-orange-100" },
]

const CARDS = [
    { id: "overdue", label: "Overdue Invoices And Bills", Component: OverdueCard },
    { id: "cash-flow", label: "Cash Flow", Component: CashFlowCard },
    { id: "profit-loss", label: "Profit And Loss", Component: ProfitLossCard },
    { id: "expenses", label: "Expenses Breakdown", Component: ExpensesBreakdownCard },
    { id: "net-income", label: "Net Income", Component: NetIncomeCard },
    { id: "payable-owing", label: "Payable And Owing", Component: PayableOwingCard },
] as const

const HIDDEN_CARDS_KEY = "dashboard.hiddenCards"

function readHidden(): string[] {
    try {
        const raw = localStorage.getItem(HIDDEN_CARDS_KEY)
        return raw ? (JSON.parse(raw) as string[]) : []
    } catch {
        return []
    }
}

function writeHidden(ids: string[]) {
    try {
        localStorage.setItem(HIDDEN_CARDS_KEY, JSON.stringify(ids))
    } catch {
        // storage unavailable (private mode) — preference just won't persist
    }
}

export default function Dashboard() {
    const { business, loading, error } = useBusiness()
    const [hidden, setHidden] = useState<string[]>(readHidden)
    // ?card=cash-flow: opened from the search box
    const [params] = useSearchParams()
    const focus = params.get("card")
    const gridRef = useRef<HTMLDivElement>(null)

    function toggleCard(id: string, show: boolean) {
        const next = show ? hidden.filter((h) => h !== id) : [...hidden, id]
        setHidden(next)
        writeHidden(next)
    }

    const visibleCards = CARDS.filter((c) => !hidden.includes(c.id) || c.id === focus)
    const focusAt = visibleCards.findIndex((c) => c.id === focus)
    useEffect(() => {
        if (focusAt < 0) return
        const t = setTimeout(() => {
            const el = gridRef.current?.children[focusAt] as HTMLElement | undefined
            if (!el) return
            el.scrollIntoView({ behavior: "smooth", block: "center" })
            el.classList.add("ring-4", "ring-blue-300", "rounded-xl")
            setTimeout(() => el.classList.remove("ring-4", "ring-blue-300"), 2500)
        }, 100)
        return () => clearTimeout(t)
    }, [focusAt, focus, loading, business])

    if (loading) return null
    if (!business) {
        return <p className="text-slate-600">{error ?? "No business found for this account."}</p>
    }


    return (
        <div className="pb-12">
            <h1 className="mb-8 font-serif text-4xl text-slate-900 sm:mb-10 sm:text-5xl">{greeting()}</h1>

            <div className="mb-10 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4 xl:gap-6">
                {QUICK_ACTIONS.map((a) => {
                    const Icon = a.icon
                    const content = (
                        <>
                            <Icon className="size-5" />
                            {a.label}
                            {a.hint && (
                                <span className="rounded bg-white/70 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-violet-700">
                                    Soon
                                </span>
                            )}
                        </>
                    )
                    const classes = cn(
                        "flex h-14 items-center justify-center gap-2.5 rounded-xl font-semibold text-slate-900 transition-colors",
                        a.className,
                        !a.to && "cursor-not-allowed opacity-70"
                    )
                    return a.to ? (
                        <Link key={a.label} to={a.to} className={classes}>
                            {content}
                        </Link>
                    ) : (
                        <div key={a.label} className={classes} title={a.hint} aria-disabled="true">
                            {content}
                        </div>
                    )
                })}
            </div>

            <div className="mb-6 flex items-center justify-between">
                <h2 className="font-serif text-3xl text-slate-900 sm:text-4xl">Insights For You</h2>
                <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                        <button
                            type="button"
                            className="flex items-center gap-2 rounded-full border border-blue-600 px-4 py-1.5 font-medium text-blue-700 hover:bg-blue-50"
                        >
                            Customize
                            <SlidersHorizontal className="size-4" />
                        </button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end" className="w-64">
                        <DropdownMenuLabel>Show On Dashboard</DropdownMenuLabel>
                        <DropdownMenuSeparator />
                        {CARDS.map((c) => (
                            <DropdownMenuCheckboxItem
                                key={c.id}
                                checked={!hidden.includes(c.id)}
                                onCheckedChange={(v) => toggleCard(c.id, v === true)}
                                onSelect={(e) => e.preventDefault()}
                            >
                                {c.label}
                            </DropdownMenuCheckboxItem>
                        ))}
                    </DropdownMenuContent>
                </DropdownMenu>
            </div>

            {visibleCards.length === 0 ? (
                <p className="rounded-lg border border-dashed border-slate-300 p-10 text-center text-slate-500">
                    All insights are hidden. Use Customize to bring some back.
                </p>
            ) : (
                <div ref={gridRef} className="grid grid-cols-1 gap-6 lg:grid-cols-2 xl:gap-10">
                    {visibleCards.map(({ id, Component }) => (
                        <Component key={id} />
                    ))}
                </div>
            )}
        </div>
    )
}
