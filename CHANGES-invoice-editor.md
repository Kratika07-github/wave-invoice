# Wave-style invoice editor (New / Edit invoice)

> **Run the database migration after unzipping:** `cd backend && alembic upgrade head`
> It adds new columns and tables; existing invoices keep working.

## The editor (`/sales/invoices/new` and `/sales/invoices/:id/edit`)

| Section | What you can do |
|---|---|
| **Business details, title, summary, logo** (collapsible) | Upload or drag a logo (JPG/PNG/GIF, max 5 MB; saved for the business). Edit the **title** (default "Invoice") and the **summary**. **Edit business info**: name, address, phone, email, home currency. |
| **Customer** | **Add a customer** opens a searchable list, plus **Create a new customer** without leaving the page. Once picked, it shows the Bill-to details and "Choose a different customer". |
| **Invoice number** | Pre-filled with the next free number and editable. Duplicates are rejected. |
| **P.O./S.O. number** | Free text. |
| **Invoice date / Payment due** | Payment terms under the due date: On receipt, Within 15/30/45/60/90 days, or Custom. Changing the terms or the invoice date moves the due date. |
| **Edit columns** | Rename Items (Products, Services, custom), Units (Quantity, Hours, custom), Price (Rate, custom) and Amount. Hide the item name, description, units, price or amount column. Saved per invoice and used in the PDF. |
| **Items** | Item name with **product suggestions** (picking one fills the description and price), description, quantity, price and live amount. **Drag ⋮⋮ to reorder**, delete with the bin icon, **Add an item**. |
| **Tax** (per item) | Pick one or more taxes, e.g. CGST 9% + SGST 9%, or **Create a new tax** (name, abbreviation, rate, tax number such as GSTIN, show it on invoices). |
| **Totals** | Subtotal, **Add a discount** (% or fixed amount, removable), one line per tax, and **Total** with a currency selector. |
| **Currency** | Every ISO currency (~160): $, €, £, ₹, AED, SGD and so on. A non-home currency asks for an **exchange rate**, so the dashboard can convert it to your home currency. |
| **Amount Due** | The total minus anything already paid. |
| **Notes / Terms, Footer** | Free text shown on the invoice and PDF. |
| **Tags** | Type and press Enter; remove with ×. |
| **Attachments** | Drag or click to add files (PDF, images, Office, CSV, ZIP; max 20 MB each, 10 per invoice). They upload when you save. In edit mode you can open or remove existing ones. |
| **Save** | **Save and continue** (top and bottom) opens the saved invoice. The ▾ menu adds **Save and create another**. Problems are listed at the top (missing customer, empty items, bad dates, missing exchange rate). |

## How the maths works (backend `app/core/invoice_calc.py`)

| Step | Rule |
|---|---|
| Line amount | quantity × price |
| Subtotal | Sum of the line amounts |
| Discount | % of the subtotal, or a fixed amount. It's capped so the total can't go below zero. |
| Tax | The discount is spread across the lines in proportion to their amounts. Each tax is charged on the discounted line amount, rounded to 2 decimals. |
| Total | Subtotal − discount + tax |

Each line stores a **snapshot of the tax name and rate**, so later rate changes never alter issued invoices. A deleted tax is archived if it has already been used. The frontend repeats the same maths so totals update as you type; the server recalculates on save, and both were tested on the same cases.

## Other changes
- **Edit invoices after sending:** invoices can be edited until they're paid or cancelled, like Wave. The new total can't drop below what's already been paid, and the status is re-derived.
- **Invoice detail page** now shows the full invoice:
  - logo, title, summary, P.O. number, terms
  - items with your column names, taxes and discount
  - currency and exchange rate
  - notes, footer, tags, attachments and payment history

  It also gains **Edit** and **Duplicate** buttons. Record a payment now has a date and reference, and is pre-filled with the amount due.
- **PDF:** logo, title, summary, P.O. number, custom columns, item names and descriptions, per-line taxes, discount, tax lines with tax numbers, currency, amount paid, notes and footer.
- **Numbering fixed** for invoices, estimates and bills. The next number follows the highest one in use (`INV-0010` → `INV-0011`, `7` → `8`, keeping your prefix), so deleting a draft no longer causes duplicates. Several recurring invoices generated together now get different numbers.
- **Deleting a draft that came from an estimate** no longer crashes; the estimate can be converted again.
- **Currencies on other pages:**
  - the Invoices list shows each invoice in its own currency
  - the dashboard and the Invoices summary convert foreign invoices to your home currency
- **New API:**
  - `GET/POST/PATCH/DELETE /sales-taxes`
  - `GET /invoices/next-number`
  - `PATCH /businesses/{id}`
  - `POST/DELETE /businesses/{id}/logo`, plus a public `GET /businesses/{id}/logo`
  - `GET/POST/DELETE /invoices/{id}/attachments`

## Not done yet
- **"Edit income account":** needs the Accounting module (chart of accounts).
- **Customer statements:** they show amounts in each invoice's own currency without converting.
- **Estimates, recurring invoices and bills:** they still use the simpler form, without taxes or currency.

## Tests
Run each of these from `backend/`:
- `python tests/test_invoice_calc.py`
- `python tests/test_invoice_insights.py`
- `python tests/test_statement_calc.py`
- `python tests/test_dashboard_calc.py`
