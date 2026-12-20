"""Budgets on one-time pre-key claims.

A sender fetches a peer's bundle when it opens a session with them, and the
fetch consumes one of the peer's one-time pre-keys. The route has no cost of its
own, so without a budget a caller can repeat it until the peer's pool is empty
and every first message to that person falls back to X3DH without a one-time
key (IL-DE-007).

Four limits, all enforced together, all set by the repository owner:

- 3 claims per (requester, target) per hour
- 10 claims per (requester, target) per 24 hours
- 30 claims per target per hour, across all requesters
- 100 claims per target per 24 hours, across all requesters

They are counters in Redis, which every worker shares, so the budget is the
deployment's and not one process's. A request reserves before the claim runs: a
rejection therefore never consumes a key. If Redis cannot answer, the request is
refused rather than served uncounted - a limiter that silently steps aside when
its store is down is decoration.
"""
from __future__ import annotations

from uuid import UUID

from redis.exceptions import RedisError

from app.core.redis import redis_otp

PAIR_HOURLY_LIMIT = 3
PAIR_DAILY_LIMIT = 10
TARGET_HOURLY_LIMIT = 30
TARGET_DAILY_LIMIT = 100

HOUR_SECONDS = 3600
DAY_SECONDS = 86400


class ClaimBudgetExceeded(Exception):
    """The caller has spent its budget for this window.

    Carries how long to wait so the route can answer 429 with a `Retry-After`
    the client can act on, rather than a bare refusal it has to guess at.
    """

    def __init__(self, retry_after: int) -> None:
        super().__init__("pre-key claim budget exceeded")
        self.retry_after = max(1, int(retry_after))


class ClaimLimiterUnavailable(Exception):
    """The budget could not be checked, so the claim is not attempted."""


def _budgets(requester: UUID, target: UUID) -> list[tuple[str, int, int]]:
    """Every counter this claim has to fit inside, most local first."""
    pair = f"{requester}:{target}"
    return [
        (f"prekey:pair:h:{pair}", PAIR_HOURLY_LIMIT, HOUR_SECONDS),
        (f"prekey:pair:d:{pair}", PAIR_DAILY_LIMIT, DAY_SECONDS),
        (f"prekey:target:h:{target}", TARGET_HOURLY_LIMIT, HOUR_SECONDS),
        (f"prekey:target:d:{target}", TARGET_DAILY_LIMIT, DAY_SECONDS),
    ]


async def _rollback(redis, keys: list[str]) -> None:
    """Give back every counter this request took, so a refusal costs nothing.

    Best effort on purpose: if the store is failing, the rollback is failing
    too, and the request is refused either way.
    """
    for key in reversed(keys):
        try:
            await redis.decr(key)
        except (RedisError, AttributeError):
            return


async def _retry_after(redis, key: str, window: int) -> int:
    try:
        ttl = await redis.ttl(key)
    except RedisError:
        return window
    return ttl if isinstance(ttl, int) and ttl > 0 else window


async def reserve(*, requester: UUID, target: UUID, redis=None) -> None:
    """Take one unit of every budget, or raise.

    Incrementing and then giving back is what makes this safe without a Lua
    script: every request that ends over a limit rolls its own increments back,
    so the counters hold the number of live reservations and a request that was
    refused leaves no trace. Two requests that both end over the limit both roll
    back, and the successes still cannot exceed the limit.
    """
    store = redis if redis is not None else redis_otp
    taken: list[str] = []

    for key, limit, window in _budgets(requester, target):
        try:
            value = await store.incr(key)
            # Taken before the expiry is set, so a failure there gives this
            # counter back too instead of leaving it at 1 with no TTL - a
            # counter that would then never expire and would spend that
            # window's budget forever (round 13).
            taken.append(key)
            # The TTL is also set when a counter exists without one, which is
            # what a half-finished earlier request can leave behind. Without
            # this the window never resets and the budget is spent for good.
            if value == 1 or await store.ttl(key) < 0:
                await store.expire(key, window)
        except RedisError as exc:
            await _rollback(store, taken)
            raise ClaimLimiterUnavailable() from exc

        if value > limit:
            retry_after = await _retry_after(store, key, window)
            await _rollback(store, taken)
            raise ClaimBudgetExceeded(retry_after)
