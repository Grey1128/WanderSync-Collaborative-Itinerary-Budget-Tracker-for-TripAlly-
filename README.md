# WanderSync

Collaborative itinerary and budget tracker for TripAlly (MCS504 group project).
Python 3.11 · Flask · SQLAlchemy 2 · PostgreSQL 15 · React-Vite PWA · PyQt6.

```
backend/     Flask API, hexagonal: domain/ ports/ application/ adapters/
frontend/    React-Vite PWA with offline expense queue
desktop/     Lean PyQt6 client using the same REST API
docs/uml/    Use-case, class, sequence and architecture diagrams (sources + PNG)
.github/     CI: flake8, mypy, pytest (SQLite + PostgreSQL 15), coverage gate, Docker push
```

## Run locally (no Docker)

```bash
# 1. API (SQLite by default; set DATABASE_URL for PostgreSQL)
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
export SECRET_KEY=$(python -c "import secrets; print(secrets.token_hex(32))")
flask --app wandersync.wsgi run --port 8000

# 2. Optional: demo accounts + a planned "Tokyo 2025" trip
python scripts/demo_seed.py http://localhost:8000
#    aiko@demo.test / ben@demo.test / coach@demo.test, password demo-password-1

# 3. PWA (proxies /api to :8000)
cd ../frontend && npm install && npm run dev        # http://localhost:5173

# 4. Desktop client
cd ../desktop && pip install PyQt6 requests && python wandersync_desktop.py
```

Without `FX_API_KEY` the API uses fixed indicative rates (see `DEFAULT_SEED` in
`backend/wandersync/adapters/web/app.py`). With a key from exchangerate-api.com
it uses live rates, caches them for an hour, and falls back to the last stored
rate if the service is down. Seed the rate cache offline with:

```bash
flask --app wandersync.wsgi fx-seed --file rates.json   # {"AUD": 1.52, "JPY": 150, ...} vs USD
flask --app wandersync.wsgi fx-seed --only AUD,GBP,JPY  # live, needs FX_API_KEY
```

## Run with Docker

```bash
cp .env.example .env    # set SECRET_KEY and POSTGRES_PASSWORD
docker compose up --build    # PWA on http://localhost:8080
```

> The Dockerfiles and compose file were written for this project but **were not
> built** in the development sandbox (Docker Hub was unreachable there). Build
> them once before the demo; the CI `docker` job also builds both images.

## Tests

```bash
cd backend
pytest --cov=wandersync                       # 71 tests, SQLite in-memory
TEST_DATABASE_URL=postgresql+psycopg://user:pw@localhost/wandersync_test \
  pytest tests/integration tests/acceptance   # same suites on PostgreSQL
flake8 wandersync tests && mypy wandersync
python scripts/benchmark.py http://localhost:8000 500   # p95 latency
cd ../frontend && npm test                    # offline queue (node --test)
```

Measured in development: 97% line coverage; p95 of 88 ms (POST /api/expenses)
and 48 ms (GET balance) over 500 requests on gunicorn (2 workers) + PostgreSQL 16,
single client on one machine.

## API summary

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/auth/register`, `/api/auth/login` | Account, JWT |
| GET/DELETE | `/api/me`, `/api/me/export` | Profile, badges, GDPR export/erasure |
| GET/POST | `/api/trips` | List / create trips |
| POST | `/api/trips/join`, `/api/trips/{id}/invite` | Join by code, invite by email |
| POST/PATCH/DELETE | `/api/trips/{id}/items[/{item}]` | Itinerary items |
| PUT | `/api/trips/{id}/days/{day}/order` | Drag-and-drop reorder |
| POST | `/api/expenses` | Record expense (idempotent on `client_ref`) |
| GET | `/api/trips/{id}/balance` | Live balances and settlements |
| GET | `/api/coach/trips?sort=&health=&q=` | Coach dashboard |
| GET | `/api/coach/trips/{id}/report?format=csv\|pdf&currency=GBP` | Budget report |

## Demo script (10 minutes)

1. Aiko creates **Tokyo 2025** (base AUD, budget A$2,500); add 2–3 stops, drag one to another day.
2. People tab: copy the invite link; Ben opens it in a second browser and joins.
3. Aiko adds **Sushi dinner ¥12,000**, split by amounts ¥7,000 / ¥5,000. Balances update.
4. Toggle DevTools "Offline", add an expense, show the "waiting to sync" pill, go online.
5. Coach (Ms Tan) joins with the same link, filters the dashboard, exports the PDF in GBP.
6. Show the architecture slide and the coverage report.
