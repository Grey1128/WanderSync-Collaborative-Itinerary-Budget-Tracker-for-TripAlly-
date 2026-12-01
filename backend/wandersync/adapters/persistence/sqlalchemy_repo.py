"""PostgreSQL (or SQLite in tests) adapter implementing the repository ports
with SQLAlchemy 2. ORM rows are mapped to/from pure domain entities so the
kernel never sees SQLAlchemy objects."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (Boolean, Date, DateTime, ForeignKey, Integer, Numeric,
                        String, Text, UniqueConstraint, create_engine, delete, select)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import (DeclarativeBase, Mapped, Session, mapped_column,
                            relationship, sessionmaker)

from ...domain.services import round_money
from ...domain.entities import (Badge, CurrencyRate, Expense, ItemCategory,
                                ItineraryItem, Notification, Role, Split, SplitType,
                                Trip, User)

MONEY = Numeric(18, 4)
RATE = Numeric(20, 10)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class Base(DeclarativeBase):
    pass


class UserRow(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TripMemberRow(Base):
    __tablename__ = "trip_members"
    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"),
                                         primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"),
                                         primary_key=True)
    position: Mapped[int] = mapped_column(Integer, default=0)


class TripRow(Base):
    __tablename__ = "trips"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    coach_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"),
                                                 nullable=True, index=True)
    base_currency: Mapped[str] = mapped_column(String(3))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    budget: Mapped[Decimal] = mapped_column(MONEY)
    invite_code: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    members: Mapped[list[TripMemberRow]] = relationship(
        cascade="all, delete-orphan", order_by=TripMemberRow.position, lazy="selectin")
    items: Mapped[list["ItemRow"]] = relationship(
        cascade="all, delete-orphan", lazy="selectin")
    expenses: Mapped[list["ExpenseRow"]] = relationship(
        cascade="all, delete-orphan", lazy="selectin")


class ItemRow(Base):
    __tablename__ = "itinerary_items"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"),
                                         index=True)
    day: Mapped[int] = mapped_column(Integer)
    position: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(20))
    start_time: Mapped[str | None] = mapped_column(String(5), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")


class SplitRow(Base):
    __tablename__ = "splits"
    expense_id: Mapped[str] = mapped_column(ForeignKey("expenses.id", ondelete="CASCADE"),
                                            primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"),
                                         primary_key=True)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    amount_base: Mapped[Decimal] = mapped_column(MONEY)
    weight: Mapped[Decimal] = mapped_column(MONEY)


class ExpenseRow(Base):
    __tablename__ = "expenses"
    __table_args__ = (UniqueConstraint("trip_id", "client_ref"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"),
                                         index=True)
    payer_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    description: Mapped[str] = mapped_column(String(200))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3))
    amount_base: Mapped[Decimal] = mapped_column(MONEY)
    fx_rate: Mapped[Decimal] = mapped_column(RATE)
    split_type: Mapped[str] = mapped_column(String(10))
    is_personal: Mapped[bool] = mapped_column(Boolean, default=False)
    client_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    splits: Mapped[list[SplitRow]] = relationship(cascade="all, delete-orphan",
                                                  lazy="selectin")


class RateRow(Base):
    __tablename__ = "currency_rates"
    base: Mapped[str] = mapped_column(String(3), primary_key=True)
    quote: Mapped[str] = mapped_column(String(3), primary_key=True)
    rate: Mapped[Decimal] = mapped_column(RATE)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BadgeRow(Base):
    __tablename__ = "badges"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"),
                                         primary_key=True)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"),
                                         primary_key=True)
    code: Mapped[str] = mapped_column(String(20), primary_key=True)
    awarded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class NotificationRow(Base):
    __tablename__ = "notifications"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"),
                                         index=True)
    channel: Mapped[str] = mapped_column(String(10))
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    sent: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------- mapping
def _user(r: UserRow) -> User:
    return User(id=r.id, email=r.email, display_name=r.display_name,
                password_hash=r.password_hash, role=Role(r.role),
                created_at=_aware(r.created_at))


def _trip(r: TripRow) -> Trip:
    base = r.base_currency

    def bm(v: Decimal) -> Decimal:
        return round_money(Decimal(v), base)

    t = Trip(id=r.id, name=r.name, owner_id=r.owner_id, coach_id=r.coach_id,
             base_currency=r.base_currency, start_date=r.start_date,
             end_date=r.end_date, budget=bm(r.budget),
             invite_code=r.invite_code, created_at=_aware(r.created_at),
             member_ids=[m.user_id for m in r.members])
    t.items = [ItineraryItem(id=i.id, trip_id=i.trip_id, day=i.day, position=i.position,
                             title=i.title, category=ItemCategory(i.category),
                             start_time=i.start_time, notes=i.notes) for i in r.items]
    t.expenses = sorted(
        (Expense(id=e.id, trip_id=e.trip_id, payer_id=e.payer_id, description=e.description,
                 amount=round_money(Decimal(e.amount), e.currency), currency=e.currency,
                 amount_base=bm(e.amount_base), fx_rate=Decimal(e.fx_rate).normalize(),
                 split_type=SplitType(e.split_type), is_personal=e.is_personal,
                 client_ref=e.client_ref, created_at=_aware(e.created_at),
                 splits=[Split(s.user_id, round_money(Decimal(s.amount), e.currency),
                               bm(s.amount_base), Decimal(s.weight).normalize())
                         for s in e.splits])
         for e in r.expenses), key=lambda e: e.created_at)
    return t


class SqlAlchemyStore:
    """One object exposing all five repositories over a shared session."""

    def __init__(self, session: Session) -> None:
        self.s = session
        self.users = _Users(session)
        self.trips = _Trips(session)
        self.rates = _Rates(session)
        self.badges = _Badges(session)
        self.notifications = _Notifications(session)


class _Users:
    def __init__(self, s: Session) -> None:
        self.s = s

    def add(self, u: User) -> None:
        self.s.add(UserRow(id=u.id, email=u.email, display_name=u.display_name,
                           password_hash=u.password_hash, role=u.role.value,
                           created_at=u.created_at))
        self.s.flush()

    def get(self, user_id: str) -> User | None:
        r = self.s.get(UserRow, user_id)
        return _user(r) if r else None

    def by_email(self, email: str) -> User | None:
        r = self.s.scalar(select(UserRow).where(UserRow.email == email))
        return _user(r) if r else None

    def delete(self, user_id: str) -> None:
        # GDPR erasure: shared expenses stay balanced, so reassign payer
        # rows to an anonymised tombstone instead of deleting them.
        r = self.s.get(UserRow, user_id)
        if r:
            r.email = f"deleted-{user_id}@invalid"
            r.display_name = "Deleted user"
            r.password_hash = "!"
            self.s.execute(delete(NotificationRow).where(NotificationRow.user_id == user_id))
            self.s.flush()


class _Trips:
    def __init__(self, s: Session) -> None:
        self.s = s

    def add(self, t: Trip) -> None:
        self.s.add(TripRow(id=t.id, created_at=t.created_at, invite_code=t.invite_code,
                           name=t.name, owner_id=t.owner_id, coach_id=t.coach_id,
                           base_currency=t.base_currency, start_date=t.start_date,
                           end_date=t.end_date, budget=t.budget))
        self.save(t)

    def get(self, trip_id: str) -> Trip | None:
        r = self.s.get(TripRow, trip_id)
        return _trip(r) if r else None

    def by_invite_code(self, code: str) -> Trip | None:
        r = self.s.scalar(select(TripRow).where(TripRow.invite_code == code))
        return _trip(r) if r else None

    def for_user(self, user_id: str) -> list[Trip]:
        rows = self.s.scalars(select(TripRow).join(TripMemberRow)
                              .where(TripMemberRow.user_id == user_id)
                              .order_by(TripRow.start_date)).all()
        return [_trip(r) for r in rows]

    def for_coach(self, coach_id: str) -> list[Trip]:
        rows = self.s.scalars(select(TripRow).where(TripRow.coach_id == coach_id)
                              .order_by(TripRow.start_date)).all()
        return [_trip(r) for r in rows]

    def save(self, t: Trip) -> None:
        r = self.s.get(TripRow, t.id)
        assert r is not None
        r.name, r.owner_id, r.coach_id = t.name, t.owner_id, t.coach_id
        r.base_currency, r.start_date, r.end_date = t.base_currency, t.start_date, t.end_date
        r.budget, r.invite_code = t.budget, t.invite_code
        r.members = [TripMemberRow(trip_id=t.id, user_id=u, position=i)
                     for i, u in enumerate(t.member_ids)]
        existing_items = {i.id: i for i in r.items}
        new_items = []
        for i in t.items:
            row = existing_items.get(i.id) or ItemRow(id=i.id, trip_id=t.id)
            row.day, row.position, row.title = i.day, i.position, i.title
            row.category, row.start_time, row.notes = i.category.value, i.start_time, i.notes
            new_items.append(row)
        r.items = new_items
        existing_exp = {e.id: e for e in r.expenses}
        new_exp = []
        for e in t.expenses:
            erow = existing_exp.get(e.id)
            if erow is None:   # expenses are immutable once recorded
                erow = ExpenseRow(
                    id=e.id, trip_id=t.id, payer_id=e.payer_id, description=e.description,
                    amount=e.amount, currency=e.currency, amount_base=e.amount_base,
                    fx_rate=e.fx_rate, split_type=e.split_type.value,
                    is_personal=e.is_personal, client_ref=e.client_ref,
                    created_at=e.created_at,
                    splits=[SplitRow(expense_id=e.id, user_id=s.user_id, amount=s.amount,
                                     amount_base=s.amount_base, weight=s.weight)
                            for s in e.splits])
            new_exp.append(erow)
        r.expenses = new_exp
        self.s.flush()


class _Rates:
    def __init__(self, s: Session) -> None:
        self.s = s

    def upsert(self, rate: CurrencyRate) -> None:
        r = self.s.get(RateRow, (rate.base, rate.quote))
        if r:
            r.rate, r.fetched_at = rate.rate, rate.fetched_at
        else:
            self.s.add(RateRow(base=rate.base, quote=rate.quote, rate=rate.rate,
                               fetched_at=rate.fetched_at))
        self.s.flush()

    def get(self, base: str, quote: str) -> CurrencyRate | None:
        r = self.s.get(RateRow, (base, quote))
        return CurrencyRate(r.base, r.quote, Decimal(r.rate), _aware(r.fetched_at)) if r else None


class _Badges:
    def __init__(self, s: Session) -> None:
        self.s = s

    def add_if_absent(self, b: Badge) -> bool:
        if self.s.get(BadgeRow, (b.user_id, b.trip_id, b.code)):
            return False
        self.s.add(BadgeRow(user_id=b.user_id, trip_id=b.trip_id, code=b.code,
                            awarded_at=b.awarded_at))
        self.s.flush()
        return True

    def for_user(self, user_id: str) -> list[Badge]:
        rows = self.s.scalars(select(BadgeRow).where(BadgeRow.user_id == user_id)).all()
        return [Badge(r.user_id, r.trip_id, r.code, _aware(r.awarded_at)) for r in rows]


class _Notifications:
    def __init__(self, s: Session) -> None:
        self.s = s

    def add(self, n: Notification) -> None:
        self.s.add(NotificationRow(id=n.id, user_id=n.user_id, channel=n.channel,
                                   subject=n.subject[:200], body=n.body, sent=n.sent,
                                   created_at=n.created_at))
        self.s.flush()

    def for_user(self, user_id: str) -> list[Notification]:
        rows = self.s.scalars(select(NotificationRow)
                              .where(NotificationRow.user_id == user_id)
                              .order_by(NotificationRow.created_at.desc())).all()
        return [Notification(id=r.id, user_id=r.user_id, channel=r.channel,
                             subject=r.subject, body=r.body, sent=r.sent,
                             created_at=_aware(r.created_at)) for r in rows]


def make_engine(url: str) -> Engine:
    kwargs: dict[str, object] = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        from sqlalchemy.pool import StaticPool
        kwargs = {"connect_args": {"check_same_thread": False}, "poolclass": StaticPool}
    return create_engine(url, **kwargs)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)
