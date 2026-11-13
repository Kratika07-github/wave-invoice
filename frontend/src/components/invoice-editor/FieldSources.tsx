import { createContext, useContext } from "react"
import type { SourceRef } from "@/lib/field-sources"
import { FromTag } from "@/components/documents/SourcePanel"

/** After "Fill This Invoice": where each filled field came from, keyed like
 *  the editor's review set ("reference", "currency", "terms",
 *  "<line key>.<name|quantity|unit_price>"). `filled` is the value the fill
 *  put there, so a field the user changed says "edited by you". */
export type FilledSource = { refs: SourceRef[]; filled: string; title: string; note?: string | null }

type Ctx = {
    sources: Record<string, FilledSource>
    open: (key: string) => void
}

export const FieldSourcesContext = createContext<Ctx | null>(null)

/** "✨ from PO" under a field filled from documents (nothing otherwise). */
export function SourceTag({ k, value, className }: { k: string; value: string; className?: string }) {
    const ctx = useContext(FieldSourcesContext)
    const s = ctx?.sources[k]
    if (!ctx || !s) return null
    const edited = norm(value) !== norm(s.filled)
    return <FromTag refs={s.refs} note={s.note} edited={edited} onOpen={() => ctx.open(k)} className={className ?? "mt-1"} />
}

function norm(v: string) {
    const t = (v ?? "").trim()
    const n = Number(t)
    return t !== "" && Number.isFinite(n) ? String(n) : t
}
