import { useEffect, useRef, useState, type FormEvent } from "react"
import { Navigate, useNavigate } from "react-router-dom"
import { ArrowRight, ImagePlus, LoaderCircle, X } from "lucide-react"
import face from "@/assets/assistant/assistant-face.webp"
import { useAuth } from "@/lib/auth"
import { useBusiness, type NewBusiness } from "@/lib/business-context"
import { apiUpload } from "@/lib/api"
import { CURRENCIES, currencyLabel } from "@/lib/currency"
import { Brand, FieldError, FormAlert, inputClass } from "@/components/auth/AuthBits"
import { cn } from "@/lib/utils"

// Step 2 of 2 after Create account: the business that goes on the invoices.
// Only the name is needed; everything else can be changed later
// ("Edit Business Info" on an invoice).

const COUNTRIES: [string, string][] = [
    ["India", "INR"],
    ["United States", "USD"],
    ["United Kingdom", "GBP"],
    ["United Arab Emirates", "AED"],
    ["Singapore", "SGD"],
    ["Canada", "CAD"],
    ["Australia", "AUD"],
    ["Germany", "EUR"],
    ["Other", ""],
]
const COMMON = ["INR", "USD", "GBP", "EUR", "AED", "SGD", "CAD", "AUD"]
const GSTIN_RE = /^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/

export default function Setup() {
    const { user } = useAuth()
    const { needsSetup, loading, addBusiness, refresh } = useBusiness()
    const navigate = useNavigate()
    const [form, setForm] = useState({ name: "", country: "India", currency: "INR", gstin: "", phone: "", address: "", email: "" })
    const [logo, setLogo] = useState<File | null>(null)
    const [preview, setPreview] = useState<string | null>(null)
    const [errors, setErrors] = useState<{ name?: string; gstin?: string }>({})
    const [error, setError] = useState<string | null>(null)
    const [busy, setBusy] = useState<"finish" | "skip" | null>(null)
    const fileRef = useRef<HTMLInputElement>(null)

    useEffect(() => {
        if (user?.email) setForm((f) => (f.email ? f : { ...f, email: user.email }))
    }, [user?.email])
    useEffect(() => () => void (preview && URL.revokeObjectURL(preview)), [preview])

    if (!loading && !needsSetup && !busy) return <Navigate to="/" replace />

    const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => {
        const v = e.target.value
        setForm((f) => {
            const next = { ...f, [k]: v }
            if (k === "country") {
                const cur = COUNTRIES.find(([c]) => c === v)?.[1]
                if (cur) next.currency = cur
                if (v !== "India") next.gstin = ""
            }
            return next
        })
        if (k === "name" || k === "gstin") setErrors((x) => ({ ...x, [k]: undefined }))
    }

    function pickLogo(e: React.ChangeEvent<HTMLInputElement>) {
        const f = e.target.files?.[0]
        e.target.value = ""
        if (!f) return
        if (!/^image\/(jpeg|png|gif|webp)$/.test(f.type)) return setError("Pick a JPG, PNG, GIF or WebP image for the logo.")
        if (f.size > 5 * 1024 * 1024) return setError("The logo must be 5 MB or smaller.")
        setError(null)
        setLogo(f)
        setPreview(URL.createObjectURL(f))
    }

    async function save(kind: "finish" | "skip", e?: FormEvent) {
        e?.preventDefault()
        setError(null)
        let body: NewBusiness
        if (kind === "skip") {
            const first = (user?.full_name || user?.email || "My").split(/[\s@]/)[0]
            body = { name: `${first}'s Business`, currency: form.currency || "INR", country: form.country || null, email: user?.email ?? null }
        } else {
            const gstin = form.gstin.replace(/\s/g, "").toUpperCase()
            const errs: typeof errors = {}
            if (!form.name.trim()) errs.name = "Enter your business name"
            if (gstin && !GSTIN_RE.test(gstin)) errs.gstin = "A GSTIN has 15 characters, e.g. 29ABCDE1234F1Z5"
            setErrors(errs)
            if (errs.name || errs.gstin) return
            body = {
                name: form.name.trim(),
                currency: form.currency,
                country: form.country || null,
                gstin: gstin || null,
                phone: form.phone.trim() || null,
                address: form.address.trim() || null,
                email: form.email.trim() || null,
            }
        }
        setBusy(kind)
        try {
            const made = await addBusiness(body)
            if (logo && kind === "finish") {
                try {
                    await apiUpload(`/api/businesses/${made.id}/logo`, logo)
                    await refresh()
                } catch {
                    /* the business is made; the logo can be added from an invoice later */
                }
            }
            navigate("/", { replace: true })
        } catch (err) {
            setError((err as Error).message || "Couldn't save. Try again.")
            setBusy(null)
        }
    }

    const label = "mb-1.5 block text-sm font-semibold text-slate-800"
    const opt = <span className="font-normal text-slate-500"> optional</span>
    const select = cn(inputClass(), "appearance-auto bg-white")

    return (
        <div className="min-h-screen bg-[#F5F7FB] px-4 py-8 text-slate-900 sm:px-6 sm:py-10">
            <div className="mx-auto flex w-full max-w-[760px] flex-col gap-5">
                <div className="flex flex-wrap items-center justify-between gap-3">
                    <Brand to="/setup" />
                    {user?.email && <span className="text-sm text-slate-500">Signed in as {user.email}</span>}
                </div>
                <div className="flex gap-2" aria-hidden>
                    <span className="h-1.5 flex-1 rounded-full bg-blue-600" />
                    <span className="h-1.5 flex-1 rounded-full bg-blue-600" />
                </div>

                <form onSubmit={(e) => save("finish", e)} noValidate className="flex flex-col gap-5 rounded-[22px] border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
                    <div>
                        <div className="text-[13px] font-bold tracking-wide text-blue-600">STEP 2 OF 2</div>
                        <h1 className="mt-1.5 text-[30px] leading-tight font-extrabold tracking-tight">Tell us about your business</h1>
                        <p className="mt-1.5 text-slate-500">This shows on your invoices. You can change it any time with “Edit Business Info” on an invoice.</p>
                    </div>

                    <div className="flex flex-wrap items-start gap-5">
                        <div className="flex w-28 flex-col items-center gap-2">
                            <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/gif,image/webp" className="hidden" onChange={pickLogo} />
                            <button
                                type="button"
                                onClick={() => fileRef.current?.click()}
                                className="relative flex size-28 items-center justify-center overflow-hidden rounded-[20px] border-2 border-dashed border-blue-300 bg-blue-50 text-blue-700 hover:bg-blue-100"
                                aria-label={logo ? "Change logo" : "Add logo"}
                            >
                                {preview ? (
                                    <img src={preview} alt="Your logo" className="size-full object-contain p-2" />
                                ) : (
                                    <span className="flex flex-col items-center gap-1 text-[13px] font-semibold">
                                        <ImagePlus className="size-6" />
                                        Logo
                                    </span>
                                )}
                            </button>
                            {logo ? (
                                <button
                                    type="button"
                                    onClick={() => {
                                        setLogo(null)
                                        setPreview(null)
                                    }}
                                    className="flex items-center gap-1 text-xs font-semibold text-slate-600 hover:text-red-700"
                                >
                                    <X className="size-3" /> Remove
                                </button>
                            ) : (
                                <span className="text-xs text-slate-500">Optional</span>
                            )}
                        </div>

                        <div className="grid min-w-0 flex-[1_1_360px] grid-cols-1 gap-4 sm:grid-cols-2">
                            <div className="sm:col-span-2">
                                <label htmlFor="b-name" className={label}>
                                    Business name <span className="text-red-600">*</span>
                                </label>
                                <input
                                    id="b-name"
                                    autoFocus
                                    value={form.name}
                                    onChange={set("name")}
                                    maxLength={255}
                                    placeholder="e.g. My Business Pvt Ltd"
                                    aria-invalid={!!errors.name}
                                    className={inputClass(!!errors.name)}
                                />
                                <FieldError id="b-name-error" message={errors.name} />
                            </div>
                            <div>
                                <label htmlFor="b-country" className={label}>
                                    Country
                                </label>
                                <select id="b-country" value={form.country} onChange={set("country")} className={select}>
                                    {COUNTRIES.map(([c]) => (
                                        <option key={c}>{c}</option>
                                    ))}
                                </select>
                            </div>
                            <div>
                                <label htmlFor="b-currency" className={label}>
                                    Currency
                                </label>
                                <select id="b-currency" value={form.currency} onChange={set("currency")} className={select}>
                                    <optgroup label="Common">
                                        {COMMON.map((c) => (
                                            <option key={c} value={c}>
                                                {currencyLabel(c)}
                                            </option>
                                        ))}
                                    </optgroup>
                                    <optgroup label="All currencies">
                                        {CURRENCIES.filter((c) => !COMMON.includes(c.code)).map((c) => (
                                            <option key={c.code} value={c.code}>
                                                {currencyLabel(c.code)}
                                            </option>
                                        ))}
                                    </optgroup>
                                </select>
                            </div>
                            {form.country === "India" && (
                                <div>
                                    <label htmlFor="b-gstin" className={label}>
                                        GSTIN{opt}
                                    </label>
                                    <input
                                        id="b-gstin"
                                        value={form.gstin}
                                        onChange={set("gstin")}
                                        maxLength={20}
                                        placeholder="29ABCDE1234F1Z5"
                                        aria-invalid={!!errors.gstin}
                                        className={cn(inputClass(!!errors.gstin), "uppercase placeholder:normal-case")}
                                    />
                                    <FieldError id="b-gstin-error" message={errors.gstin} />
                                </div>
                            )}
                            <div>
                                <label htmlFor="b-phone" className={label}>
                                    Phone{opt}
                                </label>
                                <input id="b-phone" type="tel" value={form.phone} onChange={set("phone")} maxLength={50} placeholder="+91" className={inputClass()} />
                            </div>
                            <div className={form.country === "India" ? "sm:col-span-2" : ""}>
                                <label htmlFor="b-email" className={label}>
                                    Billing email{opt}
                                </label>
                                <input id="b-email" type="email" value={form.email} onChange={set("email")} maxLength={255} placeholder="billing@company.com" className={inputClass()} />
                            </div>
                            <div className="sm:col-span-2">
                                <label htmlFor="b-address" className={label}>
                                    Address{opt}
                                </label>
                                <textarea
                                    id="b-address"
                                    value={form.address}
                                    onChange={set("address")}
                                    maxLength={500}
                                    rows={2}
                                    placeholder="Street, city, PIN"
                                    className={cn(inputClass(), "h-auto py-3")}
                                />
                            </div>
                        </div>
                    </div>

                    {error && <FormAlert>{error}</FormAlert>}

                    <div className="flex flex-wrap items-center justify-end gap-2.5 pt-1">
                        <button
                            type="button"
                            onClick={() => save("skip")}
                            disabled={!!busy}
                            className="flex h-12 items-center gap-2 px-4 font-semibold text-slate-600 hover:text-slate-900 disabled:opacity-50"
                        >
                            {busy === "skip" && <LoaderCircle className="size-4 animate-spin" />}
                            Skip for now
                        </button>
                        <button
                            type="submit"
                            disabled={!!busy}
                            className="flex h-12 items-center gap-2 rounded-xl bg-blue-600 px-6 font-bold text-white hover:bg-blue-700 disabled:opacity-60"
                        >
                            {busy === "finish" ? <LoaderCircle className="size-4 animate-spin" /> : null}
                            Finish & open dashboard
                            {busy !== "finish" && <ArrowRight className="size-4" />}
                        </button>
                    </div>
                </form>

                <section className="flex items-center gap-3.5 rounded-2xl border border-slate-200 bg-white px-4 py-4">
                    <img src={face} alt="" className="size-11 rounded-full" />
                    <span className="text-sm text-slate-700">Next, I’ll help you add your first customer and create your first invoice.</span>
                </section>
            </div>
        </div>
    )
}
