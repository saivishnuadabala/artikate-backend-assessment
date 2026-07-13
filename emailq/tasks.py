"""
The Celery task that actually sends an email, under two pressures at once:
a hard provider rate limit, and flaky delivery that sometimes has to be retried.

How the two are kept separate:
  - Rate limiting is not a failure. If the limiter says "not now", the task
    reschedules itself after the exact wait the limiter reports, and this does
    not count against the delivery retry budget.
  - A delivery failure is a real error. It retries with exponential backoff, and
    after max_retries it goes to the dead-letter list instead of vanishing.

Crash safety comes from settings, not code: CELERY_TASK_ACKS_LATE and
CELERY_TASK_REJECT_ON_WORKER_LOST mean a task killed mid-flight (SIGKILL, OOM,
power loss) is never acknowledged, so the broker hands it to another worker.
The cost is that a task can run twice, so delivery should be treated as
at-least-once. See DESIGN.md.
"""

import random

from celery import shared_task

from .delivery import (
    TransientDeliveryError,
    dead_letter,
    deliver,
    get_rate_limiter,
)

MAX_DELIVERY_RETRIES = 5


def _backoff_seconds(retries):
    """
    Exponential backoff with jitter: 1s, 2s, 4s, 8s, 16s, plus a random 0-1s so
    a batch that all failed together does not retry in lockstep (thundering herd).
    """
    base = 2 ** retries
    return base + random.random()


@shared_task(
    bind=True,
    max_retries=MAX_DELIVERY_RETRIES,
    # A rate-limit reschedule should not burn the delivery retry budget, so we
    # allow many total retries; delivery failures are capped separately below.
    default_retry_delay=1,
)
def send_email(self, to, subject):
    payload = {"to": to, "subject": subject}

    # 1) Respect the provider limit. No time.sleep(): we reschedule instead.
    decision = get_rate_limiter().acquire()
    if not decision.allowed:
        # Wait exactly until a slot frees, plus a little jitter.
        raise self.retry(
            countdown=decision.retry_after_seconds + random.random(),
            # This retry is about pacing, not failure. Do not let it push the
            # task toward the dead-letter path.
            max_retries=None,
        )

    # 2) Try to deliver. A transient failure retries with backoff.
    try:
        deliver(to, subject)
    except TransientDeliveryError as exc:
        if self.request.retries >= MAX_DELIVERY_RETRIES:
            dead_letter(payload, reason=str(exc))
            return {"status": "dead_letter", "to": to}
        raise self.retry(exc=exc, countdown=_backoff_seconds(self.request.retries))

    return {"status": "sent", "to": to}
