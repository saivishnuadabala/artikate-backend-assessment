# Section 2: Design Notes for the Rate-Limited Email Queue

## The problem in one paragraph

Transactional emails go out through a provider that hard-caps us at 200 emails
per minute. During a flash sale we can get 2,000 send requests in under 10
seconds. So the incoming rate is bursty and the outgoing rate is fixed. The
queue has to absorb the burst, drain it at exactly the allowed pace, retry the
sends that fail, and never lose an email even if a worker is killed mid-send.

## Why Celery + Redis (and not Django-Q or a hand-rolled queue)

I compared three options against the two things that actually matter here:
crash safety and operational maturity.

**Custom implementation (a Redis list plus a worker loop).**
Tempting because it is small, but it puts all the hard parts on me: acknowledgement,
visibility timeouts, retry bookkeeping, and making sure a job that was picked up
by a crashed worker gets re-run instead of lost. That last point is a real
distributed-systems problem, and getting it subtly wrong is how emails silently
disappear. Rejected. I would be rebuilding Celery, worse.

**Django-Q.**
Lighter than Celery and it uses the Django ORM as its broker, which is convenient.
But an ORM-backed broker means every enqueue and dequeue is a database write, and
a 2,000-in-10-seconds burst turns into a write storm on the same database that
serves the checkout flow. During a flash sale that is the worst possible place to
add load. Its retry and acknowledgement story is also thinner than Celery's.

**Celery + Redis (chosen).**
Redis as the broker keeps the burst off the primary database entirely. Celery
already solves the crash-safety problem correctly with `acks_late` and
`task_reject_on_worker_lost`, which are exactly the settings this scenario needs.
It has mature retry, backoff, and routing. The cost is one more moving part
(Redis) and a heavier dependency, which is a fair price for not hand-rolling
acknowledgement semantics. Redis is already in the stack for the rate limiter, so
the marginal cost is low.

## The rate limiter

The requirement is a custom limiter, not a library, backed by Redis. I picked a
**sliding-window log** over the two alternatives.

**Fixed window (`INCR` + `EXPIRE`).** Cheapest and simplest. The flaw is the
boundary: with a limit of 200 per minute, 200 sends at 12:00:59 and another 200
at 12:01:00 are two separate windows but one second apart. The provider sees 400
in a second and rejects half. For a hard external limit, that failure is not
acceptable.

**Token bucket (`DECR` + `TTL`).** Smooths bursts nicely and is a good general
choice. I did not pick it here mainly because "no more than 200 in any rolling
minute" maps more directly and more obviously onto a sliding window, and I wanted
the limiter's behaviour to be easy to reason about and prove in a test.

**Sliding window (chosen).** A Redis sorted set holds one entry per recent send,
scored by timestamp. On each attempt the limiter drops entries older than 60
seconds, counts what is left, and admits the send only if the count is under 200.
This enforces the limit across every moment, not just at clock boundaries. The
test `test_never_exceeds_limit_under_a_burst` fires 500 attempts at a 200 limit
and asserts exactly 200 are admitted.

The extra cost is memory: up to 200 small entries per window, trimmed automatically
by the `ZREMRANGEBYSCORE` call and a `PEXPIRE` on the key. For a single global
email limit that is nothing.

### Atomicity

The check and the record must be one indivisible step. If two workers both read
"199 used" and both admit their send, we have sent 201. I run the whole
remove-count-add sequence as a single **Lua script** (`EVALSHA`), so Redis
executes it start to finish with no other command interleaved. The count a worker
sees is the count it acts on. `MULTI/EXEC` would not be enough on its own here,
because the decision (is the count under the limit?) depends on a value read
inside the transaction, and that read-then-decide logic is exactly what Lua lets
me do atomically.

### What happens if Redis is down

The limiter **fails closed**: if Redis is unreachable, `acquire()` returns "denied"
and the task reschedules. The reasoning is that the limit protects a hard external
constraint. Failing open (sending anyway) risks blowing past 200/minute and having
the provider block the account, which is worse than a short delay. The trade-off
is that a Redis outage stalls email until Redis returns. For a non-critical or
best-effort stream you might choose the opposite; for provider-limited transactional
email, delay beats getting blocklisted.

## Crash safety: what happens when a worker is SIGKILL'd

This is handled by configuration, in `config/settings.py`:

- `CELERY_TASK_ACKS_LATE = True`: a task is acknowledged to the broker only after
  it finishes, not when it is picked up. If the worker dies mid-task the message
  was never acked, so Redis still has it.
- `CELERY_TASK_REJECT_ON_WORKER_LOST = True`: when Celery notices a worker vanished
  while holding a task, that task is requeued rather than dropped.
- `CELERY_WORKER_PREFETCH_MULTIPLIER = 1`: a worker holds at most one unacked task,
  so a crash strands one message, not a batch.

So if a worker is `SIGKILL`'d while sending email #457, that email is not lost. It
goes back on the queue and another worker runs it. The important consequence,
stated honestly: delivery is **at-least-once, not exactly-once**. A worker can die
*after* the provider accepted the email but *before* the ack, and the email then
sends twice. For receipts and confirmations, a rare duplicate is acceptable. If it
were not, the fix is an idempotency key per email (for example a hash of
recipient + template + order id) checked in Redis before sending, so the second
attempt is a no-op.

## Retry, backoff, and the dead-letter list

Two different failure modes, handled separately on purpose:

- **Rate-limit denial is not a failure.** The task reschedules itself after exactly
  the wait the limiter reports, and that reschedule does not count against the
  delivery retry budget. There is no `time.sleep()` anywhere; a denied task returns
  the worker to the pool and comes back later.
- **A delivery failure is a real error.** It retries with exponential backoff plus
  jitter (1s, 2s, 4s, 8s, 16s, each with a random fraction so a batch that failed
  together does not retry in lockstep). After 5 delivery attempts the email is
  moved to a **dead-letter list** in Redis instead of being dropped, so a human can
  inspect and replay it. The test `test_permanent_failure_is_dead_lettered_not_lost`
  proves a permanently failing email ends up parked, not lost, and does not raise.

## What I would add for production

- An idempotency key to make delivery effectively exactly-once (above).
- A per-recipient or per-tenant sub-limit, not just the one global limit, so one
  noisy tenant cannot starve everyone else's mail.
- Metrics on queue depth, admit/deny rate, and dead-letter size, so the burst is
  observable while it happens.
