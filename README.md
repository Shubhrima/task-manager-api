![CI](https://github.com/shubhrima/task-manager-api/actions/workflows/ci.yml/badge.svg)

# Task Manager API: an observability-first REST service

![CI](https://github.com/shubhrima/task-manager-api/actions/workflows/ci.yml/badge.svg)

A small task-manager REST API (FastAPI, PostgreSQL, JWT auth) built to show what **observability** looks like in practice: Prometheus metrics, OpenTelemetry traces, and a Grafana dashboard, all started with one command. The project also includes a real load-test investigation: I used the metrics and traces to find a slow query, fixed it with an index, and measured the result.

The API is deliberately small. The observability layer is the point.

![Grafana dashboard](docs/images/grafana-dashboard.png)

## Contents

- [Quick start](#quick-start)
- [Architecture](#architecture)
- [API endpoints](#api-endpoints)
- [Observability](#observability)
- [Load test: finding and fixing a bottleneck](#load-test-finding-and-fixing-a-bottleneck)
- [Running the tests](#running-the-tests)
- [Project structure](#project-structure)
- [Known issues and lessons learned](#known-issues-and-lessons-learned)
- [What I would do next](#what-i-would-do-next)

## Quick start

Requirements: Docker Desktop (with Compose v2). Nothing else is needed.

```bash
git clone https://github.com/shubhrima/task-manager-api.git
cd task-manager-api
docker compose up --build
```

Then open:

| Service | URL | Notes |
|---|---|---|
| API docs (Swagger) | http://127.0.0.1:8000/docs | Register, click **Authorize**, try the endpoints |
| Metrics (raw) | http://127.0.0.1:8000/metrics | Prometheus text format |
| Prometheus | http://127.0.0.1:9091 | Mapped to 9091 on the host (9090 inside the network) |
| Grafana | http://127.0.0.1:3000 | Login `admin` / `admin` (local demo only). Dashboard: **Task API** |
| Jaeger | http://127.0.0.1:16686 | Pick service `task-api` |

The Grafana datasource and dashboard are **provisioned from files** in `grafana/`, so the dashboard is there on first start with no clicking.

Stop everything with `docker compose down`. Add `-v` to also delete the database volume.

### Configuration

Settings come from environment variables, with local defaults:

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `postgresql+psycopg://postgres:postgres@db:5432/taskdb` (in Compose) | Database connection |
| `SECRET_KEY` | `dev-only-change-me` | JWT signing key. **Use 32+ random bytes in any real deployment** |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://otel-collector:4318` (in Compose) | Tracing is off when this is unset |

Create a `.env` file next to `docker-compose.yaml` to override `SECRET_KEY`. It is git-ignored.

## Architecture

```mermaid
flowchart LR
    client([Client / k6]) -->|HTTP| api[FastAPI API]
    api -->|SQL| db[(PostgreSQL)]
    api -->|OTLP/HTTP traces| otel[OpenTelemetry Collector]
    otel -->|OTLP/gRPC| jaeger[Jaeger UI]
    prom[Prometheus] -->|scrape /metrics every 5s| api
    grafana[Grafana] -->|PromQL| prom
```

- **Metrics are pulled:** Prometheus scrapes `/metrics` from the API.
- **Traces are pushed:** the API sends spans to an OpenTelemetry Collector, which forwards them to Jaeger. The app only knows one address, so the trace backend can change without touching application code.
- **Everything runs on one Compose network**, and services reach each other by service name (`db`, `api`, `prometheus`, and so on).

## API endpoints

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/auth/register` | no | Create a user (201, or 409 if the username is taken) |
| POST | `/auth/login` | no | Exchange credentials for a JWT (OAuth2 password form) |
| POST | `/tasks` | yes | Create a task |
| GET | `/tasks?skip=0&limit=50` | yes | List your tasks (paginated, `limit` max 100) |
| GET | `/tasks/{id}` | yes | Get one task |
| PATCH | `/tasks/{id}` | yes | Partially update a task |
| DELETE | `/tasks/{id}` | yes | Delete a task (204) |
| GET | `/health` | no | Liveness check |
| GET | `/metrics` | no | Prometheus metrics (hidden from Swagger) |

Design notes:

- Passwords are hashed with **bcrypt**. Tokens are signed **JWTs** with an expiry.
- Every task query is scoped to the logged-in user. Requesting another user's task returns **404, not 403**, so task IDs cannot be probed.
- Login returns the same error for a wrong username and a wrong password.
- Request bodies are validated with Pydantic, and invalid input returns 422.

## Observability

### Metrics (Prometheus)

Implemented in `app/metrics.py` as a single middleware, so no endpoint needs instrumenting by hand.

| Metric | Type | Labels |
|---|---|---|
| `http_requests_total` | Counter | method, path, status |
| `http_errors_total` | Counter | method, path (5xx only) |
| `http_request_duration_seconds` | Histogram | method, path |
| `http_requests_in_progress` | Gauge | none |

Two deliberate choices:

- **The `path` label is the route template** (`/tasks/{task_id}`), not the real URL. A label per task ID would create unbounded time series (the cardinality problem). Unknown URLs are recorded as `unmatched`.
- **A histogram, not an average,** so tail latency (p95) can be computed. An average hides slow requests.

Dashboard panels (`grafana/dashboards/task-api.json`):

```promql
# Request rate
sum(rate(http_requests_total[1m]))

# p95 latency
histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket[1m])))

# Error rate (5xx)
(sum(rate(http_errors_total[1m])) or vector(0)) / sum(rate(http_requests_total[1m]))

# p95 latency by endpoint
histogram_quantile(0.95, sum by (le, path) (rate(http_request_duration_seconds_bucket[1m])))
```

![Prometheus targets](docs/images/prometheus-targets.png)

### Traces (OpenTelemetry and Jaeger)

`app/tracing.py` auto-instruments FastAPI and SQLAlchemy. One `GET /tasks` request appears as a timeline: the HTTP handler, the database connection, the user lookup, and the task query. `/metrics` and `/health` are excluded so Prometheus scrapes do not flood Jaeger.

![Jaeger trace of GET /tasks](docs/images/jaeger-trace.png)

On a quiet system this request takes about 8 ms, of which roughly 2.4 ms is database work: a connection checkout, the auth user lookup, and the task listing query.

## Load test: finding and fixing a bottleneck

**Setup:** 500,000 tasks spread across 1,000 users (about 500 each), seeded with `scripts/seed.sql`. Load generated with [k6](https://k6.io) (`loadtest/tasks_list.js`): 10 virtual users, 60 seconds, each calling `GET /tasks?limit=50` as a logged-in user. Login happens once in `setup()` so that bcrypt does not dominate the measurement. Everything ran on one Windows machine under Docker Desktop, with a single Uvicorn worker.

### 1. Find it with the dashboards

During the load test, the **p95 latency by endpoint** panel showed `/tasks` as the slow endpoint while the others stayed near zero. Metrics answer *which endpoint is slow*.

### 2. Find the cause

Postgres does not index foreign keys automatically, so `tasks.owner_id` had no index. `EXPLAIN (ANALYZE, BUFFERS)` on the listing query showed it walking the primary key and discarding 50,000 rows to find 50:

![EXPLAIN before](docs/images/explain-before.png)

### 3. Fix it

```sql
CREATE INDEX ix_tasks_owner_id_id ON tasks (owner_id, id);
```

The index is on `(owner_id, id)` rather than just `owner_id`. The query is `WHERE owner_id = X ORDER BY id LIMIT 50`, so the composite index returns a user's rows already sorted. Postgres reads 50 index entries and stops, with no sort step. The same index is declared in `app/models.py`, so a fresh database gets it.

![EXPLAIN after](docs/images/explain-after.png)

### Results

**Query level (controlled: same session, warm cache, `owner_id = 1`):**

| | Before | After |
|---|---|---|
| Execution time | 5.3 ms | 0.1 ms |
| Buffers (pages) touched | 646 | 53 |
| Rows read and discarded by the filter | 50,000 | 0 |
| Plan | `tasks_pkey` scan + filter | Index scan on `(owner_id, id)` |

Execution time varies between runs (a separate earlier run of the "before" query measured 10.5 ms), so the page counts are the more stable comparison.

**End to end (k6, 10 VUs, 60 s):**

| | Before index | After index |
|---|---|---|
| Requests/sec | 74 (single run) | **126** (median of 3: 121, 126, 126) |
| p95 latency | 297 ms (single run) | **121 ms** (median of 3: 119 to 123 ms) |
| Failed requests | 0% | 0% |

![k6 before](docs/images/k6-before.png)
![k6 after](docs/images/k6-after.png)

**How much to trust the end-to-end numbers:** the "before" figure is a single run, taken on a different day and without SQL tracing enabled. On this machine, repeat runs varied noticeably (a later run on the same setup gave 88 req/s and p95 232 ms), so treat the end-to-end improvement as **indicative, not precise**. The three "after" runs agree to within about 4%. The query-level numbers are the controlled evidence.

### 4. What remains

After the fix, the query takes about 0.1 ms, but a request still takes about 80 ms on average under load. The database is no longer the bottleneck. The remaining time is application-level: JWT decoding, the per-request user lookup, serialising 50 rows, tracing and metrics overhead, and a single Uvicorn worker. That is where I would look next.

### Reproduce it

```bash
# 1. Start the stack and register the load-test user
docker compose up -d
curl -X POST http://127.0.0.1:8000/auth/register \
  -H "Content-Type: application/json" \
  -d '{"username":"loadtest","password":"password123"}'

# 2. Seed data (register the user first so they get tasks too)
docker compose exec -T db psql -U postgres -d taskdb < scripts/seed.sql

# 3. Optional: remove the index to reproduce the "before" state
docker compose exec db psql -U postgres -d taskdb -c "DROP INDEX IF EXISTS ix_tasks_owner_id_id;"

# 4. Run the load test, and watch Grafana while it runs
k6 run loadtest/tasks_list.js

# 5. Inspect the plan
docker compose exec db psql -P pager=off -U postgres -d taskdb \
  -c "EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM tasks WHERE owner_id = 1 ORDER BY id LIMIT 50;"

# 6. Recreate the index and run k6 again
docker compose exec db psql -U postgres -d taskdb \
  -c "CREATE INDEX ix_tasks_owner_id_id ON tasks (owner_id, id);"
docker compose exec db psql -U postgres -d taskdb -c "ANALYZE tasks;"
k6 run loadtest/tasks_list.js
```

On Windows cmd, put each command on one line and use `^` for line continuation, or escape the JSON quotes as `"{\"username\":\"loadtest\",\"password\":\"password123\"}"`.

## Running the tests

The tests use an in-memory SQLite database and keep tracing off, so no Docker or database is needed:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows cmd: .venv\Scripts\activate.bat
pip install -r requirements.txt
python -m pytest -v
```

They cover registration and login, duplicate and invalid input, auth enforcement, task CRUD, data isolation between users, and the `/metrics` endpoint. GitHub Actions runs them on every push (`.github/workflows/ci.yml`).

## Project structure

```
task-manager-api/
├── app/
│   ├── main.py          # app setup, middleware, routes
│   ├── config.py        # settings from environment variables
│   ├── database.py      # engine, session, get_db dependency
│   ├── models.py        # SQLAlchemy models (User, Task, index)
│   ├── schemas.py       # Pydantic request/response models
│   ├── security.py      # bcrypt hashing, JWT creation
│   ├── deps.py          # get_current_user dependency
│   ├── metrics.py       # Prometheus metrics middleware
│   ├── tracing.py       # OpenTelemetry setup
│   └── routers/         # auth.py, tasks.py
├── tests/               # pytest suite
├── grafana/
│   ├── provisioning/    # datasource and dashboard providers
│   └── dashboards/      # task-api.json
├── loadtest/            # k6 script
├── scripts/seed.sql     # 500k-row seed data
├── docs/images/         # screenshots used in this README
├── prometheus.yml
├── otel-collector-config.yaml
├── docker-compose.yaml
└── Dockerfile
```

## Known issues and lessons learned

- **An unpinned dependency silently disabled SQL tracing.** For a while, traces showed HTTP spans but no database spans. The cause was in the API logs: the OpenTelemetry SQLAlchemy instrumentation supports SQLAlchemy below 2.1, and `pip` had installed 2.1.9, so the instrumentor skipped itself with only a log message. Pinning SQLAlchemy to 2.0.x in `requirements.txt` fixed it. Lesson: pin dependencies, and read the container logs before assuming a code bug.
- **Grafana's p95 is an estimate.** `histogram_quantile` interpolates inside histogram buckets, so it is coarse when a value falls in a wide bucket. For exact latency percentiles, use the k6 output. Finer buckets in `app/metrics.py` would narrow the gap.
- **Percentile panels are empty when there is no traffic.** That is expected: a percentile over zero requests has no value.
- **Cold-cache query timings are misleading.** The first `EXPLAIN ANALYZE` after creating the index took 24 ms, because the pages were not cached yet. Warm measurements were used for all comparisons above.
- **Tables are created with `create_all()` at startup.** That does not alter existing tables, so schema changes need a migration tool (see below).
- **Dev-only defaults:** the Grafana `admin`/`admin` login, the default `SECRET_KEY`, and the Postgres password are for local use only.
- **Tested on Python 3.14 (Docker image `python:3.14-slim`).** If a dependency has no wheel for your Python version, use a slightly older version and keep the Dockerfile in step.

## What I would do next

- **Alembic migrations** instead of `create_all()`, so the index and future schema changes are versioned.
- **More than one Uvicorn worker** (or Gunicorn with Uvicorn workers) behind a load balancer, then re-run the load test to see how throughput scales. Prometheus metrics would need multiprocess mode.
- **Cache the per-request user lookup** (for example with Redis), since it runs on every authenticated request.
- **Trace sampling** and tuned exporter queue sizes, so traces stay complete under heavy load without overhead.
- **Alerting rules** in Prometheus for error rate and p95 latency, plus an exemplar link from latency panels to Jaeger traces.
- **Finer histogram buckets** around the latencies that matter, for more accurate dashboard percentiles.
- **A CI job** that builds the Docker image and runs a smoke test against `docker compose up`.