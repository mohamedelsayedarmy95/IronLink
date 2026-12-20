"""A frame's client_ref must be a string that fits the column.

IL-DE-006. `client_ref` is the idempotency key a client resends with, and it is
stored in a `String(64)` column. The WebSocket path takes it straight off a raw
JSON frame and hands it to the services, which used to store it without looking
at it. A value that is not a string, or one longer than the column, reached
PostgreSQL and came back as a DBAPIError - `StringDataRightTruncationError` for
the length, a type error for the rest. The socket handler catches the errors it
knows about and not this one, so the caller's connection dropped instead of the
frame being refused.

The bound lives in the services, where both transports and every frame type
meet, the same way `validate_destruct_after_seconds` does.
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.models import Group, GroupMember, GroupRole, Message, User
from app.services import group_message_service, message_service, reaction_service
from tests.conftest import requires_db

pytestmark = [requires_db, pytest.mark.asyncio]

TOO_LONG = "r" * 65


async def _user(db, name: str) -> User:
    user = User(
        phone_number="+" + str(uuid4().int)[:18],
        full_name=name,
        hashed_military_id="synthetic",
        hashed_password="synthetic",
    )
    db.add(user)
    await db.flush()
    return user


async def _dm(db, sender: User, recipient: User) -> Message:
    message = Message(
        sender_id=sender.id,
        recipient_id=recipient.id,
        message_type="text",
        content_ciphertext="ciphertext",
        status="sent",
    )
    db.add(message)
    await db.flush()
    return message


async def _group_with_member(db, member: User) -> Group:
    group = Group(name="bounds", group_type="task_force")
    db.add(group)
    await db.flush()
    db.add(GroupMember(
        group_id=group.id, user_id=member.id, role=GroupRole.OWNER,
        joined_at=datetime.now(timezone.utc),
    ))
    await db.flush()
    return group


# ── Direct messages ─────────────────────────────────────────────────────────

async def test_a_long_client_ref_is_refused_on_a_direct_message(db):
    alice = await _user(db, "alice")
    bob = await _user(db, "bob")

    with pytest.raises(message_service.InvalidClientRef):
        await message_service.save_message(
            db, sender_id=alice.id, recipient_id=bob.id, group_id=None,
            message_type="text", content_ciphertext="ciphertext",
            client_ref=TOO_LONG,
        )


async def test_a_non_string_client_ref_is_refused_on_a_direct_message(db):
    alice = await _user(db, "alice")
    bob = await _user(db, "bob")

    with pytest.raises(message_service.InvalidClientRef):
        await message_service.save_message(
            db, sender_id=alice.id, recipient_id=bob.id, group_id=None,
            message_type="text", content_ciphertext="ciphertext",
            client_ref=12345,
        )


async def test_a_client_ref_that_fits_is_stored(db):
    alice = await _user(db, "alice")
    bob = await _user(db, "bob")
    fits = "r" * 64

    message = await message_service.save_message(
        db, sender_id=alice.id, recipient_id=bob.id, group_id=None,
        message_type="text", content_ciphertext="ciphertext",
        client_ref=fits,
    )
    assert message.client_ref == fits


# ── Reactions, which is how the defect was found ────────────────────────────

async def test_a_long_client_ref_is_refused_on_a_reaction(db):
    alice = await _user(db, "alice")
    bob = await _user(db, "bob")
    message = await _dm(db, alice, bob)

    with pytest.raises(message_service.InvalidClientRef):
        await reaction_service.set_reaction(
            db, sender_id=bob.id, target_id=message.id, recipient_id=alice.id,
            group_id=None, content_ciphertext="ciphertext", client_ref=TOO_LONG,
        )


# ── Group messages go through a different service, so they get their own ────

async def test_a_long_client_ref_is_refused_on_a_group_message(db):
    member = await _user(db, "member")
    group = await _group_with_member(db, member)

    with pytest.raises(message_service.InvalidClientRef):
        await group_message_service.save_group_message(
            db, group_id=group.id, sender_id=member.id, message_type="text",
            content_ciphertext="ciphertext", client_ref=TOO_LONG,
        )


async def test_the_bound_accepts_none_and_rejects_bad_types_directly(db):
    assert message_service.validate_client_ref(None) is None
    assert message_service.validate_client_ref("ref_1") == "ref_1"
    for bad in (1, 1.5, True, b"bytes", ["ref"], {"ref": 1}):
        with pytest.raises(message_service.InvalidClientRef):
            message_service.validate_client_ref(bad)
    with pytest.raises(message_service.InvalidClientRef):
        message_service.validate_client_ref(TOO_LONG)


# ── The neighbouring fields, round 7 ───────────────────────────────────────
#
# Round 7 of the independent review found the same mechanism one field over:
# `content`, `media_key` and `media_mime` come off the same raw frame and reach
# a Text, a String(500) and a String(100) column with no check. A probe against
# PostgreSQL 16 before the fix: an integer content raises DataError, a
# 600-character media_key raises StringDataRightTruncationError, an integer
# media_mime raises DataError and a 200-character one truncates. The HTTP
# route validates these through its Pydantic schema; the socket path does not.
# The same bound now lives where both transports meet.

async def test_a_non_string_content_is_refused(db):
    alice = await _user(db, "alice")
    bob = await _user(db, "bob")

    with pytest.raises(message_service.InvalidMessageField):
        await message_service.save_message(
            db, sender_id=alice.id, recipient_id=bob.id, group_id=None,
            message_type="text", content_ciphertext=123,
        )


async def test_a_media_key_over_the_column_is_refused(db):
    alice = await _user(db, "alice")
    bob = await _user(db, "bob")

    with pytest.raises(message_service.InvalidMessageField):
        await message_service.save_message(
            db, sender_id=alice.id, recipient_id=bob.id, group_id=None,
            message_type="image", content_ciphertext="ciphertext",
            media_object_key="k" * 501,
        )


async def test_a_non_string_media_key_is_refused(db):
    alice = await _user(db, "alice")
    bob = await _user(db, "bob")

    with pytest.raises(message_service.InvalidMessageField):
        await message_service.save_message(
            db, sender_id=alice.id, recipient_id=bob.id, group_id=None,
            message_type="image", content_ciphertext="ciphertext",
            media_object_key=42,
        )


async def test_a_media_mime_over_the_column_is_refused(db):
    alice = await _user(db, "alice")
    bob = await _user(db, "bob")

    with pytest.raises(message_service.InvalidMessageField):
        await message_service.save_message(
            db, sender_id=alice.id, recipient_id=bob.id, group_id=None,
            message_type="image", content_ciphertext="ciphertext",
            media_mime_type="m" * 101,
        )


async def test_values_that_fit_are_stored(db):
    alice = await _user(db, "alice")
    bob = await _user(db, "bob")

    message = await message_service.save_message(
        db, sender_id=alice.id, recipient_id=bob.id, group_id=None,
        message_type="image", content_ciphertext="c" * 5000,
        media_object_key="k" * 500, media_mime_type="image/jpeg",
    )
    assert len(message.content_ciphertext) == 5000
    assert message.media_object_key == "k" * 500
    assert message.media_mime_type == "image/jpeg"
