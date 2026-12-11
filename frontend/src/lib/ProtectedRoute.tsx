import { Navigate, Outlet, useLocation } from "react-router-dom"
import { useAuth } from "@/lib/auth"

export function ProtectedRoute() {
    const { isAuthenticated } = useAuth()
    const location = useLocation()
    if (!isAuthenticated) {
        // Opening the site's home while signed out shows the landing page;
        // any other page goes straight to sign-in.
        // Anything else: sign in, then come back to it.
        if (location.pathname === "/") return <Navigate to="/welcome" replace />
        return <Navigate to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`} replace />
    }
    return <Outlet />
}