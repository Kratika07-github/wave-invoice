import { useEffect, useState } from "react"
import { Link, useNavigate, useParams } from "react-router-dom"
import { ArrowRight, LoaderCircle, Users } from "lucide-react"
import { useAuth } from "@/lib/auth"
import { apiGet, apiSend } from "@/lib/api"
import { openOnNextLoad } from "@/lib/business-context"
import { Brand, FormAlert } from "@/components/auth/AuthBits"
import type { InviteInfo } from "@/pages/Signup"

// The invite link (/join/<token>) someone got from an Owner or Admin.

export default function Join() {
    const { token = "" } = useParams()
    const { isAuthenticated, user, logout } = useAuth()
    const navigate = useNavigate()
    const [info, setInfo] = useState<InviteInfo | null>(null)
    const [missing, setMissing] = useState(false)
    const [busy, setBusy] = useState(false)
    const [error, setError] = useState<string | null>(null)

    useEffect(() => {
        apiGet<InviteInfo>(`/api/invites/${encodeURIComponent(token)}`)
            .then(setInfo)
            .catch(() => setMissing(true))
    }, [token])

    const here = `/join/${encodeURIComponent(token)}`
    const mine = !!user && !!info && user.email.toLowerCase() === info.email.toLowerCase()

    async function join() {
        setBusy(true)
        setError(null)
        try {
            const r = await apiSend<{ business_id: string }>("POST", `/api/invites/${encodeURIComponent(token)}/accept`)
            openOnNextLoad(r.business_id)
            window.location.assign("/") // load the app again with the new business open
        } catch (e) {
            setError((e as Error).message)
            setBusy(false)
        }
    }

    let body: React.ReactNode
    if (missing) {
        body = (
            <>
                <h1 className="text-2xl font-extrabold">This invite link isn’t valid</h1>
                <p className="text-slate-600">It may have been cancelled or replaced by a newer link. Ask the person who invited you for a new one.</p>
                <Link to="/login" className="font-semibold text-blue-700 hover:underline">
                    Go to sign in
                </Link>
            </>
        )
    } else if (!info) {
        body = <LoaderCircle className="mx-auto size-6 animate-spin text-slate-400" />
    } else {
        body = (
            <>
                <span className="flex size-12 items-center justify-center rounded-2xl bg-blue-50 text-blue-700">
                    <Users className="size-6" />
                </span>
                <h1 className="text-[26px] leading-tight font-extrabold tracking-tight">
                    Join {info.business_name} on the team
                </h1>
                <p className="text-slate-600">
                    {info.invited_by} invited <strong className="text-slate-900">{info.email}</strong> as <strong className="text-slate-900">{info.role_label}</strong>.
                </p>
                {info.expired && <FormAlert>This invite has expired. Ask {info.invited_by} to send a new link.</FormAlert>}
                {error && <FormAlert>{error}</FormAlert>}

                {!info.expired && isAuthenticated && user && !mine && (
                    <>
                        <FormAlert>
                            You’re signed in as {user.email}. This invite is for {info.email}.
                        </FormAlert>
                        <button
                            type="button"
                            onClick={() => {
                                logout()
                                navigate(`/login?next=${encodeURIComponent(here)}&email=${encodeURIComponent(info.email)}`)
                            }}
                            className="flex h-12 items-center justify-center rounded-xl border border-slate-300 font-semibold hover:bg-slate-50"
                        >
                            Sign out and use {info.email}
                        </button>
                    </>
                )}
                {!info.expired && isAuthenticated && mine && (
                    <button
                        type="button"
                        onClick={join}
                        disabled={busy}
                        className="flex h-12 items-center justify-center gap-2 rounded-xl bg-blue-600 font-bold text-white hover:bg-blue-700 disabled:opacity-60"
                    >
                        {busy && <LoaderCircle className="size-4 animate-spin" />}
                        {info.accepted ? `Open ${info.business_name}` : `Join ${info.business_name}`}
                        {!busy && <ArrowRight className="size-4" />}
                    </button>
                )}
                {!info.expired && !isAuthenticated &&
                    (info.has_account ? (
                        <Link
                            to={`/login?next=${encodeURIComponent(here)}&email=${encodeURIComponent(info.email)}`}
                            className="flex h-12 items-center justify-center gap-2 rounded-xl bg-slate-900 font-bold text-white hover:bg-slate-800"
                        >
                            Sign in to join <ArrowRight className="size-4" />
                        </Link>
                    ) : (
                        <Link
                            to={`/signup?invite=${encodeURIComponent(token)}`}
                            className="flex h-12 items-center justify-center gap-2 rounded-xl bg-blue-600 font-bold text-white hover:bg-blue-700"
                        >
                            Create your account <ArrowRight className="size-4" />
                        </Link>
                    ))}
            </>
        )
    }

    return (
        <div className="flex min-h-screen flex-col items-center bg-[#F5F7FB] px-4 py-8 text-slate-900">
            <div className="w-full max-w-md">
                <Brand />
            </div>
            <div className="my-auto flex w-full max-w-md flex-col gap-4 rounded-[22px] border border-slate-200 bg-white p-7 shadow-sm">{body}</div>
        </div>
    )
}
