import { forwardRef, useState, type InputHTMLAttributes } from "react"
import { Link } from "react-router-dom"
import { Eye, EyeOff, TriangleAlert } from "lucide-react"
import { LogoMark } from "@/components/LogoMark"
import { APP_NAME } from "@/lib/config"
import { cn } from "@/lib/utils"

// Shared pieces of the Sign in, Create account, Set up and Join pages.

export function Brand({ dark = false, to = "/welcome" }: { dark?: boolean; to?: string }) {
    return (
        <Link to={to} className={cn("flex items-center gap-2.5 text-xl font-extrabold tracking-tight", dark ? "text-white" : "text-slate-900")}>
            <LogoMark className="size-9" />
            {APP_NAME}
        </Link>
    )
}

export const inputClass = (invalid?: boolean) =>
    cn(
        "h-12 w-full rounded-xl border bg-slate-50 px-4 text-base text-slate-900 outline-none transition placeholder:text-slate-400 focus:bg-white focus:ring-4",
        invalid ? "border-red-500 ring-4 ring-red-100 focus:ring-red-100" : "border-slate-300 focus:border-blue-600 focus:ring-blue-100"
    )

export function FieldError({ id, message }: { id: string; message?: string }) {
    if (!message) return null
    return (
        <p id={id} className="mt-1.5 flex items-center gap-1.5 text-sm text-red-700">
            <TriangleAlert className="size-3.5 shrink-0" />
            {message}
        </p>
    )
}

export function FormAlert({ children }: { children: React.ReactNode }) {
    return (
        <p className="flex items-start gap-2 rounded-xl bg-red-50 px-3.5 py-3 text-sm text-red-800" role="alert">
            <TriangleAlert className="mt-0.5 size-4 shrink-0" />
            <span>{children}</span>
        </p>
    )
}

type PasswordProps = InputHTMLAttributes<HTMLInputElement> & { invalid?: boolean }

/** Password box with a Show / Hide button. */
export const PasswordInput = forwardRef<HTMLInputElement, PasswordProps>(function PasswordInput({ invalid, className, ...rest }, ref) {
    const [show, setShow] = useState(false)
    return (
        <div className="relative">
            <input ref={ref} type={show ? "text" : "password"} className={cn(inputClass(invalid), "pr-12", className)} {...rest} />
            <button
                type="button"
                onClick={() => setShow((v) => !v)}
                aria-label={show ? "Hide password" : "Show password"}
                aria-pressed={show}
                title={show ? "Hide password" : "Show password"}
                className="absolute inset-y-0 right-0 flex w-12 items-center justify-center rounded-r-xl text-slate-500 hover:text-slate-800 focus-visible:outline-2 focus-visible:outline-blue-500"
            >
                {show ? <EyeOff className="size-5" /> : <Eye className="size-5" />}
            </button>
        </div>
    )
})

/** How strong a new password is: 0-4, with a short note. Mirrors the server's rule
 * (at least 8 characters, a letter and a number). */
export function passwordStrength(pw: string): { score: number; note: string; ok: boolean } {
    const ok = pw.length >= 8 && /[A-Za-z]/.test(pw) && /\d/.test(pw)
    if (!pw) return { score: 0, note: "At least 8 characters, with a letter and a number", ok }
    let score = 1
    if (pw.length >= 8) score++
    if (/[A-Za-z]/.test(pw) && /\d/.test(pw)) score++
    if (pw.length >= 12 && /[^A-Za-z0-9]/.test(pw)) score++
    if (!ok) return { score: Math.min(score, 2), note: "Needs 8+ characters, with a letter and a number", ok }
    return { score, note: score >= 4 ? "Strong password" : "Good · add a symbol or more length to make it stronger", ok }
}

export function StrengthMeter({ password }: { password: string }) {
    const { score, note, ok } = passwordStrength(password)
    const color = !password ? "bg-slate-200" : !ok ? "bg-amber-500" : score >= 4 ? "bg-green-600" : "bg-green-500"
    return (
        <div className="mt-2" aria-live="polite">
            <div className="flex gap-1" aria-hidden>
                {[1, 2, 3, 4].map((i) => (
                    <span key={i} className={cn("h-1.5 flex-1 rounded-full", i <= score ? color : "bg-slate-200")} />
                ))}
            </div>
            <p className={cn("mt-1.5 text-xs font-medium", !password ? "text-slate-500" : ok ? "text-green-700" : "text-amber-700")}>{note}</p>
        </div>
    )
}

/** Only paths inside this app (never another site) after signing in. */
export function safeNext(next: string | null): string | null {
    return next && next.startsWith("/") && !next.startsWith("//") ? next : null
}
