# Customer documents (Zip 1 of the "fill invoice from documents" feature)

Upload a customer's MSA, SOW / work orders, POs and timesheets once. Each file's
text is read and stored. AI extraction (Zip 2) and filling invoices from these
documents (Zip 3) come next. The manual invoice flow is unchanged.

## Install

```bash
cd ~/Downloads
unzip -o wave-invoice-app-customer-documents.zip

cd wave-invoice-app/backend
source venv/bin/activate
pip install -r requirements.txt      # adds pdfplumber, python-docx, openpyxl
alembic upgrade head                 # creates the customer_documents table
uvicorn app.main:app --reload
```

Frontend: no new npm packages. Run `npm run dev` as usual.

## What's new

**Customers list**
- Click a customer's name (or row) to open their page.
- A new **Documents** column shows how many files each customer has.

**Customer page** (`/sales/customers/:id`)
- **Details** tab: view, edit or delete the customer. Deleting also removes their documents.
- **Documents** tab:
  - Drag-drop or browse to upload several files at once (up to 20 per upload, 25 MB each).
  - The type is guessed from the file name and then the document's title. You can change it with the dropdown: MSA, SOW / Work order, Purchase order, Timesheet, Rate card or Other.
  - Status: *Reading…*, then *Text ready*, *Scanned — fill manually* or *Failed* (with the reason and a retry button).
  - Actions: view the text that was read, download, delete.
- **New invoice** button opens the invoice editor with this customer already selected (`?customer=<id>`).

**Supported files:** PDF, Word .docx, Excel .xlsx/.xlsm, CSV, TXT, and images (images are marked as scanned).
Old .doc and .xls files are refused with a message asking for .docx or .xlsx.

## Backend

| File | What |
|---|---|
| `app/models/customer_document.py` | `CustomerDocument` model. Has `extracted_data` and `field_confidence` columns, filled in Zip 2 |
| `alembic/versions/e5b8c2d4f7a1_phase8_customer_documents.py` | Migration. Documents are deleted when their customer is |
| `app/core/document_text.py` | Text reading (pdfplumber, python-docx, openpyxl, csv), scanned-PDF detection, type guessing |
| `app/api/customer_documents.py` | List, upload (multiple), change type, reprocess, text, download, delete, and `GET /customer-document-counts` |
| `app/api/customers.py` | Delete now also removes the customer's files, and returns a clear 400 if the customer has invoices |
| `tests/test_document_text.py` | Parser and type-guess tests |

Files are stored under `backend/uploads/customer-documents/<business_id>/`, which is git-ignored.
Text is read in a background task after upload; the page polls every 2 seconds while anything is still *Reading…*.

## Frontend

| File | What |
|---|---|
| `src/pages/CustomerDetail.tsx` | Customer page with the Details and Documents tabs |
| `src/components/customers/DocumentsTab.tsx` | Upload area, document table, text viewer |
| `src/lib/customer-documents.ts` | Types and labels |
| `src/lib/api.ts` | `apiUploadMany` for multi-file upload |
| `src/pages/Customers.tsx` | Links to the customer page, Documents column |
| `src/components/invoice-editor/DocumentForm.tsx` | `?customer=` pre-selects the customer on a new invoice or estimate |
| `src/App.tsx` | Route `/sales/customers/:id` |

## Quick test

1. Customers → click a customer → **Documents**.
2. Drop 2–3 dummy files (a PDF, a .docx and an .xlsx timesheet). They show *Reading…* and then *Text ready*.
3. Click the eye icon to check the text was read correctly.
4. Change a type, download a file and delete one.
5. Back on the Customers list, the Documents column shows the count.
