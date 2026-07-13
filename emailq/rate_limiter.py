"""
A custom, Redis-backed sliding-window rate limiter.

Why sliding window (and not the simpler fixed window):
A fixed window ("no more than 200 between 10:00:00 and 10:00:59") allows a burst
of 200 at 10:00:59 and another 200 at 10:01:00, so 400 land in two seconds and
the provider still rejects us. A sliding window counts the last 60 seconds from
*now*, on every check, so the 200 limit holds across every moment, which is what
the provider actually enforces.

Why a Lua script:
The check-and-record has to be one atomic step. If two workers both read "199
used" and both decide they are allowed, we send 201. Running the remove/count/add
as a single Lua script means Redis executes it start to finish with nothing
interleaved, so the count a worker sees is the count it acts on. redis-py's
register_script sends the body once and calls it by SHA afterwards (EVALSHA).

Failure behaviour is fail-closed: if Redis is unreachable the limiter denies the
request rather than letting an unbounded flood through. See DESIGN.md for why
that is the right default for a hard provider limit.
"""

import time
import uuid

import redis

# KEYS[1] = the counter key
# ARGV: now_ms, window_ms, limit, unique_member
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

-- forget everything that has aged out of the window
redis.call('ZREMRANGEBYSCORE', key, 0, now - window)

local used = redis.call('ZCARD', key)
if used < limit then
    redis.call('ZADD', key, now, member)
    redis.call('PEXPIRE', key, window)
    return {1, used + 1, 0}
end

-- denied: when does the oldest entry fall out of the window?
local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
local retry_after = window
if oldest[2] then
    retry_after = (tonumber(oldest[2]) + window) - now
    if retry_after < 0 then retry_after = 0 end
end
return {0, used, retry_after}
"""


class RateLimitDecision:
    def __init__(self, allowed, used, retry_after_seconds):
        self.allowed = allowed
        self.used = used
        self.retry_after_seconds = retry_after_seconds

    def __repr__(self):
        return (
            f"RateLimitDecision(allowed={self.allowed}, used={self.used}, "
            f"retry_after={self.retry_after_seconds:.3f}s)"
        )


class SlidingWindowRateLimiter:
    def __init__(self, client, key, limit, window_seconds):
        self.client = client
        self.key = key
        self.limit = limit
        self.window_ms = int(window_seconds * 1000)
        self._script = client.register_script(_SLIDING_WINDOW_LUA)

    def acquire(self):
        """
        Try to take one slot. Returns a RateLimitDecision. Never sleeps and never
        blocks: a denied caller is told how long to wait so it can reschedule.
        """
        now_ms = int(time.time() * 1000)
        member = f"{now_ms}-{uuid.uuid4().hex}"  # unique so ZADD never collides
        try:
            allowed, used, retry_after_ms = self._script(
                keys=[self.key],
                args=[now_ms, self.window_ms, self.limit, member],
            )
        except redis.RedisError:
            # Fail closed: better to delay an email than to blow the hard limit.
            return RateLimitDecision(False, self.limit, self.window_ms / 1000.0)

        return RateLimitDecision(
            allowed=bool(allowed),
            used=int(used),
            retry_after_seconds=max(0.0, retry_after_ms / 1000.0),
        )

    def reset(self):
        """Clear the window. Only used by tests to start from a clean slate."""
        self.client.delete(self.key)
