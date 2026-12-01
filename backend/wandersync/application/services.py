"""Application services (use cases). They orchestrate the domain through
ports only, so any adapter can be swapped without touching this file."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Iterable

from werkzeug.security import check_password_hash, generate_password_hash

from ..domain.entities import (Expense, ItemCategory, ItineraryItem, Notification,
                               Role, Split, SplitType, Trip, User)
from ..domain.errors import DomainError, Forbidden, NotFound
from ..domain.services import BadgeService, ExpenseSplitter, FXConverter
from ..ports.notifier import NotificationSender
from ..ports.repositories import (BadgeRepository, NotificationRepository,
                                  TripRepository, UserRepository)


def to_decimal(value: object, name: str = "amount") -> Decimal:
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise DomainError(f"{name} is not a number")
    if not d.is_finite():
        raise DomainError(f"{name} is not a number")
    return d


@dataclass
class Repos:
    users: UserRepository
    trips: TripRepository
    badges: BadgeRepository
    notifications: NotificationRepository


class AuthService:
    def __init__(self, users: UserRepository) -> None:
        self.users = users

    def register(self, email: str, password: str, display_name: str,
                 role: str = "traveller") -> User:
        email = email.strip().lower()
        if "@" not in email or len(email) > 254:
            raise DomainError("Invalid email")
        if len(password) < 10:
            raise DomainError("Password must be at least 10 characters")
        if self.users.by_email(email):
            raise DomainError("Email already registered")
        user = User(email=email, display_name=display_name.strip()[:80] or email,
                    password_hash=generate_password_hash(password),
                    role=Role(role))
        self.users.add(user)
        return user

    def authenticate(self, email: str, password: str) -> User:
        user = self.users.by_email(email.strip().lower())
        # Same error for unknown user and wrong password (no user enumeration)
        if not user or not check_password_hash(user.password_hash, password):
            raise Forbidden("Invalid email or password")
        return user


class NotificationService:
    def __init__(self, senders: Iterable[NotificationSender],
                 repos: Repos) -> None:
        self.senders = {s.channel: s for s in senders}
        self.repos = repos

    def notify(self, user_ids: Iterable[str], subject: str, body: str,
               channels: tuple[str, ...] = ("push", "email")) -> int:
        sent = 0
        for uid in user_ids:
            user = self.repos.users.get(uid)
            if not user:
                continue
            for ch in channels:
                n = Notification(user_id=uid, channel=ch, subject=subject, body=body)
                sender = self.senders.get(ch)
                n.sent = bool(sender and sender.send(user, n))
                sent += int(n.sent)
                self.repos.notifications.add(n)
        return sent


class TripService:
    def __init__(self, repos: Repos, fx: FXConverter,
                 notifier: NotificationService,
                 public_url: str = "http://localhost:5173") -> None:
        self.repos = repos
        self.fx = fx
        self.splitter = ExpenseSplitter()
        self.badges = BadgeService()
        self.notifier = notifier
        self.public_url = public_url

    # ---- helpers ---------------------------------------------------------
    def _trip_for(self, user: User, trip_id: str, allow_coach: bool = True) -> Trip:
        trip = self.repos.trips.get(trip_id)
        if not trip:
            raise NotFound("Trip not found")
        if trip.is_member(user.id) or (allow_coach and trip.coach_id == user.id):
            return trip
        # 404 rather than 403 so trip ids cannot be probed (OWASP A01)
        raise NotFound("Trip not found")

    def _member_only(self, user: User, trip: Trip) -> None:
        if not trip.is_member(user.id):
            raise Forbidden("Only trip members can do that")

    # ---- trips -----------------------------------------------------------
    def create_trip(self, user: User, name: str, base_currency: str,
                    start: date, end: date, budget: object = 0) -> Trip:
        if not name.strip():
            raise DomainError("Trip name is required")
        trip = Trip(name=name.strip()[:120], owner_id=user.id,
                    base_currency=base_currency.upper(), start_date=start,
                    end_date=end, budget=to_decimal(budget, "budget"))
        self.repos.trips.add(trip)
        return trip

    def list_trips(self, user: User) -> list[Trip]:
        if user.role is Role.COACH:
            return self.repos.trips.for_coach(user.id) + self.repos.trips.for_user(user.id)
        return self.repos.trips.for_user(user.id)

    def get_trip(self, user: User, trip_id: str) -> Trip:
        return self._trip_for(user, trip_id)

    def join(self, user: User, invite_code: str) -> Trip:
        trip = self.repos.trips.by_invite_code(invite_code)
        if not trip:
            raise NotFound("Invite code not recognised")
        if user.role is Role.COACH:
            trip.coach_id = user.id
        else:
            trip.add_member(user.id)
            self.notifier.notify([m for m in trip.member_ids if m != user.id],
                                 f"{user.display_name} joined {trip.name}",
                                 "Say hello and start planning!", ("push",))
        self.repos.trips.save(trip)
        return trip

    def invite(self, user: User, trip_id: str, email: str) -> str:
        trip = self._trip_for(user, trip_id, allow_coach=False)
        link = f"{self.public_url}/join/{trip.invite_code}"
        invitee = self.repos.users.by_email(email.strip().lower())
        if invitee:
            self.notifier.notify([invitee.id], f"Join {trip.name} on WanderSync",
                                 f"{user.display_name} invited you: {link}", ("email",))
        return link

    # ---- itinerary -------------------------------------------------------
    def add_item(self, user: User, trip_id: str, day: int, title: str,
                 category: str = "other", start_time: str | None = None,
                 notes: str = "") -> ItineraryItem:
        trip = self._trip_for(user, trip_id, allow_coach=False)
        if not 1 <= day <= trip.days:
            raise DomainError(f"Day must be between 1 and {trip.days}")
        if not title.strip():
            raise DomainError("Title is required")
        item = ItineraryItem(trip_id=trip.id, day=day, title=title.strip()[:200],
                             category=ItemCategory(category), start_time=start_time,
                             notes=notes[:1000], position=len(trip.day_items(day)))
        trip.items.append(item)
        self.repos.trips.save(trip)
        return item

    def update_item(self, user: User, trip_id: str, item_id: str,
                    **changes: object) -> ItineraryItem:
        trip = self._trip_for(user, trip_id, allow_coach=False)
        item = next((i for i in trip.items if i.id == item_id), None)
        if not item:
            raise NotFound("Item not found")
        for key in ("title", "notes", "start_time"):
            if key in changes:
                setattr(item, key, changes[key])
        if "category" in changes:
            item.category = ItemCategory(str(changes["category"]))
        self.repos.trips.save(trip)
        return item

    def delete_item(self, user: User, trip_id: str, item_id: str) -> None:
        trip = self._trip_for(user, trip_id, allow_coach=False)
        before = len(trip.items)
        trip.items = [i for i in trip.items if i.id != item_id]
        if len(trip.items) == before:
            raise NotFound("Item not found")
        self.repos.trips.save(trip)

    def reorder_day(self, user: User, trip_id: str, day: int,
                    ordered_ids: list[str]) -> list[ItineraryItem]:
        """Drag-and-drop target: the full new order for one day. Items may
        arrive from another day (drag across days)."""
        trip = self._trip_for(user, trip_id, allow_coach=False)
        if not 1 <= day <= trip.days:
            raise DomainError("Invalid day")
        by_id = {i.id: i for i in trip.items}
        if any(i not in by_id for i in ordered_ids) or len(set(ordered_ids)) != len(ordered_ids):
            raise DomainError("Unknown or duplicate item id")
        for pos, iid in enumerate(ordered_ids):
            by_id[iid].day, by_id[iid].position = day, pos
        # Re-pack the remaining items on that day and on any day we pulled from
        for d in {i.day for i in trip.items}:
            for pos, item in enumerate(trip.day_items(d)):
                item.position = pos
        self.repos.trips.save(trip)
        return trip.day_items(day)

    # ---- expenses --------------------------------------------------------
    def record_expense(self, user: User, trip_id: str, description: str,
                       amount: object, currency: str, split_type: str = "equal",
                       weights: dict[str, object] | None = None,
                       payer_id: str | None = None, personal: bool = False,
                       client_ref: str | None = None) -> tuple[Expense, bool]:
        """Returns (expense, created). Repeated client_ref returns the
        original expense with created=False: safe offline re-sync."""
        trip = self._trip_for(user, trip_id, allow_coach=False)
        if client_ref:
            existing = next((e for e in trip.expenses if e.client_ref == client_ref), None)
            if existing:
                return existing, False
        amt = to_decimal(amount)
        ccy = currency.upper()
        payer = payer_id or user.id
        if not trip.is_member(payer):
            raise DomainError("Payer must be a trip member")
        stype = SplitType(split_type)
        if personal:
            w = {payer: Decimal("1")}
            stype = SplitType.EQUAL
        elif weights:
            w = {u: to_decimal(v, "weight") for u, v in weights.items()}
        else:
            w = {m: Decimal("1") for m in trip.member_ids}
            stype = SplitType.EQUAL if stype is not SplitType.EXACT else stype
        if any(not trip.is_member(u) for u in w):
            raise DomainError("Split participants must be trip members")

        rate = self.fx.rate(ccy, trip.base_currency)
        shares = self.splitter.split(stype, amt, w, ccy)
        amount_base = self.fx.apply_rate(amt, rate, trip.base_currency)
        # Split the base amount with the same weights so base shares sum exactly
        positive = {u: s for u, s in shares.items() if s > 0}
        base_shares = self.splitter.allocate(amount_base, positive or w, trip.base_currency)
        splits = [Split(user_id=u, amount=shares[u],
                        amount_base=base_shares.get(u, Decimal("0")), weight=w[u])
                  for u in w]
        exp = Expense(trip_id=trip.id, payer_id=payer, description=description.strip()[:200],
                      amount=amt, currency=ccy, amount_base=amount_base, fx_rate=rate,
                      split_type=stype, splits=splits, is_personal=personal,
                      client_ref=client_ref)
        trip.expenses.append(exp)
        self.repos.trips.save(trip)
        if not personal:
            others = [u for u in w if u != user.id]
            self.notifier.notify(others, f"New expense in {trip.name}",
                                 f"{user.display_name} added {description} "
                                 f"({amt} {ccy})", ("push",))
        return exp, True

    def delete_expense(self, user: User, trip_id: str, expense_id: str) -> None:
        trip = self._trip_for(user, trip_id, allow_coach=False)
        exp = next((e for e in trip.expenses if e.id == expense_id), None)
        if not exp:
            raise NotFound("Expense not found")
        if exp.payer_id != user.id and trip.owner_id != user.id:
            raise Forbidden("Only the payer or trip owner can delete this expense")
        trip.expenses.remove(exp)
        self.repos.trips.save(trip)

    def balance(self, user: User, trip_id: str) -> dict[str, object]:
        trip = self._trip_for(user, trip_id)
        return {
            "base_currency": trip.base_currency,
            "total_spent": trip.total_spent(),
            "budget": trip.budget,
            "budget_health": trip.budget_health(),
            "balances": trip.balance(),
            "settlements": trip.settlements(),
        }

    # ---- coach -----------------------------------------------------------
    def coach_dashboard(self, coach: User, sort: str = "name",
                        health: str | None = None, query: str | None = None
                        ) -> list[dict[str, object]]:
        if coach.role is not Role.COACH:
            raise Forbidden("Coach role required")
        rows = []
        for t in self.repos.trips.for_coach(coach.id):
            spent = t.total_spent()
            rows.append({"id": t.id, "name": t.name, "base_currency": t.base_currency,
                         "start_date": t.start_date, "members": len(t.member_ids),
                         "budget": t.budget, "spent": spent,
                         "used_pct": (spent / t.budget * 100).quantize(Decimal("0.1"))
                         if t.budget else None,
                         "health": t.budget_health()})
        if health:
            rows = [r for r in rows if r["health"] == health]
        if query:
            rows = [r for r in rows if query.lower() in str(r["name"]).lower()]
        keys = {"name": lambda r: str(r["name"]).lower(),
                "spent": lambda r: r["spent"], "start": lambda r: r["start_date"],
                "used": lambda r: r["used_pct"] or Decimal("0")}
        desc = sort.startswith("-")
        key = keys.get(sort.lstrip("-"), keys["name"])
        rows.sort(key=key, reverse=desc)
        return rows

    def coach_trip(self, coach: User, trip_id: str) -> Trip:
        trip = self._trip_for(coach, trip_id)
        if trip.coach_id != coach.id:
            raise Forbidden("Not the coach of this trip")
        return trip

    # ---- badges / GDPR ---------------------------------------------------
    def award_badges(self, trip_id: str, today: date) -> int:
        trip = self.repos.trips.get(trip_id)
        if not trip:
            raise NotFound("Trip not found")
        return sum(self.repos.badges.add_if_absent(b)
                   for b in self.badges.evaluate(trip, today))
