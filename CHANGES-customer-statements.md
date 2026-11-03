# Customer Statements (Sales & Payments > Customer Statements)

A statement summarises one customer's account. There are two types, matching Wave:

| Type | What it shows | Date range |
|---|---|---|
| **Outstanding invoices** | Every unpaid or partly paid invoice right now: invoice #, dates, total, paid, due and days overdue. The summary splits it into **Overdue**, **Not yet due** and **Amount due**. | None (as of today) |
| **Account activity** | An **opening balance**, then every invoice (+) and payment (−) in date order with a **running balance**, then the **balance due** at the end of the period. | From / To |

Drafts and cancelled invoices (and any payments on them) are left out, so the balances always add up.

## How to use it
1. Pick a **customer** and a **statement type**. For Account activity, also pick **From** and **To** dates. The default range is the last 3 months plus this month so far.
2. Click **Create statement**. The statement appears on the page, and invoice numbers link to each invoice.
3. Then choose one of:
   - **Print**: prints only the statement, without the sidebar or top bar.
   - **Download PDF**: an A4 PDF with the same layout.
   - **Email customer**: opens your email app with the customer's address, a subject and a summary already filled in. Attach the PDF yourself.

Statements are generated fresh every time and aren't stored, so they always show the latest numbers.

## Not built yet (needs the automation/email phase)
- Sending the email from the app itself
- A shareable customer link
- Refunds and credit notes on activity statements (the app doesn't have these yet)

## API
- `GET /api/businesses/{business_id}/customers/{customer_id}/statement?type=outstanding`
- `GET /api/businesses/{business_id}/customers/{customer_id}/statement?type=activity&start=YYYY-MM-DD&end=YYYY-MM-DD`
- Add `/pdf` after `/statement` for the PDF version.

## Files
New:
- `backend/app/core/statement_calc.py`
- `backend/app/core/statement_pdf.py`
- `backend/app/api/statements.py`
- `backend/app/schemas/statement.py`
- `backend/tests/test_statement_calc.py`
- `frontend/src/pages/CustomerStatements.tsx`

Changed:
- `backend/app/main.py`
- `frontend/src/App.tsx`
- `frontend/src/components/AppShell.tsx` (new menu item, print styles)
- `frontend/src/components/TopBar.tsx` (hidden when printing)
- `frontend/src/lib/api.ts` (`apiDownload` helper)

No database migration is needed and there are no new packages.

Run the tests with: `cd backend && python tests/test_statement_calc.py`
