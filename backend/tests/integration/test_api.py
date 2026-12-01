"""Integration tests: HTTP -> Flask adapter -> services -> SQLAlchemy (SQLite)."""
from decimal import Decimal as D
from typing import Any


class TestPostExpenses:
    def test_records_and_converts_foreign_currency(self, api: Any) -> None:
        a = api.register("Aiko")
        b = api.register("Ben")
        t = api.trip(a)
        api.join(b, t)
        r = api.expense(a, t, description="Sushi dinner", amount="12000", currency="JPY",
                        split_type="percent", weights={a["id"]: 60, b["id"]: 40})
        assert r.status_code == 201
        assert D(r.json["amount_base"]) == D("120.00")      # 12000 JPY * (1.5/150)
        assert {s["user_id"]: D(s["amount"]) for s in r.json["splits"]} == \
            {a["id"]: D("7200"), b["id"]: D("4800")}
        assert sum(D(s["amount_base"]) for s in r.json["splits"]) == D("120.00")
        assert r.json["fx_source"] == "live"

    def test_default_is_equal_split_among_members(self, api: Any) -> None:
        a, b = api.register("A"), api.register("B")
        t = api.trip(a)
        api.join(b, t)
        r = api.expense(a, t, amount="10")
        assert sorted(D(s["amount"]) for s in r.json["splits"]) == [D("5.00"), D("5.00")]

    def test_validation_errors(self, api: Any) -> None:
        a = api.register("A")
        t = api.trip(a)
        assert api.expense(a, t, amount="abc").status_code == 422
        assert api.expense(a, t, amount="-1").status_code == 422
        assert api.expense(a, t, split_type="percent",
                           weights={a["id"]: 50}).status_code == 422
        assert api.expense(a, t, weights={"stranger": 1}).status_code == 422
        r = api.c.post("/api/expenses", headers=a["h"], json={"trip_id": t["id"]})
        assert r.status_code == 400

    def test_non_member_gets_404_not_403(self, api: Any) -> None:
        a, x = api.register("A"), api.register("X")
        t = api.trip(a)
        assert api.expense(x, t).status_code == 404

    def test_requires_auth(self, client: Any) -> None:
        assert client.post("/api/expenses", json={}).status_code == 401
        r = client.post("/api/expenses", json={}, headers={"Authorization": "Bearer bad"})
        assert r.status_code == 401

    def test_duplicate_client_ref_is_idempotent(self, api: Any) -> None:
        a = api.register("A")
        t = api.trip(a)
        first = api.expense(a, t, client_ref="dev1-0001")
        again = api.expense(a, t, client_ref="dev1-0001")
        assert (first.status_code, again.status_code) == (201, 200)
        assert first.json["id"] == again.json["id"]
        trip = api.c.get(f"/api/trips/{t['id']}", headers=a["h"]).json
        assert len(trip["expenses"]) == 1

    def test_delete_rules(self, api: Any) -> None:
        a, b = api.register("A"), api.register("B")
        t = api.trip(a)
        api.join(b, t)
        eid = api.expense(a, t).json["id"]
        url = f"/api/trips/{t['id']}/expenses/{eid}"
        b_eid = api.expense(b, t).json["id"]
        assert api.c.delete(url, headers=b["h"]).status_code == 403
        assert api.c.delete(url, headers=a["h"]).status_code == 204
        assert api.c.delete(f"/api/trips/{t['id']}/expenses/{b_eid}",
                            headers=a["h"]).status_code == 204   # owner may delete
        assert api.c.delete(url, headers=a["h"]).status_code == 404


class TestGetBalance:
    def test_balance_and_settlements(self, api: Any) -> None:
        a, b, c = api.register("A"), api.register("B"), api.register("C")
        t = api.trip(a)
        api.join(b, t)
        api.join(c, t)
        api.expense(a, t, amount="90")
        api.expense(b, t, amount="30", personal=True)
        r = api.c.get(f"/api/trips/{t['id']}/balance", headers=c["h"])
        assert r.status_code == 200
        bal = {k: D(v) for k, v in r.json["balances"].items()}
        assert bal == {a["id"]: D("60.00"), b["id"]: D("-30.00"), c["id"]: D("-30.00")}
        assert D(r.json["total_spent"]) == D("120.00")
        assert {(s["from"], s["to"]) for s in r.json["settlements"]} == \
            {(b["id"], a["id"]), (c["id"], a["id"])}

    def test_balance_hidden_from_outsiders(self, api: Any) -> None:
        a, x = api.register("A"), api.register("X")
        t = api.trip(a)
        assert api.c.get(f"/api/trips/{t['id']}/balance", headers=x["h"]).status_code == 404


class TestCurrencyFallbackCache:
    def test_uses_cached_rate_when_fx_service_down(self, api: Any, fx: Any) -> None:
        a = api.register("A")
        t = api.trip(a)
        assert api.expense(a, t, amount="1500", currency="JPY").json["fx_source"] == "live"
        fx.down = True
        r = api.expense(a, t, amount="3000", currency="JPY")
        assert r.status_code == 201
        assert r.json["fx_source"] == "cache" and D(r.json["amount_base"]) == D("30.00")

    def test_503_when_no_rate_cached(self, api: Any, fx: Any) -> None:
        a = api.register("A")
        t = api.trip(a)
        fx.down = True
        r = api.expense(a, t, amount="10", currency="EUR")
        assert r.status_code == 503
        trip = api.c.get(f"/api/trips/{t['id']}", headers=a["h"]).json
        assert trip["expenses"] == []        # failed request rolled back


class TestItinerary:
    def test_crud_and_drag_drop_across_days(self, api: Any) -> None:
        a = api.register("A")
        t = api.trip(a)
        base = f"/api/trips/{t['id']}"
        ids = [api.c.post(f"{base}/items", headers=a["h"],
                          json={"day": 1, "title": f"Stop {i}", "category": "attraction"}
                          ).json["id"] for i in range(3)]
        d2 = api.c.post(f"{base}/items", headers=a["h"], json={"day": 2, "title": "Train",
                                                               "category": "transport"}).json
        # Move "Train" from day 2 to the top of day 1, then reverse the rest
        r = api.c.put(f"{base}/days/1/order", headers=a["h"],
                      json={"item_ids": [d2["id"], ids[2], ids[1], ids[0]]})
        assert [i["title"] for i in r.json] == ["Train", "Stop 2", "Stop 1", "Stop 0"]
        assert [i["position"] for i in r.json] == [0, 1, 2, 3]
        r = api.c.patch(f"{base}/items/{ids[0]}", headers=a["h"],
                        json={"title": "Senso-ji", "start_time": "09:00", "owner_id": "hax"})
        assert r.json["title"] == "Senso-ji" and r.json["start_time"] == "09:00"
        assert api.c.delete(f"{base}/items/{ids[1]}", headers=a["h"]).status_code == 204
        assert len(api.c.get(base, headers=a["h"]).json["items"]) == 3

    def test_item_validation(self, api: Any) -> None:
        a = api.register("A")
        t = api.trip(a)
        base = f"/api/trips/{t['id']}"
        assert api.c.post(f"{base}/items", headers=a["h"],
                          json={"day": 99, "title": "x"}).status_code == 422
        assert api.c.post(f"{base}/items", headers=a["h"],
                          json={"day": 1, "title": "x", "category": "spa"}).status_code == 422
        assert api.c.put(f"{base}/days/1/order", headers=a["h"],
                         json={"item_ids": ["nope"]}).status_code == 422
        assert api.c.delete(f"{base}/items/nope", headers=a["h"]).status_code == 404


class TestAuthAndSecurity:
    def test_register_login_and_duplicate(self, client: Any, api: Any) -> None:
        api.register("A")
        r = client.post("/api/auth/login", json={"email": "A@example.com ",
                                                 "password": "correct-horse-1"})
        assert r.status_code == 200 and r.json["token"]
        assert client.post("/api/auth/register", json={
            "email": "a@example.com", "password": "correct-horse-1"}).status_code == 422

    def test_same_error_for_unknown_user_and_bad_password(self, client: Any, api: Any) -> None:
        api.register("A")
        r1 = client.post("/api/auth/login", json={"email": "a@example.com", "password": "nope"})
        r2 = client.post("/api/auth/login", json={"email": "z@example.com", "password": "nope"})
        assert r1.status_code == r2.status_code == 403 and r1.json == r2.json

    def test_weak_password_and_bad_role(self, client: Any) -> None:
        assert client.post("/api/auth/register", json={
            "email": "a@b.co", "password": "short"}).status_code == 422
        assert client.post("/api/auth/register", json={
            "email": "a@b.co", "password": "long-enough-1", "role": "admin"}).status_code == 422

    def test_login_rate_limited(self, client: Any) -> None:
        codes = [client.post("/api/auth/login", json={"email": "x@y.z", "password": "p"}
                             ).status_code for _ in range(11)]
        assert codes[-1] == 429

    def test_security_headers(self, client: Any) -> None:
        r = client.get("/api/health")
        assert r.headers["X-Content-Type-Options"] == "nosniff"
        assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]

    def test_non_json_body(self, api: Any) -> None:
        a = api.register("A")
        r = api.c.post("/api/trips", headers=a["h"], data="x")
        assert r.status_code == 422


class TestGdpr:
    def test_export_then_erase(self, api: Any) -> None:
        a, b = api.register("A"), api.register("B")
        t = api.trip(a)
        api.join(b, t)
        api.expense(a, t, amount="10")
        data = api.c.get("/api/me/export", headers=b["h"]).json
        assert data["user"]["email"] == "b@example.com" and len(data["trips"]) == 1
        assert api.c.delete("/api/me", headers=b["h"]).status_code == 204
        assert api.c.get("/api/me", headers=b["h"]).status_code == 401
        members = api.c.get(f"/api/trips/{t['id']}", headers=a["h"]).json["members"]
        assert "Deleted user" in [m["display_name"] for m in members]
        bal = api.c.get(f"/api/trips/{t['id']}/balance", headers=a["h"]).json
        assert sum(D(v) for v in bal["balances"].values()) == 0


class TestNotificationsInvitesBadges:
    def test_invite_join_and_expense_notify(self, api: Any, outbox: Any) -> None:
        a, b = api.register("A"), api.register("B")
        t = api.trip(a)
        r = api.c.post(f"/api/trips/{t['id']}/invite", headers=a["h"],
                       json={"email": "b@example.com"})
        assert r.json["link"].endswith(f"/join/{t['invite_code']}")
        assert outbox[0].outbox[-1][0] == "b@example.com"
        api.join(b, t)
        api.expense(b, t, description="Ramen")
        notes = api.c.get("/api/me/notifications", headers=a["h"]).json
        assert any("Ramen" in n["body"] for n in notes)
        assert api.c.post("/api/trips/join", headers=b["h"],
                          json={"code": "nope"}).status_code == 404

    def test_badges_awarded_once(self, api: Any) -> None:
        a = api.register("A")
        r = api.c.post("/api/trips", headers=a["h"], json={
            "name": "Past", "start_date": "2020-01-01", "end_date": "2020-01-02",
            "budget": 100})
        tid = r.json["id"]
        api.expense(a, r.json, amount="50")
        assert api.c.post(f"/api/admin/badges/{tid}", headers=a["h"]).json["awarded"] == 1
        assert api.c.post(f"/api/admin/badges/{tid}", headers=a["h"]).json["awarded"] == 0
        assert api.c.get("/api/me", headers=a["h"]).json["badges"][0]["code"] == "BUDGET_HERO"


class TestCoachDashboard:
    def test_filter_sort_and_role_guard(self, api: Any) -> None:
        a = api.register("A")
        coach = api.register("Coach", role="coach")
        t1 = api.trip(a, name="Tokyo 2025", budget=100)
        t2 = api.trip(a, name="Bali", budget=1000)
        for t in (t1, t2):
            api.join(coach, t)
        api.expense(a, t1, amount="95")
        rows = api.c.get("/api/coach/trips?sort=-used", headers=coach["h"]).json
        assert [r["name"] for r in rows] == ["Tokyo 2025", "Bali"]
        assert rows[0]["health"] == "warning" and rows[0]["used_pct"] == "95.0"
        rows = api.c.get("/api/coach/trips?health=healthy", headers=coach["h"]).json
        assert [r["name"] for r in rows] == ["Bali"]
        assert api.c.get("/api/coach/trips?q=tok", headers=coach["h"]).json[0]["name"] == \
            "Tokyo 2025"
        assert api.c.get("/api/coach/trips", headers=a["h"]).status_code == 403
        # coach is not a member, so cannot add expenses
        assert api.expense(coach, t1).status_code == 404

    def test_pdf_report(self, api: Any) -> None:
        a, coach = api.register("A"), api.register("Coach", role="coach")
        t = api.trip(a)
        api.join(coach, t)
        api.expense(a, t, amount="12000", currency="JPY", description="Sushi")
        r = api.c.get(f"/api/coach/trips/{t['id']}/report?format=pdf&currency=GBP",
                      headers=coach["h"])
        assert r.status_code == 200 and r.data[:4] == b"%PDF"
        assert api.c.get(f"/api/coach/trips/{t['id']}/report",
                         headers=a["h"]).status_code == 403


def test_currencies_and_cli_seed(app: Any, client: Any, tmp_path: Any) -> None:
    assert "JPY" in client.get("/api/currencies").json
    f = tmp_path / "rates.json"
    f.write_text('{"AUD": 1.5, "GBP": 0.8, "XYZ": 0}')
    result = app.test_cli_runner().invoke(args=["fx-seed", "--file", str(f)])
    assert "Seeded 4 rates against USD" in result.output
    result = app.test_cli_runner().invoke(args=["fx-seed"])
    assert result.exit_code != 0 and "FX_API_KEY" in result.output
