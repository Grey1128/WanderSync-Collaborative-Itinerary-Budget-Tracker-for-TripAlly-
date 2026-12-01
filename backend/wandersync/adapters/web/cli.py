"""CLI helper for FX-rate seeding: `flask --app wandersync.wsgi fx-seed`."""
from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import click
from flask import Flask

from ...domain.entities import CurrencyRate
from ...domain.errors import FXUnavailable
from ..fx.providers import ExchangeRateApiProvider
from ..persistence.sqlalchemy_repo import SqlAlchemyStore


def seed_rates(store: SqlAlchemyStore, base: str, table: dict[str, Any],
               quotes: list[str] | None = None) -> int:
    """Store base->quote and quote->base for each quote. Returns rows written."""
    n = 0
    for quote, value in table.items():
        if quotes and quote not in quotes:
            continue
        rate = Decimal(str(value))
        if quote == base or rate <= 0:
            continue
        store.rates.upsert(CurrencyRate(base, quote, rate))
        store.rates.upsert(CurrencyRate(quote, base, Decimal(1) / rate))
        n += 2
    return n


def register_cli(app: Flask, session_factory: Any) -> None:
    @app.cli.command("fx-seed")
    @click.option("--base", default="USD", show_default=True)
    @click.option("--file", "path", type=click.Path(exists=True), default=None,
                  help="JSON file of {CODE: rate} against --base (offline seeding)")
    @click.option("--only", default="", help="Comma-separated codes to keep")
    def fx_seed(base: str, path: str | None, only: str) -> None:
        """Seed the currency_rates cache from ExchangeRate-API or a JSON file."""
        cfg = app.config["WS"]
        base = base.upper()
        if path:
            with open(path, encoding="utf-8") as fh:
                table = json.load(fh)
        elif cfg.FX_API_KEY:
            try:
                table = ExchangeRateApiProvider(cfg.FX_API_KEY).latest(base)
            except FXUnavailable as exc:
                raise click.ClickException(str(exc))
        else:
            raise click.ClickException("Set FX_API_KEY or pass --file")
        quotes = [q.strip().upper() for q in only.split(",") if q.strip()] or None
        with session_factory() as s:
            n = seed_rates(SqlAlchemyStore(s), base, table, quotes)
            s.commit()
        click.echo(f"Seeded {n} rates against {base}")
