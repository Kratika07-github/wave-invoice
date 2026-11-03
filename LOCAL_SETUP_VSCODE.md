# Local Setup Guide — VS Code

This walks you through running the backend (built so far — Phase 0: auth +
business creation) on your own machine in VS Code. The frontend and later
phases will get their own setup additions as they're built.

---

## 1. Install prerequisites

| Tool | Why | Check if installed |
|---|---|---|
| **VS Code** | Editor | `code --version` |
| **Python 3.11+** | Backend runtime | `python3 --version` |
| **PostgreSQL 14+** | Database | `psql --version` |
| **Git** | Version control | `git --version` |
| **Docker Desktop** *(optional but recommended)* | Easiest way to run Postgres without installing it natively | `docker --version` |

If you don't already have Postgres and don't want to install it natively,
skip to **Option B** in Step 3 — Docker is simpler and avoids OS-specific
install issues.

---

## 2. Get the project into VS Code

1. Unzip the project you downloaded from this chat (or `git clone` once you've
   pushed it to a repo) into a folder, e.g. `~/projects/wave-invoice-app`
2. Open VS Code → **File → Open Folder** → select `wave-invoice-app`
3. Install these VS Code extensions (VS Code will likely prompt you for the
   Python one automatically):
   - **Python** (Microsoft) — IntelliSense, debugging
   - **Pylance** — type checking
   - **REST Client** or **Thunder Client** — for testing API endpoints from
     inside VS Code without leaving the editor
   - **Docker** (if using Option B below)

---

## 3. Set up PostgreSQL

### Option A — Native install
- macOS: `brew install postgresql@16 && brew services start postgresql@16`
- Windows: install via the [official installer](https://www.postgresql.org/download/windows/)
- Linux: `sudo apt install postgresql postgresql-contrib`

Then create the dev database and set a password:
```bash
psql -U postgres -c "ALTER USER postgres WITH PASSWORD 'postgres';"
psql -U postgres -c "CREATE DATABASE invoice_app;"
```

### Option B — Docker (recommended)
Create `docker-compose.yml` in the project root:

```yaml
services:
  postgres:
    image: postgres:16
    restart: unless-stopped
    environment:
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: postgres
      POSTGRES_DB: invoice_app
    ports:
      - "5432:5432"
    volumes:
      - pgdata:/var/lib/postgresql/data

volumes:
  pgdata:
```

Then:
```bash
docker compose up -d
```

Either option gives you the same result: Postgres reachable at
`localhost:5432`, database `invoice_app`, user/password `postgres`/`postgres`
— which matches the backend's default `.env.example`.

---

## 4. Set up the backend in VS Code

Open a terminal inside VS Code (**Terminal → New Terminal**) — it opens
already scoped to your project folder.

```bash
cd backend

# Create a virtual environment
python3 -m venv venv

# Activate it
source venv/bin/activate        # macOS/Linux
venv\Scripts\activate           # Windows (PowerShell: venv\Scripts\Activate.ps1)

# Install dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
```

Open `.env` in VS Code and set a real secret:
```bash
python -c "import secrets; print(secrets.token_hex(32))"
```
Paste that value in as `JWT_SECRET_KEY`.

### Point VS Code at the right Python interpreter
`Cmd/Ctrl + Shift + P` → **Python: Select Interpreter** → choose the one
inside `backend/venv/` (e.g. `./backend/venv/bin/python`). This makes
IntelliSense and the built-in debugger use your project's dependencies.

### Run migrations
```bash
alembic upgrade head
```
This creates the `users`, `businesses`, and `business_members` tables.

### Start the server
```bash
uvicorn app.main:app --reload
```
- API root: http://localhost:8000
- Interactive docs (Swagger UI): http://localhost:8000/docs
- Health check: http://localhost:8000/api/health

`--reload` means VS Code file saves auto-restart the server — no need to
stop/start manually while developing.

---

## 5. Debugging in VS Code (instead of plain `uvicorn` in a terminal)

Create `.vscode/launch.json`:

```json
{
  "version": "0.2.0",
  "configurations": [
    {
      "name": "FastAPI: uvicorn",
      "type": "debugpy",
      "request": "launch",
      "module": "uvicorn",
      "args": ["app.main:app", "--reload"],
      "cwd": "${workspaceFolder}/backend",
      "envFile": "${workspaceFolder}/backend/.env",
      "jinja": true
    }
  ]
}
```

Now `F5` starts the server with full breakpoint support — set a breakpoint in
any route handler (e.g. `app/api/auth.py`) and step through a real request.

---

## 6. Test the API from VS Code

Install the **Thunder Client** extension, then create a request:

- `POST http://localhost:8000/api/auth/signup`
  Body (JSON): `{"email": "you@example.com", "password": "testpass123", "full_name": "Your Name"}`
- `POST http://localhost:8000/api/auth/login`
  Body (form-encoded): `username=you@example.com&password=testpass123`
  → copy the `access_token` from the response
- `GET http://localhost:8000/api/auth/me`
  Header: `Authorization: Bearer <token from above>`
- `POST http://localhost:8000/api/businesses`
  Header: `Authorization: Bearer <token>`
  Body: `{"name": "Acme Consulting", "email": "billing@acme.com"}`

Or just use the Swagger UI at `/docs` — it has an "Authorize" button that
handles the bearer token for you and lets you try every endpoint from the
browser.

---

## 7. Recommended VS Code workspace settings

Create `.vscode/settings.json`:

```json
{
  "python.defaultInterpreterPath": "${workspaceFolder}/backend/venv/bin/python",
  "python.testing.pytestEnabled": true,
  "editor.formatOnSave": true,
  "[python]": {
    "editor.defaultFormatter": "ms-python.black-formatter"
  }
}
```

(Install the **Black Formatter** extension if you want that auto-formatting.)

---

## 8. Day-to-day workflow once this is set up

1. `cd backend && source venv/bin/activate`
2. `uvicorn app.main:app --reload` (or hit `F5` in VS Code)
3. Make changes, test via `/docs` or Thunder Client
4. When you add/change a model: `alembic revision --autogenerate -m "description"` then `alembic upgrade head`
5. Commit as normal with Git

---

## 9. When the frontend is ready

The build plan's Phase 0 included scaffolding a Next.js frontend alongside
this backend. Once that's added to the project, this guide gets a matching
section: `cd frontend && npm install && npm run dev`, plus a
`.vscode/launch.json` entry for debugging it too. That'll be a follow-up to
this doc rather than a rewrite.
