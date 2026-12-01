from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D

import pytest

from wandersync.adapters.fx.providers import StaticRateProvider
from wandersync.domain.entities import (Expense, ItineraryItem, Split, SplitType,
                                        Trip)
from wandersync.domain.errors import DomainError
from wandersync.domain.services import BadgeService, FXConverter

FX = FXConverter(StaticRateProvider({"AUD": "1.5", "JPY": "150", "GBP": "0.8"}))


class TestFXConverterApplyRate:
    def test_rounds_to_target_minor_units(self) -> None:
        assert FXConverter.apply_rate(D("12000"), D("0.01"), "AUD") == D("120.00")
        assert FXConverter.apply_rate(D("10"), D("0.333333"), "AUD") == D("3.33")

    def test_to_zero_decimal_currency(self) -> None:
        assert FXConverter.apply_rate(D("10.00"), D("100.456"), "JPY") == D("1005")

    @pytest.mark.parametrize("rate", [D("0"), D("-1")])
    def test_rejects_non_positive_rate(self, rate: D) -> None:
        with pytest.raises(DomainError):
            FXConverter.apply_rate(D("1"), rate, "AUD")

    def test_convert_uses_cross_rate(self) -> None:
        amount, rate = FX.convert(D("12000"), "JPY", "AUD")
        assert rate == D("0.01") and amount == D("120.00")

    def test_same_currency_is_identity(self) -> None:
        assert FX.convert(D("5"), "aud", "AUD") == (D("5.00"), D("1"))


def _trip(members: list[str], budget: str = "300") -> Trip:
    return Trip(name="T", owner_id=members[0], base_currency="AUD",
                start_date=date(2025, 4, 1), end_date=date(2025, 4, 3),
                budget=D(budget), member_ids=list(members))


def _exp(trip: Trip, payer: str, amt: str, shares: dict[str, str],
         personal: bool = False) -> Expense:
    return Expense(trip_id=trip.id, payer_id=payer, description="e", amount=D(amt),
                   currency="AUD", amount_base=D(amt), fx_rate=D("1"),
                   split_type=SplitType.EXACT, is_personal=personal,
                   splits=[Split(u, D(v), D(v)) for u, v in shares.items()])


class TestTripBalance:
    def test_balances_sum_to_zero(self) -> None:
        t = _trip(["a", "b", "c"])
        t.expenses += [_exp(t, "a", "90", {"a": "30", "b": "30", "c": "30"}),
                       _exp(t, "b", "30", {"a": "15", "b": "15"})]
        bal = t.balance()
        assert bal == {"a": D("45"), "b": D("-15"), "c": D("-30")}
        assert sum(bal.values()) == 0

    def test_personal_expenses_are_ignored(self) -> None:
        t = _trip(["a", "b"])
        t.expenses.append(_exp(t, "a", "50", {"a": "50"}, personal=True))
        assert t.balance() == {"a": D("0"), "b": D("0")}
        assert t.total_spent() == D("50")

    def test_settlements_clear_all_debts(self) -> None:
        t = _trip(["a", "b", "c"])
        t.expenses.append(_exp(t, "a", "90", {"a": "30", "b": "30", "c": "30"}))
        assert sorted(t.settlements()) == [("b", "a", D("30")), ("c", "a", D("30"))]

    def test_budget_health_bands(self) -> None:
        t = _trip(["a"], budget="100")
        assert t.budget_health() == "healthy"
        t.expenses.append(_exp(t, "a", "90", {"a": "90"}))
        assert t.budget_health() == "warning"
        t.expenses.append(_exp(t, "a", "20", {"a": "20"}))
        assert t.budget_health() == "over"
        assert _trip(["a"], budget="0").budget_health() == "no-budget"

    def test_invalid_dates_rejected_and_owner_is_member(self) -> None:
        with pytest.raises(DomainError):
            Trip(name="x", owner_id="a", base_currency="AUD",
                 start_date=date(2025, 1, 2), end_date=date(2025, 1, 1))
        t = Trip(name="x", owner_id="a", base_currency="AUD",
                 start_date=date(2025, 1, 1), end_date=date(2025, 1, 1))
        assert t.member_ids == ["a"] and t.days == 1


class TestBadges:
    def test_early_bird_and_budget_hero(self) -> None:
        t = _trip(["a", "b"], budget="100")
        t.created_at = datetime(2025, 1, 1, tzinfo=timezone.utc)
        t.items.append(ItineraryItem(trip_id=t.id, day=1, title="Temple"))
        t.expenses.append(_exp(t, "a", "80", {"a": "40", "b": "40"}))
        codes = sorted({b.code for b in BadgeService().evaluate(t, date(2025, 5, 1))})
        assert codes == ["BUDGET_HERO", "EARLY_BIRD"]

    def test_no_badges_when_late_and_over_budget(self) -> None:
        t = _trip(["a"], budget="10")
        t.created_at = datetime.combine(t.start_date - timedelta(days=3), datetime.min.time(),
                                        tzinfo=timezone.utc)
        t.items.append(ItineraryItem(trip_id=t.id, day=1, title="x"))
        t.expenses.append(_exp(t, "a", "20", {"a": "20"}))
        assert BadgeService().evaluate(t, date(2025, 5, 1)) == []
