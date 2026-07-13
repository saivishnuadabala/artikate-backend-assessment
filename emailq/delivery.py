"""
The pieces the task leans on: a Redis client, the shared rate limiter, a stand-in
for the real email provider, and a dead-letter sink.

deliver() is intentionally swappable. In tests we point it at failures to prove
the retry and dead-letter paths. In a live demo it records every send in a Redis
list so you can watch the queue drain in real time (useful for the optional
Section 5 recording).
"""

import redis
from django.conf import settings

from .rate_limiter import SlidingWindowRateLimiter

PREFIX = settings.REDIS_KEY_PREFIX  # "artikate:"

RATE_LIMIT_KEY = f"{PREFIX}email:rate"
SENT_KEY = f"{PREFIX}email:sent"
DEAD_LETTER_KEY = f"{PREFIX}email:deadletter"


class TransientDeliveryError(Exception):
    """A failure worth retrying, e.g. the provider timed out."""


_client = None


def get_client():
    """One shared redis client, created lazily so import never needs Redis up."""
    global _client
    if _client is None:
        _client = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)
    return _client


def get_rate_limiter():
    return SlidingWindowRateLimiter(
        client=get_client(),
        key=RATE_LIMIT_KEY,
        limit=settings.EMAIL_RATE_LIMIT,
        window_seconds=settings.EMAIL_RATE_WINDOW_SECONDS,
    )


def deliver(to, subject):
    """
    Hand the email to the provider. This stub just records it. Tests monkeypatch
    this function to simulate provider failures. Keep it side-effect-light so it
    stays easy to replace with a real SMTP/API call.
    """
    get_client().rpush(SENT_KEY, f"{to}|{subject}")


def dead_letter(payload, reason):
    """Park an email that exhausted its retries, so nothing is silently lost."""
    to = payload.get("to")
    subject = payload.get("subject")
    get_client().rpush(DEAD_LETTER_KEY, f"{to}|{subject}|{reason}")
