# AI extraction from customer documents (Zip 2)

Every document uploaded on a customer's **Documents** tab is now read by AI, and its billing details are pulled out:
- bill-to party, currency, payment terms, PO number
- invoicing rules (monthly, one invoice per consultant, where to send it)
- tax
- each consultant's name, role, rate and rate unit, overtime and dates
- timesheet hours

Scanned PDFs and photos are read too, by a vision model.

Each value gets a confidence score. Low-confidence values show **"Review it once"**; nothing else about where a value came from is shown.
Filling the invoice from these values comes in Zip 3. The manual invoice flow is unchanged.

## Install

```bash
cd ~/Downloads
unzip -o wave-invoice-app-document-extraction.zip
cd wave-invoice-app/backend
source venv/bin/activate
pip install -r requirements.txt     # nothing new, just to be safe
alembic upgrade head                # 3 new columns on customer_documents
```

Check that `backend/.env` has these lines (your key stays as it is):

```
LLM_PROVIDER=groq
GROQ_API_KEY=gsk_...
GROQ_MODEL=openai/gpt-oss-120b
GROQ_VISION_MODEL=qwen/qwen3.8-27b
```

Then restart the backend (`uvicorn app.main:app --reload`). The `.env` file is only read at start-up.

### Try it from the terminal first (optional)

```bash
python -m app.scripts.try_extraction ~/Downloads/Dwellfox_LLC_Syed_Muhammad_Asim_PO.pdf
```

This prints the extracted values and the fields that would get "Review it once", without touching the app.

## How it works

```
upload ─► Reading… ─► (text file)  text read locally (pdfplumber / python-docx / openpyxl)
                  └─► (scan/photo) pages rendered to images ─► vision model writes out the text
      ─► Extracting… ─► text model returns every fact with the exact words it came from
      ─► Extracted     (values + confidence saved on the document)
```

- **Confidence is computed by the app, not taken from the AI.** A value is low (below 0.75) when:
  - the quoted words aren't really in the document
  - the value isn't in its quote (e.g. says 30 but the quote says "Net 35")
  - it fails a sanity check, such as a non-ISO currency, more hours than the period allows, a rate with no unit, or an end date before the start date
  - it was read from a scan, which lowers every score slightly
- **Rate limits:** Groq "rate limit" replies are retried automatically, up to 4 tries, waiting as Groq asks. If it still fails, the document stays *Text ready* with the reason, and the ✨ button (or **Extract again**) retries it.
- **No key:** uploads work as in Zip 1, documents stop at *Text ready*, and the tab shows "AI extraction is off".
- **Scanned files:** up to 12 pages are read, 3 per request (Groq's limit).
- **Privacy:** text and scan images are sent to Groq. Use dummy or masked documents while testing.

## What's on screen

- Status flow: **Reading… → Extracting… → Extracted**. A scan that was read by AI shows "scan read by AI" under the file name.
- ✨ **Extract details** on documents that are *Text ready*. This covers files uploaded before this update and retries.
- 👁 opens the document with two tabs:
  - **Extracted details**: facts, a consultants table and a timesheet table. Low-confidence values are amber with "Review it once", and the tab shows how many there are.
  - **Document text**: the text that was read.
  - **Extract again** button.

## Files

| File | What |
|---|---|
| `app/core/llm.py` | Groq / Anthropic client (stdlib only): JSON calls, image calls, retries, clear error messages |
| `app/core/document_extract.py` | Prompts, extraction schema, normalising values, confidence scoring |
| `app/core/document_images.py` | Scanned PDF or photo to JPEG pages (pypdfium2 + Pillow, already installed with pdfplumber) |
| `app/core/document_pipeline.py` | Background steps: read, vision read, extract |
| `app/api/customer_documents.py` | `POST …/{id}/extract`, `GET …/{id}/extraction`, `GET /api/businesses/{id}/ai-status` |
| `app/core/config.py`, `.env.example` | `LLM_PROVIDER`, `GROQ_*`, `ANTHROPIC_*` settings |
| `alembic/versions/f3c6a9d1b2e8_phase8b_document_extraction.py` | Adds `text_source`, `extraction_model` and `extracted_at` |
| `app/scripts/try_extraction.py` | Command-line test |
| `tests/test_document_extract.py`, `tests/test_document_images.py` | Tests with canned AI replies |
| `frontend/src/components/customers/ExtractionView.tsx` | Extracted-details view with "Review it once" |
| `frontend/src/components/customers/DocumentsTab.tsx` | AI status banner, Extract button, document dialog with tabs |

## Quick test

1. Restart the backend after checking `.env`.
2. Create a customer **Softcom Systems, Inc.** and upload the MSA and PO on its Documents tab.
3. Watch them go *Reading… → Extracting… → Extracted*. This takes about 5–20 seconds each.
4. 👁 on the PO should show:
   - Syed Muhammad Asim, Project Manager, **$70.00/hr**
   - **Net 35 days**, currency **USD**
   - invoicing **Monthly**
5. 👁 on the MSA should show the invoice split **One invoice per consultant**, and **no** payment terms, because the MSA says to follow the PO.
6. Upload a scanned PDF or a phone photo of a document. It should show "scan read by AI" and its values.
