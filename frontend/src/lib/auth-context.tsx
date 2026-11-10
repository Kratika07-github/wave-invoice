import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react"
import { api, getToken } from "./api"
import { API_URL, TOKEN_KEY } from "./config"
import { queryClient } from "./query-client"

export type CurrentUser = {
    id: string
    email: string
    full_name?: string | null
    is_active: boolean
    has_photo?: boolean
    photo_version?: number | null
}

type AuthContextValue = {
    isAuthenticated: boolean
    user: CurrentUser | null
    login: (email: string, password: string) => Promise<void>
    signup: (email: string, password: string, fullName?: string) => Promise<void>
    logout: () => void
    /** Load the signed-in user again (e.g. after changing the profile photo). */
    refreshUser: () => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

// One shared auth state for the whole app. Previously each component called
// its own useAuth() with separate useState, so logging in on the Login page
// never reached BusinessProvider and pages stayed blank until a refresh.
export function AuthProvider({ children }: { children: ReactNode }) {
    const [isAuthenticated, setIsAuthenticated] = useState(() => !!getToken())
    const [user, setUser] = useState<CurrentUser | null>(null)

    useEffect(() => {
        // keeps auth state in sync if the token is cleared/set in another tab
        const onStorage = () => setIsAuthenticated(!!getToken())
        window.addEventListener("storage", onStorage)
        return () => window.removeEventListener("storage", onStorage)
    }, [])

    useEffect(() => {
        if (!isAuthenticated) {
            setUser(null)
            return
        }
        let cancelled = false
        api.GET("/api/auth/me").then(({ data }) => {
            if (!cancelled && data) setUser(data as CurrentUser)
        })
        return () => {
            cancelled = true
        }
    }, [isAuthenticated])

    const login = useCallback(async (email: string, password: string) => {
        // FastAPI's OAuth2PasswordRequestForm expects form-encoded "username",
        // even though the identifier is the user's email.
        const form = new URLSearchParams()
        form.set("username", email)
        form.set("password", password)

        const response = await fetch(`${API_URL}/api/auth/login`, {
            method: "POST",
            headers: { "Content-Type": "application/x-www-form-urlencoded" },
            body: form,
        })
        if (!response.ok) {
            // The status tells the Sign In page "wrong password" (4xx) from "server trouble" (5xx).
            throw Object.assign(new Error("Login failed"), { status: response.status })
        }
        const data: { access_token: string; token_type: string } = await response.json()
        localStorage.setItem(TOKEN_KEY, data.access_token)
        queryClient.clear() // never show the previous user's cached data
        setIsAuthenticated(true)
    }, [])

    const signup = useCallback(
        async (email: string, password: string, fullName?: string) => {
            const { error } = await api.POST("/api/auth/signup", {
                body: { email, password, full_name: fullName ?? null },
            })
            if (error) throw new Error("Signup failed")
            await login(email, password)
        },
        [login]
    )

    const refreshUser = useCallback(async () => {
        const { data } = await api.GET("/api/auth/me")
        if (data) setUser(data as CurrentUser)
    }, [])

    const logout = useCallback(() => {
        localStorage.removeItem(TOKEN_KEY)
        queryClient.clear()
        setIsAuthenticated(false)
    }, [])

    return (
        <AuthContext.Provider value={{ isAuthenticated, user, login, signup, logout, refreshUser }}>
            {children}
        </AuthContext.Provider>
    )
}

export function useAuth(): AuthContextValue {
    const ctx = useContext(AuthContext)
    if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>")
    return ctx
}
