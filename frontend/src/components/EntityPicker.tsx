import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from "@/components/ui/select"

// Generic "pick one" dropdown reused for customer pickers (Invoices,
// Estimates, Recurring) and vendor pickers (Bills). Keeps a single
// implementation instead of one bespoke <select> per page.
export type PickableEntity = {
    id: string
    name: string
    company?: string | null
}

type EntityPickerProps = {
    entities: PickableEntity[]
    value: string | undefined
    onChange: (id: string) => void
    placeholder?: string
    disabled?: boolean
}

export function EntityPicker({
    entities,
    value,
    onChange,
    placeholder = "Select...",
    disabled,
}: EntityPickerProps) {
    return (
        <Select value={value} onValueChange={onChange} disabled={disabled}>
            <SelectTrigger className="w-full">
                <SelectValue placeholder={placeholder} />
            </SelectTrigger>
            <SelectContent>
                {entities.length === 0 && (
                    <div className="px-3 py-2 text-sm text-slate-400">
                        No options available
                    </div>
                )}
                {entities.map((entity) => (
                    <SelectItem key={entity.id} value={entity.id}>
                        {entity.name}
                        {entity.company ? ` — ${entity.company}` : ""}
                    </SelectItem>
                ))}
            </SelectContent>
        </Select>
    )
}