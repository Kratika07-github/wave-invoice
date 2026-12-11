import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { Bell, Building2, FileText, FolderOpen, IndianRupee, Mail, Search, Sparkles } from "lucide-react"
import { useAuth } from "@/lib/auth"
import { cn } from "@/lib/utils"
import { APP_NAME } from "@/lib/config"
import { LogoMark } from "@/components/LogoMark"
import face from "@/assets/assistant/assistant-face.webp"
import hiBlink from "@/assets/assistant/assistant-hi-blink.webp"
import hiBody from "@/assets/assistant/assistant-hi-body.webp"
import hiFront from "@/assets/assistant/assistant-hi-front.webp"
import hiHand from "@/assets/assistant/assistant-hi-hand.webp"
import standBlink from "@/assets/assistant/assistant-stand-blink.webp"
import standBody from "@/assets/assistant/assistant-stand-body.webp"
import standFront from "@/assets/assistant/assistant-stand-front.webp"
import standHand from "@/assets/assistant/assistant-stand-hand.webp"

// Public landing page (/welcome): dark, with the app's own assistant waving in
// the hero and a chat that plays questions and answers on a loop. Animations
// are in index.css (lp-*) and stop for people who prefer reduced motion.

const CHATS: [string, string][] = [
    ["Who hasn’t paid this month?", "Two customers are late:\nBrightline · INV-0012 · ₹40,000\nFabrikam · INV-0007 · ₹22,000"],
    ["How much did we bill Contoso this quarter?", "Contoso Tech: ₹5,15,000 across 3 invoices.\n₹1,15,500 is still open."],
    ["Any new timesheets today?", "Yes, 1 from Acme Systems (November hours).\nWant me to draft the invoice?"],
]

const TICKER: [string, string][] = [
    ["text-emerald-400", "Acme Systems paid ₹85,500"],
    ["text-violet-400", "Draft INV-0016 made from a timesheet"],
    ["text-blue-400", "Northwind Labs opened INV-0014"],
    ["text-amber-400", "Reminder sent to Brightline"],
    ["text-blue-400", "Timesheet received from Contoso"],
    ["text-emerald-400", "Fabrikam paid ₹33,000"],
]

const STEPS = [
    { n: "1", t: "It arrives", d: "A client emails the month’s timesheet. SmartInvoice picks it up from your mailbox and files it under the right customer.", bar: "bg-blue-400", delay: "0s" },
    { n: "2", t: "It gets read", d: "Consultants, hours, rates, PO and period are pulled out of the sheet and matched with the rate card.", bar: "bg-violet-400", delay: "0.6s" },
    { n: "3", t: "It’s ready", d: "A draft invoice waits for your approval, every line linked to its source. One click sends the PDF.", bar: "bg-emerald-400", delay: "1.2s" },
]

const FEATURES = [
    { t: "Email intake", d: "Connect a mailbox once and client attachments sort themselves.", icon: Mail, tone: "bg-blue-950 text-blue-300" },
    { t: "Payments", d: "Record part or full payments. Status and amount due update on their own.", icon: IndianRupee, tone: "bg-emerald-950 text-emerald-300" },
    { t: "Notifications", d: "Know the moment an invoice is viewed, paid or falls overdue.", icon: Bell, tone: "bg-amber-950 text-amber-300" },
    { t: "Documents hub", d: "Contracts, timesheets and rate cards, kept with each customer.", icon: FolderOpen, tone: "bg-violet-950 text-violet-300" },
    { t: "Fast search", d: "Find any invoice, customer, consultant or amount from one box.", icon: Search, tone: "bg-cyan-950 text-cyan-300" },
    { t: "Several businesses", d: "One login for every company, each with its own team and mailbox.", icon: Building2, tone: "bg-pink-950 text-pink-300" },
]

const FAQ = [
    { q: "What files can SmartInvoice read?", a: "PDF, Word (.docx) and Excel (.xlsx) timesheets, contracts and rate cards, uploaded by you or received by email." },
    { q: "Does anything go out without me?", a: "No. Every AI draft waits for your approval, and you can change any field before it is sent." },
    { q: "Can I bill in other currencies?", a: "Yes. Invoices can use other currencies with an exchange rate, and the dashboard shows totals in your home currency." },
    { q: "Which mailboxes can I connect?", a: "Any mailbox that supports IMAP with an app password, such as Gmail or Outlook. The password is stored encrypted." },
]

const layer = "absolute inset-0 size-full select-none"

export default function Landing() {
    const { isAuthenticated } = useAuth()
    const [tick, setTick] = useState(0)
    useEffect(() => {
        const id = setInterval(() => setTick((t) => t + 1), 1300)
        return () => clearInterval(id)
    }, [])
    const step = tick % 7
    const [q, a] = CHATS[Math.floor(tick / 7) % CHATS.length]

    const primary = isAuthenticated ? { to: "/", label: "Open dashboard" } : { to: "/signup", label: "Get started" }

    return (
        <div className="min-h-screen bg-[#070D1C] text-white">
            <header className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-7 gap-y-3 px-6 py-5">
                <Link to="/welcome" className="flex items-center gap-2.5 text-white">
                    <LogoMark className="size-9" />
                    <span className="text-xl font-extrabold tracking-tight">{APP_NAME}</span>
                </Link>
                <nav aria-label="Sections" className="flex flex-wrap gap-x-6 gap-y-1 text-[15px] text-slate-300">
                    <a href="#how" className="hover:text-white">How it works</a>
                    <a href="#features" className="hover:text-white">Features</a>
                    <a href="#assistant" className="hover:text-white">Assistant</a>
                    <a href="#faq" className="hover:text-white">FAQ</a>
                </nav>
                <div className="ml-auto flex gap-2">
                    {!isAuthenticated && (
                        <Link to="/login" className="flex h-11 items-center px-4 font-semibold text-white hover:text-blue-200">
                            Sign in
                        </Link>
                    )}
                    <Link to={primary.to} className="flex h-11 items-center rounded-xl bg-white px-5 font-bold text-[#070D1C] hover:bg-blue-50">
                        {primary.label}
                    </Link>
                </div>
            </header>

            {/* Hero */}
            <section className="mx-auto flex max-w-6xl flex-wrap items-center gap-10 px-6 pt-12 pb-10">
                <div className="min-w-0 flex-[1_1_440px]">
                    <span className="inline-flex h-9 items-center gap-2.5 rounded-full border border-[#1E3A5F] px-4 text-sm font-semibold text-sky-200">
                        <span className="lp-live size-2 rounded-full bg-emerald-400" />
                        Your billing assistant is online
                    </span>
                    <h1 className="mt-6 text-5xl leading-[1.04] font-extrabold tracking-tight sm:text-6xl">
                        Meet the teammate who <span className="text-blue-400">does your billing.</span>
                    </h1>
                    <p className="mt-5 max-w-xl text-lg leading-relaxed text-slate-300">
                        He reads every timesheet your clients email, drafts the invoice for you to approve, and answers any question about who owes what.
                    </p>
                    <div className="mt-8 flex flex-wrap gap-3">
                        <Link to={primary.to} className="flex h-14 items-center rounded-2xl bg-blue-500 px-7 text-base font-bold text-white hover:bg-blue-400">
                            {isAuthenticated ? "Open dashboard" : "Start free"}
                        </Link>
                        <a href="#how" className="flex h-14 items-center gap-2.5 rounded-2xl border border-slate-700 px-6 text-base font-semibold text-white hover:border-slate-500">
                            <span className="flex size-6 items-center justify-center rounded-full bg-white text-[10px] text-[#070D1C]">▶</span>
                            See how it works
                        </a>
                    </div>
                </div>

                <div className="relative min-h-[500px] min-w-0 flex-[1_1_440px]">
                    {/* the assistant, waving */}
                    <span aria-hidden="true" className="asst-stand-fade absolute right-2 bottom-0 block h-[292px] w-[300px]">
                        <img src={standBody} alt="" draggable={false} className={layer} />
                        <img src={standBlink} alt="" draggable={false} className={cn(layer, "asst-photo-blink")} />
                        <img src={standHand} alt="" draggable={false} className={cn(layer, "lp-wave-stand")} />
                        <img src={standFront} alt="" draggable={false} className={layer} />
                    </span>

                    {/* chat that plays on a loop */}
                    <div className="absolute top-2 left-0 flex min-h-[230px] w-[360px] max-w-full flex-col gap-2.5 rounded-3xl border border-[#1E3A5F] bg-[#0F1B33] p-4" aria-live="polite">
                        <div className="flex items-center gap-2.5 text-sm text-slate-400">
                            <img src={face} alt="" className="size-8 rounded-full bg-white" />
                            SmartInvoice assistant · live data
                        </div>
                        {step >= 1 && <div className="lp-rise max-w-[85%] self-end rounded-2xl rounded-br-md bg-blue-500 px-3.5 py-2.5 text-sm">{q}</div>}
                        {(step === 2 || step === 3) && (
                            <div className="lp-rise flex gap-1.5 self-start rounded-2xl bg-slate-800 px-3.5 py-3" aria-label="Typing">
                                <span className="lp-dot size-1.5 rounded-full bg-slate-300" />
                                <span className="lp-dot size-1.5 rounded-full bg-slate-300 [animation-delay:.2s]" />
                                <span className="lp-dot size-1.5 rounded-full bg-slate-300 [animation-delay:.4s]" />
                            </div>
                        )}
                        {step >= 4 && (
                            <div className="lp-rise max-w-[92%] self-start rounded-2xl rounded-bl-md bg-slate-800 px-3.5 py-3 text-sm leading-relaxed whitespace-pre-line">{a}</div>
                        )}
                    </div>

                    {/* floating cards */}
                    <div className="lp-float absolute right-[250px] bottom-[150px] hidden items-center gap-2.5 rounded-2xl bg-white px-3.5 py-3 text-sm text-slate-900 shadow-2xl sm:flex">
                        <span className="flex size-8 items-center justify-center rounded-lg bg-emerald-100 font-extrabold text-emerald-700">₹</span>
                        <span>
                            <strong className="block">₹85,500 received</strong>Acme Systems
                        </span>
                    </div>
                    <div className="lp-float absolute top-10 right-0 hidden rounded-2xl border border-violet-800 bg-[#1E1B4B] px-3.5 py-3 text-sm text-violet-100 [animation-delay:1.2s] sm:block">
                        <strong className="block">✦ Draft ready</strong>INV-0015 · 3 lines from a timesheet
                    </div>
                    <div className="lp-float absolute bottom-6 left-0 rounded-2xl border border-[#1E3A5F] bg-[#0F1B33] px-3.5 py-3 text-sm text-slate-300 [animation-delay:.6s]">
                        <strong className="block text-white">✉ Timesheet arrived</strong>Contoso_Nov_timesheet.xlsx
                    </div>
                </div>
            </section>

            {/* live ticker */}
            <div className="overflow-hidden border-y border-[#13203A] py-4" aria-hidden="true">
                <div className="lp-marquee flex w-max gap-12 text-[15px] whitespace-nowrap text-slate-400">
                    {[...TICKER, ...TICKER].map(([c, s], i) => (
                        <span key={i}>
                            <span className={c}>●</span> {s}
                        </span>
                    ))}
                </div>
            </div>

            {/* how it works */}
            <section id="how" className="mx-auto max-w-6xl scroll-mt-6 px-6 pt-24 pb-10">
                <p className="text-sm font-bold tracking-[0.1em] text-blue-400">WATCH IT WORK</p>
                <h2 className="mt-3 max-w-2xl text-4xl leading-tight font-extrabold tracking-tight sm:text-5xl">A timesheet in. A finished invoice out.</h2>
                <div className="mt-11 grid grid-cols-1 gap-5 md:grid-cols-3">
                    {STEPS.map((s) => (
                        <div key={s.n} className="rounded-3xl border border-[#1E3A5F] bg-[#0F1B33] p-6">
                            <span className="text-sm font-bold text-slate-400">STEP {s.n}</span>
                            <h3 className="mt-3 text-xl font-bold">{s.t}</h3>
                            <p className="mt-2 leading-relaxed text-slate-300">{s.d}</p>
                            <div className="mt-5 h-1.5 overflow-hidden rounded-full bg-slate-800">
                                <div className={cn("lp-bar h-1.5 rounded-full", s.bar)} style={{ animationDelay: s.delay }} />
                            </div>
                        </div>
                    ))}
                </div>
            </section>

            {/* features */}
            <section id="features" className="mx-auto max-w-6xl scroll-mt-6 px-6 py-14">
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                    <div className="rounded-3xl bg-white p-7 text-slate-900 sm:col-span-2">
                        <p className="text-sm font-bold text-violet-700">EVERY NUMBER HAS A SOURCE</p>
                        <h3 className="mt-2.5 text-2xl font-extrabold tracking-tight sm:text-3xl">Hover a line, see where it came from</h3>
                        <div className="mt-5 flex flex-col gap-2 text-sm">
                            <div className="flex justify-between gap-3 rounded-xl bg-violet-50 px-3.5 py-3">
                                <span>Priya Sharma · 168 hrs</span>
                                <span className="font-bold text-violet-700">timesheet · row 4</span>
                            </div>
                            <div className="flex justify-between gap-3 rounded-xl bg-slate-50 px-3.5 py-3">
                                <span>Rate ₹550 / hr</span>
                                <span className="font-bold text-violet-700">rate card · page 2</span>
                            </div>
                        </div>
                    </div>
                    <div className="flex flex-col justify-between rounded-3xl bg-violet-600 p-7">
                        <Sparkles className="size-8" />
                        <div>
                            <h3 className="mt-6 text-2xl font-extrabold tracking-tight">AI billing</h3>
                            <p className="mt-2 text-violet-100">Timesheets, contracts and rate cards become invoice drafts you can check line by line.</p>
                        </div>
                    </div>
                    {FEATURES.map((f) => {
                        const Icon = f.icon
                        return (
                            <div key={f.t} className="rounded-3xl border border-[#1E3A5F] bg-[#0F1B33] p-6 transition-transform hover:-translate-y-1">
                                <span className={cn("flex size-11 items-center justify-center rounded-xl", f.tone)}>
                                    <Icon className="size-5" />
                                </span>
                                <h3 className="mt-4 text-lg font-bold">{f.t}</h3>
                                <p className="mt-2 text-sm leading-relaxed text-slate-300">{f.d}</p>
                            </div>
                        )
                    })}
                </div>
            </section>

            {/* FAQ */}
            <section id="faq" className="mx-auto max-w-3xl scroll-mt-6 px-6 py-14">
                <h2 className="text-center text-4xl font-extrabold tracking-tight">Questions, answered</h2>
                <div className="mt-8 flex flex-col gap-3">
                    {FAQ.map((f) => (
                        <details key={f.q} className="group rounded-2xl border border-[#1E3A5F] bg-[#0F1B33] px-5 py-4">
                            <summary className="flex cursor-pointer list-none items-center justify-between gap-3 text-base font-semibold">
                                {f.q}
                                <span className="text-blue-400 transition-transform group-open:rotate-45">+</span>
                            </summary>
                            <p className="mt-3 leading-relaxed text-slate-300">{f.a}</p>
                        </details>
                    ))}
                </div>
            </section>

            {/* assistant CTA */}
            <section id="assistant" className="mx-auto max-w-6xl scroll-mt-6 px-6 pt-10 pb-24">
                <div className="flex flex-wrap items-center gap-9 rounded-[28px] bg-blue-500 p-8 sm:p-11">
                    <span aria-hidden="true" className="relative block size-36 shrink-0 overflow-hidden rounded-full bg-white">
                        <img src={hiBody} alt="" draggable={false} className={layer} />
                        <img src={hiBlink} alt="" draggable={false} className={cn(layer, "asst-photo-blink")} />
                        <img src={hiHand} alt="" draggable={false} className={cn(layer, "lp-wave-hi")} />
                        <img src={hiFront} alt="" draggable={false} className={layer} />
                    </span>
                    <div className="min-w-0 flex-[1_1_340px]">
                        <h2 className="text-3xl leading-tight font-extrabold tracking-tight sm:text-4xl">Say hi to your billing assistant</h2>
                        <p className="mt-3 text-lg text-blue-100">Connect your mailbox, drop in one timesheet and he’ll have a draft ready before your coffee cools.</p>
                    </div>
                    <Link to={primary.to} className="flex h-14 items-center gap-2 rounded-2xl bg-[#070D1C] px-7 text-base font-bold text-white hover:bg-slate-900">
                        <FileText className="size-5" />
                        {isAuthenticated ? "Open dashboard" : "Get started free"}
                    </Link>
                </div>
            </section>

            <footer className="border-t border-[#13203A]">
                <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-6 gap-y-2 px-6 py-6 text-sm text-slate-400">
                    <span className="font-extrabold text-white">{APP_NAME}</span>
                    <span>Invoicing for service businesses</span>
                    <span className="ml-auto">© {new Date().getFullYear()} {APP_NAME}</span>
                </div>
            </footer>
        </div>
    )
}
