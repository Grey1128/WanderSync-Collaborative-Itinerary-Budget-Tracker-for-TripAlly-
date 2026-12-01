"""Adapter unit tests with fakes standing in for the network."""
from decimal import Decimal as D
from typing import Any

import pytest
import requests

from wandersync.adapters.fx.providers import (ExchangeRateApiProvider,
                                              FallbackRateProvider, StaticRateProvider)
from wandersync.adapters.notify.senders import FcmPushSender, SmtpEmailSender
from wandersync.domain.entities import CurrencyRate, Notification, User
from wandersync.domain.errors import FXUnavailable


class FakeResp:
    def __init__(self, data: Any, status: int = 200) -> None:
        self.data, self.status_code = data, status

    def json(self) -> Any:
        if isinstance(self.data, Exception):
            raise self.data
        return self.data


class FakeSession:
    def __init__(self, resp: Any) -> None:
        self.resp, self.urls = resp, []

    def get(self, url: str, timeout: float) -> Any:
        self.urls.append(url)
        if isinstance(self.resp, Exception):
            raise self.resp
        return self.resp


class DictRates:
    def __init__(self) -> None:
        self.d: dict[tuple[str, str], CurrencyRate] = {}

    def upsert(self, r: CurrencyRate) -> None:
        self.d[(r.base, r.quote)] = r

    def get(self, b: str, q: str) -> CurrencyRate | None:
        return self.d.get((b, q))


class TestExchangeRateApi:
    def test_parses_success_payload(self) -> None:
        s = FakeSession(FakeResp({"result": "success", "base_code": "JPY",
                                  "conversion_rates": {"JPY": 1, "AUD": 0.0101}}))
        p = ExchangeRateApiProvider("KEY", session=s)
        assert p.get_rate("JPY", "AUD") == D("0.0101")
        assert s.urls == ["https://v6.exchangerate-api.com/v6/KEY/latest/JPY"]

    @pytest.mark.parametrize("resp", [
        FakeResp({"result": "error", "error-type": "quota-reached"}),
        requests.ConnectionError("down"),
        FakeResp(ValueError("not json")),
        FakeResp({"result": "success", "conversion_rates": {"USD": 1}}),
    ])
    def test_errors_become_fx_unavailable(self, resp: Any) -> None:
        with pytest.raises(FXUnavailable):
            ExchangeRateApiProvider("K", session=FakeSession(resp)).get_rate("USD", "AUD")

    def test_default_session_is_http_cached(self) -> None:
        import requests_cache
        assert isinstance(ExchangeRateApiProvider("K").session, requests_cache.CachedSession)


class TestFallback:
    def test_live_rate_is_persisted(self) -> None:
        store = DictRates()
        p = FallbackRateProvider(StaticRateProvider({"AUD": "1.5"}), store)
        assert p.get_rate("USD", "AUD") == D("1.5") and p.last_source == "live"
        assert store.get("USD", "AUD") is not None

    def test_uses_cache_then_inverse_when_primary_down(self) -> None:
        store = DictRates()
        store.upsert(CurrencyRate("USD", "AUD", D("1.6")))
        down = StaticRateProvider({})
        p = FallbackRateProvider(down, store)
        assert p.get_rate("USD", "AUD") == D("1.6") and p.last_source == "cache"
        assert p.get_rate("AUD", "USD") == D(1) / D("1.6")

    def test_stale_or_missing_cache_raises(self) -> None:
        from datetime import datetime, timezone
        store = DictRates()
        store.upsert(CurrencyRate("USD", "AUD", D("1.6"),
                                  datetime(2020, 1, 1, tzinfo=timezone.utc)))
        with pytest.raises(FXUnavailable):
            FallbackRateProvider(StaticRateProvider({}), store, max_age_hours=24
                                 ).get_rate("USD", "AUD")
        with pytest.raises(FXUnavailable):
            FallbackRateProvider(StaticRateProvider({}), DictRates()).get_rate("USD", "EUR")


USER = User(email="a@example.com", display_name="A", password_hash="x")
NOTE = Notification(user_id=USER.id, channel="email", subject="Hi", body="Body")


class FakeSMTP:
    sent: list[Any] = []
    fail = False

    def __init__(self, host: str, port: int, timeout: int) -> None:
        pass

    def __enter__(self) -> "FakeSMTP":
        if FakeSMTP.fail:
            raise OSError("refused")
        return self

    def __exit__(self, *a: Any) -> None:
        pass

    def starttls(self) -> None:
        pass

    def login(self, u: str, p: str) -> None:
        pass

    def send_message(self, m: Any) -> None:
        FakeSMTP.sent.append(m)


def test_smtp_sender_success_and_failure() -> None:
    s = SmtpEmailSender("smtp", 587, "no-reply@x", "u", "p", smtp_factory=FakeSMTP)
    assert s.send(USER, NOTE) is True
    assert FakeSMTP.sent[-1]["To"] == "a@example.com"
    FakeSMTP.fail = True
    assert s.send(USER, NOTE) is False
    FakeSMTP.fail = False


def test_fcm_sender() -> None:
    calls: list[Any] = []

    class Http:
        @staticmethod
        def post(url: str, json: Any, timeout: int, headers: Any) -> Any:
            calls.append((url, json))
            return FakeResp({}, 200)

    s = FcmPushSender("proj", "tok", lambda uid: "device-1", http=Http)
    assert s.send(USER, NOTE) is True
    assert calls[0][0].endswith("/projects/proj/messages:send")
    assert calls[0][1]["message"]["token"] == "device-1"
    assert FcmPushSender("p", "t", lambda uid: None).send(USER, NOTE) is False
