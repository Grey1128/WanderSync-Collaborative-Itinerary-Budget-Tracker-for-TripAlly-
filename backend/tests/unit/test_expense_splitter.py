from decimal import Decimal as D

import pytest

from wandersync.domain.entities import SplitType
from wandersync.domain.errors import DomainError
from wandersync.domain.services import ExpenseSplitter, minor_units, round_money

S = ExpenseSplitter()


class TestCalcEqualShare:
    def test_divides_evenly(self) -> None:
        assert S.calc_equal_share(D("90"), ["a", "b", "c"], "AUD") == \
            {"a": D("30.00"), "b": D("30.00"), "c": D("30.00")}

    def test_remainder_cent_goes_to_first_participant(self) -> None:
        out = S.calc_equal_share(D("100"), ["a", "b", "c"], "AUD")
        assert out == {"a": D("33.34"), "b": D("33.33"), "c": D("33.33")}
        assert sum(out.values()) == D("100")

    def test_zero_decimal_currency_yen(self) -> None:
        out = S.calc_equal_share(D("12000"), ["a", "b", "c", "d", "e", "f", "g"], "JPY")
        assert all(v == v.to_integral_value() for v in out.values())
        assert sum(out.values()) == D("12000")
        assert max(out.values()) - min(out.values()) == D("1")

    def test_three_decimal_currency(self) -> None:
        out = S.calc_equal_share(D("10"), ["a", "b", "c"], "KWD")
        assert out["a"] == D("3.334") and sum(out.values()) == D("10")

    def test_single_participant_pays_all(self) -> None:
        assert S.calc_equal_share(D("42.50"), ["a"], "EUR") == {"a": D("42.50")}

    @pytest.mark.parametrize("amount", [D("0"), D("-5")])
    def test_rejects_non_positive_amount(self, amount: D) -> None:
        with pytest.raises(DomainError):
            S.calc_equal_share(amount, ["a"], "AUD")

    def test_rejects_empty_and_duplicate_participants(self) -> None:
        with pytest.raises(DomainError):
            S.calc_equal_share(D("10"), [], "AUD")
        with pytest.raises(DomainError):
            S.calc_equal_share(D("10"), ["a", "a"], "AUD")


class TestOtherSplitTypes:
    def test_percent(self) -> None:
        assert S.calc_percent(D("12000"), {"a": D("60"), "b": D("40")}, "JPY") == \
            {"a": D("7200"), "b": D("4800")}

    def test_percent_must_total_100(self) -> None:
        with pytest.raises(DomainError, match="100"):
            S.calc_percent(D("10"), {"a": D("60"), "b": D("30")}, "AUD")

    def test_shares(self) -> None:
        out = S.calc_shares(D("100"), {"a": D("2"), "b": D("1")}, "AUD")
        assert out == {"a": D("66.67"), "b": D("33.33")}

    def test_shares_reject_negative_and_all_zero(self) -> None:
        with pytest.raises(DomainError):
            S.calc_shares(D("10"), {"a": D("-1"), "b": D("2")}, "AUD")
        with pytest.raises(DomainError):
            S.calc_shares(D("10"), {"a": D("0")}, "AUD")

    def test_exact_must_sum(self) -> None:
        assert S.calc_exact(D("10"), {"a": D("7"), "b": D("3")}, "AUD")["a"] == D("7.00")
        with pytest.raises(DomainError):
            S.calc_exact(D("10"), {"a": D("7"), "b": D("2")}, "AUD")

    @pytest.mark.parametrize("stype", list(SplitType))
    def test_dispatch_always_sums_to_total(self, stype: SplitType) -> None:
        weights = {"a": D("50"), "b": D("50")} if stype is not SplitType.EXACT \
            else {"a": D("6"), "b": D("4")}
        assert sum(S.split(stype, D("10"), weights, "AUD").values()) == D("10")


def test_minor_units_and_rounding() -> None:
    assert minor_units("jpy") == 0 and minor_units("AUD") == 2 and minor_units("BHD") == 3
    assert round_money(D("1.005"), "AUD") == D("1.01")   # half-up, not banker's
