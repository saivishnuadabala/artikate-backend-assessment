# Artikate Studio Backend Assessment

A small Django project answering the four sections of the assessment. Each section
lives in its own app, and the reasoning for each lives in a Markdown file next to
the code, because on this assessment the reasoning is half the point.

| Section | What it is | Code | Write-up |
|--------|------------|------|----------|
| 1 | Diagnose and fix a slow endpoint (N+1) | `orders/` | `orders/INVESTIGATION.md` |
| 2 | Rate-limited async email queue | `emailq/` | `DESIGN.md` |
| 3 | Automatic multi-tenant data isolation | `tenancy/` | `ANSWERS.md` (Section 3) |
| 4 | Written architecture review (2 of 3) | — | `ANSWERS.md` (Section 4) |

## What you need

- Python 3.10+ (built and tested on 3.12)
- Redis running on `localhost:6379` (only Section 2 uses it)

The database is SQLite, so there is nothing to install for it. Everything Redis
touches lives on **DB 15** with an `artikate:` key prefix, so this project never
collides with anything else using your Redis.

## Setup (under 5 minutes)

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py test          # runs the whole suite
```

If Redis is not running, the Section 2 tests skip themselves cleanly and the rest
of the suite still passes. To run Section 2 for real, start Redis first
(`redis-server`, or `sudo service redis-server start`).

## Section 1: see the slow endpoint and the fix

```bash
python manage.py seed_orders --orders 250     # one customer, 250 orders
python manage.py runserver
```

Then compare the two endpoints (use the customer id the seed command prints):

- `http://localhost:8000/api/orders/summary/?customer_id=1` — the broken version, hundreds of queries
- `http://localhost:8000/api/orders/summary-fixed/?customer_id=1` — the fix, one query

Open `http://localhost:8000/silk/` to see the query counts side by side in the
profiler. The full diagnosis story and the measured numbers are in
`orders/INVESTIGATION.md`.

## Section 2: run the email queue for real

The tests already prove the rate limiter and the retry/dead-letter behaviour. To
watch it live:

```bash
# terminal 1: a worker
celery -A config worker --loglevel=info

# terminal 2: submit a burst of jobs
python manage.py shell -c "from emailq.tasks import send_email; [send_email.delay(f'user{i}@example.com','Receipt') for i in range(500)]"

# watch the queue and the results in Redis
redis-cli -n 15 llen artikate:email:sent
redis-cli -n 15 zcard artikate:email:rate
```

With the provider limit at 200/minute, the `sent` list fills at that pace no matter
how fast jobs are submitted. `DESIGN.md` explains the design choices.

## Section 3: multi-tenant isolation

There is nothing to run by hand; the guarantees are in the tests
(`tenancy/tests.py`), which prove tenant A cannot reach tenant B's rows through any
ORM call, and that a plain `.objects.all()` does not bypass scoping. The middleware
resolves the tenant from a JWT claim, an `X-Tenant-Slug` header, or the subdomain.
The async reasoning is in `ANSWERS.md`.

## Running one section's tests

```bash
python manage.py test orders     # Section 1
python manage.py test emailq     # Section 2 (needs Redis)
python manage.py test tenancy    # Section 3
```

## Layout

```
config/      Django project: settings, urls, the Celery app
orders/      Section 1: models, broken + fixed views, INVESTIGATION.md
emailq/      Section 2: rate_limiter.py, tasks.py, delivery.py
tenancy/     Section 3: context.py, managers.py, middleware.py, models.py
DESIGN.md    Section 2 design notes
ANSWERS.md   Section 3 async answer + Section 4 essays
```
