# Invoices page redesign (Sales & Payments > Invoices)

Rebuilt to match Wave's Invoices screen.

**Header**
- "Invoices" title and a **Create an invoice** button.

**Summary strip**
- **Overdue**: total still owed on invoices past their due date.
- **Due within next 30 days**: total owed on invoices due from today to 30 days from now.
- **Average time to get paid**: average days from issue date to final payment, for invoices fully paid in the last 12 months.
- **Upcoming payout**: shows "None" until online payments exist.
- "Last updated X ago" with a refresh button, and the online-payments banner (marked *coming soon*).

**Filters** (the active-filter count shows next to them, with Clear filters)
- All customers
- All statuses
- From / To dates (filters by invoice date)
- Search by invoice number

**Tabs**

| Tab | Shows | Order | Columns |
|---|---|---|---|
| **Unpaid** (with count) | Sent, viewed, partly paid and overdue invoices that still have money owed | Earliest due first | Status, Due ("In 5 days" / "17 days ago"), Date, Number, Customer, Amount due |
| **Draft** (with count) | Drafts | Newest first | Status, Date, Number, Customer, Total |
| **All invoices** | Everything | Newest first | Status, Date, Number, Customer, Total, Amount due |

- An invoice past its due date shows **Overdue** automatically, without waiting for the reminders job.
- Clicking a row opens the invoice.

**Row actions**
- Main button: **Record a payment** for unpaid invoices (opens the invoice with the payment form already open), **Review** for drafts, **View** for others.
- The ▾ menu: View, Record a payment, Download PDF, **Duplicate**, and **Delete** (drafts only, with a confirmation).

**Empty states**
- "Get paid fast." with Create your first invoice.
- Separate messages when a tab is empty or the filters match nothing.

## Files
New:
- `backend/app/core/invoice_insights.py`
- `backend/tests/test_invoice_insights.py`

Changed:
- `backend/app/api/invoices.py` (new `GET /invoices/summary`)
- `backend/app/schemas/invoice.py` (`InvoiceSummaryOut`)
- `frontend/src/pages/Invoices.tsx` (rewritten)
- `frontend/src/pages/InvoiceDetail.tsx` (`?pay=1` opens the payment form)

No database migration is needed and there are no new packages.
