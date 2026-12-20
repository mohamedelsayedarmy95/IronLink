"""Who is allowed to ask about a group's AI consent state.

Every AI endpoint has to say who has not agreed yet, because a refusal that
names nobody is a refusal the user cannot act on. For a member that answer is
the point of the feature. For anyone else it is the group's roster: the same
list of names the group's own routes keep behind membership.

So the scope check has to run before any of it is read, and it has to run
before a consent row is written too - a stranger's row is still state.

IL-DE-001. Regression: before the fix, GET returned 200 with the member's
name in `waiting_on`, and PUT created the outsider's consent row.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import select

from app.api.routes import ai
from app.core.database import get_db
from app.core.security import create_access_token
from app.models import AiConsent, Group, GroupMember, GroupRole, User, UserSession
from app.services import ai_consent_service
from tests.conftest import requires_db

pytestmark = [requires_db, pytest.mark.asyncio]


@pytest_asyncio.fixture
async def world(db):
    app = FastAPI()
    app.include_router(ai.router, prefix="/api/v1")

    async def database():
        yield db
        await db.flush()

    app.dependency_overrides[get_db] = database

    people: dict[str, User] = {}
    headers: dict[str, dict[str, str]] = {}
    for name in ("member", "outsider"):
        user = User(
            phone_number="+" + str(uuid4().int)[:18],
            full_name=name,
            hashed_military_id="synthetic",
            hashed_password="synthetic",
        )
        db.add(user)
        await db.flush()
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

    group = Group(name="consent scope", group_type="task_force")
    db.add(group)
    await db.flush()
    db.add(GroupMember(
        group_id=group.id,
        user_id=people["member"].id,
        role=GroupRole.OWNER,
        joined_at=datetime.now(timezone.utc),
    ))
    await db.flush()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield {
            "db": db,
            "client": client,
            "people": people,
            "headers": headers,
            "group": group,
        }


async def request(world, who: str, method: str, path: str, **kwargs):
    return await world["client"].request(
        method, "/api/v1" + path, headers=world["headers"].get(who, {}), **kwargs
    )


# ── A non-member gets the answer an unknown id gets ──────────────────────────

async def test_a_non_member_cannot_read_a_groups_consent_state(world):
    response = await request(
        world, "outsider", "GET", f"/ai/consent?group_id={world['group'].id}"
    )

    assert response.status_code == 404
    # Not just the status: the body must not carry the roster either.
    assert "waiting_on" not in response.text
    assert world["people"]["member"].full_name not in response.text


async def test_a_non_member_cannot_write_consent_for_a_group(world):
    response = await request(
        world,
        "outsider",
        "PUT",
        "/ai/consent",
        json={"granted": True, "group_id": str(world["group"].id)},
    )

    assert response.status_code == 404
    rows = (
        await world["db"].scalars(
            select(AiConsent).where(
                AiConsent.user_id == world["people"]["outsider"].id
            )
        )
    ).all()
    assert rows == []


async def test_a_non_member_cannot_use_a_group_to_reach_the_ai_provider(world):
    """The same refusal, on the endpoints that send text onward."""
    response = await request(
        world,
        "outsider",
        "POST",
        "/ai/translate",
        json={"text": "hello", "target_lang": "arb_Arab",
              "group_id": str(world["group"].id)},
    )

    assert response.status_code == 404
    assert "waiting_on" not in response.text


# ── A member still gets the answer the feature exists to give ────────────────

async def test_a_member_still_sees_the_group_state(world):
    response = await request(
        world, "member", "GET", f"/ai/consent?group_id={world['group'].id}"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["everyone_agreed"] is False
    assert body["total_participants"] == 1


async def test_a_member_can_record_their_own_consent(world):
    response = await request(
        world,
        "member",
        "PUT",
        "/ai/consent",
        json={"granted": True, "group_id": str(world["group"].id)},
    )

    assert response.status_code == 200
    assert response.json()["granted"] is True


# ── The service refuses on its own, not only at the route ────────────────────

async def test_the_service_refuses_a_non_member(world):
    with pytest.raises(ai_consent_service.NotAMember):
        await ai_consent_service.require_group(
            world["db"],
            group_id=world["group"].id,
            user_id=world["people"]["outsider"].id,
        )
