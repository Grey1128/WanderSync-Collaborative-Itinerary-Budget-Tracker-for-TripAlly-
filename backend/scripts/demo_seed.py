"""Create demo accounts and a pre-planned "Tokyo 2025" trip for rehearsal.

Usage: python scripts/demo_seed.py http://localhost:8000
Accounts (password: demo-password-1): aiko@demo.test, ben@demo.test,
coach@demo.test. The live demo then adds the sushi dinner itself.
"""
from __future__ import annotations

import sys

import requests

PW = "demo-password-1"


def account(base: str, email: str, name: str, role: str = "traveller") -> requests.Session:
    s = requests.Session()
    r = s.post(f"{base}/api/auth/register", json={"email": email, "password": PW,
                                                  "display_name": name, "role": role})
    if r.status_code == 422:      # already exists
        r = s.post(f"{base}/api/auth/login", json={"email": email, "password": PW})
    r.raise_for_status()
    s.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return s


def main(base: str) -> None:
    aiko = account(base, "aiko@demo.test", "Aiko")
    ben = account(base, "ben@demo.test", "Ben")
    coach = account(base, "coach@demo.test", "Ms Tan", "coach")
    trip = aiko.post(f"{base}/api/trips", json={
        "name": "Tokyo 2025", "base_currency": "AUD", "start_date": "2025-12-10",
        "end_date": "2025-12-13", "budget": 2500}).json()
    plan = [(1, "15:40", "Narita Express to Shinjuku", "transport"),
            (1, "18:00", "Check in, Hotel Gracery", "accommodation"),
            (2, "09:00", "Senso-ji, Asakusa", "attraction"),
            (2, "12:30", "Tsukiji outer market", "food"),
            (2, "16:00", "teamLab Planets", "attraction"),
            (3, "10:00", "Meiji Jingu", "attraction"),
            (3, "14:00", "Shibuya crossing and Hachiko", "attraction"),
            (4, "11:00", "Train to Narita", "transport")]
    for day, time, title, cat in plan:
        aiko.post(f"{base}/api/trips/{trip['id']}/items",
                  json={"day": day, "start_time": time, "title": title, "category": cat})
    ben.post(f"{base}/api/trips/join", json={"code": trip["invite_code"]}).raise_for_status()
    coach.post(f"{base}/api/trips/join", json={"code": trip["invite_code"]}).raise_for_status()
    ben.post(f"{base}/api/expenses", json={"trip_id": trip["id"], "description": "Hotel deposit",
                                           "amount": "640", "currency": "AUD"})
    aiko.post(f"{base}/api/expenses", json={"trip_id": trip["id"], "description": "Suica top-up",
                                            "amount": "4000", "currency": "JPY"})
    print(f"Seeded trip {trip['id']} (invite code {trip['invite_code']})")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000")
