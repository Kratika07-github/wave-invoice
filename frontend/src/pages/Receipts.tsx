import { useState } from "react"
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query"
import { api } from "@/lib/api"
import { API_URL } from "@/lib/config"
import { useBusiness } from "@/lib/business-context"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { formatMoney, formatDate } from "@/lib/format"
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from "@/components/ui/table"
import {
    Dialog,
    DialogContent,
    DialogHeader,
    DialogTitle,
    DialogTrigger,
} from "@/components/ui/dialog"
import { Plus, Download } from "lucide-react"

export default function Receipts() {
    const { business } = useBusiness()
    const queryClient = useQueryClient()
    const [dialogOpen, setDialogOpen] = useState(false)

    const [file, setFile] = useState<File | null>(null)
    const [vendorName, setVendorName] = useState("")
    const [amount, setAmount] = useState("")
    const [notes, setNotes] = useState("")
    const [uploadError, setUploadError] = useState<string | null>(null)

    const {
        data: receipts,
        isLoading,
        isError,
    } = useQuery({
        queryKey: ["receipts", business?.id],
        queryFn: async () => {
            const { data, error } = await api.GET(
                "/api/businesses/{business_id}/receipts",
                { params: { path: { business_id: business!.id } } }
            )
            if (error) throw new Error("Failed to load receipts")
            return data
        },
        enabled: !!business,
    })

    function resetForm() {
        setFile(null)
        setVendorName("")
        setAmount("")
        setNotes("")
        setUploadError(null)
    }

    const uploadReceipt = useMutation({
        mutationFn: async () => {
            if (!file) throw new Error("Please select a file")
            const token = localStorage.getItem("token")

            const formData = new FormData()
            formData.append("file", file)
            if (vendorName) formData.append("vendor_name", vendorName)
            if (amount) formData.append("amount", amount)
            if (notes) formData.append("notes", notes)

            const response = await fetch(
                `${API_URL}/api/businesses/${business!.id}/receipts`,
                {
                    method: "POST",
                    headers: token ? { Authorization: `Bearer ${token}` } : {},
                    body: formData,
                }
            )

            if (!response.ok) {
                const errBody = await response.json().catch(() => null)
                throw new Error(errBody?.detail ?? "Failed to upload receipt")
            }
            return response.json()
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ["receipts", business?.id] })
            setDialogOpen(false)
            resetForm()
        },
        onError: (err: Error) => {
            setUploadError(err.message)
        },
    })

    async function downloadReceipt(receiptId: string, filename: string) {
        const token = localStorage.getItem("token")
        const response = await fetch(
            `${API_URL}/api/businesses/${business!.id}/receipts/${receiptId}/file`,
            { headers: token ? { Authorization: `Bearer ${token}` } : {} }
        )
        if (!response.ok) {
            alert("Failed to download receipt")
            return
        }
        const blob = await response.blob()
        const url = window.URL.createObjectURL(blob)
        const a = document.createElement("a")
        a.href = url
        a.download = filename
        document.body.appendChild(a)
        a.click()
        a.remove()
        window.URL.revokeObjectURL(url)
    }

    if (!business) return null

    return (
        <div>
            <div className="flex items-center justify-between mb-6">
                <h1 className="text-3xl font-bold tracking-tight text-slate-900">Receipts</h1>
                <Dialog
                    open={dialogOpen}
                    onOpenChange={(open) => {
                        setDialogOpen(open)
                        if (!open) resetForm()
                    }}
                >
                    <DialogTrigger asChild>
                        <Button>
                            <Plus className="w-4 h-4 mr-1" />
                            Upload Receipt
                        </Button>
                    </DialogTrigger>
                    <DialogContent>
                        <DialogHeader>
                            <DialogTitle>Upload Receipt</DialogTitle>
                        </DialogHeader>
                        <div className="flex flex-col gap-4">
                            <div className="flex flex-col gap-2">
                                <Label htmlFor="file">File (image or PDF, max 10MB)</Label>
                                <Input
                                    id="file"
                                    type="file"
                                    accept="image/jpeg,image/png,image/webp,application/pdf"
                                    onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                                />
                            </div>
                            <div className="flex flex-col gap-2">
                                <Label htmlFor="vendor_name">Vendor Name</Label>
                                <Input
                                    id="vendor_name"
                                    value={vendorName}
                                    onChange={(e) => setVendorName(e.target.value)}
                                />
                            </div>
                            <div className="flex flex-col gap-2">
                                <Label htmlFor="amount">Amount</Label>
                                <Input
                                    id="amount"
                                    type="number"
                                    step="0.01"
                                    value={amount}
                                    onChange={(e) => setAmount(e.target.value)}
                                />
                            </div>
                            <div className="flex flex-col gap-2">
                                <Label htmlFor="notes">Notes</Label>
                                <Input
                                    id="notes"
                                    value={notes}
                                    onChange={(e) => setNotes(e.target.value)}
                                />
                            </div>
                            {uploadError && <p className="text-sm text-red-500">{uploadError}</p>}
                            <Button
                                onClick={() => uploadReceipt.mutate()}
                                disabled={!file || uploadReceipt.isPending}
                            >
                                {uploadReceipt.isPending ? "Uploading..." : "Upload"}
                            </Button>
                        </div>
                    </DialogContent>
                </Dialog>
            </div>

            {isLoading && <p className="text-slate-500">Loading receipts...</p>}
            {isError && <p className="text-red-500">Failed to load receipts.</p>}

            {receipts && receipts.length === 0 && (
                <p className="text-slate-500">
                    No receipts yet. Upload one to keep track of an expense.
                </p>
            )}

            {receipts && receipts.length > 0 && (
                <Table>
                    <TableHeader>
                        <TableRow>
                            <TableHead>File</TableHead>
                            <TableHead>Vendor</TableHead>
                            <TableHead>Amount</TableHead>
                            <TableHead>Uploaded</TableHead>
                            <TableHead className="w-10" />
                        </TableRow>
                    </TableHeader>
                    <TableBody>
                        {receipts.map((r) => (
                            <TableRow key={r.id}>
                                <TableCell className="font-medium">{r.original_filename}</TableCell>
                                <TableCell>{r.vendor_name ?? "—"}</TableCell>
                                <TableCell>{r.amount ? formatMoney(r.amount) : "—"}</TableCell>
                                <TableCell>{formatDate(r.uploaded_at)}</TableCell>
                                <TableCell>
                                    <Button
                                        variant="ghost"
                                        size="icon"
                                        onClick={() => downloadReceipt(r.id, r.original_filename)}
                                    >
                                        <Download className="w-4 h-4 text-slate-400" />
                                    </Button>
                                </TableCell>
                            </TableRow>
                        ))}
                    </TableBody>
                </Table>
            )}
        </div>
    )
}