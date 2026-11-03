# Estimates: Wave-style editor (same as invoices)

> **Run the database migration after unzipping:** `cd backend && alembic upgrade head`
> It adds the estimate fields. Existing estimates keep working, their discounts carry over, and they take your business currency.

## New / Edit estimate (`/sales/estimates/new`, `/sales/estimates/:id/edit`)
It's the same editor as invoices, so everything in `CHANGES-invoice-editor.md` applies:
- logo, title, summary, Edit business info
- customer picker with "Create a new customer"
- Edit columns
- items with product suggestions and drag-to-reorder
- per-item taxes
- % or fixed discount
- every currency, with an exchange rate
- notes, footer, tags, attachments
- Save and continue / Save and create another

Differences from invoices, matching Wave:

| | Invoice | Estimate |
|---|---|---|
| Number | Invoice number (INV-…) | Estimate number (EST-…) |
| Reference | P.O./S.O. number | Customer ref |
| Dates | Invoice date / Payment due | Date / Valid until |
| Terms under the second date | On Receipt … Within 90 days | Within 15/30/45/60/90 days (default **30**) |
| New page starts with | one empty item row | no rows, just "Add item" |
| Totals | … Amount Due, amount paid | … Total only |
| Customer box | Add a customer | Add customer |

**Preview** (on both editors, top and bottom) shows the unsaved document exactly as the customer will see it.

## Estimate page (`/sales/estimates/:id`)
- **Status:** Draft, Sent, Accepted, Declined, plus **Expired** (past "Valid until") and **Converted**. Change it with "Mark as sent / accepted / declined"; Accepted and Declined can be swapped if the customer changes their mind.
- **Convert to invoice:** creates a draft invoice carrying everything over:
  - customer, items with their taxes, discount, currency and exchange rate
  - notes, footer, tags, column names
  - the customer ref becomes the invoice's **P.O./S.O. number**

  It works on any estimate, once, as in Wave. The estimate is marked Accepted and then links to its invoice. Deleting that draft invoice frees the estimate to convert again.
- **Other actions:**
  - Edit and Delete (until it has been converted)
  - Duplicate
  - Download PDF (Estimate Number, Customer Ref, Date, Valid Until, Grand Total)
  - Attachments and tags

## Estimates list (`/sales/estimates`)
- **Filters:** customer, status (including Expired and Converted), date range, estimate #.
- **Tabs:** **Active** (sent or accepted), **Draft**, **All**.
- **Columns:** Status, Date, Number, Customer, Valid until (red when expired), Amount in the estimate's own currency.
- **Row button:** "Convert to invoice", or "View invoice" once converted. The ▾ menu has View, Edit, Download PDF, Duplicate and Delete.

## Under the hood
- **Shared code:** line, tax, discount and currency logic now lives in one place (`backend/app/api/document_helpers.py`) for invoices and estimates. The editor is one shared component (`frontend/src/components/invoice-editor/DocumentForm.tsx`) configured per document type. So the detail pages, Preview and the PDF all render the same way.
- **New API:**
  - `GET /estimates/next-number`
  - `POST /estimates/{id}/duplicate`
  - `GET /estimates/{id}/pdf`
  - `GET/POST/DELETE /estimates/{id}/attachments`
- **Changed API:** `PATCH /estimates/{id}` is now allowed until the estimate is converted (not just for drafts).
