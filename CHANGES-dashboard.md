# Dashboard update

## What's new

**Dashboard** (`/`): built to mirror Wave's "Insights for you" page.
- Greeting by time of day and four quick actions: Create estimate, Create invoice, Add transaction (marked *Soon*, since it needs Accounting) and Add bill.
- Six insight cards, which you can show or hide with **Customize** (the choice is saved in the browser):
  - **Overdue invoices and bills**: the most-overdue items, with days late and amount due; a celebration state when nothing is overdue.
  - **Cash flow**: monthly inflow and outflow bars plus a net-change line. Choose Last 12 months, Current fiscal year or Previous fiscal year.
  - **Profit and loss**: monthly income vs expenses, with the same period choices.
  - **Expenses breakdown**: a donut chart of the top 5 plus Other.
  - **Net income**: previous vs current, compared by fiscal year, fiscal quarter or month.
  - **Payable and owing**: money owed to you and by you, grouped by age (coming due, 1-30, 31-60, 61-90, >90 days).
- Cards with no real data yet show **sample data** with a yellow "Sample" badge, like Wave.

**Top bar**
- A notifications bell that reads the existing notifications feed.
- A user menu showing your name, email and business, with **Sign out**.

**Sidebar**
- **Create new** now opens a menu (Invoice, Estimate, Recurring invoice, Customer, Product, Bill, Vendor, Receipt).
- The sidebar can be collapsed, and on phones it becomes a slide-over that starts closed.

## Where the numbers come from (temporary)
Until the accounting module exists, the dashboard reads straight from your documents:

| Figure | Source |
|---|---|
| Income | Invoices that are not draft or cancelled, dated by issue date |
| Expenses | Bills that are not draft or cancelled (by issue date), plus receipts with an amount that aren't attached to a bill |
| Inflow | Invoice payments |
| Outflow | Bill payments, plus those standalone receipts |
| Overdue / aging | Open invoices and bills, judged by due date |

Other rules:
- The financial year starts in **April**: `DEFAULT_FISCAL_YEAR_START_MONTH` in `backend/app/core/dashboard_calc.py`.
- Expenses are grouped **by vendor** until expense categories exist.
- When the ledger is built, only the `_load_*` functions in `backend/app/api/dashboard.py` need to change. The API responses and the frontend stay the same.

## Fixes included
- **`requirements.txt`**: the broken last line is fixed, so `pip install -r requirements.txt` works.
- **Login**: auth is now a shared React context, so pages load right after you sign in (no more F5).
- **Expired or invalid tokens**: any 401 now clears the token and sends you to the sign-in page.
- **API address**: now comes from `VITE_API_URL` (defaults to `http://localhost:8000`) instead of being hard-coded in 4 places.
- **`alembic/env.py`**: now imports every model, so `alembic revision --autogenerate` won't try to drop tables.
- **`.gitignore`**: added at the project root.

## Files
New:
- `backend/app/core/dashboard_calc.py`
- `backend/app/api/dashboard.py`
- `backend/app/schemas/dashboard.py`
- `backend/tests/test_dashboard_calc.py`
- `frontend/src/pages/Dashboard.tsx`
- `frontend/src/components/dashboard/{charts.tsx,cards.tsx,data.ts}`
- `frontend/src/components/TopBar.tsx`
- `frontend/src/lib/config.ts`
- `frontend/src/lib/auth-context.tsx`

Changed:
- `backend/app/main.py`
- `backend/requirements.txt`
- `backend/alembic/env.py`
- `frontend/src/App.tsx`
- `frontend/src/main.tsx`
- `frontend/src/components/AppShell.tsx`
- `frontend/src/lib/api.ts`
- `frontend/src/lib/auth.ts` (now re-exports `auth-context.tsx`)
- `frontend/src/lib/business-context.tsx`
- `frontend/src/pages/InvoiceDetail.tsx`
- `frontend/src/pages/Receipts.tsx`

No database migration is needed. No new npm or pip packages are needed: the charts are plain SVG.

Run the backend tests with: `cd backend && python tests/test_dashboard_calc.py`
