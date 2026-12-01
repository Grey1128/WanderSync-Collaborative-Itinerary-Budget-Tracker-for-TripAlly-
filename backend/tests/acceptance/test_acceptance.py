"""Acceptance tests: user-level scenarios from the brief, driven through
the public HTTP API exactly as a client would."""
import csv
import io
import uuid
from decimal import Decimal as D
from typing import Any


class OfflineQueue:
    """Python mirror of the PWA's offline queue (frontend/src/offlineQueue.js):
    expenses get a client_ref when created; while offline they are queued;
    on reconnect they are replayed in order and removed only on 2xx."""

    def __init__(self, api: Any, user: dict[str, Any]) -> None:
        self.api, self.user = api, user
        self.online = True
        self.pending: list[dict[str, Any]] = []

    def add(self, **expense: Any) -> str:
        expense["client_ref"] = f"{self.user['id'][:6]}-{uuid.uuid4().hex[:12]}"
        self.pending.append(expense)
        if self.online:
            self.flush()
        return str(expense["client_ref"])

    def flush(self) -> int:
        synced = 0
        while self.pending and self.online:
            r = self.api.c.post("/api/expenses", headers=self.user["h"], json=self.pending[0])
            if r.status_code not in (200, 201):
                break
            self.pending.pop(0)
            synced += 1
        return synced


def test_offline_expense_queued_then_synced_on_reconnect(api: Any) -> None:
    a, b = api.register("Aiko"), api.register("Ben")
    t = api.trip(a)
    api.join(b, t)
    q = OfflineQueue(api, a)
    q.online = False
    q.add(trip_id=t["id"], description="Metro", amount="600", currency="JPY")
    q.add(trip_id=t["id"], description="Onigiri", amount="400", currency="JPY")
    # Nothing has reached the server yet
    assert api.c.get(f"/api/trips/{t['id']}", headers=a["h"]).json["expenses"] == []
    assert len(q.pending) == 2

    q.online = True
    assert q.flush() == 2 and q.pending == []
    trip = api.c.get(f"/api/trips/{t['id']}", headers=b["h"]).json
    assert [e["description"] for e in trip["expenses"]] == ["Metro", "Onigiri"]
    bal = api.c.get(f"/api/trips/{t['id']}/balance", headers=b["h"]).json["balances"]
    assert D(bal[b["id"]]) == D("-5.00")        # 1000 JPY = 10 AUD, half each


def test_resync_after_lost_response_does_not_duplicate(api: Any) -> None:
    """Request reached the server but the reply was lost: client retries."""
    a = api.register("Aiko")
    t = api.trip(a)
    payload = {"trip_id": t["id"], "description": "Taxi", "amount": "2000",
               "currency": "JPY", "client_ref": "dev-lost-reply"}
    api.c.post("/api/expenses", headers=a["h"], json=payload)
    q = OfflineQueue(api, a)
    q.pending.append(payload)
    assert q.flush() == 1
    assert len(api.c.get(f"/api/trips/{t['id']}", headers=a["h"]).json["expenses"]) == 1


def test_coach_exports_csv_with_gbp_totals(api: Any) -> None:
    a, b = api.register("Aiko"), api.register("Ben")
    coach = api.register("Ms Tan", role="coach")
    t = api.trip(a)
    api.join(b, t)
    api.join(coach, t)
    api.expense(a, t, description="Sushi dinner", amount="12000", currency="JPY",
                split_type="shares", weights={a["id"]: 2, b["id"]: 1})
    api.expense(b, t, description="Hotel", amount="300", currency="AUD")

    r = api.c.get(f"/api/coach/trips/{t['id']}/report?format=csv&currency=GBP",
                  headers=coach["h"])
    assert r.status_code == 200 and r.mimetype == "text/csv"
    assert "Tokyo2025-GBP.csv" in r.headers["Content-Disposition"]
    text = r.data.decode()
    assert "Reporting currency: GBP" in text
    rows = list(csv.reader(io.StringIO(text)))
    header = next(row for row in rows if row and row[0] == "date")
    assert header[-1] == "amount_GBP"
    lines = {row[1]: D(row[-1]) for row in rows if len(row) == 7 and row[0] not in
             ("date", "TOTAL")}
    # AUD->GBP = 0.8/1.5. Sushi: 120 AUD -> 64.00 GBP. Hotel: 300 AUD -> 160.00 GBP
    assert lines == {"Sushi dinner": D("64.00"), "Hotel": D("160.00")}
    total = next(row for row in rows if row and row[0] == "TOTAL")
    assert D(total[-1]) == D("224.00")
    summary = {row[0]: row for row in rows if row and row[0] in ("Aiko", "Ben")}
    # Own spend: Aiko 2/3 of 64 + half of 160 = 42.67 + 80; Ben 21.33 + 80
    assert D(summary["Aiko"][2]) == D("122.67")
    assert D(summary["Ben"][2]) == D("101.33")
    assert D(summary["Aiko"][2]) + D(summary["Ben"][2]) == D("224.00")


def test_demo_script_tokyo_2025(api: Any) -> None:
    """The 10-minute demo from the brief, end to end."""
    aiko = api.register("Aiko")
    ben = api.register("Ben")
    coach = api.register("Coach", role="coach")
    trip = api.trip(aiko, "Tokyo 2025")
    link = api.c.post(f"/api/trips/{trip['id']}/invite", headers=aiko["h"],
                      json={"email": "ben@example.com"}).json["link"]
    api.c.post("/api/trips/join", headers=ben["h"], json={"code": link.rsplit("/", 1)[1]})
    api.c.post("/api/trips/join", headers=coach["h"], json={"code": trip["invite_code"]})
    r = api.expense(aiko, trip, description="Sushi dinner", amount="12000", currency="JPY",
                    split_type="exact", weights={aiko["id"]: 7000, ben["id"]: 5000})
    assert r.status_code == 201
    bal = api.c.get(f"/api/trips/{trip['id']}/balance", headers=ben["h"]).json
    assert D(bal["balances"][ben["id"]]) == D("-50.00")
    pdf = api.c.get(f"/api/coach/trips/{trip['id']}/report?format=pdf&currency=GBP",
                    headers=coach["h"])
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")
