import { useEffect, useState } from "react"
import { useForm } from "react-hook-form"
import { zodResolver } from "@hookform/resolvers/zod"
import { z } from "zod"
import { ArrowRight, Check, Users } from "lucide-react"
import { Link, useNavigate, useSearchParams } from "react-router-dom"
import { useAuth } from "@/lib/auth"
import { apiGet } from "@/lib/api"
import { Brand, FieldError, FormAlert, PasswordInput, StrengthMeter, inputClass, passwordStrength, safeNext } from "@/components/auth/AuthBits"
import { cn } from "@/lib/utils"

// Create account (step 1 of 2). Step 2 is /setup (your business).
// Opened from an invite link (?invite=…): the email is the invited one and
// there is no step 2: the person joins that business instead.

const schema = z.object({
    fullName: z.string().trim().min(2, "Enter your name").max(255, "That name is too long"),
    email: z.string().trim().min(1, "Enter your email").email("Enter a valid email, e.g. name@company.com"),
    password: z
        .string()
        .min(8, "At least 8 characters")
        .refine((v) => passwordStrength(v).ok, "Use at least one letter and one number"),
})
type Values = z.infer<typeof schema>

export type InviteInfo = {
    business_name: string
    email: string
    role: string
    role_label: string
    invited_by: string
    has_account: boolean
    accepted: boolean
    expired: boolean
}

export default function Signup() {
    const { signup } = useAuth()
    const navigate = useNavigate()
    const [params] = useSearchParams()
    const inviteToken = params.get("invite")
    const next = safeNext(params.get("next"))
    const [invite, setInvite] = useState<InviteInfo | null>(null)
    const [error, setError] = useState<string | null>(null)

    const {
        register,
        handleSubmit,
        watch,
        setValue,
        formState: { errors, isSubmitting },
    } = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched", defaultValues: { fullName: "", email: "", password: "" } })
    const password = watch("password")

    useEffect(() => {
        if (!inviteToken) return
        apiGet<InviteInfo>(`/api/invites/${encodeURIComponent(inviteToken)}`)
            .then((info) => {
                setInvite(info)
                setValue("email", info.email)
            })
            .catch(() => setInvite(null))
    }, [inviteToken, setValue])

    async function onSubmit(v: Values) {
        setError(null)
        try {
            await signup(v.email.trim(), v.password, v.fullName.trim())
            // Invited: already in that business. Otherwise: step 2.
            navigate(invite ? "/" : next?.startsWith("/join/") ? next : "/setup", { replace: true })
        } catch (e) {
            const msg = (e as Error).message || ""
            if (/already registered/i.test(msg)) setError("An account with this email already exists. Sign in instead.")
            else if (/request failed \(5|failed to fetch|network/i.test(msg)) setError("Can't reach the server. Try again in a minute.")
            else setError(msg || "Couldn't create the account. Try again.")
        }
    }

    const steps = invite
        ? [
              { n: 1, t: "Your account", d: "Name, email, password", on: true },
              { n: 2, t: `Join ${invite.business_name}`, d: `As ${invite.role_label}, invited by ${invite.invited_by}`, on: false },
          ]
        : [
              { n: 1, t: "Your account", d: "Name, email, password", on: true },
              { n: 2, t: "Your business", d: "Name, currency, GSTIN", on: false },
          ]

    return (
        <div className="flex min-h-screen flex-wrap bg-white text-slate-900">
            <aside className="flex flex-[1_1_420px] flex-col gap-7 bg-[#070D1C] p-8 text-white sm:p-12">
                <Brand dark />
                <h2 className="mt-6 max-w-md text-[34px] leading-[1.12] font-extrabold tracking-tight">
                    {invite ? `${invite.invited_by} invited you to ${invite.business_name}.` : "Two quick steps and your assistant is ready."}
                </h2>
                <ol className="flex flex-col gap-3.5">
                    {steps.map((s) => (
                        <li key={s.n} className="flex items-center gap-3.5">
                            <span
                                className={cn(
                                    "flex size-[34px] shrink-0 items-center justify-center rounded-full font-bold",
                                    s.on ? "bg-blue-500" : "border-2 border-slate-700 text-slate-400"
                                )}
                            >
                                {s.n}
                            </span>
                            <span>
                                <strong className={cn("block", !s.on && "text-slate-300")}>{s.t}</strong>
                                <span className="text-sm text-slate-400">{s.d}</span>
                            </span>
                        </li>
                    ))}
                </ol>
                <ul className="mt-auto flex flex-col gap-2 text-sm text-slate-400">
                    {["Free to start · no card needed", "Your data stays in your business", "Every change is logged"].map((t) => (
                        <li key={t} className="flex items-center gap-2">
                            <Check className="size-4 text-blue-400" />
                            {t}
                        </li>
                    ))}
                </ul>
            </aside>

            <main className="flex flex-[1_1_460px] items-center justify-center px-6 py-12">
                <form onSubmit={handleSubmit(onSubmit)} noValidate className="flex w-full max-w-[420px] flex-col gap-4">
                    <div>
                        <div className="text-[13px] font-bold tracking-wide text-blue-600">STEP 1 OF 2</div>
                        <h1 className="mt-1.5 text-[32px] font-extrabold tracking-tight">Create your account</h1>
                    </div>

                    {inviteToken && invite && (invite.expired || invite.accepted) && (
                        <FormAlert>
                            {invite.accepted
                                ? "This invite has already been used. Sign in instead."
                                : "This invite has expired. Ask for a new link, or create your own business below."}
                        </FormAlert>
                    )}
                    {invite && !invite.expired && !invite.accepted && (
                        <p className="flex items-start gap-2.5 rounded-xl bg-blue-50 px-3.5 py-3 text-sm text-blue-900">
                            <Users className="mt-0.5 size-4 shrink-0" />
                            <span>
                                You’ll join <strong>{invite.business_name}</strong> as <strong>{invite.role_label}</strong>.
                            </span>
                        </p>
                    )}

                    <div>
                        <label htmlFor="fullName" className="mb-1.5 block text-sm font-semibold">
                            Full name
                        </label>
                        <input
                            id="fullName"
                            autoComplete="name"
                            placeholder="Your name"
                            aria-invalid={!!errors.fullName}
                            className={inputClass(!!errors.fullName)}
                            {...register("fullName")}
                        />
                        <FieldError id="fullName-error" message={errors.fullName?.message} />
                    </div>
                    <div>
                        <label htmlFor="email" className="mb-1.5 block text-sm font-semibold">
                            Work email
                        </label>
                        <input
                            id="email"
                            type="email"
                            autoComplete="email"
                            placeholder="you@company.com"
                            readOnly={!!invite && !invite.expired && !invite.accepted}
                            aria-invalid={!!errors.email}
                            className={cn(inputClass(!!errors.email), invite && !invite.expired && "read-only:bg-slate-100 read-only:text-slate-600")}
                            {...register("email", { onChange: () => error && setError(null) })}
                        />
                        <FieldError id="email-error" message={errors.email?.message} />
                    </div>
                    <div>
                        <label htmlFor="password" className="mb-1.5 block text-sm font-semibold">
                            Password
                        </label>
                        <PasswordInput
                            id="password"
                            autoComplete="new-password"
                            placeholder="At least 8 characters"
                            invalid={!!errors.password}
                            aria-invalid={!!errors.password}
                            {...register("password")}
                        />
                        <StrengthMeter password={password} />
                        <FieldError id="password-error" message={errors.password?.message} />
                    </div>

                    {error && (
                        <FormAlert>
                            {error}{" "}
                            {/already exists/.test(error) && (
                                <Link to={`/login?email=${encodeURIComponent(watch("email"))}`} className="font-semibold underline">
                                    Sign in
                                </Link>
                            )}
                        </FormAlert>
                    )}

                    <button
                        type="submit"
                        disabled={isSubmitting}
                        className="mt-1 flex h-[50px] items-center justify-center gap-2 rounded-xl bg-blue-600 text-base font-bold text-white hover:bg-blue-700 disabled:opacity-60"
                    >
                        {isSubmitting ? "Creating your account…" : invite ? `Create account & join` : "Create account"}
                        {!isSubmitting && <ArrowRight className="size-4" />}
                    </button>
                    <p className="text-center text-sm text-slate-500">
                        Already have an account?{" "}
                        <Link to={`/login${next ? `?next=${encodeURIComponent(next)}` : ""}`} className="font-semibold text-blue-700 hover:underline">
                            Sign in
                        </Link>
                    </p>
                </form>
            </main>
        </div>
    )
}
