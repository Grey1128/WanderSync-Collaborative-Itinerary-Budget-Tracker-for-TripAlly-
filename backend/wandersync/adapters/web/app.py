"""Flask REST adapter (driving side). It translates HTTP into application
service calls and nothing more: no business rules live here."""
from __future__ import annotations

import time
from collections import defaultdict, deque
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from functools import wraps
from typing import Any, Callable

import jwt
from flask import Flask, Response, g, jsonify, request
from flask.json.provider import DefaultJSONProvider

from ...application.services import (AuthService, NotificationService, Repos,
                                     TripService)
from ...config import Config
from ...domain.entities import (Expense, ItineraryItem, Role, Trip, User)
from ...domain.errors import DomainError, Forbidden, FXUnavailable, NotFound
from ...domain.services import FXConverter
from ..export.reports import to_csv, to_pdf
from ..fx.providers import (ExchangeRateApiProvider, FallbackRateProvider,
                            StaticRateProvider)
from ..notify.senders import FcmPushSender, InMemorySender, SmtpEmailSender
from ..persistence.sqlalchemy_repo import (SqlAlchemyStore, make_engine,
                                           make_session_factory)

# Indicative seed rates per 1 USD, used only when no API key is configured
# and nothing is cached yet. Refresh with `flask --app wandersync.wsgi fx-seed`.
DEFAULT_SEED = {"AUD": "1.52", "GBP": "0.79", "EUR": "0.92", "JPY": "150.0",
                "MYR": "4.70", "SGD": "1.35", "NZD": "1.66", "CNY": "7.20"}


class DecimalJSON(DefaultJSONProvider):
    @staticmethod
    def default(o: Any) -> Any:
        if isinstance(o, Decimal):
            return str(o)
        if isinstance(o, (date, datetime)):
            return o.isoformat()
        return DefaultJSONProvider.default(o)


# ------------------------------------------------------------ serialisers
def user_json(u: User) -> dict[str, Any]:
    return {"id": u.id, "email": u.email, "display_name": u.display_name,
            "role": u.role.value}


def item_json(i: ItineraryItem) -> dict[str, Any]:
    return {"id": i.id, "day": i.day, "position": i.position, "title": i.title,
            "category": i.category.value, "start_time": i.start_time, "notes": i.notes}


def expense_json(e: Expense) -> dict[str, Any]:
    return {"id": e.id, "payer_id": e.payer_id, "description": e.description,
            "amount": e.amount, "currency": e.currency, "amount_base": e.amount_base,
            "fx_rate": e.fx_rate, "split_type": e.split_type.value,
            "is_personal": e.is_personal, "client_ref": e.client_ref,
            "created_at": e.created_at,
            "splits": [{"user_id": s.user_id, "amount": s.amount,
                        "amount_base": s.amount_base, "weight": s.weight}
                       for s in e.splits]}


def trip_json(t: Trip, store: SqlAlchemyStore, full: bool = True) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": t.id, "name": t.name, "base_currency": t.base_currency,
        "start_date": t.start_date, "end_date": t.end_date, "days": t.days,
        "budget": t.budget, "total_spent": t.total_spent(),
        "budget_health": t.budget_health(), "owner_id": t.owner_id,
        "coach_id": t.coach_id, "invite_code": t.invite_code}
    if full:
        members = [store.users.get(m) for m in t.member_ids]
        data["members"] = [{"id": m.id, "display_name": m.display_name}
                           for m in members if m]
        data["items"] = [item_json(i) for d in range(1, t.days + 1) for i in t.day_items(d)]
        data["expenses"] = [expense_json(e) for e in t.expenses]
    return data


def create_app(config: Config | None = None, fx_provider: Any = None,
               senders: list[Any] | None = None) -> Flask:
    cfg = config or Config()
    app = Flask(__name__)
    app.json = DecimalJSON(app)
    app.config["WS"] = cfg
    engine = make_engine(cfg.DATABASE_URL)
    session_factory = make_session_factory(engine)

    if fx_provider is None:
        fx_provider = (ExchangeRateApiProvider(cfg.FX_API_KEY) if cfg.FX_API_KEY
                       else StaticRateProvider(DEFAULT_SEED))
    if senders is None:
        senders = [SmtpEmailSender(cfg.SMTP_HOST, cfg.SMTP_PORT, cfg.SMTP_FROM,
                                   cfg.SMTP_USER, cfg.SMTP_PASSWORD)
                   if cfg.SMTP_HOST else InMemorySender("email"),
                   FcmPushSender(cfg.FCM_PROJECT_ID, cfg.FCM_TOKEN, lambda uid: None)
                   if cfg.FCM_PROJECT_ID else InMemorySender("push")]
    app.extensions["ws_senders"] = senders
    app.extensions["ws_session_factory"] = session_factory
    app.extensions["ws_engine"] = engine
    login_attempts: dict[str, deque[float]] = defaultdict(deque)

    # ---------------------------------------------------- request wiring
    @app.before_request
    def _open() -> None:
        g.db = session_factory()
        g.store = SqlAlchemyStore(g.db)
        repos = Repos(g.store.users, g.store.trips, g.store.badges, g.store.notifications)
        g.fx_chain = FallbackRateProvider(fx_provider, g.store.rates, cfg.FX_MAX_AGE_HOURS)
        g.fx = FXConverter(g.fx_chain)
        g.auth = AuthService(g.store.users)
        g.trips = TripService(repos, g.fx, NotificationService(senders, repos),
                              cfg.PUBLIC_URL)

    @app.teardown_request
    def _close(exc: BaseException | None) -> None:
        db = g.pop("db", None)
        if db is None:
            return
        if exc is None and getattr(g, "commit", True):
            db.commit()
        else:
            db.rollback()
        db.close()

    @app.after_request
    def _headers(resp: Response) -> Response:
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Access-Control-Allow-Origin"] = cfg.CORS_ORIGIN
        resp.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
        resp.headers["Vary"] = "Origin"
        return resp

    def _err(status: int, msg: str) -> tuple[Response, int]:
        g.commit = False
        return jsonify(error=msg), status

    @app.errorhandler(NotFound)
    def _nf(e: Exception) -> Any:
        return _err(404, str(e))

    @app.errorhandler(Forbidden)
    def _fb(e: Exception) -> Any:
        return _err(403, str(e))

    @app.errorhandler(FXUnavailable)
    def _fx(e: Exception) -> Any:
        return _err(503, str(e))

    @app.errorhandler(DomainError)
    def _de(e: Exception) -> Any:
        return _err(422, str(e))

    @app.errorhandler(ValueError)
    def _ve(e: Exception) -> Any:
        return _err(422, "Invalid value")

    @app.errorhandler(KeyError)
    def _ke(e: Exception) -> Any:
        return _err(400, f"Missing field {e}")

    # ---------------------------------------------------- auth helpers
    def issue_token(user: User) -> str:
        now = datetime.now(timezone.utc)
        return jwt.encode({"sub": user.id, "role": user.role.value, "iat": now,
                           "exp": now + timedelta(minutes=cfg.TOKEN_TTL_MINUTES)},
                          cfg.SECRET_KEY, algorithm="HS256")

    def auth_required(fn: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            header = request.headers.get("Authorization", "")
            if not header.startswith("Bearer "):
                return _err(401, "Authentication required")
            try:
                claims = jwt.decode(header[7:], cfg.SECRET_KEY, algorithms=["HS256"])
            except jwt.PyJWTError:
                return _err(401, "Invalid or expired token")
            user = g.store.users.get(claims["sub"])
            if not user or user.password_hash == "!":
                return _err(401, "Account no longer exists")
            g.user = user
            return fn(*args, **kwargs)
        return wrapper

    def body() -> dict[str, Any]:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise DomainError("JSON object body required")
        return data

    # ---------------------------------------------------- routes
    @app.get("/api/health")
    def health() -> Any:
        return jsonify(status="ok")

    @app.post("/api/auth/register")
    def register() -> Any:
        d = body()
        if d.get("role", "traveller") not in ("traveller", "coach"):
            raise DomainError("Invalid role")
        user = g.auth.register(d["email"], d["password"], d.get("display_name", ""),
                               d.get("role", "traveller"))
        return jsonify(user=user_json(user), token=issue_token(user)), 201

    @app.post("/api/auth/login")
    def login() -> Any:
        ip = request.remote_addr or "?"
        q = login_attempts[ip]
        now = time.monotonic()
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= cfg.LOGIN_ATTEMPTS_PER_MINUTE:
            return _err(429, "Too many login attempts, try again in a minute")
        q.append(now)
        d = body()
        user = g.auth.authenticate(d["email"], d["password"])
        return jsonify(user=user_json(user), token=issue_token(user))

    @app.get("/api/me")
    @auth_required
    def me() -> Any:
        return jsonify(user=user_json(g.user),
                       badges=[{"code": b.code, "trip_id": b.trip_id, "awarded_at": b.awarded_at}
                               for b in g.store.badges.for_user(g.user.id)])

    @app.get("/api/me/export")
    @auth_required
    def export_me() -> Any:
        """GDPR Art. 20 data portability."""
        trips = g.trips.list_trips(g.user)
        return jsonify(user=user_json(g.user),
                       trips=[trip_json(t, g.store) for t in trips],
                       notifications=[{"subject": n.subject, "body": n.body,
                                       "channel": n.channel, "created_at": n.created_at}
                                      for n in g.store.notifications.for_user(g.user.id)])

    @app.delete("/api/me")
    @auth_required
    def erase_me() -> Any:
        """GDPR Art. 17 erasure: personal data is anonymised; shared expense
        rows remain so other members' balances stay correct."""
        g.store.users.delete(g.user.id)
        return "", 204

    @app.get("/api/me/notifications")
    @auth_required
    def notifications() -> Any:
        return jsonify([{"id": n.id, "subject": n.subject, "body": n.body,
                         "channel": n.channel, "created_at": n.created_at}
                        for n in g.store.notifications.for_user(g.user.id)[:50]])

    @app.get("/api/currencies")
    def currencies() -> Any:
        table = getattr(fx_provider, "table", None) or getattr(fx_provider, "last_table", {})
        if not table and isinstance(fx_provider, ExchangeRateApiProvider):
            try:
                table = fx_provider.latest("USD")
            except FXUnavailable:
                table = {}
        return jsonify(sorted(table.keys()) or sorted(DEFAULT_SEED))

    @app.get("/api/trips")
    @auth_required
    def list_trips() -> Any:
        return jsonify([trip_json(t, g.store, full=False) for t in g.trips.list_trips(g.user)])

    @app.post("/api/trips")
    @auth_required
    def create_trip() -> Any:
        d = body()
        trip = g.trips.create_trip(g.user, d["name"], d.get("base_currency", "AUD"),
                                   date.fromisoformat(d["start_date"]),
                                   date.fromisoformat(d["end_date"]), d.get("budget", 0))
        return jsonify(trip_json(trip, g.store)), 201

    @app.get("/api/trips/<trip_id>")
    @auth_required
    def get_trip(trip_id: str) -> Any:
        return jsonify(trip_json(g.trips.get_trip(g.user, trip_id), g.store))

    @app.post("/api/trips/join")
    @auth_required
    def join_trip() -> Any:
        trip = g.trips.join(g.user, body()["code"])
        return jsonify(trip_json(trip, g.store))

    @app.post("/api/trips/<trip_id>/invite")
    @auth_required
    def invite(trip_id: str) -> Any:
        link = g.trips.invite(g.user, trip_id, body().get("email", ""))
        return jsonify(link=link)

    @app.post("/api/trips/<trip_id>/items")
    @auth_required
    def add_item(trip_id: str) -> Any:
        d = body()
        item = g.trips.add_item(g.user, trip_id, int(d["day"]), d["title"],
                                d.get("category", "other"), d.get("start_time"),
                                d.get("notes", ""))
        return jsonify(item_json(item)), 201

    @app.patch("/api/trips/<trip_id>/items/<item_id>")
    @auth_required
    def update_item(trip_id: str, item_id: str) -> Any:
        allowed = {k: v for k, v in body().items()
                   if k in ("title", "notes", "start_time", "category")}
        return jsonify(item_json(g.trips.update_item(g.user, trip_id, item_id, **allowed)))

    @app.delete("/api/trips/<trip_id>/items/<item_id>")
    @auth_required
    def delete_item(trip_id: str, item_id: str) -> Any:
        g.trips.delete_item(g.user, trip_id, item_id)
        return "", 204

    @app.put("/api/trips/<trip_id>/days/<int:day>/order")
    @auth_required
    def reorder(trip_id: str, day: int) -> Any:
        items = g.trips.reorder_day(g.user, trip_id, day, list(body()["item_ids"]))
        return jsonify([item_json(i) for i in items])

    @app.post("/api/expenses")
    @auth_required
    def record_expense() -> Any:
        d = body()
        exp, created = g.trips.record_expense(
            g.user, d["trip_id"], d.get("description", ""), d["amount"], d["currency"],
            d.get("split_type", "equal"), d.get("weights"), d.get("payer_id"),
            bool(d.get("personal", False)), d.get("client_ref"))
        out = expense_json(exp)
        out["fx_source"] = g.fx_chain.last_source
        return jsonify(out), (201 if created else 200)

    @app.delete("/api/trips/<trip_id>/expenses/<expense_id>")
    @auth_required
    def delete_expense(trip_id: str, expense_id: str) -> Any:
        g.trips.delete_expense(g.user, trip_id, expense_id)
        return "", 204

    @app.get("/api/trips/<trip_id>/balance")
    @auth_required
    def balance(trip_id: str) -> Any:
        b = g.trips.balance(g.user, trip_id)
        b["settlements"] = [{"from": f, "to": t, "amount": a} for f, t, a in b["settlements"]]
        return jsonify(b)

    @app.get("/api/coach/trips")
    @auth_required
    def coach_trips() -> Any:
        return jsonify(g.trips.coach_dashboard(g.user, request.args.get("sort", "name"),
                                               request.args.get("health"),
                                               request.args.get("q")))

    @app.get("/api/coach/trips/<trip_id>/report")
    @auth_required
    def coach_report(trip_id: str) -> Any:
        if g.user.role is not Role.COACH:
            raise Forbidden("Coach role required")
        trip = g.trips.coach_trip(g.user, trip_id)
        ccy = request.args.get("currency", "GBP").upper()
        users = {m: u for m in trip.member_ids if (u := g.store.users.get(m))}
        safe = "".join(c for c in trip.name if c.isalnum() or c in "-_") or "trip"
        if request.args.get("format", "csv") == "pdf":
            return Response(to_pdf(trip, users, g.fx, ccy), mimetype="application/pdf",
                            headers={"Content-Disposition":
                                     f'attachment; filename="{safe}-{ccy}.pdf"'})
        return Response(to_csv(trip, users, g.fx, ccy), mimetype="text/csv",
                        headers={"Content-Disposition":
                                 f'attachment; filename="{safe}-{ccy}.csv"'})

    @app.post("/api/admin/badges/<trip_id>")
    @auth_required
    def run_badges(trip_id: str) -> Any:
        g.trips.get_trip(g.user, trip_id)
        n = g.trips.award_badges(trip_id, date.today())
        return jsonify(awarded=n)

    @app.route("/api/<path:_p>", methods=["OPTIONS"])
    def preflight(_p: str) -> Any:
        return "", 204

    from .cli import register_cli
    register_cli(app, session_factory)
    return app
