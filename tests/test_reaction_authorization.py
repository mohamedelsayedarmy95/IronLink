"""Who may react to a message.

A reaction is stored as a message that points at another message, so writing
one is a write into that conversation. The service used to check only that the
target existed and was still visible - never that the person reacting was in
the conversation. "If they could not see it, they could not have obtained its
id" was the reasoning, and it is an assumption about ids rather than a check.

The socket path makes the consequence concrete: a reaction frame carries the
group id, and the handler publishes the result to every member of that group.
So an outsider with one message id could put a row in someone else's
conversation and push a frame to everyone in a group they are not in
(IL-DE-005).
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from sqlalchemy import select

from app.models import Group, GroupMember, GroupRole, Message, User
from app.services import reaction_service
from tests.conftest import requires_db

pytestmark = [requires_db, pytest.mark.asyncio]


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


async def _group_message(db, sender: User, group: Group) -> Message:
    message = Message(
        sender_id=sender.id,
        group_id=group.id,
        message_type="text",
        content_ciphertext="ciphertext",
        status="sent",
    )
    db.add(message)
    await db.flush()
    return message


# ── A direct conversation belongs to the two people in it ───────────────────

async def test_an_outsider_cannot_react_to_a_direct_message(db):
    alice = await _user(db, "alice")
    bob = await _user(db, "bob")
    outsider = await _user(db, "outsider")
    message = await _dm(db, alice, bob)

    with pytest.raises(reaction_service.ReactionTargetMissing):
        await reaction_service.set_reaction(
            db,
            sender_id=outsider.id,
            target_id=message.id,
            recipient_id=bob.id,
            group_id=None,
            content_ciphertext="ciphertext",
        )


async def test_both_participants_can_react_to_a_direct_message(db):
    alice = await _user(db, "alice")
    bob = await _user(db, "bob")
    message = await _dm(db, alice, bob)

    from_bob = await reaction_service.set_reaction(
        db, sender_id=bob.id, target_id=message.id, recipient_id=alice.id,
        group_id=None, content_ciphertext="ciphertext",
    )
    assert from_bob is not None and from_bob.reply_to_id == message.id

    from_alice = await reaction_service.set_reaction(
        db, sender_id=alice.id, target_id=message.id, recipient_id=bob.id,
        group_id=None, content_ciphertext="ciphertext",
    )
    assert from_alice is not None


async def test_a_participant_cannot_file_the_reaction_elsewhere(db):
    """The conversation comes from the message, not from the caller: pointing
    the recipient at a third person would deliver the reaction to them."""
    alice = await _user(db, "alice")
    bob = await _user(db, "bob")
    carol = await _user(db, "carol")
    message = await _dm(db, alice, bob)

    with pytest.raises(reaction_service.ReactionTargetMissing):
        await reaction_service.set_reaction(
            db, sender_id=alice.id, target_id=message.id, recipient_id=carol.id,
            group_id=None, content_ciphertext="ciphertext",
        )


# ── A group message belongs to the group's members ──────────────────────────

async def test_a_non_member_cannot_react_to_a_group_message(db):
    member = await _user(db, "member")
    outsider = await _user(db, "outsider")
    group = Group(name="reactions", group_type="task_force")
    db.add(group)
    await db.flush()
    db.add(GroupMember(
        group_id=group.id, user_id=member.id, role=GroupRole.OWNER,
        joined_at=datetime.now(timezone.utc),
    ))
    await db.flush()
    message = await _group_message(db, member, group)

    with pytest.raises(reaction_service.ReactionTargetMissing):
        await reaction_service.set_reaction(
            db, sender_id=outsider.id, target_id=message.id, recipient_id=None,
            group_id=group.id, content_ciphertext="ciphertext",
        )


async def test_a_member_can_react_to_a_group_message(db):
    member = await _user(db, "member")
    group = Group(name="reactions", group_type="task_force")
    db.add(group)
    await db.flush()
    db.add(GroupMember(
        group_id=group.id, user_id=member.id, role=GroupRole.OWNER,
        joined_at=datetime.now(timezone.utc),
    ))
    await db.flush()
    message = await _group_message(db, member, group)

    reaction = await reaction_service.set_reaction(
        db, sender_id=member.id, target_id=message.id, recipient_id=None,
        group_id=group.id, content_ciphertext="ciphertext",
    )
    assert reaction is not None and reaction.reply_to_id == message.id


async def test_a_member_cannot_point_a_reaction_at_another_group(db):
    member = await _user(db, "member")
    other_owner = await _user(db, "other-owner")
    mine = Group(name="mine", group_type="task_force")
    theirs = Group(name="theirs", group_type="task_force")
    db.add_all([mine, theirs])
    await db.flush()
    db.add_all([
        GroupMember(group_id=mine.id, user_id=member.id, role=GroupRole.OWNER,
                    joined_at=datetime.now(timezone.utc)),
        GroupMember(group_id=theirs.id, user_id=other_owner.id, role=GroupRole.OWNER,
                    joined_at=datetime.now(timezone.utc)),
    ])
    await db.flush()
    message = await _group_message(db, other_owner, theirs)

    with pytest.raises(reaction_service.ReactionTargetMissing):
        await reaction_service.set_reaction(
            db, sender_id=member.id, target_id=message.id, recipient_id=None,
            group_id=mine.id, content_ciphertext="ciphertext",
        )


# ── The filed scope must match the message's own scope ──────────────────────
#
# Round 4 of the independent review found the gap this closes. A reaction frame
# carries both `to` and `group`, and the socket handler publishes on whichever
# the frame names. Checking only the field that matched the message left the
# other one free: a participant of a direct conversation could name their own
# message, name the other participant as `to`, and name a group they are not in
# as `group`. The service accepted it, the row was filed under that group, and
# the handler published it to every member of that group. The mirror case - a
# member filing a group reaction at an arbitrary person - was accepted too.
# The message's own scope now decides, and the frame must agree with it exactly.

async def test_a_direct_reaction_cannot_be_filed_under_a_group(db):
    alice = await _user(db, "alice")
    bob = await _user(db, "bob")
    victim_owner = await _user(db, "victim-owner")
    victim = Group(name="victim", group_type="task_force")
    db.add(victim)
    await db.flush()
    db.add(GroupMember(
        group_id=victim.id, user_id=victim_owner.id, role=GroupRole.OWNER,
        joined_at=datetime.now(timezone.utc),
    ))
    await db.flush()
    message = await _dm(db, alice, bob)

    with pytest.raises(reaction_service.ReactionTargetMissing):
        await reaction_service.set_reaction(
            db, sender_id=alice.id, target_id=message.id, recipient_id=bob.id,
            group_id=victim.id, content_ciphertext="ciphertext",
        )

    # Nothing was written under the victim group.
    leaked = await db.scalar(
        select(Message.id).where(Message.group_id == victim.id)
    )
    assert leaked is None


async def test_a_group_reaction_cannot_be_filed_at_a_person(db):
    member = await _user(db, "member")
    carol = await _user(db, "carol")
    group = Group(name="reactions", group_type="task_force")
    db.add(group)
    await db.flush()
    db.add(GroupMember(
        group_id=group.id, user_id=member.id, role=GroupRole.OWNER,
        joined_at=datetime.now(timezone.utc),
    ))
    await db.flush()
    message = await _group_message(db, member, group)

    with pytest.raises(reaction_service.ReactionTargetMissing):
        await reaction_service.set_reaction(
            db, sender_id=member.id, target_id=message.id, recipient_id=carol.id,
            group_id=group.id, content_ciphertext="ciphertext",
        )


# ── A note to yourself is a conversation with one participant ───────────────
#
# Round 5 of the independent review found this. `save_message` accepts a direct
# message whose sender and recipient are the same user, and nothing upstream
# refuses one. The participation set then holds a single element, so the set
# difference that used to derive "the other person" came back empty and
# `.pop()` raised KeyError: an unhandled 500 on the HTTP route, and on the
# socket path an exception the handler does not catch, so the caller's
# connection dropped. The other participant is now read from the message
# instead of derived by subtraction.

async def test_reacting_to_your_own_note_does_not_crash(db):
    alice = await _user(db, "alice")
    note = await _dm(db, alice, alice)

    reaction = await reaction_service.set_reaction(
        db, sender_id=alice.id, target_id=note.id, recipient_id=alice.id,
        group_id=None, content_ciphertext="ciphertext",
    )
    assert reaction is not None and reaction.reply_to_id == note.id


async def test_a_note_to_yourself_cannot_file_the_reaction_at_someone_else(db):
    alice = await _user(db, "alice")
    bob = await _user(db, "bob")
    note = await _dm(db, alice, alice)

    with pytest.raises(reaction_service.ReactionTargetMissing):
        await reaction_service.set_reaction(
            db, sender_id=alice.id, target_id=note.id, recipient_id=bob.id,
            group_id=None, content_ciphertext="ciphertext",
        )
