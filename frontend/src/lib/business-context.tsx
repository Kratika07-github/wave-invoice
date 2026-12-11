import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react"
import { apiGet, apiSend } from "./api"
import { useAuth } from "./auth"
import { queryClient } from "./query-client"

// The business last opened in this browser (one login can have several).
const PICKED_KEY = "books.business"
function readPicked(): string | null {
    try {
        return localStorage.getItem(PICKED_KEY)
    } catch {
        return null
    }
}
/** Open this business next time the app loads (e.g. after joining a team). */
export function openOnNextLoad(id: string) {
    writePicked(id)
}
function writePicked(id: string) {
    try {
        localStorage.setItem(PICKED_KEY, id)
    } catch {
        /* private mode: just not remembered */
    }
}

export type NewBusiness = {
    name: string
    currency: string
    email?: string | null
    phone?: string | null
    address?: string | null
    gstin?: string | null
    country?: string | null
}

/** Your role in a business (Settings -> Team). */
export type Role = "owner" | "admin" | "accountant" | "viewer"

export type Business = {
    id: string
    name: string
    address: string | null
    email: string | null
    phone: string | null
    currency: string // home currency, e.g. "INR"
    has_logo: boolean
    gstin?: string | null
    country?: string | null
    my_role?: Role | null
    /** paused by the platform admin: nothing in it can be opened */
    suspended?: boolean
}

type BusinessContextValue = {
    business: Business | null
    /** Every business this login can open, oldest first. */
    businesses: Business[]
    /** Open another business: everything on screen is reloaded for it. */
    switchBusiness: (id: string) => void
    /** Make a new business and open it. */
    addBusiness: (b: NewBusiness) => Promise<Business>
    loading: boolean
    error: string | null
    /** Signed in but no business yet: the app sends you to "Set up your business". */
    needsSetup: boolean
    /** Reload after editing business info or uploading a logo. */
    refresh: () => Promise<void>
    /** Bumps whenever the logo changes, to bust the <img> cache. */
    logoVersion: number
}

const BusinessContext = createContext<BusinessContextValue>({
    business: null,
    businesses: [],
    switchBusiness: () => {},
    addBusiness: async () => {
        throw new Error("Not ready")
    },
    loading: true,
    error: null,
    needsSetup: false,
    refresh: async () => {},
    logoVersion: 0,
})

export function BusinessProvider({ children }: { children: ReactNode }) {
    const { isAuthenticated } = useAuth()
    const [business, setBusiness] = useState<Business | null>(null)
    const [businesses, setBusinesses] = useState<Business[]>([])
    const current = useRef<string | null>(null)
    const [loading, setLoading] = useState(true)
    const [error, setError] = useState<string | null>(null)
    const [needsSetup, setNeedsSetup] = useState(false)
    const [logoVersion, setLogoVersion] = useState(0)

    const load = useCallback(async () => {
        try {
            const data = (await apiGet<Business[]>("/api/businesses")).map((b) => ({ ...b, currency: b.currency || "INR" }))
            setBusinesses(data)
            setNeedsSetup(!data || data.length === 0)
            if (!data || data.length === 0) {
                setError("No business found for this account")
                setBusiness(null)
                current.current = null
            } else {
                // The one open now, else the one last opened here, else the first.
                const want = current.current ?? readPicked()
                const pick = data.find((b) => b.id === want) ?? data[0]
                current.current = pick.id
                setBusiness(pick)
                setError(null)
            }
        } catch {
            setError("Couldn't load your business")
        } finally {
            setLoading(false)
        }
    }, [])

    useEffect(() => {
        if (!isAuthenticated) {
            setBusiness(null)
            setBusinesses([])
            setNeedsSetup(false)
            current.current = null
            setLoading(false)
            return
        }
        setLoading(true)
        load()
    }, [isAuthenticated, load])

    const refresh = useCallback(async () => {
        await load()
        setLogoVersion((v) => v + 1)
    }, [load])

    const switchBusiness = useCallback(
        (id: string) => {
            const next = businesses.find((b) => b.id === id)
            if (!next || next.id === current.current) return
            // Nothing of the old business may show in the new one.
            queryClient.clear()
            current.current = next.id
            writePicked(next.id)
            setBusiness(next)
            // All Activity: "You opened <business>" (nothing breaks if it fails)
            apiSend("POST", `/api/businesses/${next.id}/activity/opened`).catch(() => {})
        },
        [businesses]
    )

    const addBusiness = useCallback(async (b: NewBusiness) => {
        const made = await apiSend<Business>("POST", "/api/businesses", b)
        queryClient.clear()
        current.current = made.id
        writePicked(made.id)
        await load()
        return made
    }, [load])

    return (
        <BusinessContext.Provider value={{ business, businesses, switchBusiness, addBusiness, loading, error, needsSetup, refresh, logoVersion }}>
            {children}
        </BusinessContext.Provider>
    )
}

export function useBusiness() {
    return useContext(BusinessContext)
}
