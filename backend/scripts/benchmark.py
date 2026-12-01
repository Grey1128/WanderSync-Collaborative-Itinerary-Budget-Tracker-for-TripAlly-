"""Measure p95 latency of the two hottest endpoints against a running server.

Usage: python scripts/benchmark.py http://localhost:8000 500
"""
from __future__ import annotations

import statistics
import sys
import time
import uuid

import requests


def p95(samples: list[float]) -> float:
    return statistics.quantiles(samples, n=100)[94]


def main(base: str, n: int) -> None:
    s = requests.Session()
    email = f"bench-{uuid.uuid4().hex[:8]}@example.com"
    tok = s.post(f"{base}/api/auth/register", json={
        "email": email, "password": "benchmark-pass", "display_name": "Bench"}).json()["token"]
    s.headers["Authorization"] = f"Bearer {tok}"
    trip = s.post(f"{base}/api/trips", json={
        "name": "Bench", "base_currency": "AUD", "start_date": "2026-01-01",
        "end_date": "2026-01-10", "budget": 5000}).json()
    results: dict[str, list[float]] = {"POST /api/expenses": [], "GET balance": []}
    for i in range(n):
        t0 = time.perf_counter()
        r = s.post(f"{base}/api/expenses", json={
            "trip_id": trip["id"], "description": f"e{i}", "amount": "1200",
            "currency": "JPY"})
        results["POST /api/expenses"].append((time.perf_counter() - t0) * 1000)
        assert r.status_code == 201, r.text
        t0 = time.perf_counter()
        r = s.get(f"{base}/api/trips/{trip['id']}/balance")
        results["GET balance"].append((time.perf_counter() - t0) * 1000)
        assert r.status_code == 200
    for name, xs in results.items():
        print(f"{name:22s} n={len(xs)}  median={statistics.median(xs):6.1f} ms  "
              f"p95={p95(xs):6.1f} ms  max={max(xs):6.1f} ms")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000",
         int(sys.argv[2]) if len(sys.argv) > 2 else 300)
