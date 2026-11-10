"""Integration tests: the real FastAPI app + a real PostgreSQL test database.
Only the LLM and the exchange-rate API are faked (no network, no API key, no
emails sent).

    cd backend && source venv/bin/activate
    pip install pytest httpx          # once
    pytest tests/integration -q

The tests use their own database: your DATABASE_URL with "_test" added to the
name (wave_invoice -> wave_invoice_test), created and migrated on the first run.
Set TEST_DATABASE_URL to use another one. They never touch your real data:
they refuse to start on a database whose name doesn't end in "_test"."""
import os, sys, uuid, re
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # backend/, for "import app"
sys.path.insert(0, str(Path(__file__).resolve().parent))      # helpers next to the tests

if "app.core.config" in sys.modules:
    raise SystemExit("Run the integration tests on their own: pytest tests/integration")


def _test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        from dotenv import dotenv_values
        env = {**dotenv_values(Path(__file__).resolve().parents[2] / ".env"), **os.environ}
        base = env.get("DATABASE_URL")
        if not base:
            raise SystemExit("Set DATABASE_URL in backend/.env (or TEST_DATABASE_URL) so the tests can find PostgreSQL.")
        if base.startswith("postgres://"):
            base = "postgresql://" + base[len("postgres://"):]
        head, sep, query = base.partition("?")  # swap only the database name, keep the rest as typed
        cut = head.rfind("/")
        url = head[: cut + 1] + (head[cut + 1:] or "invoice") + "_test" + sep + query
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    from sqlalchemy.engine import make_url
    name = make_url(url).database or ""
    if not name.endswith("_test"):
        raise SystemExit(f"The test database must be a separate one ending in _test (got {name!r}).")
    return url


def _prepare(url: str) -> None:
    """Create the test database if it's missing, then bring it up to date with the migrations."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    u = make_url(url)
    admin = create_engine(u.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        if not c.execute(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": u.database}).scalar():
            c.execute(text(f'CREATE DATABASE "{u.database}"'))
    admin.dispose()
    from alembic import command
    from alembic.config import Config
    backend = Path(__file__).resolve().parents[2]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "alembic"))
    command.upgrade(cfg, "head")


_URL = _test_db_url()
os.environ["DATABASE_URL"] = _URL
os.environ["GROQ_API_KEY"] = ""
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["EMAIL_POLLER"] = "false"
os.environ["CRON_SECRET"] = ""
_prepare(_URL)

import pytest
from fastapi.testclient import TestClient

import app.main
from app.core import file_storage, llm, fx_rates
from app.core.config import settings
import fake_llm

from sqlalchemy.engine import make_url as _mk
if not (_mk(settings.database_url).database or "").endswith("_test"):  # last check before any test writes
    raise SystemExit(f"Refusing to run: the app is pointed at {_mk(settings.database_url).database!r}, not a _test database.")

DOCS = str(Path(__file__).parent / "files") + "/"
FX_DOWN = []


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setattr(file_storage, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr(settings, "groq_api_key", "test-key")
    monkeypatch.setattr(llm, "complete_json", fake_llm.complete_json)
    monkeypatch.setattr(settings, "assistant_llm_provider", "off")  # chat Level 2: tests turn it on themselves
    calls = []
    def fake_rate(base, quote, on, today=None):
        calls.append((base, quote, on))
        if base == "XXX" or FX_DOWN:
            raise fx_rates.FxError("Couldn't get the exchange rate")
        r = {("USD", "INR"): Decimal("88.50"), ("EUR", "INR"): Decimal("95.10")}.get((base, quote), Decimal("2"))
        return fx_rates.FxRate(base, quote, r, on, "test")
    import app.api.exchange_rates as ex, app.api.billing_runs as br, app.api.invoices as invapi
    for mod in (fx_rates, ex, br, invapi):
        if hasattr(mod, "get_rate"):
            monkeypatch.setattr(mod, "get_rate", fake_rate, raising=False)
    fake_llm.FAIL.clear()
    yield


@pytest.fixture()
def client():
    with TestClient(app.main.app) as c:
        yield c


class Api:
    def __init__(self, c, currency="INR", email="billing@dwellfox.example"):
        self.c = c
        em = f"u{uuid.uuid4().hex[:10]}@test.example"
        r = c.post("/api/auth/signup", json={"email": em, "password": "secret123"}); assert r.status_code in (200, 201), r.text
        r = c.post("/api/auth/login", data={"username": em, "password": "secret123"}); assert r.status_code == 200, r.text
        self.h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        r = c.post("/api/businesses", json={"name": "Dwellfox LLC", "currency": currency, "email": email}, headers=self.h)
        assert r.status_code in (200, 201), r.text
        self.biz = r.json()["id"]
        self.base = f"/api/businesses/{self.biz}"

    def get(self, p, **k): return self.c.get(self.base + p, headers=self.h, **k)
    def post(self, p, **k): return self.c.post(self.base + p, headers=self.h, **k)
    def patch(self, p, **k): return self.c.patch(self.base + p, headers=self.h, **k)
    def delete(self, p, **k): return self.c.delete(self.base + p, headers=self.h, **k)
    def put(self, p, **k): return self.c.put(self.base + p, headers=self.h, **k)

    def customer(self, name="Brightline Technologies Inc.", **extra):
        r = self.post("/customers", json={"name": "Accounts Payable", "company": name, **extra}); assert r.status_code == 201, r.text
        return r.json()["id"]

    def tax(self, rate="18", name="GST"):
        r = self.post("/sales-taxes", json={"name": name, "abbreviation": name, "rate": rate}); assert r.status_code == 201, r.text
        return r.json()["id"]

    def invoice(self, cust, lines=None, expect=201, **fields):
        body = {"customer_id": cust, "issue_date": "2026-11-02", "due_date": "2026-12-02",
                "line_items": lines or [{"name": "Consulting", "quantity": "10", "unit_price": "100"}], **fields}
        r = self.post("/invoices", json=body)
        assert r.status_code == expect, r.text
        return r.json()

    def upload(self, cust, *names, path=None):
        files = [("files", (n, open(DOCS + n, "rb").read())) for n in names]
        r = self.post(path or f"/customers/{cust}/documents", files=files)
        assert r.status_code == 201, r.text
        return r.json()


@pytest.fixture()
def api(client):
    return Api(client)
