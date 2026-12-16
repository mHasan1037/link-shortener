# Link Shortener API

A FastAPI URL shortener backed by PostgreSQL. The current project covers authenticated link creation, redirects, cursor pagination, bulk creation, idempotency keys, and the database groundwork for click analytics.

## Stack

- Python, FastAPI, SQLAlchemy asyncio, and Alembic
- PostgreSQL with asyncpg
- Docker Compose for the API, PostgreSQL, Redis, and Kafka in KRaft mode
- JWT authentication
- Redis caching and fixed-window IP rate limiting

## Run locally

1. Copy `.env.example` to `.env` and set `SECRET_KEY`, `IP_HASH_SECRET`, and (optionally) the `POSTGRES_*` values for your environment. Compose provides development defaults for the database and internal service URLs.
2. Start the services (the API container applies Alembic migrations before it starts):

   ```bash
   docker compose up --build
   ```

   To start Jaeger as well, use the optional observability profile:

   ```bash
   docker compose --profile observability up --build
   ```

3. The API is available at `http://localhost:8000`; health check: `GET /health`. Compose waits for healthy Postgres, Redis, and Kafka before starting the API, then starts the consumer after the API is healthy.

Interactive API documentation is available at `/docs`. Stop the stack with `docker compose down`; add `-v` only when you also want to delete the local PostgreSQL data volume.

## CI and container image

GitHub Actions runs Ruff, pytest (with PostgreSQL and Redis service containers), and a Docker build on every push and pull request. A push to `master` also publishes `ghcr.io/<owner>/<repository>:latest` and a commit SHA tag to GitHub Container Registry. The workflow uses `GITHUB_TOKEN`; ensure the repository or organization allows Actions to write packages.

## Implemented features

- `POST /auth/register` and `POST /auth/login` for account creation and JWT login.
- `POST /links` creates an authenticated user's link. Short codes are base62 encodings of generated database IDs.
- `GET /{code}` redirects to the original URL with HTTP 302.
- Redirects cache active `short_code → URL` mappings in Redis for `REDIRECT_CACHE_TTL_SECONDS` (default 3600); a miss reads PostgreSQL. Cache operations fail open if Redis is unavailable.
- Redis fixed-window rate limiting is applied by client IP to API routes (default 120 requests per 60 seconds). Rejected requests return `429` and `Retry-After`. Configure with `RATE_LIMIT_REQUESTS` and `RATE_LIMIT_WINDOW_SECONDS`.
- Structured JSON application logs include a request ID. Send `X-Request-ID` to supply one; otherwise the API generates it and returns it in the response header.
- `GET /metrics` exposes Prometheus request totals, request latency histograms, Redis redirect cache lookup outcomes, and Kafka consumer lag by partition. Scrape this endpoint from Prometheus.
- OpenTelemetry exports FastAPI, SQLAlchemy, and Kafka producer/consumer spans to Jaeger over OTLP HTTP. With Compose running, open Jaeger at `http://localhost:16686` and select `link-shortener-api` or `link-shortener-click-consumer`.
- `GET /links?limit=20&cursor=...` lists the authenticated user's links in descending ID order.
- `POST /links/bulk` creates up to 100 links in one database transaction; a failure rolls the batch back.
- `Idempotency-Key` on `POST /links` stores the response per user and returns it for a repeated request. Reusing a key with a different URL returns HTTP 409.
- PostgreSQL has a unique short-code index, a user ownership index, and the click-history composite index described below.


- Link listing uses an ID cursor (`id < cursor`) and returns `next_cursor` when another page exists.
- Bulk creation uses one SQLAlchemy session transaction. All links are committed together or rolled back together.
- Single-link creation accepts an optional `Idempotency-Key` header. The key, request hash, and serialized response are saved in `idempotency_keys`, scoped to the authenticated user. A repeated key and matching request returns the stored response; a changed request gets a conflict response.

Example:

```http
POST /links
Authorization: Bearer <access-token>
Idempotency-Key: signup-campaign-001
Content-Type: application/json

{"original_url":"https://example.com/landing"}
```


`clicks` has the composite B-tree index `ix_clicks_link_id_clicked_at` on `(link_id, clicked_at)`. It supports retrieving one link's click history in time order. The index is declared in `app/db/models.py` and created by the initial Alembic migration.

After starting PostgreSQL and applying migrations, seed at least 100,000 links and one million clicks (defaults):

```bash
python -m scripts.benchmark_click_index seed
```

Then compare PostgreSQL execution plans:

```bash
python -m scripts.benchmark_click_index benchmark
```

The benchmark runs `EXPLAIN (ANALYZE, BUFFERS, VERBOSE, SUMMARY)` for the same click-history query before and after creating the index. The index is dropped and recreated within a transaction that is rolled back, leaving the existing schema index in place. Run this against a development database with the seeded data. The seed command adds uniquely named benchmark rows each time it runs.

Record actual output from your machine here; timings depend on PostgreSQL version, hardware, cache state, and dataset size.

| Plan | Execution time | Shared buffers | Plan node |
| --- | ---: | ---: | --- |
| Before composite index | _Run benchmark_ | _Run benchmark_ | _Run benchmark_ |
| After composite index | _Run benchmark_ | _Run benchmark_ | _Run benchmark_ |

## API quick start

Register and log in first, then pass the returned bearer token to protected link endpoints.

```bash
curl -X POST http://localhost:8000/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@example.com","password":"a-strong-password"}'

curl -X POST http://localhost:8000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@example.com","password":"a-strong-password"}'
```

Use `Authorization: Bearer <access-token>` for `POST /links`, `GET /links`, and `POST /links/bulk`.

## Project layout

```text
app/
  api/          Authentication and link routes
  core/         Settings and security helpers
  db/           SQLAlchemy models and async session
  schemas/      Request and response models
  services/     Link creation logic
alembic/        Database migrations
scripts/        Data seeding and index benchmark
tests/          API tests
```

## Current scope

Kafka event production and consumption are implemented. Redirects enqueue a `click` event with the short code, UTC timestamp, salted SHA-256 IP hash, user agent, and referrer. A background worker publishes to the `clicks` topic with a timeout and exponential backoff; Kafka failures do not block redirect responses. The consumer writes idempotent batches, and authenticated owners can query `GET /links/{id}/stats`. The bounded publisher queue (`KAFKA_EVENT_QUEUE_SIZE`) is process-local, so events can be dropped if it fills, all retries fail, or the API restarts.
