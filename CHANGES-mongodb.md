# MongoDB instead of PostgreSQL (branch `mongodb`)

The backend now stores everything in MongoDB. The frontend is unchanged.

## How it works

- **`backend/app/db/sa/`** — a small layer with the same names as SQLAlchemy
  (`Mapped`, `mapped_column`, `relationship`, `Session`, `db.query(...)`,
  `func`, `or_` …) that talks to MongoDB. The models, endpoints, AI billing,
  activity log and chat code keep their logic; only their imports changed
  (`from sqlalchemy …` → `from app.db.sa …`).
- One collection per old table, same names. `_id` = the old UUID, so every
  link and reference stays the same.
- Money (`Numeric`) is stored as Decimal128 and rounded like Postgres; dates as
  `"YYYY-MM-DD"`; date-times in UTC; enums by name; JSON fields as documents.
- Save / undo: changes are written at flush; `rollback()` (and a request that
  ends without commit) puts the old documents back.
- Foreign keys: `ondelete="CASCADE"` / `"SET NULL"` still apply; deleting a row
  that others still point to is refused (e.g. a customer with invoices).
- Unique rules (user email, notification keys, mailbox per business …) are
  MongoDB unique indexes: **`backend/app/db/indexes.py`**, run at startup and
  by `python -m app.db.indexes`.
- Postgres advisory locks → **`backend/app/db/locks.py`** (a `_locks` collection).

## Files

| File | What |
|---|---|
| `backend/app/db/sa/*` | the SQLAlchemy-style layer over MongoDB (new) |
| `backend/app/db/session.py` | MongoDB connection (`MONGODB_URL`, `MONGODB_DB`) |
| `backend/app/db/indexes.py`, `locks.py` | indexes, shared locks (new) |
| `backend/app/models/_all.py` | loads every model (new) |
| `backend/app/scripts/pg_to_mongo.py` | copies the old Postgres data once (new) |
| `backend/app/core/config.py` | `mongodb_url`, `mongodb_db` settings |
| `backend/app/core/activity.py` | log rows written with `raw_insert` |
| `backend/app/core/billed_periods.py`, `email_intake.py` | shared lock instead of `pg_advisory_lock` |
| `backend/app/models/invoice.py` | archived invoices hidden with `register_loader_criteria` |
| `backend/app/main.py` | indexes at startup |
| `backend/tests/integration/conftest.py` | tests on a MongoDB `<name>_test` database |
| every other model / api / core file | import lines only |
| `render.yaml` | `MONGODB_URL`, no Postgres database |

`alembic/` stays for the old Postgres database but is no longer used.
