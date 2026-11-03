# Fill invoices from documents (Zip 3)

The invoice editor now has two tabs above the form:

- **Manual**: the editor exactly as before. This is the default for every new invoice.
- **From documents**: fills the same form from the customer's extracted documents.

## Install

```bash
cd ~/Downloads
unzip -o wave-invoice-app-fill-from-documents.zip
cd wave-invoice-app/backend
source venv/bin/activate
alembic upgrade head            # adds review_fields + fill_source to invoices
uvicorn app.main:app --reload
```

The frontend has no new packages. Refresh the browser after it reloads.

## Using it

1. **Sales & Payments → Invoices → Create an invoice** (or **New invoice** on a customer's page).
2. Pick the customer in **Bill to**, then click the **From documents** tab.
3. The tab lists the customer's documents. Extracted ones are ticked.
   - You can untick any you don't want used.
   - **Upload timesheet or document** adds a new file right here. It is read, extracted and ticked automatically.
4. Click **Fill invoice from documents**. The form below fills in:
   - currency
   - payment terms and due date
   - P.O. number
   - summary ("Syed Muhammad Asim — October 2026")
   - one line per consultant: hours × rate, with role, client and period in the description
   - an extra line for overtime
5. Check the fields marked **Review it once** (amber outline). The mark goes away when you click into or change the field.
6. Save. If any "Review it once" fields are left, you're asked once whether to save anyway.

### How values are chosen

- **Most specific document wins:** timesheet > PO > SOW > rate card > MSA, and newer before older.
- **"Review it once"** appears only when:
  - the value had low confidence
  - two documents disagree
  - a needed value is missing (e.g. no PO number, no timesheet hours)
  - overtime has no OT rate, so it is billed at the normal rate
  - the documents bill a different company than the customer you chose
- **Consultants are matched by name** across documents ("Syed M. Asim" = "Syed Muhammad Asim").
- **Billing period:** the newest timesheet period. With no timesheet it is last month, and the hours are left blank for you to enter.
- **Rates by unit:**

  | Unit | Quantity |
  |---|---|
  | hourly | hours |
  | daily | days |
  | monthly | 1, or worked ÷ (worked + leave) days with "Review it once" |
  | fixed | 1 |

- **Several invoices:** if the MSA says one invoice per consultant (or per PO), or consultants are on different POs, the tab lists each invoice. Fill one, save, then come back and fill the next.

### Refill

- A **draft** invoice remembers what it was filled with.
- If the customer's documents are extracted again later (e.g. a corrected timesheet), the tab shows **Refill unchanged fields**.
- Refill updates only fields you haven't edited since the fill, adds new consultants, and tells you what changed.
- Sent and paid invoices are never refilled.

## Also in this zip

- Extraction fixes from testing:
  - Groq requests send a User-Agent (fixes 403 / 1010)
  - the PO "Client Name" is picked up as the end client
  - invoice split is only taken when the document says it
  - emails broken across lines are matched
- `Timesheet_Syed_Muhammad_Asim_Oct2026.xlsx` (sent separately) is a dummy timesheet that matches the Softcom PO.

## Files

| File | What |
|---|---|
| `backend/app/core/invoice_fill.py` | Merge rules: pick facts, match consultants, build lines, split invoices |
| `backend/app/api/customer_documents.py` | `POST /customers/{id}/documents/fill-invoice` |
| `backend/app/models/invoice.py`, `schemas/invoice.py`, `api/invoices.py` | `review_fields`, `fill_source` |
| `backend/alembic/versions/a7d2e5c9f4b3_phase8c_invoice_fill.py` | Migration |
| `backend/tests/test_invoice_fill.py` | Merge rule tests |
| `frontend/src/components/invoice-editor/FromDocumentsPanel.tsx` | The From documents tab |
| `frontend/src/components/invoice-editor/ReviewHint.tsx` | "Review it once" marker |
| `frontend/src/components/invoice-editor/DocumentForm.tsx` | Tabs, fill / refill, markers, save check |
| `frontend/src/components/invoice-editor/LineItems.tsx`, `CustomerCard.tsx` | Markers on item name, quantity, price and Bill to |
| `frontend/src/lib/invoice-fill.ts` | Types |

Estimates are unchanged: there are no tabs on the estimate editor.
