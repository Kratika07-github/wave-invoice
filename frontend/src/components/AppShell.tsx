import { Fragment, useState } from "react"
import { Link, NavLink, Outlet, useLocation } from "react-router-dom"
import {
    ChevronLeft,
    ChevronRight,
    Plus,
    LayoutDashboard,
    CreditCard,
    ShoppingCart,
    FileText,
    Scale,
    Landmark,
    Wallet,
    PieChart,
    Users,
    Percent,
    Gift,
    ChevronDown,
} from "lucide-react"
import { cn } from "@/lib/utils"
import { useBusiness } from "@/lib/business-context"
import { TopBar } from "@/components/TopBar"
import { ChatWidget } from "@/components/assistant/ChatWidget"
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuLabel,
    DropdownMenuSeparator,
    DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

const CREATE_NEW: { group: string; items: { label: string; path: string }[] }[] = [
    {
        group: "Sales",
        items: [
            { label: "Invoice", path: "/sales/invoices/new" },
            { label: "Estimate", path: "/sales/estimates/new" },
            { label: "Recurring Invoice", path: "/sales/recurring/new" },
            { label: "Customer", path: "/sales/customers" },
            { label: "Product Or Service", path: "/sales/products-services" },
        ],
    },
    {
        group: "Purchases",
        items: [
            { label: "Bill", path: "/purchases/bills/new" },
            { label: "Vendor", path: "/purchases/vendors" },
            { label: "Receipt", path: "/receipts" },
        ],
    },
]

type SubItem = {
    label: string
    path: string
}

type NavItem = {
    label: string
    icon: React.ElementType
    path?: string       // present = single link, no children
    children?: SubItem[] // present = expandable flyout
}

const navItems: NavItem[] = [
    { label: "Dashboard", icon: LayoutDashboard, path: "/" },
    {
        label: "Sales & Payments",
        icon: CreditCard,
        children: [
            { label: "Invoices", path: "/sales/invoices" },
            { label: "Estimates", path: "/sales/estimates" },
            { label: "Recurring Invoices", path: "/sales/recurring" },
            { label: "Bill From Timesheets", path: "/sales/bill-from-timesheets" },
            { label: "Documents", path: "/sales/documents" },
            { label: "Customer Statements", path: "/sales/customer-statements" },
            { label: "Customers", path: "/sales/customers" },
            { label: "Products & Services", path: "/sales/products-services" },
        ],
    },
    {
        label: "Purchases",
        icon: ShoppingCart,
        children: [
            { label: "Bills", path: "/purchases/bills" },
            { label: "Vendors", path: "/purchases/vendors" },
        ],
    },
    { label: "Receipts", icon: FileText, path: "/receipts" },
    { label: "Accounting", icon: Scale },
    { label: "Banking", icon: Landmark },
    { label: "Payroll", icon: Wallet },
    { label: "Reports", icon: PieChart },
    { label: "Wave Advisors", icon: Users },
    { label: "Tax Filing", icon: Percent },
    { label: "Perks", icon: Gift },
]

export function AppShell() {
    const { business } = useBusiness()
    // Another business opened: start every page, the search box and the
    // chat afresh, so nothing of the previous business stays on screen.
    return (
        <Fragment key={business?.id ?? "none"}>
            <Shell />
        </Fragment>
    )
}

function Shell() {
    const location = useLocation()

    // A section starts expanded if the current URL is already inside it —
    // e.g. landing on /sales/invoices via a direct link should show the
    // Sales & Payments flyout open, not collapsed.
    const [expanded, setExpanded] = useState<Record<string, boolean>>(() => {
        const initial: Record<string, boolean> = {}
        for (const item of navItems) {
            if (item.children?.some((c) => location.pathname.startsWith(c.path))) {
                initial[item.label] = true
            }
        }
        return initial
    })

    function toggle(label: string) {
        setExpanded((prev) => ({ ...prev, [label]: !prev[label] }))
    }

    // Starts closed on phones/tablets, where the sidebar overlays the page.
    const [collapsed, setCollapsed] = useState(() => window.innerWidth < 1024)

    return (
        <div className="flex min-h-screen flex-col bg-white">
            <TopBar />
            <div className="flex flex-1">
                <aside
                    className={cn(
                        "fixed top-16 left-0 z-40 flex print:hidden h-[calc(100vh-4rem)] shrink-0 flex-col border-r border-slate-200 bg-white transition-[width] duration-200 lg:sticky",
                        collapsed ? "w-0 border-r-0" : "w-64 shadow-xl lg:shadow-none"
                    )}
                >
                    <div className={cn("flex min-h-0 flex-1 flex-col overflow-hidden", collapsed && "invisible")}>
                        <div className="p-4">
                            <DropdownMenu>
                                <DropdownMenuTrigger asChild>
                                    <button
                                        className="flex items-center gap-2 text-base font-semibold text-blue-700 hover:text-blue-800"
                                        type="button"
                                    >
                                        <span className="flex size-5 items-center justify-center rounded-full bg-blue-600 text-white">
                                            <Plus className="size-3.5" strokeWidth={3} />
                                        </span>
                                        Create New
                                    </button>
                                </DropdownMenuTrigger>
                                <DropdownMenuContent align="start" className="w-56">
                                    {CREATE_NEW.map((section, i) => (
                                        <div key={section.group}>
                                            {i > 0 && <DropdownMenuSeparator />}
                                            <DropdownMenuLabel className="text-xs text-slate-500">{section.group}</DropdownMenuLabel>
                                            {section.items.map((item) => (
                                                <DropdownMenuItem key={item.label} asChild>
                                                    <Link to={item.path}>{item.label}</Link>
                                                </DropdownMenuItem>
                                            ))}
                                        </div>
                                    ))}
                                </DropdownMenuContent>
                            </DropdownMenu>
                        </div>

                <nav className="flex-1 px-2 overflow-y-auto">
                    {navItems.map((item) => {
                        const Icon = item.icon

                        // Disabled: no path, no children — not built yet.
                        if (!item.path && !item.children) {
                            return (
                                <div
                                    key={item.label}
                                    className="flex items-center gap-3 px-3 py-2.5 rounded-md text-slate-300 cursor-not-allowed select-none"
                                    aria-disabled="true"
                                >
                                    <Icon className="w-5 h-5" />
                                    <span className="text-sm">{item.label}</span>
                                </div>
                            )
                        }

                        // Expandable section with sub-items.
                        if (item.children) {
                            const isOpen = !!expanded[item.label]
                            const isActiveSection = item.children.some((c) =>
                                location.pathname.startsWith(c.path)
                            )
                            return (
                                <div key={item.label}>
                                    <button
                                        type="button"
                                        onClick={() => toggle(item.label)}
                                        className={cn(
                                            "w-full flex items-center gap-3 px-3 py-2.5 rounded-md text-sm transition-colors",
                                            isActiveSection
                                                ? "text-blue-700 font-medium"
                                                : "text-slate-600 hover:bg-slate-100"
                                        )}
                                    >
                                        <Icon className="w-5 h-5" />
                                        <span className="flex-1 text-left">{item.label}</span>
                                        <ChevronDown
                                            className={cn(
                                                "w-4 h-4 transition-transform",
                                                isOpen && "rotate-180"
                                            )}
                                        />
                                    </button>
                                    {isOpen && (
                                        <div className="ml-8 flex flex-col border-l border-slate-200 pl-3 mb-1">
                                            {item.children.map((sub) => (
                                                <NavLink
                                                    key={sub.path}
                                                    to={sub.path}
                                                    className={({ isActive }) =>
                                                        cn(
                                                            "py-2 text-sm transition-colors",
                                                            isActive
                                                                ? "text-blue-700 font-medium"
                                                                : "text-slate-500 hover:text-slate-800"
                                                        )
                                                    }
                                                >
                                                    {sub.label}
                                                </NavLink>
                                            ))}
                                        </div>
                                    )}
                                </div>
                            )
                        }

                        // Plain single-link item.
                        return (
                            <NavLink
                                key={item.label}
                                to={item.path!}
                                end={item.path === "/"}
                                className={({ isActive }) =>
                                    cn(
                                        "flex items-center gap-3 px-3 py-2.5 rounded-md text-sm transition-colors",
                                        isActive
                                            ? "bg-blue-50 text-blue-700 font-medium"
                                            : "text-slate-600 hover:bg-slate-100"
                                    )
                                }
                            >
                                <Icon className="w-5 h-5" />
                                {item.label}
                            </NavLink>
                        )
                    })}
                </nav>

                        <div className="m-4 rounded-lg bg-slate-50 p-4">
                            <p className="text-sm font-semibold text-slate-900">Accept Card &amp; UPI Payments</p>
                            <p className="mt-1 text-xs text-slate-500">Get paid online straight from your invoices.</p>
                            <span className="mt-2 inline-block text-xs font-semibold uppercase tracking-wide text-blue-700">
                                Coming Soon
                            </span>
                        </div>
                    </div>

                    <button
                        type="button"
                        onClick={() => setCollapsed((c) => !c)}
                        aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
                        className="absolute top-1/2 -right-4 z-20 flex h-16 w-4 -translate-y-1/2 items-center justify-center rounded-r-md border border-l-0 border-slate-300 bg-white text-slate-600 hover:bg-slate-50"
                    >
                        {collapsed ? <ChevronRight className="size-3.5" /> : <ChevronLeft className="size-3.5" />}
                    </button>
                </aside>

                <main className="min-w-0 flex-1">
                    <div className="mx-auto max-w-7xl px-5 py-8 sm:px-10 sm:py-10 lg:px-16 print:max-w-none print:p-0">
                        <Outlet />
                    </div>
                </main>
            </div>
            <ChatWidget />
        </div>
    )
}
