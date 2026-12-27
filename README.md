# Tomato Live | Phase 2

FastAPI authenticates application JWTs and uses supabase-py for PostgreSQL tables and RPCs. Redis holds live coordinates and presence in database 0 and Celery messages in database 1. PostgreSQL owns orders, reservations, assignments and durable dispatch jobs. Beat schedules work every second. Only workers match riders. Supabase Auth is unused.

## Upgrade an existing Phase 1 project

1. Stop application writers while migrating. In Supabase SQL Editor open a new query, paste all of **migrations/002_dispatch.sql** and run it once as the owner. For a fresh project only, run **migrations/001_tomato.sql** first in a separate query. Both expect the normal Supabase roles and Data API access to public.
2. The incremental migration keeps existing rows, starts existing offers and jobs in round 1, adds lease tokens and indexes, and replaces accept_offer. RLS remains enabled. The dispatch functions use invoker rights with execution granted to service_role and revoked from PUBLIC, anon and authenticated. Existing READY jobs will be processed when workers start.
3. Keep the existing .env. For a new checkout only, copy .env.example if .env is missing. Set SUPABASE_URL and the backend SUPABASE_KEY (secret or service_role), a random JWT_SECRET of at least 32 characters, and WEBHOOK_SECRET. Never expose them to clients or Git. For isolated evaluation only, use ENABLE_EVAL=true and the evaluation webhook signing secret. The unauthenticated generator creates persistent actors. Disable evaluation elsewhere.

## Windows PowerShell

Run from the checkout. If Docker Desktop is installed per user and docker is missing from PATH, run the conditional below in each new terminal.

~~~powershell
Set-Location "$HOME\Downloads\tomato-live"
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    $env:Path = "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin;$env:Path"
}
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
if (-not (Test-Path .venv\Scripts\python.exe)) { py -3.12 -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
~~~

### Docker Desktop

After configuring .env and applying the migration, run the following.

~~~powershell
docker compose config --quiet
docker compose up -d --build
docker compose ps
Invoke-RestMethod http://localhost:8000/ready
docker compose logs --tail 30 worker beat
~~~

Compose overrides both Redis URLs with redis://redis:6379/0 and redis://redis:6379/1. Run one Beat scheduler. The Beat schedule file lives in writable /tmp. Use docker compose down to stop this stack. /health checks the API process, /ready checks database and Redis connectivity, and /docs exposes Swagger. Check the worker and Beat separately. Supply a bare JWT in Swagger Authorize.

### Native Python with Redis in Docker

Use this instead of the full Compose stack. Leave REDIS_URL and CELERY_BROKER_URL on localhost in .env. Run each long-running Python command in a separate terminal from the checkout. The solo pool supports local Windows development. Use Linux containers with prefork for parallel workers.

~~~powershell
docker compose up -d redis
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
~~~

~~~powershell
.\.venv\Scripts\python.exe -m celery -A app.workers.celery_app:app worker --pool=solo -l INFO
~~~

~~~powershell
.\.venv\Scripts\python.exe -m celery -A app.workers.celery_app:app beat -l INFO
~~~

### Configuration defaults

~~~dotenv
REDIS_URL=redis://localhost:6379/0
CELERY_BROKER_URL=redis://localhost:6379/1
DISPATCH_RADIUS_KM=5
DISPATCH_RETRY_SECONDS=5
OFFER_TIMEOUT_SECONDS=30
RIDER_OFFLINE_SECONDS=60
DISPATCH_BATCH_SIZE=50
DISPATCH_LOCK_SECONDS=30
~~~

## Location and dispatch

1. Evaluation seeds static actor coordinates. Each rider must authenticate and POST lat and lng to /api/riders/{id}/location every five seconds. A transactional Redis pipeline sends GEOADD riders:geo longitude latitude UUID and SET online:<uuid> 1 EX 60. At 100 riders this averages 20 pipelines per second with no PostgreSQL ping writes. GEOSEARCH uses ascending distance from the restaurant within 5 km. One MGET filters missing presence keys. Stale GEO members remain safe to ignore and a later ping overwrites coordinates.
2. A paid order moves from PLACED to ACCEPTED to READY. The existing set_status transaction inserts dispatch_jobs. The restaurant response never waits for matching. Beat schedules poll and expire each second. The poll task claims up to 50 due rows with FOR UPDATE SKIP LOCKED, increments attempts, assigns fresh UUID tokens and advances run_after to the lease deadline. It sends one Celery message per claim with restaurant coordinates.
3. Each match sends the complete online list to dispatch_order in one RPC. PostgreSQL locks the order, then its job, checks ownership and lease time, and confirms READY, paid and unassigned. It filters out non-riders, full riders and those attempted this round. It locks one nearest eligible rider and rechecks load in a fresh statement after waiting. A lost capacity race retries on the next tick. If no candidate qualifies it waits five seconds and advances the round if anyone was tried.
4. Unfinished assignments plus unexpired PENDING offers consume capacity. The open_offer partial unique index permits one pending offer per order. Creation reserves a slot and parks the job until the deadline. Expiry workers skip locked orders, mark elapsed offers EXPIRED and wake the job. The matcher can also expire a pending row when the job itself comes due. The next attempt skips previous riders in that round. No worker sleeps through the timeout.
5. Rider inbox and acceptance enforce JWT role and ownership. accept_offer locks order, rider and offer in that order, verifies ownership, payment, state and assignment, and checks capacity excluding that exact reservation. It compares expires_at with clock_timestamp() after locking. A late or duplicate acceptance returns HTTP 409 even before cleanup. A successful transaction inserts the unique assignment, accepts the offer and removes the job. Expiry serializes on the same order and only updates PENDING rows. PICKED_UP retains capacity. DELIVERED sets finished_at and frees the slot.
6. An old or duplicate message cannot write through a replaced or cleared token. Worker failures retry up to three times with a delay. If publishing fails or a worker dies, unprocessed leases become claimable again. Durable jobs have no retry limit. Logs identify task errors by exception type without logging request bodies or credentials.

## Tests

Run the isolated unit and API tests without a database connection.

~~~powershell
Remove-Item Env:TEST_DATABASE_URL -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe -m pytest -q
~~~

The SQL tests write rows, claim global jobs and expire offers. Use a **dedicated disposable database** with no competing workers. These PowerShell commands create a local test container with trust authentication bound to loopback only. Use a free port and a new container name. Stop on any setup error.

~~~powershell
docker run --name tomato-dispatch-tests --rm -d -p 127.0.0.1:55432:5432 -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16-alpine
do { Start-Sleep -Seconds 1; docker exec tomato-dispatch-tests pg_isready -h 127.0.0.1 -U postgres } until ($LASTEXITCODE -eq 0)
docker exec tomato-dispatch-tests psql -U postgres -v ON_ERROR_STOP=1 -c "create role anon; create role authenticated; create role service_role bypassrls;"
Get-Content -Raw migrations/001_tomato.sql | docker exec -i tomato-dispatch-tests psql -U postgres -v ON_ERROR_STOP=1
Get-Content -Raw migrations/002_dispatch.sql | docker exec -i tomato-dispatch-tests psql -U postgres -v ON_ERROR_STOP=1
$env:TEST_DATABASE_URL = "postgresql://postgres@127.0.0.1:55432/postgres"
.\.venv\Scripts\python.exe -m pytest -q
Remove-Item Env:TEST_DATABASE_URL
docker stop tomato-dispatch-tests
~~~

### End-to-end verification

Use a separate evaluation deployment with no other nearby online riders or competing orders. The simulator writes permanent orders to the API's configured database. With API, Redis, worker and Beat running, use the same signing secret and timeout as the server.

~~~powershell
.\.venv\Scripts\python.exe simulator/dispatch_smoke.py
~~~

The simulator picks a random location per run to reduce interference from earlier orders. It keeps three riders online, completes a nearest-rider order, then ignores the next first offer and checks reassignment, late rejection, pickup and delivery. Allow at least one timeout interval. The original simulator/smoke.py stops at READY and leaves work for the dispatcher. Run it separately.

## Assumptions and limits

- Capacity is concurrent work. Holding 300 assignments across 100 riders requires three slots each. With the default evaluation capacity of two, additional orders wait for delivery or more riders.
- Local benchmark with four Docker worker processes, local PostgREST, PostgreSQL and Redis used 100 riders at capacity three near one restaurant, 300 customers, signed payments and concurrent inbox polling. All 300 distinct orders were assigned in 17.66 seconds from seeding, with zero over-capacity riders. This measures assignment, excluding delivery. Hosted latency, quotas and Windows solo throughput can differ.
- Online presence is a Redis snapshot. A rider can disconnect after selection. The offer deadline bounds that reservation. Stale GEO members increase search cost over time. Redis GEO latitude is limited to about ±85.051129 degrees. Keep API clocks synchronized for inbox filtering and webhook signatures. PostgreSQL decides acceptance.
- All production writes must use the backend RPCs. Manual inserts can bypass reservation checks. A dedicated broker and a single scheduler are assumed. Tracking and support remain planned HTTP 501 endpoints.

## Tables and decisions

| Table | Purpose |
|---|---|
| actors | All four roles. One UUID per actor. Argon2 hashes for regular accounts. Seed coordinates are static, live positions go to Redis. |
| orders | Restaurant, customer, destination, total, state and payment timestamp. Unique customer and idempotency key pair. |
| payments | Successful payments only. One provider event ID and one payment per order. |
| offers | Rider inbox with one pending offer per order and a 30 second deadline. |
| assignments | One row per assigned order. Count unfinished deliveries for rider load. |
| order_status_history | Actor and timestamp for each transition. |
| dispatch_jobs | Durable work queue. A READY transition creates a job in the same transaction. |

Only customers self-register. For a local admin account, register a new test customer and promote its verified UUID in the SQL editor with UPDATE public.actors SET role='admin' WHERE id='<your-uuid>'; then log in again. Admin can read all orders. Use eval for restaurant and rider tokens. RLS blocks direct client access. The backend uses privileged credentials and checks the caller before reading or changing data.

The brief leaves some payloads open. This starter uses UUIDs, INR amounts in rupees with up to two decimals, customer-provided mock totals and delivery_location with lat and lng. See openapi.json for request formats. Reuse of an order key with changed values returns 409. A successful payment permits restaurant acceptance. Customer or restaurant can cancel only while PLACED. Refunds are outside this prototype. Assigned riders handle pickup and delivery. The webhook checks raw bytes, a five-minute timestamp window and duplicate IDs.
