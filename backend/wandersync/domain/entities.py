"""Domain entities for WanderSync.

Pure Python: no Flask, SQLAlchemy or HTTP imports. Everything outside the
kernel depends on these classes, never the other way round.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum

from .errors import DomainError


def new_id() -> str:
    return uuid.uuid4().hex


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Role(str, Enum):
    TRAVELLER = "traveller"
    COACH = "coach"


class SplitType(str, Enum):
    EQUAL = "equal"
    PERCENT = "percent"
    SHARES = "shares"
    EXACT = "exact"


class ItemCategory(str, Enum):
    ATTRACTION = "attraction"
    TRANSPORT = "transport"
    ACCOMMODATION = "accommodation"
    FOOD = "food"
    OTHER = "other"


@dataclass
class User:
    email: str
    display_name: str
    password_hash: str
    role: Role = Role.TRAVELLER
    id: str = field(default_factory=new_id)
    created_at: datetime = field(default_factory=utcnow)


@dataclass
class CurrencyRate:
    """Rate to convert 1 unit of ``base`` into ``quote``."""
    base: str
    quote: str
    rate: Decimal
    fetched_at: datetime = field(default_factory=utcnow)


@dataclass
class Split:
    user_id: str
    amount: Decimal          # in the expense's original currency
    amount_base: Decimal     # in the trip base currency
    weight: Decimal = Decimal("1")  # percent or share count as entered


@dataclass
class Expense:
    trip_id: str
    payer_id: str
    description: str
    amount: Decimal
    currency: str
    amount_base: Decimal
    fx_rate: Decimal
    split_type: SplitType
    splits: list[Split] = field(default_factory=list)
    is_personal: bool = False
    client_ref: str | None = None   # idempotency key for offline sync
    id: str = field(default_factory=new_id)
    created_at: datetime = field(default_factory=utcnow)


@dataclass
class ItineraryItem:
    trip_id: str
    day: int
    title: str
    category: ItemCategory = ItemCategory.OTHER
    position: int = 0
    start_time: str | None = None
    notes: str = ""
    id: str = field(default_factory=new_id)


@dataclass
class Badge:
    user_id: str
    trip_id: str
    code: str      # "EARLY_BIRD" | "BUDGET_HERO"
    awarded_at: datetime = field(default_factory=utcnow)


@dataclass
class Notification:
    user_id: str
    channel: str   # "email" | "push"
    subject: str
    body: str
    id: str = field(default_factory=new_id)
    created_at: datetime = field(default_factory=utcnow)
    sent: bool = False


@dataclass
class Trip:
    name: str
    owner_id: str
    base_currency: str
    start_date: date
    end_date: date
    budget: Decimal = Decimal("0")
    coach_id: str | None = None
    member_ids: list[str] = field(default_factory=list)
    expenses: list[Expense] = field(default_factory=list)
    items: list[ItineraryItem] = field(default_factory=list)
    invite_code: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    id: str = field(default_factory=new_id)
    created_at: datetime = field(default_factory=utcnow)

    def __post_init__(self) -> None:
        if self.end_date < self.start_date:
            raise DomainError("Trip end date is before start date")
        if self.owner_id not in self.member_ids:
            self.member_ids.append(self.owner_id)

    @property
    def days(self) -> int:
        return (self.end_date - self.start_date).days + 1

    def add_member(self, user_id: str) -> None:
        if user_id not in self.member_ids:
            self.member_ids.append(user_id)

    def is_member(self, user_id: str) -> bool:
        return user_id in self.member_ids

    def total_spent(self) -> Decimal:
        return sum((e.amount_base for e in self.expenses), Decimal("0"))

    def balance(self) -> dict[str, Decimal]:
        """Net position of every member in the base currency.

        Positive: the group owes this member. Negative: they owe the group.
        Personal expenses affect nobody's balance. Balances sum to zero.
        """
        net: dict[str, Decimal] = {m: Decimal("0") for m in self.member_ids}
        for exp in self.expenses:
            if exp.is_personal:
                continue
            net[exp.payer_id] = net.get(exp.payer_id, Decimal("0")) + exp.amount_base
            for s in exp.splits:
                net[s.user_id] = net.get(s.user_id, Decimal("0")) - s.amount_base
        return net

    def settlements(self) -> list[tuple[str, str, Decimal]]:
        """Greedy minimal transfer list: (debtor, creditor, amount)."""
        bal = self.balance()
        debtors: list[tuple[str, Decimal]] = sorted(
            ((u, -a) for u, a in bal.items() if a < 0), key=lambda x: -x[1])
        creditors: list[tuple[str, Decimal]] = sorted(
            ((u, a) for u, a in bal.items() if a > 0), key=lambda x: -x[1])
        out: list[tuple[str, str, Decimal]] = []
        i = j = 0
        while i < len(debtors) and j < len(creditors):
            (du, da), (cu, ca) = debtors[i], creditors[j]
            amt = min(da, ca)
            out.append((du, cu, amt))
            debtors[i], creditors[j] = (du, da - amt), (cu, ca - amt)
            if da - amt == 0:
                i += 1
            if ca - amt == 0:
                j += 1
        return out

    def budget_health(self) -> str:
        if self.budget <= 0:
            return "no-budget"
        ratio = self.total_spent() / self.budget
        if ratio <= Decimal("0.8"):
            return "healthy"
        if ratio <= Decimal("1"):
            return "warning"
        return "over"

    def day_items(self, day: int) -> list[ItineraryItem]:
        return sorted((i for i in self.items if i.day == day), key=lambda i: i.position)
