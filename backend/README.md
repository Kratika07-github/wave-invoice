# Backend — Wave-Parity Invoice App (Phase 0)

FastAPI + MongoDB (models keep a SQLAlchemy-style API, see app/db/sa/core.py). Implements auth (signup/login) and
multi-tenant business creation — the Phase 0 foundation from the build plan.

## Quickstart

```bash
# 1. Create and activate a virtual environment
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure environment
cp .env.example .env
# edit .env — at minimum set a real JWT_SECRET_KEY and your MONGODB_URL

# 4. Indexes (the app also does this at startup)
python -m app.db.indexes

# 5. Only once, if you have data in the old Postgres database (DATABASE_URL):
python -m app.scripts.pg_to_mongo

# 6. Start the dev server
uvicorn app.main:app --reload
```

API docs (interactive): http://localhost:8000/docs
Health check: http://localhost:8000/api/health

## Project layout

```
app/
  api/          # route handlers (auth.py, businesses.py, deps.py)
  core/         # config.py (env settings), security.py (JWT/password hashing)
  db/           # session.py (MongoDB connection, Base), sa/ (SQLAlchemy-style layer), indexes.py
  models/       # SQLAlchemy ORM models
  schemas/      # Pydantic request/response schemas
  main.py       # FastAPI app entrypoint
alembic/        # old Postgres migrations (not used with MongoDB)
requirements.txt
.env.example
```

## Known gotcha already fixed here

`passlib==1.7.4` is incompatible with `bcrypt>=5`, which will make every signup
throw `ValueError: password cannot be longer than 72 bytes`. This repo already
pins `bcrypt==4.0.1` in `requirements.txt` to avoid it — don't upgrade bcrypt
without checking passlib compatibility first.
