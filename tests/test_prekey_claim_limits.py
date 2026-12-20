"""Budgets on one-time pre-key claims.

IL-DE-007. A sender fetches a peer's bundle once per session, and each fetch
consumes one of the peer's one-time pre-keys. The route had no cost, so a caller
could repeat it until the pool was empty and every first message to that person
fell back to X3DH without a one-time key.

Four limits, all enforced together and all set by the repository owner: 3 per
(requester, target) per hour, 10 per pair per 24 hours, 30 per target per hour
across all requesters, and 100 per target per 24 hours. A rejection happens
before any key is claimed, so a refused request costs the peer nothing, and a
Redis failure refuses the request rather than serving it uncounted.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from redis.exceptions import RedisError
from sqlalchemy import func, select

from app.api.routes import keys as keys_routes
from app.core.database import get_db
from app.core.security import create_access_token
from app.models import OneTimePreKey, User, UserKeyBundle, UserSession
from app.services import prekey_limits
from tests.conftest import requires_db
from tests.fakes import FakeRedis

pytestmark = [requires_db, pytest.mark.asyncio]


def _pair(requester, target):
    return f"{requester}:{target}"


# ── The budgets themselves ──────────────────────────────────────────────────

async def test_three_claims_per_pair_per_hour():
    redis = FakeRedis()
    requester, target = uuid4(), uuid4()

    for _ in range(prekey_limits.PAIR_HOURLY_LIMIT):
        await prekey_limits.reserve(requester=requester, target=target, redis=redis)

    with pytest.raises(prekey_limits.ClaimBudgetExceeded) as exc:
        await prekey_limits.reserve(requester=requester, target=target, redis=redis)
    assert exc.value.retry_after >= 1


async def test_a_refusal_leaves_the_counters_where_the_successes_left_them():
    redis = FakeRedis()
    requester, target = uuid4(), uuid4()
    for _ in range(prekey_limits.PAIR_HOURLY_LIMIT):
        await prekey_limits.reserve(requester=requester, target=target, redis=redis)

    with pytest.raises(prekey_limits.ClaimBudgetExceeded):
        await prekey_limits.reserve(requester=requester, target=target, redis=redis)

    pair_key = f"prekey:pair:h:{_pair(requester, target)}"
    assert int(redis.store[pair_key]) == prekey_limits.PAIR_HOURLY_LIMIT
    target_key = f"prekey:target:h:{target}"
    assert int(redis.store[target_key]) == prekey_limits.PAIR_HOURLY_LIMIT


async def test_ten_claims_per_pair_per_day():
    redis = FakeRedis()
    requester, target = uuid4(), uuid4()
    daily_key = f"prekey:pair:d:{_pair(requester, target)}"
    redis.store[daily_key] = str(prekey_limits.PAIR_DAILY_LIMIT)

    with pytest.raises(prekey_limits.ClaimBudgetExceeded):
        await prekey_limits.reserve(requester=requester, target=target, redis=redis)
    assert int(redis.store.get(f"prekey:pair:h:{_pair(requester, target)}", "0")) == 0


async def test_thirty_claims_per_target_per_hour_across_requesters():
    redis = FakeRedis()
    target = uuid4()
    for _ in range(prekey_limits.TARGET_HOURLY_LIMIT):
        await prekey_limits.reserve(requester=uuid4(), target=target, redis=redis)

    with pytest.raises(prekey_limits.ClaimBudgetExceeded):
        await prekey_limits.reserve(requester=uuid4(), target=target, redis=redis)


async def test_a_hundred_claims_per_target_per_day_across_requesters():
    redis = FakeRedis()
    target = uuid4()
    redis.store[f"prekey:target:d:{target}"] = str(prekey_limits.TARGET_DAILY_LIMIT)

    with pytest.raises(prekey_limits.ClaimBudgetExceeded):
        await prekey_limits.reserve(requester=uuid4(), target=target, redis=redis)


async def test_concurrent_requests_cannot_exceed_the_limit():
    redis = FakeRedis()
    requester, target = uuid4(), uuid4()
    outcomes: list[str] = []

    async def claim():
        try:
            await prekey_limits.reserve(requester=requester, target=target, redis=redis)
            outcomes.append("ok")
        except prekey_limits.ClaimBudgetExceeded:
            outcomes.append("refused")

    await asyncio.gather(*[claim() for _ in range(12)])

    assert outcomes.count("ok") == prekey_limits.PAIR_HOURLY_LIMIT
    assert outcomes.count("refused") == 12 - prekey_limits.PAIR_HOURLY_LIMIT


async def test_redis_failure_fails_closed():
    class BrokenRedis(FakeRedis):
        async def incr(self, key):
            raise RedisError("connection refused")

    with pytest.raises(prekey_limits.ClaimLimiterUnavailable):
        await prekey_limits.reserve(
            requester=uuid4(), target=uuid4(), redis=BrokenRedis()
        )


# ── The route ──────────────────────────────────────────────────────────────

async def _person(db, name: str) -> User:
    user = User(
        phone_number="+" + str(uuid4().int)[:18],
        full_name=name,
        hashed_military_id="synthetic",
        hashed_password="synthetic",
    )
    db.add(user)
    await db.flush()
    return user


@pytest_asyncio.fixture
async def world(db, monkeypatch):
    redis = FakeRedis()
    monkeypatch.setattr(prekey_limits, "redis_otp", redis)

    app = FastAPI()
    app.include_router(keys_routes.router, prefix="/api/v1")

    async def database():
        yield db
        await db.flush()

    app.dependency_overrides[get_db] = database

    people: dict[str, User] = {}
    headers: dict[str, dict[str, str]] = {}
    for name in ("requester", "target"):
        user = await _person(db, name)
        session = UserSession(
            user_id=user.id,
            refresh_token_hash=uuid4().hex,
            ip_address="127.0.0.1",
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
        db.add(session)
        await db.flush()
        people[name] = user
        headers[name] = {
            "Authorization": "Bearer "
            + create_access_token(user.id, user.token_version, user.role, session.id)
        }

    target = people["target"]
    db.add(UserKeyBundle(
        user_id=target.id,
        registration_id=1234,
        identity_key="aWRlbnRpdHk=",
        signed_prekey_id=1,
        signed_prekey_public="c2lnbmVk",
        signed_prekey_signature="c2ln",
    ))
    for key_id in range(10):
        db.add(OneTimePreKey(user_id=target.id, key_id=key_id, public_key="cHJla2V5"))
    await db.flush()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield {"db": db, "client": client, "people": people, "headers": headers,
               "redis": redis}


async def fetch(world, who: str, target_id):
    return await world["client"].get(
        f"/api/v1/keys/bundle/{target_id}", headers=world["headers"][who]
    )


async def _prekey_rows(world) -> int:
    return await world["db"].scalar(select(func.count()).select_from(OneTimePreKey))


async def test_a_legitimate_first_contact_still_works(world):
    target = world["people"]["target"]

    response = await fetch(world, "requester", target.id)

    assert response.status_code == 200
    assert response.json()["one_time_prekey"] is not None
    assert await _prekey_rows(world) == 9


async def test_the_fourth_claim_in_an_hour_is_refused_and_costs_no_key(world):
    target = world["people"]["target"]
    for _ in range(prekey_limits.PAIR_HOURLY_LIMIT):
        assert (await fetch(world, "requester", target.id)).status_code == 200

    before = await _prekey_rows(world)
    response = await fetch(world, "requester", target.id)

    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) >= 1
    assert await _prekey_rows(world) == before


async def test_redis_down_refuses_the_claim_and_costs_no_key(world, monkeypatch):
    target = world["people"]["target"]

    class BrokenRedis(FakeRedis):
        async def incr(self, key):
            raise RedisError("connection refused")

    monkeypatch.setattr(prekey_limits, "redis_otp", BrokenRedis())
    before = await _prekey_rows(world)

    response = await fetch(world, "requester", target.id)

    assert response.status_code == 503
    assert await _prekey_rows(world) == before


async def test_a_counter_is_never_left_without_an_expiry():
    """Round 13: if setting the expiry fails, the counter goes back too.

    A counter left at 1 with no TTL never expires, and every later claim
    increments it further without ever setting one, so that window's budget is
    spent forever. The counter is taken before the expiry is set so the
    rollback covers it.
    """

    class ExpireBroken(FakeRedis):
        async def expire(self, key, seconds):
            raise RedisError("cannot set expiry")

    redis = ExpireBroken()
    requester, target = uuid4(), uuid4()

    with pytest.raises(prekey_limits.ClaimLimiterUnavailable):
        await prekey_limits.reserve(requester=requester, target=target, redis=redis)

    pair_key = f"prekey:pair:h:{_pair(requester, target)}"
    assert int(redis.store.get(pair_key, "0")) == 0


async def test_a_counter_without_a_ttl_gets_one():
    class NoTtlRedis(FakeRedis):
        async def ttl(self, key):
            return -1

        async def expire(self, key, seconds):
            self.expired = getattr(self, "expired", []) + [key]
            return True

    redis = NoTtlRedis()
    redis.store["prekey:pair:h:seeded"] = "1"
    requester, target = uuid4(), uuid4()

    await prekey_limits.reserve(requester=requester, target=target, redis=redis)

    assert f"prekey:pair:h:{_pair(requester, target)}" in redis.expired
