"""Daily exchange rates for foreign-currency invoices.

Source: Frankfurter (https://frankfurter.dev), which republishes the European
Central Bank's daily reference rates. Free, no API key. Rates are published
once per working day (~16:00 CET); for weekends and holidays it returns the
last working day's rate, and says which day that was.

Results are cached in memory: past dates forever, today's for an hour. The
network call is the only side effect, kept in `_fetch_json` so tests can
replace it.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.core.config import settings

USER_AGENT = "wave-invoice-app/1.0 (+exchange-rates)"
TODAY_TTL_SECONDS = 3600


class FxError(Exception):
    """A failure worth showing to the user as-is."""


@dataclass(frozen=True)
class FxRate:
    base: str
    quote: str
    rate: Decimal
    rate_date: date  # the day the rate was published (may be before the asked date)
    source: str


_cache: dict[tuple[str, str, date], tuple[float, FxRate]] = {}


def _fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=settings.fx_timeout_seconds) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            message = json.loads(body).get("message", "")
        except (json.JSONDecodeError, AttributeError):
            message = ""
        if exc.code == 404 or "not found" in message.lower():
            raise FxError("No rate is published for this currency.") from exc
        raise FxError(f"The exchange-rate service returned an error ({exc.code}).") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise FxError("Couldn't reach the exchange-rate service. Enter the rate manually.") from exc


def get_rate(base: str, quote: str, on: date, today: date | None = None) -> FxRate:
    """Value of 1 `base` in `quote` on date `on` (future dates use the latest rate)."""
    base, quote = base.upper(), quote.upper()
    if base == quote:
        return FxRate(base, quote, Decimal(1), on, "same currency")
    if not settings.fx_api_url.strip():
        raise FxError("Automatic exchange rates are turned off. Enter the rate manually.")
    today = today or date.today()  # noqa: DTZ011 — invoice dates are local dates
    day = min(on, today)
    key = (base, quote, day)
    hit = _cache.get(key)
    if hit and (day < today or time.time() - hit[0] < TODAY_TTL_SECONDS):
        return hit[1]

    path = "latest" if day >= today else day.isoformat()
    query = urllib.parse.urlencode({"base": base, "symbols": quote})
    data = _fetch_json(f"{settings.fx_api_url.rstrip('/')}/{path}?{query}")
    raw = (data.get("rates") or {}).get(quote)
    if raw is None:
        raise FxError(f"No {base} → {quote} rate is published. Enter the rate manually.")
    try:
        rate_date = date.fromisoformat(str(data.get("date"))[:10])
    except ValueError:
        rate_date = day
    fx = FxRate(base, quote, Decimal(str(raw)).quantize(Decimal("0.000001")), rate_date, "ECB reference rate")
    _cache[key] = (time.time(), fx)
    return fx
