import { useState } from "react"
import { useForm } from "react-hook-form"
import { zodResolver } from "@hookform/resolvers/zod"
import { z } from "zod"
import { ArrowRight, BookOpen, Check, Eye, EyeOff, Lock, TriangleAlert } from "lucide-react"
import { useNavigate } from "react-router-dom"
import { useAuth } from "@/lib/auth"
import { APP_NAME } from "@/lib/config"

const POINTS = [
    "Timesheets From Email Turn Into Draft Invoices",
    "Rates, Overtime And PO Numbers Filled In For You",
    "Know Who Has Paid, Who Hasn't, And What's Overdue",
]

const RECENT = [
    { number: "INV-0005", customer: "Brightline Tech", amount: "$22,712", status: "Sent", tone: "bg-blue-100 text-blue-700" },
    { number: "INV-0004", customer: "Softcom Systems", amount: "$11,780", status: "Paid", tone: "bg-green-100 text-green-700" },
]

// What the Sign In form accepts. Messages show under each box.
const signInSchema = z.object({
    email: z.string().trim().min(1, "Enter your email").email("Enter a valid email, e.g. name@company.com"),
    password: z.string().min(1, "Enter your password"),
})
type SignInValues = z.infer<typeof signInSchema>

const FIELD = "h-12 w-full rounded-xl border-[1.5px] px-3.5 text-base outline-none focus:ring-4"
function fieldClass(state: "error" | "ok" | "idle") {
    if (state === "error") return `${FIELD} border-red-600 ring-4 ring-red-100 focus:ring-red-100`
    if (state === "ok") return `${FIELD} border-green-600 focus:border-green-600 focus:ring-green-100`
    return `${FIELD} border-slate-300 focus:border-blue-600 focus:ring-blue-100`
}

function FieldError({ id, message }: { id: string; message?: string }) {
    if (!message) return null
    return (
        <p id={id} className="mt-1.5 flex items-center gap-1.5 text-sm text-red-700">
            <TriangleAlert className="size-3.5 shrink-0" />
            {message}
        </p>
    )
}

export default function Login() {
    const [showPassword, setShowPassword] = useState(false)
    const [error, setError] = useState<string | null>(null)

    const { login } = useAuth()
    const navigate = useNavigate()

    const {
        register,
        handleSubmit,
        formState: { errors, touchedFields, isSubmitting },
    } = useForm<SignInValues>({
        resolver: zodResolver(signInSchema),
        mode: "onTouched", // check a box when you leave it, then again as you type
        defaultValues: { email: "", password: "" },
    })

    const stateOf = (name: keyof SignInValues) => (errors[name] ? "error" : touchedFields[name] ? "ok" : "idle")

    async function onSubmit(values: SignInValues) {
        setError(null)
        try {
            await login(values.email, values.password)
            navigate("/")
        } catch (e) {
            const status = (e as { status?: number }).status
            if (status === undefined || status >= 500) {
                setError("Can't reach the server. Check your internet or try again in a minute.")
            } else {
                setError("Incorrect email or password. Check both and try again.")
            }
        }
    }
    const clearServerError = () => error && setError(null)

    return (
        <div className="flex min-h-screen bg-white text-slate-900">
            {/* Left: what the app does (hidden on small screens) */}
            <aside className="relative hidden w-[46%] flex-col overflow-hidden bg-gradient-to-br from-blue-900 via-blue-600 to-blue-500 px-14 py-12 text-white lg:flex">
                <div className="flex items-center gap-2.5 text-2xl font-bold">
                    <span className="flex size-10 items-center justify-center rounded-xl bg-white/20">
                        <BookOpen className="size-5" />
                    </span>
                    {APP_NAME}
                </div>
                <div className="mt-24 max-w-md">
                    <h1 className="text-5xl leading-tight font-bold">
                        Timesheets In.
                        <br />
                        Invoices Out.
                    </h1>
                    <p className="mt-5 text-lg leading-relaxed text-white/85">
                        Billing For IT Staffing Teams: From Consultant Hours To Paid Invoices, In One Place.
                    </p>
                    <ul className="mt-10 flex flex-col gap-4">
                        {POINTS.map((p) => (
                            <li key={p} className="flex items-start gap-3">
                                <span className="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full bg-white/20">
                                    <Check className="size-3.5" />
                                </span>
                                {p}
                            </li>
                        ))}
                    </ul>
                </div>
                <div className="pointer-events-none absolute right-14 bottom-16 w-80 -rotate-3 rounded-2xl bg-white p-4 text-sm text-slate-900 shadow-2xl">
                    <div className="mb-1 font-semibold text-slate-500">Recent Invoices</div>
                    {RECENT.map((r) => (
                        <div key={r.number} className="flex items-center justify-between border-b border-slate-100 py-2.5 last:border-0">
                            <div>
                                <div className="font-semibold">{r.number}</div>
                                <div className="text-slate-500">{r.customer}</div>
                            </div>
                            <div className="text-right">
                                <div className="font-semibold">{r.amount}</div>
                                <span className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-semibold ${r.tone}`}>{r.status}</span>
                            </div>
                        </div>
                    ))}
                </div>
                <div className="pointer-events-none absolute -bottom-52 -left-36 size-[420px] rounded-full border-[60px]" style={{ borderColor: "rgba(255,255,255,0.06)" }} />
            </aside>

            {/* Right: sign-in form */}
            <main className="flex flex-1 items-center justify-center px-6 py-12">
                <div className="w-full max-w-[400px]">
                    <div className="mb-10 flex items-center gap-2.5 text-2xl font-bold text-blue-900 lg:hidden">
                        <span className="flex size-10 items-center justify-center rounded-xl bg-blue-600 text-white">
                            <BookOpen className="size-5" />
                        </span>
                        {APP_NAME}
                    </div>
                    <h2 className="text-3xl font-bold">Welcome Back</h2>
                    <p className="mt-2 mb-8 text-slate-500">Sign In To Continue Billing</p>

                    <form onSubmit={handleSubmit(onSubmit)} noValidate className="flex flex-col">
                        <label htmlFor="email" className="mb-1.5 text-sm font-semibold text-slate-700">
                            Email
                        </label>
                        <input
                            id="email"
                            type="email"
                            autoComplete="email"
                            aria-invalid={!!errors.email}
                            aria-describedby={errors.email ? "email-error" : undefined}
                            className={fieldClass(stateOf("email"))}
                            {...register("email", { onChange: clearServerError })}
                        />
                        <FieldError id="email-error" message={errors.email?.message} />

                        <label htmlFor="password" className="mt-5 mb-1.5 text-sm font-semibold text-slate-700">
                            Password
                        </label>
                        <div className="relative">
                            <input
                                id="password"
                                type={showPassword ? "text" : "password"}
                                autoComplete="current-password"
                                aria-invalid={!!errors.password}
                                aria-describedby={errors.password ? "password-error" : undefined}
                                className={`${fieldClass(error ? "error" : stateOf("password"))} pr-12`}
                                {...register("password", { onChange: clearServerError })}
                            />
                            <button
                                type="button"
                                onClick={() => setShowPassword((v) => !v)}
                                aria-label={showPassword ? "Hide password" : "Show password"}
                                aria-pressed={showPassword}
                                title={showPassword ? "Hide Password" : "Show Password"}
                                className="absolute inset-y-0 right-0 flex w-12 items-center justify-center rounded-r-xl text-slate-500 hover:text-slate-800 focus-visible:outline-2 focus-visible:outline-blue-500"
                            >
                                {showPassword ? <EyeOff className="size-5" /> : <Eye className="size-5" />}
                            </button>
                        </div>
                        <FieldError id="password-error" message={errors.password?.message} />

                        {error && (
                            <p className="mt-5 flex items-start gap-2 rounded-lg bg-red-50 px-3 py-2.5 text-sm text-red-800" role="alert">
                                <TriangleAlert className="mt-0.5 size-4 shrink-0" />
                                {error}
                            </p>
                        )}
                        <button
                            type="submit"
                            disabled={isSubmitting}
                            className="mt-6 flex h-12 items-center justify-center gap-2 rounded-full bg-blue-600 text-base font-semibold text-white hover:bg-blue-700 disabled:opacity-60"
                        >
                            {isSubmitting ? "Signing In..." : "Sign In"}
                            {!isSubmitting && <ArrowRight className="size-4" />}
                        </button>
                    </form>
                    <p className="mt-7 flex items-center justify-center gap-1.5 text-sm text-slate-500">
                        <Lock className="size-3.5" />
                        Secure Sign In
                    </p>
                </div>
            </main>
        </div>
    )
}
