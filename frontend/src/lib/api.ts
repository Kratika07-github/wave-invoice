import createClient from "openapi-fetch"
import type { paths } from "./api-types"
import { API_URL, TOKEN_KEY } from "./config"

export const api = createClient<paths>({ baseUrl: API_URL })

// localStorage for now — swap for httpOnly cookies before production, since
// localStorage is readable by any script on the page.
// "Keep me signed in" unticked: the token lives in sessionStorage instead, so
// it's gone when the browser closes.
export function getToken(): string | null {
    try {
        return localStorage.getItem(TOKEN_KEY) ?? sessionStorage.getItem(TOKEN_KEY)
    } catch {
        return null
    }
}

export function saveToken(token: string, remember: boolean) {
    clearToken()
    ;(remember ? localStorage : sessionStorage).setItem(TOKEN_KEY, token)
}

export function clearToken() {
    try {
        localStorage.removeItem(TOKEN_KEY)
        sessionStorage.removeItem(TOKEN_KEY)
    } catch {
        /* storage blocked */
    }
}

// Called whenever the backend rejects our token (expired after 24h, signed
// with an old secret, or the user no longer exists). Clears it and sends the
// user back to the sign-in page instead of leaving every page blank.
export function handleUnauthorized() {
    clearToken()
    if (window.location.pathname !== "/login") {
        window.location.href = "/login"
    }
}

api.use({
    onRequest({ request }) {
        const token = getToken()
        if (token) {
            request.headers.set("Authorization", `Bearer ${token}`)
        }
        return request
    },
    onResponse({ response }) {
        if (response.status === 401 && !response.url.includes("/api/auth/login")) {
            handleUnauthorized()
        }
        return response
    },
})

// Plain typed GET for endpoints not yet in the generated api-types.ts (e.g.
// the dashboard). Once you run `npm run generate-api-types` with the backend
// up, these can move to api.GET like everything else.
export async function apiGet<T>(path: string, query?: Record<string, string>): Promise<T> {
    const url = new URL(path, API_URL)
    if (query) {
        for (const [k, v] of Object.entries(query)) url.searchParams.set(k, v)
    }
    const token = getToken()
    const response = await fetch(url, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
    if (response.status === 401) {
        handleUnauthorized()
        throw new Error("Not signed in")
    }
    if (!response.ok) {
        throw new Error(`Request failed (${response.status})`)
    }
    return (await response.json()) as T
}

// Downloads an authenticated file (e.g. a PDF). Plain <a href> links can't
// send the Authorization header, so fetch the bytes and save the blob.
export async function apiDownload(path: string, query: Record<string, string> | undefined, filename: string) {
    const url = new URL(path, API_URL)
    if (query) {
        for (const [k, v] of Object.entries(query)) url.searchParams.set(k, v)
    }
    const token = getToken()
    const response = await fetch(url, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
    if (response.status === 401) {
        handleUnauthorized()
        throw new Error("Not signed in")
    }
    if (!response.ok) throw new Error(`Download failed (${response.status})`)
    const blobUrl = window.URL.createObjectURL(await response.blob())
    const a = document.createElement("a")
    a.href = blobUrl
    a.download = filename
    document.body.appendChild(a)
    a.click()
    a.remove()
    window.URL.revokeObjectURL(blobUrl)
}

// JSON request for endpoints whose shapes are newer than api-types.ts.
// Throws an Error carrying the backend's own message ("Invoice number INV-7
// is already used ...") so forms can show it.
export async function apiSend<T>(method: "POST" | "PATCH" | "DELETE", path: string, body?: unknown): Promise<T> {
    const token = getToken()
    const response = await fetch(new URL(path, API_URL), {
        method,
        headers: {
            ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
            ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: body !== undefined ? JSON.stringify(body) : undefined,
    })
    if (response.status === 401) {
        handleUnauthorized()
        throw new Error("Not signed in")
    }
    if (!response.ok) throw new Error(await errorMessage(response))
    return (response.status === 204 ? undefined : await response.json()) as T
}

// Multipart upload of a single file (logo, attachment).
export async function apiUpload<T>(path: string, file: File, field = "file"): Promise<T> {
    const form = new FormData()
    form.append(field, file)
    const token = getToken()
    const response = await fetch(new URL(path, API_URL), {
        method: "POST",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        body: form,
    })
    if (response.status === 401) {
        handleUnauthorized()
        throw new Error("Not signed in")
    }
    if (!response.ok) throw new Error(await errorMessage(response))
    return (await response.json()) as T
}

// Multipart upload of several files under one field name (customer documents).
export async function apiUploadMany<T>(path: string, files: File[], field = "files"): Promise<T> {
    const form = new FormData()
    for (const f of files) form.append(field, f)
    const token = getToken()
    const response = await fetch(new URL(path, API_URL), {
        method: "POST",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        body: form,
    })
    if (response.status === 401) {
        handleUnauthorized()
        throw new Error("Not signed in")
    }
    if (!response.ok) throw new Error(await errorMessage(response))
    return (await response.json()) as T
}

async function errorMessage(response: Response): Promise<string> {
    try {
        const data = await response.json()
        if (typeof data?.detail === "string") return data.detail
        if (Array.isArray(data?.detail) && data.detail[0]?.msg) {
            return String(data.detail[0].msg).replace(/^Value error, /, "")
        }
    } catch {
        // not JSON
    }
    return `Request failed (${response.status})`
}
