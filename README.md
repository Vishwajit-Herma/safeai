# SafeAI Ops — Morning Service Triage Dashboard

A Django + React operations dashboard built for a 10-minute morning check across 8 services and 30 days of usage data (`data/service-usage.json`).

## Run in One Command

Using `uv` (no virtualenv setup required):

```bash
uv run --no-project --with django python manage.py runserver
```

Or with standard Python/pip:

```bash
pip install -r requirements.txt && python manage.py runserver
```

Then open **http://127.0.0.1:8000/**.

## Run Tests

```bash
uv run --no-project --with django python manage.py test
```

## What It Shows

- **Auto-detected Alerts**: Compares the most recent 7 days against the prior baseline to surface degrading services automatically (e.g. `search` error rate jumping and p95 latency climbing past 1,300 ms, plus `reports` chronic high baseline latency).
- **3 Decision-Making KPIs**:
  1. **Weighted Error Rate (%)** & total errors across requests
  2. **Average p95 Latency (ms)** (excluding `null` samples)
  3. **Total Spend ($)** & **Cost per 1M Requests**
- **Filters**: Filter by service (dropdown or clicking a service row), date range (`from` / `to`), and text search (`service`, `region`, or `date`).

## Data Rough Edges Handled (`usage/data_loader.py`)

1. **Exact duplicate row**: `2026-10-12` `payments-api` appeared twice identically — deduplicated.
2. **Case-variant collision**: `2026-10-19` had `"Payments-API"` (`588,035` requests, `46 ms` p95) alongside `payments-api` (`95,398` requests) while `web-gateway` was missing on that date. Normalized service names and quarantined the colliding row so `payments-api` totals aren't corrupted.
3. **Null `p95_ms`**: `2026-10-05` (`media-resize`) and `2026-10-15` (`auth-api`) had `null` latency — excluded from latency averages rather than coerced to `0`.
4. **Negative `cost_usd`**: `2026-10-09` (`search`) had `-130.28` — excluded from spend totals and flagged in the Data Quality Audit.
5. **Out-of-order dates**: Sorted all cleaned records chronologically by `(date, service)` before trend/alert computation.

## `frty2` Inspiration Note

Inspired by **Assure's inspections** and **WAWM's shared inbox**, the top "Needs Attention" cards include an **Acknowledge / Reopen** triage control (persisted in `localStorage`) alongside an **Inspect** quick-filter button so a 10-minute morning check turns into clear, tracked follow-ups.

## One Thing I'd Change With More Time

Persist alert acknowledgments, owner assignments, and inspection notes in a Django database model (`SQLite`/`Postgres`) instead of `localStorage` so the triage state is shared across the whole ops team, and add a dedicated `Vite + TypeScript` build pipeline if the frontend grows beyond a single triage screen.
