"""Who may ask about a one-to-one conversation's AI consent.

The group scope was fixed first (IL-DE-001). The direct scope had the same
hole: the consent check read both parties' rows but never asked whether the two
people had any relationship at all, and the refusal named the other person. So
anyone holding a user id could learn that the account existed, its owner's full
name, and whether they had agreed to AI processing, without ever having
exchanged a message with them.

IL-DE-002. The relationship is defined as: a stored one-to-one message on the
server in either direction. A known id, a saved number, a search, a pending
chat or an unanswered request are none of those things, and a block in either
direction ends the relationship.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from app.api.routes import ai
from app.core.database import get_db
from app.core.security import create_access_token
from app.models import Message, User, UserBlock, UserSession
from app.services import ai_consent_service, message_service
from tests.conftest import requires_db

pytestmark = [requires_db, pytest.mark.asyncio]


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


async def _conversation(db, a: User, b: User) -> Message:
    message = Message(
        sender_id=a.id,
        recipient_id=b.id,
        message_type="text",
        content_ciphertext="ciphertext",
        status="sent",
    )
    db.add(message)
    await db.flush()
    return message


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
    for name in ("alice", "bob", "stranger"):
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

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield {"db": db, "client": client, "people": people, "headers": headers}


async def request(world, who: str, method: str, path: str, **kwargs):
    return await world["client"].request(
        method, "/api/v1" + path, headers=world["headers"].get(who, {}), **kwargs
    )


async def both_consent(world, a: User, b: User) -> None:
    db = world["db"]
    await ai_consent_service.grant(
        db, user_id=a.id, scope_type="direct", scope_id=b.id
    )
    await ai_consent_service.grant(
        db, user_id=b.id, scope_type="direct", scope_id=a.id
    )


# ── With no relationship, nothing about the other account is revealed ────────

async def test_a_stranger_learns_nothing_about_the_peer(world):
    alice = world["people"]["alice"]
    bob = world["people"]["bob"]

    response = await request(world, "stranger", "GET", f"/ai/consent?peer_id={bob.id}")

    assert response.status_code == 200
    body = response.json()
    assert body["granted"] is False
    assert body["everyone_agreed"] is False
    assert body["waiting_on"] == []
    # The body must not carry the name either, whatever the status.
    assert bob.full_name not in response.text
    assert str(alice.id) not in response.text


async def test_a_stranger_cannot_use_the_peer_for_ai(world):
    bob = world["people"]["bob"]

    response = await request(
        world, "stranger", "POST", f"/ai/chats/{bob.id}/summary", json={}
    )

    assert response.status_code == 404
    assert bob.full_name not in response.text


# ── A real conversation is the relationship ─────────────────────────────────

async def test_an_existing_conversation_is_enough(world):
    alice = world["people"]["alice"]
    bob = world["people"]["bob"]
    await _conversation(world["db"], alice, bob)
    await _conversation(world["db"], bob, alice)
    await both_consent(world, alice, bob)

    response = await request(world, "alice", "GET", f"/ai/consent?peer_id={bob.id}")

    assert response.status_code == 200
    assert response.json()["everyone_agreed"] is True


async def test_one_message_from_each_side_is_a_conversation(world):
    alice = world["people"]["alice"]
    bob = world["people"]["bob"]
    await _conversation(world["db"], bob, alice)
    await _conversation(world["db"], alice, bob)

    assert await ai_consent_service.has_direct_relationship(
        world["db"], user_id=alice.id, peer_id=bob.id
    )


async def test_consent_withdrawn_is_reported_inside_a_conversation(world):
    alice = world["people"]["alice"]
    bob = world["people"]["bob"]
    await _conversation(world["db"], alice, bob)
    await _conversation(world["db"], bob, alice)
    await both_consent(world, alice, bob)
    await ai_consent_service.revoke(
        world["db"], user_id=bob.id, scope_type="direct", scope_id=alice.id
    )

    response = await request(world, "alice", "GET", f"/ai/consent?peer_id={bob.id}")

    assert response.status_code == 200
    body = response.json()
    assert body["everyone_agreed"] is False
    assert body["waiting_on"] == [bob.full_name]


# ── A block ends the relationship ───────────────────────────────────────────

async def test_a_block_ends_the_relationship(world):
    alice = world["people"]["alice"]
    bob = world["people"]["bob"]
    await _conversation(world["db"], alice, bob)
    await _conversation(world["db"], bob, alice)
    await both_consent(world, alice, bob)
    world["db"].add(UserBlock(blocker_id=bob.id, blocked_id=alice.id))
    await world["db"].flush()

    response = await request(world, "alice", "GET", f"/ai/consent?peer_id={bob.id}")

    assert response.status_code == 200
    body = response.json()
    assert body["everyone_agreed"] is False
    assert body["waiting_on"] == []
    assert bob.full_name not in response.text


# ── Own consent is always the user's to manage ──────────────────────────────

async def test_a_user_can_always_manage_their_own_consent(world):
    bob = world["people"]["bob"]

    response = await request(
        world, "stranger", "PUT", "/ai/consent",
        json={"peer_id": str(bob.id), "granted": True},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["granted"] is True
    assert bob.full_name not in response.text


# ── Messaging is not gated by any of this ───────────────────────────────────

async def test_starting_a_new_conversation_is_not_gated(world):
    alice = world["people"]["alice"]
    stranger = world["people"]["stranger"]

    message = await message_service.save_message(
        world["db"],
        sender_id=alice.id,
        recipient_id=stranger.id,
        group_id=None,
        message_type="text",
        content_ciphertext="ciphertext",
    )

    assert message is not None and message.recipient_id == stranger.id


# ── Only a conversation is a conversation ───────────────────────────────────
#
# Round 10 of the independent review found the predicate too loose: it counted
# any row with no group id, so a sender-key distribution row between two members
# of the same group, a reaction left behind by a deleted message, or a
# destructed message as the only row each looked like a conversation. None of
# them is one. The predicate now counts content message types only, and only
# while the message is still visible.

async def _row(db, *, sender: User, recipient: User, message_type: str, **extra) -> Message:
    fields = {"status": "sent", **extra}
    message = Message(
        sender_id=sender.id,
        recipient_id=recipient.id,
        message_type=message_type,
        content_ciphertext="ciphertext",
        **fields,
    )
    db.add(message)
    await db.flush()
    return message


async def test_a_sender_key_row_is_not_a_conversation(world):
    alice = world["people"]["alice"]
    bob = world["people"]["bob"]
    await _row(world["db"], sender=alice, recipient=bob, message_type="skdm")

    assert not await ai_consent_service.has_direct_relationship(
        world["db"], user_id=alice.id, peer_id=bob.id
    )

    response = await request(world, "alice", "GET", f"/ai/consent?peer_id={bob.id}")
    assert response.json()["waiting_on"] == []
    assert bob.full_name not in response.text


async def test_a_reaction_row_is_not_a_conversation(world):
    alice = world["people"]["alice"]
    bob = world["people"]["bob"]
    await _row(world["db"], sender=alice, recipient=bob, message_type="reaction")

    assert not await ai_consent_service.has_direct_relationship(
        world["db"], user_id=alice.id, peer_id=bob.id
    )


async def test_a_system_row_is_not_a_conversation(world):
    alice = world["people"]["alice"]
    bob = world["people"]["bob"]
    await _row(world["db"], sender=alice, recipient=bob, message_type="system")

    assert not await ai_consent_service.has_direct_relationship(
        world["db"], user_id=alice.id, peer_id=bob.id
    )


async def test_a_destructed_message_is_not_a_conversation(world):
    alice = world["people"]["alice"]
    bob = world["people"]["bob"]
    await _row(
        world["db"], sender=alice, recipient=bob, message_type="text",
        is_destructed=True,
    )

    assert not await ai_consent_service.has_direct_relationship(
        world["db"], user_id=alice.id, peer_id=bob.id
    )


async def test_an_expired_message_is_not_a_conversation(world):
    alice = world["people"]["alice"]
    bob = world["people"]["bob"]
    await _row(
        world["db"], sender=alice, recipient=bob, message_type="text",
        destruct_after_seconds=60,
        destruct_at=datetime.now(timezone.utc) - timedelta(minutes=5),
    )

    assert not await ai_consent_service.has_direct_relationship(
        world["db"], user_id=alice.id, peer_id=bob.id
    )


# ── A saved number is not a relationship ────────────────────────────────────
#
# ContactRelation is a one-way address-book link: having someone's number saved
# says nothing about whether they have ever spoken to you, and nothing about
# whether they agreed to anything. The owner's contract is explicit that it is
# never enough on its own.

async def test_a_saved_contact_is_not_a_relationship(world):
    from app.models import ContactRelation

    alice = world["people"]["alice"]
    bob = world["people"]["bob"]
    world["db"].add(ContactRelation(owner_id=alice.id, contact_user_id=bob.id, source="phone"))
    await world["db"].flush()

    assert not await ai_consent_service.has_direct_relationship(
        world["db"], user_id=alice.id, peer_id=bob.id
    )

    response = await request(world, "alice", "GET", f"/ai/consent?peer_id={bob.id}")
    assert response.status_code == 200
    assert response.json()["waiting_on"] == []
    assert bob.full_name not in response.text


# ── Repeating the request changes nothing ───────────────────────────────────

async def test_repeated_and_concurrent_requests_stay_neutral(world):
    import asyncio

    bob = world["people"]["bob"]

    async def ask():
        return await request(
            world, "stranger", "GET", f"/ai/consent?peer_id={bob.id}"
        )

    responses = await asyncio.gather(*[ask() for _ in range(5)])
    for response in responses:
        assert response.status_code == 200
        body = response.json()
        assert body["everyone_agreed"] is False
        assert body["waiting_on"] == []
        assert bob.full_name not in response.text

    # A second round after the first must answer the same way.
    again = await ask()
    assert again.json()["waiting_on"] == []


# ── One side is not enough ──────────────────────────────────────────────────
#
# The owner's ruling after review round 11: revealing the other party's
# identity or consent state needs a real direct message from each side to the
# other. One message from one side is something a stranger can produce on
# demand, and it says nothing about whether the other person took part. A reply
# is not required specifically - what is required is an independent message in
# each direction.

async def test_one_message_from_the_caller_is_not_a_relationship(world):
    alice = world["people"]["alice"]
    bob = world["people"]["bob"]
    await _conversation(world["db"], alice, bob)

    assert not await ai_consent_service.has_direct_relationship(
        world["db"], user_id=alice.id, peer_id=bob.id
    )

    response = await request(world, "alice", "GET", f"/ai/consent?peer_id={bob.id}")
    assert response.json()["waiting_on"] == []
    assert bob.full_name not in response.text


async def test_one_message_from_the_peer_is_not_a_relationship_either(world):
    alice = world["people"]["alice"]
    bob = world["people"]["bob"]
    await _conversation(world["db"], bob, alice)

    assert not await ai_consent_service.has_direct_relationship(
        world["db"], user_id=alice.id, peer_id=bob.id
    )


async def test_a_failed_message_does_not_count(world):
    alice = world["people"]["alice"]
    bob = world["people"]["bob"]
    await _row(world["db"], sender=alice, recipient=bob, message_type="text")
    await _row(
        world["db"], sender=bob, recipient=alice, message_type="text",
        status="failed",
    )

    assert not await ai_consent_service.has_direct_relationship(
        world["db"], user_id=alice.id, peer_id=bob.id
    )


async def test_a_deleted_message_does_not_count_towards_the_exchange(world):
    alice = world["people"]["alice"]
    bob = world["people"]["bob"]
    await _conversation(world["db"], alice, bob)
    await _row(
        world["db"], sender=bob, recipient=alice, message_type="text",
        deleted_for_everyone=True,
    )

    assert not await ai_consent_service.has_direct_relationship(
        world["db"], user_id=alice.id, peer_id=bob.id
    )
