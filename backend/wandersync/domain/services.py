"""Domain services: ExpenseSplitter, FXConverter, BadgeService."""
from __future__ import annotations

from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from ..ports.fx import RateProvider
from .entities import Badge, SplitType, Trip
from .errors import DomainError

# ISO 4217 minor units that differ from the default of 2.
_MINOR_UNITS = {
    "JPY": 0, "KRW": 0, "VND": 0, "CLP": 0, "ISK": 0, "UGX": 0, "XAF": 0,
    "XOF": 0, "PYG": 0, "RWF": 0, "KMF": 0, "GNF": 0, "VUV": 0, "XPF": 0,
    "BHD": 3, "KWD": 3, "OMR": 3, "JOD": 3, "TND": 3, "LYD": 3, "IQD": 3,
}


def minor_units(currency: str) -> int:
    return _MINOR_UNITS.get(currency.upper(), 2)


def quantum(currency: str) -> Decimal:
    return Decimal(1).scaleb(-minor_units(currency))


def round_money(amount: Decimal, currency: str) -> Decimal:
    return amount.quantize(quantum(currency), rounding=ROUND_HALF_UP)


class ExpenseSplitter:
    """Turns an amount and a split rule into exact per-person shares.

    Shares always sum to the original amount. Leftover minor units (the
    "lost cent") go to the participants with the largest rounding
    remainder, ties broken by input order, so results are deterministic.
    """

    @staticmethod
    def allocate(amount: Decimal, weights: dict[str, Decimal],
                 currency: str) -> dict[str, Decimal]:
        if amount <= 0:
            raise DomainError("Amount must be positive")
        if not weights:
            raise DomainError("At least one participant is required")
        if any(w < 0 for w in weights.values()):
            raise DomainError("Weights cannot be negative")
        total_w = sum(weights.values(), Decimal("0"))
        if total_w == 0:
            raise DomainError("Weights must not all be zero")
        q = quantum(currency)
        exact = {u: amount * w / total_w for u, w in weights.items()}
        floored = {u: v.quantize(q, rounding=ROUND_DOWN) for u, v in exact.items()}
        leftover = int(((amount - sum(floored.values(), Decimal("0"))) / q)
                       .to_integral_value())
        order = sorted(weights.keys(),
                       key=lambda u: (-(exact[u] - floored[u]), list(weights).index(u)))
        for u in order[:leftover]:
            floored[u] += q
        return floored

    def calc_equal_share(self, amount: Decimal, user_ids: list[str],
                         currency: str) -> dict[str, Decimal]:
        if len(set(user_ids)) != len(user_ids):
            raise DomainError("Duplicate participant")
        return self.allocate(amount, {u: Decimal("1") for u in user_ids}, currency)

    def calc_percent(self, amount: Decimal, percents: dict[str, Decimal],
                     currency: str) -> dict[str, Decimal]:
        if sum(percents.values(), Decimal("0")) != Decimal("100"):
            raise DomainError("Percentages must add up to 100")
        return self.allocate(amount, percents, currency)

    def calc_shares(self, amount: Decimal, shares: dict[str, Decimal],
                    currency: str) -> dict[str, Decimal]:
        return self.allocate(amount, shares, currency)

    def calc_exact(self, amount: Decimal, amounts: dict[str, Decimal],
                   currency: str) -> dict[str, Decimal]:
        rounded = {u: round_money(a, currency) for u, a in amounts.items()}
        if sum(rounded.values(), Decimal("0")) != round_money(amount, currency):
            raise DomainError("Exact amounts must add up to the expense total")
        return rounded

    def split(self, split_type: SplitType, amount: Decimal,
              weights: dict[str, Decimal], currency: str) -> dict[str, Decimal]:
        if split_type is SplitType.EQUAL:
            return self.calc_equal_share(amount, list(weights), currency)
        if split_type is SplitType.PERCENT:
            return self.calc_percent(amount, weights, currency)
        if split_type is SplitType.SHARES:
            return self.calc_shares(amount, weights, currency)
        return self.calc_exact(amount, weights, currency)


class FXConverter:
    """Converts money between currencies using a pluggable RateProvider."""

    def __init__(self, provider: RateProvider) -> None:
        self._provider = provider

    @staticmethod
    def apply_rate(amount: Decimal, rate: Decimal, to_currency: str) -> Decimal:
        if rate <= 0:
            raise DomainError("FX rate must be positive")
        return round_money(amount * rate, to_currency)

    def rate(self, from_ccy: str, to_ccy: str) -> Decimal:
        from_ccy, to_ccy = from_ccy.upper(), to_ccy.upper()
        if from_ccy == to_ccy:
            return Decimal("1")
        return self._provider.get_rate(from_ccy, to_ccy)

    def convert(self, amount: Decimal, from_ccy: str,
                to_ccy: str) -> tuple[Decimal, Decimal]:
        r = self.rate(from_ccy, to_ccy)
        return self.apply_rate(amount, r, to_ccy), r


class BadgeService:
    """Gamification rules.

    EARLY_BIRD: the user added at least one itinerary item 30+ days before
    the trip starts (we approximate with trip creation date).
    BUDGET_HERO: trip has ended and total spend is within budget.
    """
    EARLY_DAYS = 30

    def evaluate(self, trip: Trip, today: date) -> list[Badge]:
        badges: list[Badge] = []
        planned_early = (trip.start_date - trip.created_at.date()).days >= self.EARLY_DAYS
        if planned_early and trip.items:
            badges += [Badge(u, trip.id, "EARLY_BIRD") for u in trip.member_ids]
        if today > trip.end_date and trip.budget > 0 and trip.total_spent() <= trip.budget:
            badges += [Badge(u, trip.id, "BUDGET_HERO") for u in trip.member_ids]
        return badges
