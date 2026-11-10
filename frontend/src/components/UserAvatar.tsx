import { useEffect, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { getToken, handleUnauthorized } from "@/lib/api"
import { API_URL } from "@/lib/config"
import { useAuth } from "@/lib/auth"
import { cn } from "@/lib/utils"

/** "Riya Sharma" -> "RS", "riya.sharma@x.com" -> "RS". */
export function initialsOf(name: string): string {
    return (
        name
            .split(/[\s._-]+/)
            .filter((w) => /^[\p{L}\p{N}]/u.test(w)) // "Acme & Co" -> "AC"
            .slice(0, 2)
            .map((w) => w[0]!.toUpperCase())
            .join("") || "?"
    )
}

export function displayNameOf(user: { full_name?: string | null; email?: string } | null): string {
    return user?.full_name || user?.email?.split("@")[0] || "Account"
}

async function fetchPhoto(): Promise<Blob | null> {
    const token = getToken()
    const response = await fetch(new URL("/api/auth/me/photo", API_URL), {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
    if (response.status === 401) {
        handleUnauthorized()
        return null
    }
    return response.ok ? await response.blob() : null
}

/** The signed-in user's profile photo, or their initials on a blue circle. */
export function UserAvatar({ size = 28, className, onDark = false }: { size?: number; className?: string; onDark?: boolean }) {
    const { user } = useAuth()
    const photoQ = useQuery({
        // the photo needs the sign-in token, so it's fetched (an <img src> can't send it)
        queryKey: ["my-photo", user?.id, user?.photo_version],
        queryFn: fetchPhoto,
        enabled: !!user?.has_photo,
        staleTime: Infinity,
    })
    const [src, setSrc] = useState<string | null>(null)
    useEffect(() => {
        if (!user?.has_photo || !photoQ.data) {
            setSrc(null)
            return
        }
        const url = URL.createObjectURL(photoQ.data)
        setSrc(url)
        return () => URL.revokeObjectURL(url)
    }, [photoQ.data, user?.has_photo])

    const style = { width: size, height: size, fontSize: Math.round(size * 0.38) }
    if (src) {
        return (
            <img src={src} alt="" style={style}
                 className={cn("shrink-0 rounded-full object-cover", onDark && "ring-2 ring-white/40", className)} />
        )
    }
    return (
        <span
            style={style}
            className={cn(
                "flex shrink-0 items-center justify-center rounded-full font-bold tracking-wide text-white",
                onDark ? "bg-white/20" : "bg-gradient-to-br from-blue-900 to-blue-600",
                className
            )}
            aria-hidden
        >
            {initialsOf(displayNameOf(user))}
        </span>
    )
}

/** Shrink a picked image to a 256 px square (centre crop) before upload: small and quick. */
export async function squarePhoto(file: File, side = 256): Promise<File> {
    const url = URL.createObjectURL(file)
    try {
        const img = await new Promise<HTMLImageElement>((resolve, reject) => {
            const i = new Image()
            i.onload = () => resolve(i)
            i.onerror = () => reject(new Error("That file isn't an image we can read."))
            i.src = url
        })
        const crop = Math.min(img.naturalWidth, img.naturalHeight)
        const canvas = document.createElement("canvas")
        canvas.width = canvas.height = side
        const ctx = canvas.getContext("2d")!
        ctx.fillStyle = "#fff" // transparent PNGs get a white background in the JPEG
        ctx.fillRect(0, 0, side, side)
        ctx.drawImage(img, (img.naturalWidth - crop) / 2, (img.naturalHeight - crop) / 2, crop, crop, 0, 0, side, side)
        const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.9))
        if (!blob) throw new Error("Couldn't read that image.")
        return new File([blob], "photo.jpg", { type: "image/jpeg" })
    } finally {
        URL.revokeObjectURL(url)
    }
}
