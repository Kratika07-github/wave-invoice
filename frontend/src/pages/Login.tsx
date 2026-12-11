import { useState } from "react"
import { useForm } from "react-hook-form"
import { zodResolver } from "@hookform/resolvers/zod"
import { z } from "zod"
import { ArrowRight, History, IndianRupee, Lock, Sparkles } from "lucide-react"
import { Link, useNavigate, useSearchParams } from "react-router-dom"
import { useAuth } from "@/lib/auth"
import { APP_NAME } from "@/lib/config"
import { Brand, FieldError, FormAlert, PasswordInput, inputClass, safeNext } from "@/components/auth/AuthBits"

// Sign in (design "B"): the form on the left, what the app does on the right.
// The right side shows no amounts or names: nobody is signed in yet, so any
// numbers there would be made up. Real figures are on the dashboard.

const signInSchema = z.object({
    email: z.string().trim().min(1, "Enter your email").email("Enter a valid email, e.g. name@company.com"),
    password: z.string().min(1, "Enter your password"),
})
type SignInValues = z.infer<typeof signInSchema>

const BARS = [30, 45, 38, 55, 50, 62, 48, 70, 66, 92]
const CHIPS = [
    { icon: Sparkles, text: "Timesheets become invoices", cls: "bg-violet-100 text-violet-700" },
    { icon: IndianRupee, text: "GST-ready invoices", cls: "bg-green-100 text-green-700" },
    { icon: History, text: "Every change logged", cls: "bg-blue-100 text-blue-700" },
]

export default function Login() {
    const [error, setError] = useState<string | null>(null)
    const [remember, setRemember] = useState(true)
    const { login } = useAuth()
    const navigate = useNavigate()
    const [params] = useSearchParams()
    const next = safeNext(params.get("next"))

    const {
        register,
        handleSubmit,
        formState: { errors, isSubmitting },
    } = useForm<SignInValues>({
        resolver: zodResolver(signInSchema),
        mode: "onTouched",
        defaultValues: { email: params.get("email") ?? "", password: "" },
    })

    async function onSubmit(values: SignInValues) {
        setError(null)
        try {
            await login(values.email, values.password, remember)
            // Always the home page (dashboard), except an invite link, which finishes joining the team.
            navigate(next?.startsWith("/join/") ? next : "/", { replace: true })
        } catch (e) {
            const status = (e as { status?: number }).status
            if (status === undefined || status >= 500) {
                setError("Can't reach the server. Check your internet or try again in a minute.")
            } else if (status === 429 || status === 403) {
                setError((e as Error).message) // too many tries / account paused
            } else {
                setError("Incorrect email or password. Check both and try again.")
            }
        }
    }
    const clearServerError = () => error && setError(null)
    const signupHref = `/signup${next ? `?next=${encodeURIComponent(next)}` : ""}`

    return (
        <div className="flex min-h-screen flex-wrap bg-white text-slate-900">
            <main className="flex min-h-screen flex-[1_1_480px] flex-col bg-slate-50 bg-[radial-gradient(#CBD5E1_1px,transparent_1px)] [background-size:22px_22px] px-6 py-8 sm:px-12">
                <Brand />
                <div className="mx-auto my-auto flex w-full max-w-[440px] flex-col gap-4 py-8">
                    <form
                        onSubmit={handleSubmit(onSubmit)}
                        noValidate
                        className="flex flex-col gap-4 rounded-3xl border border-slate-200 bg-white p-6 shadow-[0_20px_50px_rgba(15,23,42,0.08)] sm:p-8"
                    >
                        <div>
                            <h1 className="text-[30px] leading-tight font-extrabold tracking-tight">Good to see you again</h1>
                            <p className="mt-1.5 text-[15px] text-slate-500">Sign in to see who owes you what.</p>
                        </div>

                        <div>
                            <label htmlFor="email" className="mb-1.5 block text-sm font-semibold text-slate-700">
                                Email
                            </label>
                            <input
                                id="email"
                                type="email"
                                autoComplete="email"
                                placeholder="you@company.com"
                                aria-invalid={!!errors.email}
                                aria-describedby={errors.email ? "email-error" : undefined}
                                className={inputClass(!!errors.email)}
                                {...register("email", { onChange: clearServerError })}
                            />
                            <FieldError id="email-error" message={errors.email?.message} />
                        </div>

                        <div>
                            <label htmlFor="password" className="mb-1.5 block text-sm font-semibold text-slate-700">
                                Password
                            </label>
                            <PasswordInput
                                id="password"
                                autoComplete="current-password"
                                placeholder="Your password"
                                invalid={!!errors.password || !!error}
                                aria-invalid={!!errors.password}
                                aria-describedby={errors.password ? "password-error" : undefined}
                                {...register("password", { onChange: clearServerError })}
                            />
                            <FieldError id="password-error" message={errors.password?.message} />
                        </div>

                        <label className="flex cursor-pointer items-center gap-2 text-sm text-slate-600">
                            <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} className="size-4 accent-blue-600" />
                            Keep me signed in on this device
                        </label>

                        {error && <FormAlert>{error}</FormAlert>}

                        <button
                            type="submit"
                            disabled={isSubmitting}
                            className="flex h-13 items-center justify-center gap-2 rounded-xl bg-slate-900 text-base font-bold text-white transition-colors hover:bg-slate-800 disabled:opacity-60"
                        >
                            {isSubmitting ? "Signing in…" : "Sign in"}
                            {!isSubmitting && <ArrowRight className="size-4" />}
                        </button>
                        <p className="text-center text-sm text-slate-500">
                            New to {APP_NAME}?{" "}
                            <Link to={signupHref} className="font-bold text-blue-700 hover:underline">
                                Create a free account →
                            </Link>
                        </p>
                    </form>

                    <ul className="grid grid-cols-3 gap-2.5">
                        {CHIPS.map(({ icon: Icon, text, cls }) => (
                            <li key={text} className="flex flex-col gap-1.5 rounded-2xl border border-slate-200 bg-white p-3">
                                <span className={`flex size-8 items-center justify-center rounded-lg ${cls}`}>
                                    <Icon className="size-4" />
                                </span>
                                <span className="text-[13px] leading-snug font-semibold text-slate-800">{text}</span>
                            </li>
                        ))}
                    </ul>
                </div>
                <p className="flex items-center gap-1.5 text-[13px] text-slate-400">
                    <Lock className="size-3.5" />
                    Mailbox passwords are stored encrypted · every change is logged
                </p>
            </main>

            <aside className="relative hidden min-h-screen flex-[1_1_520px] overflow-hidden bg-blue-600 p-12 text-white lg:block">
                <h2 className="max-w-[460px] text-[38px] leading-[1.1] font-extrabold tracking-tight">Everything you’re owed, in one place.</h2>

                <div className="lp-float absolute top-[200px] left-12 w-80 rounded-[20px] bg-white p-5 text-slate-900 shadow-[0_24px_50px_rgba(15,23,42,0.25)]">
                    <div className="flex items-center justify-between">
                        <span className="text-[13px] text-slate-500">Your dashboard</span>
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-bold tracking-wider text-slate-600">PREVIEW</span>
                    </div>
                    <div className="mt-1 text-lg leading-snug font-extrabold">What’s owed, overdue and paid, at a glance</div>
                    <div className="mt-3.5 flex h-[90px] items-end gap-1.5" aria-hidden>
                        {BARS.map((h, i) => (
                            <div
                                key={i}
                                className={`auth-grow flex-1 rounded-t ${i === BARS.length - 1 ? "bg-blue-600" : "bg-blue-200"}`}
                                style={{ height: `${h}%`, animationDelay: `${i * 0.06}s` }}
                            />
                        ))}
                    </div>
                </div>

                <div
                    className="lp-float absolute top-[300px] right-10 flex items-center gap-3 rounded-2xl bg-white px-4 py-3.5 text-slate-900 shadow-[0_20px_40px_rgba(15,23,42,0.25)]"
                    style={{ animationDelay: "1s", animationDuration: "7s" }}
                >
                    <span className="flex size-[38px] items-center justify-center rounded-lg bg-green-100 text-green-700">
                        <IndianRupee className="size-5" />
                    </span>
                    <span className="text-sm">
                        <strong className="block">Paid? You’ll know first</strong>
                        Viewed, paid and overdue alerts
                    </span>
                </div>

                <div
                    className="lp-float absolute bottom-[70px] left-[120px] rounded-2xl bg-indigo-950 px-4 py-3.5 text-sm text-violet-100 shadow-[0_20px_40px_rgba(15,23,42,0.3)]"
                    style={{ animationDelay: "0.5s", animationDuration: "5.5s" }}
                >
                    <strong className="flex items-center gap-1.5 text-white">
                        <Sparkles className="size-4" />
                        Invoices from timesheets
                    </strong>
                    Your assistant drafts them, you approve
                </div>
            </aside>
        </div>
    )
}
