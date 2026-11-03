import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react"
import { apiGet } from "./api"
import { useAuth } from "./auth"

export type Business = {
    id: string
    name: string
    address: string | null
    email: string | null
    phone: string | null
    currency: string // home currency, e.g. "INR"
    has_logo: boolean
}

type BusinessContextValue = {
    business: Business | null
    loading: boolean
    error: string | null
    /** Reload after editing business info or uploading a logo. */
    refresh: () => Promise<void>
    /** Bumps whenever the logo changes, to bust the <img> cache. */
    logoVersion: number
}

const BusinessContext = createContext<BusinessContextValue>({
    business: null,
    loading: true,
    error: null,
    refresh: async () => {},
    logoVersion: 0,
})

export function BusinessProvider({ children }: { children: ReactNode }) {
    const { isAuthenticated } = useAuth()
    const [business, setBusiness] = useState<Business | null>(null)
    const [loading, setLoading] = useState(true)
    const [error, setError] = useState<string | null>(null)
    const [logoVersion, setLogoVersion] = useState(0)

    const load = useCallback(async () => {
        try {
            const data = await apiGet<Business[]>("/api/businesses")
            if (!data || data.length === 0) {
                setError("No business found for this account")
                setBusiness(null)
            } else {
                // Single-business assumption for now — first business in the list.
                setBusiness({ ...data[0], currency: data[0].currency || "INR" })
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

    return (
        <BusinessContext.Provider value={{ business, loading, error, refresh, logoVersion }}>
            {children}
        </BusinessContext.Provider>
    )
}

export function useBusiness() {
    return useContext(BusinessContext)
}
