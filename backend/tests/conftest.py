from __future__ import annotations

import os
from typing import Any

import pytest

from wandersync.adapters.fx.providers import StaticRateProvider
from wandersync.adapters.notify.senders import InMemorySender
from wandersync.adapters.persistence.sqlalchemy_repo import Base
from wandersync.adapters.web.app import create_app
from wandersync.config import Config

# Fixed test rates per 1 USD so expected values are hand-checkable.
TEST_RATES = {"AUD": "1.5", "GBP": "0.8", "JPY": "150", "EUR": "0.9"}


class SwitchableProvider:
    """Wraps a provider and can be told to fail, to simulate an FX outage."""

    def __init__(self, inner: Any) -> None:
        self.inner, self.down = inner, False
        self.table = inner.table

    def get_rate(self, base: str, quote: str) -> Any:
        from wandersync.domain.errors import FXUnavailable
        if self.down:
            raise FXUnavailable("simulated outage")
        return self.inner.get_rate(base, quote)


@pytest.fixture
def fx() -> SwitchableProvider:
    return SwitchableProvider(StaticRateProvider(TEST_RATES))


@pytest.fixture
def outbox() -> list[InMemorySender]:
    return [InMemorySender("email"), InMemorySender("push")]


@pytest.fixture
def app(fx: SwitchableProvider, outbox: list[InMemorySender]) -> Any:
    # SQLite in-memory by default; set TEST_DATABASE_URL to run against
    # PostgreSQL (CI does this with a postgres:15 service container).
    url = os.getenv("TEST_DATABASE_URL", "sqlite://")
    cfg = Config(DATABASE_URL=url, SECRET_KEY="t" * 32, TESTING=True)
    application = create_app(cfg, fx_provider=fx, senders=outbox)
    yield application
    engine = application.extensions["ws_engine"]
    if not url.startswith("sqlite"):
        Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def client(app: Any) -> Any:
    return app.test_client()


class Api:
    def __init__(self, client: Any) -> None:
        self.c = client

    def register(self, name: str, role: str = "traveller") -> dict[str, Any]:
        r = self.c.post("/api/auth/register", json={
            "email": f"{name.lower()}@example.com", "password": "correct-horse-1",
            "display_name": name, "role": role})
        assert r.status_code == 201, r.json
        return {"id": r.json["user"]["id"],
                "h": {"Authorization": f"Bearer {r.json['token']}"}}

    def trip(self, owner: dict[str, Any], name: str = "Tokyo 2025",
             base: str = "AUD", budget: int = 3000) -> dict[str, Any]:
        r = self.c.post("/api/trips", headers=owner["h"], json={
            "name": name, "base_currency": base, "start_date": "2025-04-01",
            "end_date": "2025-04-05", "budget": budget})
        assert r.status_code == 201, r.json
        return dict(r.json)

    def join(self, user: dict[str, Any], trip: dict[str, Any]) -> None:
        r = self.c.post("/api/trips/join", headers=user["h"], json={"code": trip["invite_code"]})
        assert r.status_code == 200, r.json

    def expense(self, user: dict[str, Any], trip: dict[str, Any], **kw: Any) -> Any:
        payload = {"trip_id": trip["id"], "description": "x", "amount": "100",
                   "currency": trip.get("base_currency", "AUD")}
        payload.update(kw)
        return self.c.post("/api/expenses", headers=user["h"], json=payload)


@pytest.fixture
def api(client: Any) -> Api:
    return Api(client)
