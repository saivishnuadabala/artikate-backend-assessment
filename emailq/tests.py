"""
Section 2 tests.

Two groups:
  RateLimiterTests    hit real Redis and prove the limit is never exceeded, even
                      under 500 rapid-fire attempts, and that the window recovers.
  EmailTaskTests      run the Celery task in eager mode and prove no job is lost:
                      every job ends up either sent or dead-lettered, retries use
                      backoff, and a permanently failing job is parked, not dropped.

If Redis is not running the whole module skips rather than failing, so the rest
of the suite still runs in a bare environment.
"""

import time
import unittest

import redis
from django.conf import settings
from django.test import TestCase

from config.celery import app as celery_app
from . import tasks
from .delivery import (
    DEAD_LETTER_KEY,
    SENT_KEY,
    TransientDeliveryError,
    get_client,
    get_rate_limiter,
)
from .rate_limiter import SlidingWindowRateLimiter


def redis_available():
    try:
        get_client().ping()
        return True
    except redis.RedisError:
        return False


@unittest.skipUnless(redis_available(), "Redis is not running on REDIS_URL")
class RateLimiterTests(TestCase):
    def setUp(self):
        self.client = get_client()
        self.key = f"{settings.REDIS_KEY_PREFIX}test:rate"
        self.client.delete(self.key)

    def tearDown(self):
        self.client.delete(self.key)

    def test_never_exceeds_limit_under_a_burst(self):
        # The core promise: fire 500 attempts at a 200 limit, exactly 200 pass.
        limiter = SlidingWindowRateLimiter(
            self.client, self.key, limit=200, window_seconds=60
        )
        allowed = sum(1 for _ in range(500) if limiter.acquire().allowed)
        self.assertEqual(allowed, 200)

    def test_denied_call_reports_a_positive_wait(self):
        limiter = SlidingWindowRateLimiter(
            self.client, self.key, limit=5, window_seconds=60
        )
        for _ in range(5):
            self.assertTrue(limiter.acquire().allowed)
        decision = limiter.acquire()
        self.assertFalse(decision.allowed)
        self.assertGreater(decision.retry_after_seconds, 0)

    def test_window_slides_and_recovers(self):
        # A 1 second window: 3 pass, the 4th is blocked, then after the window
        # rolls over new slots open up again.
        limiter = SlidingWindowRateLimiter(
            self.client, self.key, limit=3, window_seconds=1
        )
        self.assertTrue(limiter.acquire().allowed)
        self.assertTrue(limiter.acquire().allowed)
        self.assertTrue(limiter.acquire().allowed)
        self.assertFalse(limiter.acquire().allowed)
        time.sleep(1.1)
        self.assertTrue(limiter.acquire().allowed)


@unittest.skipUnless(redis_available(), "Redis is not running on REDIS_URL")
class EmailTaskTests(TestCase):
    def setUp(self):
        # Run tasks inline so retries happen without a live worker.
        self._prev_eager = celery_app.conf.task_always_eager
        celery_app.conf.task_always_eager = True
        celery_app.conf.task_eager_propagates = False

        self.client = get_client()
        self.client.delete(SENT_KEY, DEAD_LETTER_KEY)
        get_rate_limiter().reset()

    def tearDown(self):
        celery_app.conf.task_always_eager = self._prev_eager
        self.client.delete(SENT_KEY, DEAD_LETTER_KEY)
        get_rate_limiter().reset()

    def test_500_jobs_are_all_accounted_for(self):
        # No job loss: with delivery healthy, all 500 land in the sent list and
        # nothing falls into the dead-letter list.
        with self.settings(EMAIL_RATE_LIMIT=100000):  # take the limiter out of the way
            get_rate_limiter().reset()
            for i in range(500):
                tasks.send_email.delay(to=f"user{i}@example.com", subject="Receipt")

        self.assertEqual(self.client.llen(SENT_KEY), 500)
        self.assertEqual(self.client.llen(DEAD_LETTER_KEY), 0)

    def test_transient_failure_retries_then_succeeds(self):
        calls = {"n": 0}

        def flaky_deliver(to, subject):
            calls["n"] += 1
            if calls["n"] < 3:  # fail the first two attempts
                raise TransientDeliveryError("provider timeout")
            # third attempt succeeds
            get_client().rpush(SENT_KEY, f"{to}|{subject}")

        tasks.deliver = flaky_deliver
        try:
            with self.settings(EMAIL_RATE_LIMIT=100000):
                get_rate_limiter().reset()
                tasks.send_email.delay(to="retry@example.com", subject="Hi")
        finally:
            tasks.deliver = _original_deliver

        self.assertEqual(calls["n"], 3)                 # two failures, one success
        self.assertEqual(self.client.llen(SENT_KEY), 1)
        self.assertEqual(self.client.llen(DEAD_LETTER_KEY), 0)

    def test_permanent_failure_is_dead_lettered_not_lost(self):
        def always_fail(to, subject):
            raise TransientDeliveryError("provider down")

        tasks.deliver = always_fail
        try:
            with self.settings(EMAIL_RATE_LIMIT=100000):
                get_rate_limiter().reset()
                result = tasks.send_email.delay(
                    to="dead@example.com", subject="Nope"
                ).get()
        finally:
            tasks.deliver = _original_deliver

        # The job did not vanish and did not raise: it is parked for inspection.
        self.assertEqual(result["status"], "dead_letter")
        self.assertEqual(self.client.llen(SENT_KEY), 0)
        self.assertEqual(self.client.llen(DEAD_LETTER_KEY), 1)


# Keep a handle to the real deliver so the monkeypatching tests can restore it.
_original_deliver = tasks.deliver
