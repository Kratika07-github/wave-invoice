"""Exchange rates: URL building, caching, weekends, errors. No network."""

from datetime import date
from decimal import Decimal

from app.core import fx_rates as fx


def _reset(monkeypatch, reply=None, error=None):
    fx._cache.clear()
    calls = []
    monkeypatch.setattr(fx.settings, "fx_api_url", "https://api.frankfurter.dev/v1", raising=False)
    monkeypatch.setattr(fx.settings, "fx_timeout_seconds", 5, raising=False)

    def fake(url):
        calls.append(url)
        if error:
            raise error
        return reply

    monkeypatch.setattr(fx, "_fetch_json", fake)
    return calls


def test_past_date_and_cache(monkeypatch):
    calls = _reset(monkeypatch, {"amount": 1.0, "base": "USD", "date": "2026-10-23", "rates": {"INR": 84.1234567}})
    r = fx.get_rate("usd", "INR", date(2026, 10, 25), today=date(2026, 10, 28))  # a Sunday
    assert r.rate == Decimal("84.123457") and r.rate_date == date(2026, 10, 23)
    assert calls == ["https://api.frankfurter.dev/v1/2026-10-25?base=USD&symbols=INR"]
    fx.get_rate("USD", "INR", date(2026, 10, 25), today=date(2026, 10, 28))
    assert len(calls) == 1  # cached


def test_today_and_future_use_latest(monkeypatch):
    calls = _reset(monkeypatch, {"date": "2026-10-28", "rates": {"INR": 84.2}})
    fx.get_rate("USD", "INR", date(2026, 11, 5), today=date(2026, 10, 28))
    assert calls[0].endswith("/latest?base=USD&symbols=INR")


def test_same_currency_needs_no_call(monkeypatch):
    calls = _reset(monkeypatch, {})
    assert fx.get_rate("INR", "inr", date(2026, 10, 1)).rate == 1
    assert calls == []


def test_missing_currency_and_errors(monkeypatch):
    _reset(monkeypatch, {"date": "2026-10-28", "rates": {}})
    try:
        fx.get_rate("AED", "INR", date(2026, 10, 1), today=date(2026, 10, 28))
        raise AssertionError
    except fx.FxError as e:
        assert "No AED" in str(e)
    _reset(monkeypatch, error=fx.FxError("Couldn't reach the exchange-rate service. Enter the rate manually."))
    try:
        fx.get_rate("USD", "INR", date(2026, 10, 1), today=date(2026, 10, 28))
        raise AssertionError
    except fx.FxError as e:
        assert "manually" in str(e)


def test_turned_off(monkeypatch):
    _reset(monkeypatch, {})
    monkeypatch.setattr(fx.settings, "fx_api_url", "", raising=False)
    try:
        fx.get_rate("USD", "INR", date(2026, 10, 1))
        raise AssertionError
    except fx.FxError as e:
        assert "turned off" in str(e)
