"""Integration tests: the real FastAPI app + a real MongoDB test database.
Only the LLM and the exchange-rate API are faked (no network, no API key, no
emails sent).

    cd backend && source venv/bin/activate
    pip install pytest httpx          # once
    pytest tests/integration -q

The tests use their own database on the same MongoDB (MONGODB_URL in .env):
your database name with "_test" added (invoice_app -> invoice_app_test). It is
emptied at the start of every run. Set TEST_MONGODB_DB to use another name,
and TEST_MONGODB_URL to use another server (a local one is much faster).
They never touch your real data: they refuse to start on a database whose
name doesn't end in "_test"."""
import os, sys, uuid, re
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # backend/, for "import app"
sys.path.insert(0, str(Path(__file__).resolve().parent))      # helpers next to the tests

if "app.core.config" in sys.modules:
    raise SystemExit("Run the integration tests on their own: pytest tests/integration")


def _test_db_name() -> str:
    name = os.environ.get("TEST_MONGODB_DB")
    if not name:
        from dotenv import dotenv_values
        env = {**dotenv_values(Path(__file__).resolve().parents[2] / ".env"), **os.environ}
        base = env.get("MONGODB_DB") or ""
        if not base:
            url = env.get("MONGODB_URL") or ""
            path = url.split("://", 1)[-1].split("/", 1)[1] if "/" in url.split("://", 1)[-1] else ""
            base = path.split("?", 1)[0] or "invoice_app"
        name = base + "_test"
    if not name.endswith("_test"):
        raise SystemExit(f"The test database must be a separate one ending in _test (got {name!r}).")
    return name


_DB = _test_db_name()
os.environ["MONGODB_DB"] = _DB
if os.environ.get("TEST_MONGODB_URL"):  # e.g. a local mongodb://localhost:27017 (much faster than Atlas)
    os.environ["MONGODB_URL"] = os.environ["TEST_MONGODB_URL"]
os.environ["GROQ_API_KEY"] = ""
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["EMAIL_POLLER"] = "false"
os.environ["CRON_SECRET"] = ""

from app.db.session import get_client, database_name  # noqa: E402

if not database_name().endswith("_test"):  # last check before any test writes
    raise SystemExit(f"Refusing to run: the app is pointed at {database_name()!r}, not a _test database.")
get_client().drop_database(database_name())  # a clean database every run
from app.db.indexes import ensure_indexes  # noqa: E402

ensure_indexes()

import pytest
from fastapi.testclient import TestClient

import app.main
from app.core import file_storage, llm, fx_rates
from app.core.config import settings
import fake_llm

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
