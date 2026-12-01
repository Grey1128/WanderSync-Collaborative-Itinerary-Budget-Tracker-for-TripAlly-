"""FX adapters implementing the RateProvider port.

ExchangeRateApiProvider  -> live rates from ExchangeRate-API v6
                            (GET https://v6.exchangerate-api.com/v6/{key}/latest/{BASE}),
                            HTTP-cached for an hour with requests-cache.
StaticRateProvider       -> fixed table, for tests and the offline demo.
FallbackRateProvider     -> tries a primary provider, persists every rate it
                            gets, and falls back to the last stored rate
                            when the primary fails ("currency fallback cache").
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Mapping

import requests

from ...domain.entities import CurrencyRate
from ...domain.errors import FXUnavailable
from ...ports.fx import RateProvider
from ...ports.repositories import RateRepository

log = logging.getLogger(__name__)
API_ROOT = "https://v6.exchangerate-api.com/v6"


class ExchangeRateApiProvider:
    def __init__(self, api_key: str, session: Any | None = None,
                 timeout: float = 3.0, cache_seconds: int = 3600) -> None:
        if session is None:
            import requests_cache
            session = requests_cache.CachedSession(
                "wandersync_fx", backend="memory", expire_after=cache_seconds)
        self.session = session
        self.api_key = api_key
        self.timeout = timeout
        self.last_table: dict[str, Decimal] = {}

    def latest(self, base: str) -> dict[str, Decimal]:
        try:
            resp = self.session.get(f"{API_ROOT}/{self.api_key}/latest/{base}",
                                    timeout=self.timeout)
            data = resp.json()
        except (requests.RequestException, ValueError) as exc:
            raise FXUnavailable(f"FX service unreachable: {exc}") from exc
        if data.get("result") != "success":
            raise FXUnavailable(f"FX service error: {data.get('error-type', 'unknown')}")
        self.last_table = {k: Decimal(str(v)) for k, v in data["conversion_rates"].items()}
        return self.last_table

    def get_rate(self, base: str, quote: str) -> Decimal:
        table = self.latest(base)
        if quote not in table:
            raise FXUnavailable(f"Unsupported currency {quote}")
        return table[quote]


class StaticRateProvider:
    """Rates are given against one pivot currency; any pair is derived."""

    def __init__(self, per_pivot: Mapping[str, str | Decimal], pivot: str = "USD") -> None:
        self.pivot = pivot
        self.table = {k: Decimal(str(v)) for k, v in per_pivot.items()}
        self.table[pivot] = Decimal("1")

    def get_rate(self, base: str, quote: str) -> Decimal:
        if base not in self.table or quote not in self.table:
            raise FXUnavailable(f"No rate for {base}->{quote}")
        return self.table[quote] / self.table[base]


class FallbackRateProvider:
    def __init__(self, primary: RateProvider, store: RateRepository,
                 max_age_hours: float | None = None) -> None:
        self.primary = primary
        self.store = store
        self.max_age_hours = max_age_hours
        self.last_source = "live"

    def get_rate(self, base: str, quote: str) -> Decimal:
        try:
            rate = self.primary.get_rate(base, quote)
            self.store.upsert(CurrencyRate(base, quote, rate))
            self.last_source = "live"
            return rate
        except FXUnavailable as exc:
            cached = self.store.get(base, quote)
            if cached is None:
                inverse = self.store.get(quote, base)
                if inverse is not None and inverse.rate > 0:
                    cached = CurrencyRate(base, quote, Decimal(1) / inverse.rate,
                                          inverse.fetched_at)
            if cached is None:
                raise
            if self.max_age_hours is not None:
                age = datetime.now(timezone.utc) - cached.fetched_at
                if age.total_seconds() > self.max_age_hours * 3600:
                    raise FXUnavailable("Cached rate too old") from exc
            log.warning("FX primary failed (%s); using cached %s->%s from %s",
                        exc, base, quote, cached.fetched_at.isoformat())
            self.last_source = "cache"
            return cached.rate
