import { Fragment, useState } from "react"
import { Link, Navigate, NavLink, Outlet } from "react-router-dom"
import {
    ChevronLeft,
    ChevronRight,
    Plus,
    LayoutDashboard,
    FileText,
    Users,
    Sparkles,
    FolderOpen,
    ScrollText,
    UserCog,
    Eye,
    PauseCircle,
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
            { label: "Customer", path: "/sales/customers" },
        ],
    },
    {
        group: "Billing Tools",
        items: [{ label: "Invoices From Timesheets", path: "/sales/bill-from-timesheets" }],
    },
]

type NavLinkItem = {
    label: string // short name under the icon
    title: string // full name (tooltip, screen readers)
    icon: React.ElementType
    path: string
    ai?: boolean
}

// Slim dark sidebar (dashboard design "Option C"): icon + short name.
// Only built sections are listed. Estimates, Recurring Invoices, Products &
// Services and Purchases (Bills, Vendors, Receipts) are hidden from the menu;
// their pages still open from a direct link.
const NAV: NavLinkItem[] = [
    { label: "Home", title: "Dashboard", icon: LayoutDashboard, path: "/" },
    { label: "Invoices", title: "Invoices", icon: FileText, path: "/sales/invoices" },
    { label: "Customers", title: "Customers", icon: Users, path: "/sales/customers" },
    { label: "AI Billing", title: "Bill From Timesheets", icon: Sparkles, path: "/sales/bill-from-timesheets", ai: true },
    { label: "Documents", title: "Documents", icon: FolderOpen, path: "/sales/documents" },
    { label: "Statements", title: "Customer Statements", icon: ScrollText, path: "/sales/customer-statements" },
]

export function AppShell() {
    const { business, needsSetup } = useBusiness()
    // Signed in but no business yet (new account): step 2 of sign-up.
    if (needsSetup) return <Navigate to="/setup" replace />
    // Another business opened: start every page, the search box and the
    // chat afresh, so nothing of the previous business stays on screen.
    return (
        <Fragment key={business?.id ?? "none"}>
            <Shell />
        </Fragment>
    )
}

function Shell() {
    const { business } = useBusiness()
    const role = business?.my_role ?? "owner"
    const manager = role === "owner" || role === "admin"
    // Starts closed on phones/tablets, where the sidebar overlays the page.
    const [collapsed, setCollapsed] = useState(() => window.innerWidth < 1024)

    return (
        <div className="flex min-h-screen flex-col bg-[#F5F7FB]">
            <TopBar />
            <div className="flex flex-1">
                <aside
                    className={cn(
                        "fixed top-16 left-0 z-40 flex print:hidden h-[calc(100vh-4rem)] shrink-0 flex-col bg-[#101828] transition-[width] duration-200 lg:sticky",
                        collapsed ? "w-0" : "w-[92px] shadow-xl lg:shadow-none"
                    )}
                >
                    <div className={cn("flex min-h-0 flex-1 flex-col items-center gap-1.5 overflow-y-auto overflow-x-hidden py-4", collapsed && "invisible")}>
                        {role !== "viewer" && (
                        <DropdownMenu>
                            <DropdownMenuTrigger asChild>
                                <button
                                    type="button"
                                    title="Create new"
                                    aria-label="Create new"
                                    className="mb-3 flex size-12 items-center justify-center rounded-2xl bg-blue-600 text-white shadow-sm transition-colors hover:bg-blue-500"
                                >
                                    <Plus className="size-6" strokeWidth={2.5} />
                                </button>
                            </DropdownMenuTrigger>
                            <DropdownMenuContent side="right" align="start" className="w-56">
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
                        )}

                        <nav aria-label="Main" className="flex w-full flex-col items-center gap-1.5 px-2.5">
                            {NAV.map((item) => {
                                const Icon = item.icon
                                return (
                                    <NavLink
                                        key={item.path}
                                        to={item.path}
                                        end={item.path === "/"}
                                        title={item.title}
                                        aria-label={item.title}
                                        className={({ isActive }) =>
                                            cn(
                                                "relative flex w-full flex-col items-center gap-1 rounded-xl px-1 py-2.5 text-[11px] font-semibold transition-colors",
                                                isActive ? "bg-white/12 text-white" : "text-slate-300 hover:bg-white/6 hover:text-white"
                                            )
                                        }
                                    >
                                        <Icon className="size-5" />
                                        <span className="w-full truncate text-center">{item.label}</span>
                                        {item.ai && <span className="absolute top-1.5 right-3 size-2 rounded-full bg-violet-400" aria-hidden />}
                                    </NavLink>
                                )
                            })}
                        </nav>
                        {manager && (
                            <NavLink
                                to="/settings/team"
                                title="Team"
                                aria-label="Team"
                                className={({ isActive }) =>
                                    cn(
                                        "mt-6 flex w-[72px] flex-col items-center gap-1 rounded-xl px-1 py-2.5 text-[11px] font-semibold transition-colors",
                                        isActive ? "bg-white/12 text-white" : "text-slate-300 hover:bg-white/6 hover:text-white"
                                    )
                                }
                            >
                                <UserCog className="size-5" />
                                Team
                            </NavLink>
                        )}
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
                        {business?.suspended && (
                            <p className="mb-6 flex items-start gap-2.5 rounded-xl border border-orange-200 bg-orange-50 px-4 py-3 text-sm text-orange-900 print:hidden">
                                <PauseCircle className="mt-0.5 size-4 shrink-0" />
                                This business has been paused, so nothing in it can be opened. Contact support to restore it.
                            </p>
                        )}
                        {role === "viewer" && !business?.suspended && (
                            <p className="mb-6 flex items-start gap-2.5 rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700 print:hidden">
                                <Eye className="mt-0.5 size-4 shrink-0 text-slate-500" />
                                You have view-only access to {business?.name}. Ask an Owner or Admin if you need to make changes.
                            </p>
                        )}
                        <Outlet />
                    </div>
                </main>
            </div>
            <ChatWidget />
        </div>
    )
}
