# Link Shortener API

A backend URL shortener built with FastAPI, PostgreSQL, Redis, and Kafka. It provides authenticated link management, fast redirects, and asynchronous click analytics, with containerized development and a GitHub Actions pipeline.

## Features

- **Accounts and access control:** register and log in with email and password; protected link routes use bearer JWTs. Links and analytics are scoped to their owner.
- **Short links:** create a short URL using an ID-derived Base62 code and redirect with HTTP 302. URLs are validated on input.
- **Link management:** list links with descending ID cursor pagination and create up to 100 links in one atomic bulk request.
- **Idempotent creation:** `POST /links` accepts `Idempotency-Key`. Matching retries return the saved response; reusing a key with a different URL returns HTTP 409.
- **Click analytics:** redirects enqueue click events containing a timestamp, salted IP hash, user agent, and referrer. A Kafka consumer writes events in batches, deduplicates by event ID, and supports owner-only link statistics.
- **Caching and rate limits:** Redis caches active short-code mappings and applies a fixed-window per-IP API rate limit. Cache failures fall back to PostgreSQL; rate-limit rejections return HTTP 429 and `Retry-After`.
- **Database query support:** unique short-code index, user ownership index, unique click-event constraint, and composite `(link_id, clicked_at)` index for click history.
- **Observability:** JSON logs with request IDs, Prometheus metrics at `/metrics`, and OpenTelemetry traces for HTTP, SQLAlchemy, and Kafka.
- **Delivery:** Docker Compose runs the application stack; GitHub Actions runs Ruff, tests, and an image build, and publishes the image to GHCR on pushes to `master`.

## Technology

| Area | Technologies |
| --- | --- |
| API | Python 3.12, FastAPI, Pydantic Settings |
| Persistence | PostgreSQL 16, SQLAlchemy asyncio, asyncpg, Alembic |
| Cache and limits | Redis 7 |
| Event pipeline | Apache Kafka 3.9 (KRaft), aiokafka |
| Security | JWT bearer tokens, password hashing |
| Metrics and traces | Prometheus client, OpenTelemetry, optional Jaeger |
| Packaging and CI | Docker, Docker Compose, GitHub Actions, Ruff, pytest |

## Architecture

```text
                         +------------------+
                         |      Client      |
                         +--------+---------+
                                  | HTTP API
                                  v
                    +-------------+-------------+
                    |        FastAPI API        |
                    +--+-----------+----------+-+
                       |           |          |
    users, links,      |           |          | 302 redirect
    idempotency, stats |           |          +---------> Client
                       v           v
                 +----------+  +----------+
                 |PostgreSQL|  |  Redis   |
                 +----^-----+  +----^-----+
                      |             | consumer lag
      idempotent batch|             |
                      |             |
               +------+-----+       |
               |   Click    |-------+
               | consumer   |
               +------+-----+
                      ^
                      | click events (async)
                      |
                 +----+-----+
                 |  Kafka   |
                 |  clicks  |
                 +----------+

   FastAPI API and Click consumer --traces--> Jaeger (optional)
   Prometheus scraper --GET /metrics--> FastAPI API
```

The API queues click events locally and publishes them in a background task, so Kafka delivery does not hold up redirects. The consumer commits Kafka offsets only after the database batch succeeds. Event IDs and a unique database constraint make redelivery safe.

## Run with Docker Compose

Requirements: Docker Engine and the Docker Compose plugin.

1. Create a local environment file:

   ```bash
   cp .env.example .env
   ```

   Set `SECRET_KEY` and `IP_HASH_SECRET` to private, random values. Compose provides development defaults for PostgreSQL, Redis, and Kafka; override database values in `.env` if needed.

2. Build and start the API, consumer, and dependencies:

   ```bash
   docker compose up --build
   ```

   The API container applies Alembic migrations before starting. Compose waits for PostgreSQL, Redis, and Kafka health checks before starting the API, then starts the consumer when the API is healthy.

3. Visit `http://localhost:8000/docs` for interactive API documentation. Check `http://localhost:8000/health` for service health. Stop the stack with `docker compose down`.

To include Jaeger for tracing, run:

```bash
docker compose --profile observability up --build
```

Jaeger UI: `http://localhost:16686`. PostgreSQL data is stored in the `postgres_data` volume. `docker compose down -v` also removes that data.

## Run locally

Start PostgreSQL, Redis, and Kafka, then configure `.env` with reachable service URLs. Python 3.12 is expected.

```bash
python -m venv .venv
# Activate the environment for your shell, then:
python -m pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload
```

Run the click consumer in another terminal using the same environment:

```bash
python -m app.workers.click_consumer
```

The API publisher starts as part of the FastAPI application. Local trace export requires a Jaeger or other OTLP HTTP receiver configured by `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`.

## API overview

Interactive OpenAPI documentation is served at `/docs`.

| Method | Path | Authentication | Description |
| --- | --- | --- | --- |
| `GET` | `/health` | No | Health response |
| `GET` | `/metrics` | No | Prometheus metrics |
| `POST` | `/auth/register` | No | Create an account |
| `POST` | `/auth/login` | No | Obtain an access token |
| `POST` | `/links` | Bearer token | Create a short link; optional `Idempotency-Key` header |
| `POST` | `/links/bulk` | Bearer token | Create up to 100 links atomically |
| `GET` | `/links` | Bearer token | List owned links with `limit` and `cursor` |
| `GET` | `/links/{link_id}/stats` | Bearer token | Click totals, clicks by day, and top referrers for an owned link |
| `GET` | `/{code}` | No | Redirect to the original URL and enqueue a click event |

### Example workflow

Register and log in, then use the returned access token for link endpoints:

```bash
curl -X POST http://localhost:8000/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@example.com","password":"a-strong-password"}'

curl -X POST http://localhost:8000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@example.com","password":"a-strong-password"}'

curl -X POST http://localhost:8000/links \
  -H 'Authorization: Bearer <access-token>' \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: campaign-001' \
  -d '{"original_url":"https://example.com/landing"}'
```

Use the returned `short_code` at `http://localhost:8000/{short_code}`. Link listing accepts a `limit` from 1 to 100 and an optional `cursor` from the preceding page's `next_cursor`.

## Configuration

Configuration is read from environment variables or `.env`; see [.env.example](.env.example) for the full list.

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | Async PostgreSQL connection string |
| `SECRET_KEY` | Signing key for access tokens |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Access token lifetime (default 30) |
| `REDIS_URL` | Redis connection string |
| `REDIRECT_CACHE_TTL_SECONDS` | Redirect cache TTL (default 3600) |
| `RATE_LIMIT_REQUESTS` | Requests allowed per rate-limit window (default 120) |
| `RATE_LIMIT_WINDOW_SECONDS` | Rate-limit window duration (default 60) |
| `KAFKA_BOOTSTRAP_SERVERS` | Kafka broker address |
| `KAFKA_CLICK_TOPIC` | Click event topic (default `clicks`) |
| `KAFKA_PRODUCER_TIMEOUT_SECONDS` | Producer timeout per attempt |
| `KAFKA_PRODUCER_MAX_RETRIES` | Producer retry count |
| `KAFKA_EVENT_QUEUE_SIZE` | Maximum in-process pending click events |
| `IP_HASH_SECRET` | Salt used to hash client IPs before publishing events |
| `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` | OTLP HTTP trace endpoint |
| `LOG_LEVEL` | Application log level |

Compose sets service hostnames and connection URLs for containers. For local processes, use addresses such as `localhost` in `.env`.

## Database index benchmark

The benchmark script seeds links and click records, then compares the click-history query plan with and without the composite index. Run it against a development database only; the seed command adds uniquely named rows on each run.

```bash
python -m scripts.benchmark_click_index seed
python -m scripts.benchmark_click_index benchmark
```

The benchmark prints `EXPLAIN (ANALYZE, BUFFERS, VERBOSE, SUMMARY)` output. Timings depend on the database, hardware, cache state, and dataset size; no benchmark results are included until measured in a particular environment.

## Development and CI

Install dependencies, configure the database and Redis environment, then run:

```bash
ruff check .
pytest -q
```

The GitHub Actions workflow runs on pushes and pull requests. It starts PostgreSQL and Redis service containers, installs requirements, runs Ruff and pytest, and builds the Docker image. Pushes to `master` also publish `latest` and commit-SHA tags to `ghcr.io/<owner>/<repository>` using `GITHUB_TOKEN`; Actions must have permission to write packages.

## Project structure

```text
app/
  api/          Auth and link endpoints
  core/         Settings, security, rate limiting, observability
  db/           SQLAlchemy models and async sessions
  schemas/      Request and response schemas
  services/     Link creation, Redis cache, click event publisher
  workers/      Kafka click consumer and analytics persistence
alembic/        Database migrations
scripts/        Database seed and index benchmark
tests/          API tests
.github/        CI workflow
```

## Reliability notes

Click event publication is best-effort: the bounded queue is in process memory, so an event can be dropped if the queue fills, all producer retries fail, or the API process stops before delivery. This keeps Kafka outages from blocking redirect responses. The consumer processes events at least once and uses the unique event ID to avoid duplicate click rows.
