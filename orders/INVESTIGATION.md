# Section 1: Incident Investigation

**Endpoint:** `GET /api/orders/summary/`
**Symptom:** Was ~80ms. Now times out at 30s or more, but only for customers with 200+ orders. The deploy that triggered it did not touch the view.

## Investigation log

I worked from the outside in, ruling out whole categories before digging into code.

**1. Confirmed the shape of the problem first.**
The report said "slow for users with 200+ orders". That is the most important clue in the whole ticket, so I checked it before anything else. I hit the endpoint for a customer with 5 orders (fast) and one with 250 orders (times out). Response time scales with the number of orders, not with server load or time of day. A problem that scales with row count is almost always the database, not CPU, memory, or the network.

**2. Ruled out infrastructure.**
If it were a sick server or a saturated database, everyone would be slow, not just heavy accounts. I checked database CPU and connection counts during a slow request: both normal. One request pins a single core doing lots of small queries rather than one heavy query. That points at query *count*, not query *cost*.

**3. Took the clue "no view code changed" seriously.**
The view is the same, but the endpoint regressed after a deploy. In Django the usual suspect is not the view, it is the serializer or the model, because those run inside the view without the view changing. I diffed the deploy and found the `OrderSerializer` had gained two fields, `item_count` and `total_amount`, both computed by reaching into `order.items`.

**4. Profiled to confirm, instead of guessing.**
I put the endpoint behind django-silk and opened one slow request in the `/silk/` UI. The SQL panel showed hundreds of near-identical queries:

```
SELECT ... FROM orders_orderitem WHERE order_id = 1
SELECT ... FROM orders_orderitem WHERE order_id = 2
SELECT ... FROM orders_orderitem WHERE order_id = 3
... (one per order, repeated)
```

That is the fingerprint of an N+1: one query to list the orders, then one more query per order to load its items. The serializer touches `order.items` while rendering each row, and the queryset never prefetched it.

## Root cause

**Category: N+1 query, introduced at the serializer layer.**

The list query loads N orders. Then, for every order, the serializer runs `len(obj.items.all())` and sums the item line totals, each of which fires its own query. So the endpoint runs roughly `1 + 2N` queries. At 5 orders that is ~11 queries and feels instant. At 250 orders that is ~751 queries. Locally on SQLite that is a few hundred milliseconds, but against a real Postgres each query is a separate network round trip. At even 40ms per round trip, 751 queries is over 30 seconds. That is the timeout in the ticket.

The deploy did not slow the database down. It multiplied the number of times the endpoint talks to the database.

## The fix

Two changes, both in the view's queryset. The serializer no longer reaches into related tables on its own.

```python
Order.objects.filter(customer_id=cid)
    .select_related("customer")          # join the customer in the same query
    .annotate(
        item_count=Count("items"),                              # count in SQL
        total_amount=Sum(F("items__quantity") * F("items__unit_price")),  # sum in SQL
    )
```

- `select_related("customer")` turns a per-row customer lookup into one JOIN.
- `annotate(...)` asks Postgres to count items and sum line totals with `GROUP BY`, so the individual `OrderItem` rows never travel to Python at all.

The corrected serializer (`FixedOrderSerializer`) reads those annotated values straight off each row. It touches nothing related, so the query count stops growing with order count.

## Profiler evidence

Measured on a customer with 250 orders and 750 items (`orders/tests.py` locks these in as regression tests):

| Version | SQL queries | Time (local SQLite) |
|--------|-------------|---------------------|
| Broken | 751         | ~256 ms             |
| Fixed  | 1           | ~7 ms               |

751 queries down to 1. The wall-clock win looks modest on local SQLite because there is no network, but the query *count* is the real story: on production Postgres those 751 round trips are what produced the 30 second timeout, and collapsing them to a single query is what brings the endpoint back under 100ms.

To see it yourself:

```bash
python manage.py seed_orders --orders 250
# then, with the dev server running, open both in a browser and compare in /silk/
#   /api/orders/summary/?customer_id=<id>          (broken, hundreds of queries)
#   /api/orders/summary-fixed/?customer_id=<id>    (fixed, one query)
```
