# Tomato Live | Phase 1

FastAPI uses supabase-py for PostgreSQL tables and RPCs. The application issues its own 24-hour JWTs. Supabase Auth is unused. Use a fresh, isolated evaluation project with synthetic data. The published evaluation webhook key is for mock payments only.

## Start on Windows with Docker Desktop

1. Create a Supabase project. Open SQL Editor and run all of migrations/001_tomato.sql once. This assumes the normal Supabase roles and Data API access to public. The migration is transactional and does not drop existing tables.
2. From this folder in PowerShell run the following commands.

~~~powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"
~~~

3. Edit .env. Set SUPABASE_URL to the project URL, SUPABASE_KEY to its backend secret key or legacy service_role key and JWT_SECRET to the generated value. Never put these values in frontend code, logs or Git. Use ENABLE_EVAL=true and WEBHOOK_SECRET=whsec_aiopen_r2_test for the isolated evaluation deployment. The unauthenticated actor generator creates real rows. Disable it elsewhere. Compose sets the internal Redis URL automatically.
4. Run the services.

~~~powershell
docker compose up --build
~~~

Open http://localhost:8000/ready for connectivity and http://localhost:8000/docs for Swagger. /health only checks that the process runs. Use Authorize with the bare token from /api/auth/login or /api/eval/actors.

## Python 3.12 development and tests

~~~powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m pytest -q
~~~

If running the API outside Docker, start only Redis with docker compose up -d redis, then run python -m uvicorn app.main:app --reload. Keep REDIS_URL set to localhost in .env. For Linux or macOS activate using source .venv/bin/activate.

With the API running locally and eval enabled, run python simulator/smoke.py from this folder. This creates one customer, rider, restaurant and paid READY order. It checks location, deduplication, the signed webhook and restaurant transitions. It stops at the dispatch queue. Use disposable data.

API unit tests mock external dependencies. The optional SQL test writes data. Set TEST_DATABASE_URL to a disposable PostgreSQL connection string after applying the migration to include it. The application itself never uses this DSN. A local non-Supabase test server needs roles anon, authenticated and service_role (BYPASSRLS) before migration.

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

## Remaining work

The queue is populated but no dispatcher runs yet. Celery is configured only. Implement a worker that claims due jobs, searches riders:geo and excludes missing online:<uuid> keys, checks capacity, expires stale offers and retries the next rider. GEO members persist after their presence key expires. Follow the order, rider, offer lock sequence in accept_offer. The existing offers routes work with database offers. Add SSE and ETA plus AI support and delay classification (two planned endpoints currently return HTTP 501). Add the full moving rider simulator and live load tests before submission. No frontend or live deployment is included.
