"""Who has agreed that a conversation may be sent to the AI provider.

The AI features are the one place in this product where message plaintext
leaves the device and reaches a third party. Everything here exists to make
that impossible without every affected person's agreement, and to make the
refusal explain itself rather than looking like a bug.
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AiConsent,
    AiScopeType,
    GroupMember,
    Message,
    User,
    UserBlock,
)
from app.models.message import MessageStatus, MessageType
from app.services import message_service


class NotAMember(Exception):
    """The caller is not in the group whose consent state they asked about.

    Its own exception rather than a plain refusal so the routes can answer it
    the way they answer an unknown group id - 404 - instead of confirming
    that the id is real.
    """


class NoDirectRelationship(Exception):
    """The caller and the peer have no one-to-one conversation on the server.

    Its own exception, answered the way an unknown id is answered, because a
    stranger must not learn from this whether the account exists at all.
    """


class AiConsentMissing(Exception):
    """Not everyone whose words would be transmitted has agreed.

    Carries who is still missing so the interface can say "waiting for
    Sara" rather than a bare refusal — the difference between something the
    user can act on and something that looks broken.
    """

    def __init__(self, missing: list[str], total: int) -> None:
        super().__init__("consent missing")
        self.missing = missing
        self.total = total


async def _active(
    db: AsyncSession, user_id: UUID, scope_type: str, scope_id: UUID
) -> AiConsent | None:
    return await db.scalar(
        select(AiConsent).where(
            AiConsent.user_id == user_id,
            AiConsent.scope_type == scope_type,
            AiConsent.scope_id == scope_id,
            AiConsent.revoked_at.is_(None),
        )
    )


async def has_consent(
    db: AsyncSession, *, user_id: UUID, scope_type: str, scope_id: UUID
) -> bool:
    return await _active(db, user_id, scope_type, scope_id) is not None


async def grant(
    db: AsyncSession, *, user_id: UUID, scope_type: str, scope_id: UUID
) -> AiConsent:
    """Records one person's half of the agreement.

    Re-granting after a withdrawal creates a new row rather than clearing
    the old one's revoked_at, so the periods of exposure stay distinct.
    """
    existing = await _active(db, user_id, scope_type, scope_id)
    if existing is not None:
        return existing

    consent = AiConsent(
        user_id=user_id,
        scope_type=scope_type,
        scope_id=scope_id,
        granted_at=datetime.now(timezone.utc),
    )
    db.add(consent)
    await db.commit()
    await db.refresh(consent)
    return consent


async def revoke(
    db: AsyncSession, *, user_id: UUID, scope_type: str, scope_id: UUID
) -> bool:
    """Withdraws it. Returns False if there was nothing to withdraw.

    Stamps revoked_at rather than deleting: withdrawal stops future
    transmission, it cannot un-send what already went, and the record is
    what keeps that honest.
    """
    consent = await _active(db, user_id, scope_type, scope_id)
    if consent is None:
        return False
    consent.revoked_at = datetime.now(timezone.utc)
    await db.commit()
    return True


#: The message types that mean two people actually talked. Reactions, sender
#: keys and system notices are stored as messages but are not conversation.
_CONVERSATION_MESSAGE_TYPES = (
    MessageType.TEXT.value,
    MessageType.IMAGE.value,
    MessageType.VIDEO.value,
    MessageType.AUDIO.value,
    MessageType.FILE.value,
    MessageType.LOCATION.value,
)


async def _has_message_from(
    db: AsyncSession, *, sender_id: UUID, recipient_id: UUID
) -> bool:
    """Whether this person has sent a real one-to-one message to that one.

    Content only: a reaction is a reply to something else, a sender-key row is
    key material, a system row is the server speaking, and a failed message was
    never delivered. A message that was deleted for everyone, or whose lifetime
    has ended, is gone and proves nothing.
    """
    found = await db.scalar(
        select(Message.id)
        .where(
            Message.group_id.is_(None),
            Message.sender_id == sender_id,
            Message.recipient_id == recipient_id,
            Message.deleted_for_everyone.is_(False),
            Message.message_type.in_(_CONVERSATION_MESSAGE_TYPES),
            Message.status != MessageStatus.FAILED.value,
            message_service.visible_message_clause(),
        )
        .limit(1)
    )
    return found is not None


async def has_direct_relationship(
    db: AsyncSession, *, user_id: UUID, peer_id: UUID
) -> bool:
    """Whether these two people have a one-to-one conversation here.

    The relationship is a stored direct message from each person to the other.
    One message from one side is not enough: a stranger can produce that on
    demand and the other person never took part. Knowing someone's id is not a
    relationship, a saved phone number is not one, a search is not one, and
    neither is a pending chat or an unanswered request.

    A block in either direction ends it. The person who blocked withdrew the
    relationship, and the person who was blocked must not be able to use it to
    learn anything about them.

    Your own id counts: consent is yours to read and manage, and there is
    nobody else's state to protect in a conversation with yourself.
    """
    if user_id == peer_id:
        return True

    blocked = await db.scalar(
        select(UserBlock.id)
        .where(
            or_(
                and_(UserBlock.blocker_id == user_id, UserBlock.blocked_id == peer_id),
                and_(UserBlock.blocker_id == peer_id, UserBlock.blocked_id == user_id),
            )
        )
        .limit(1)
    )
    if blocked is not None:
        return False

    # Only a message somebody actually said counts. A reaction row is a reply
    # to a message, a sender-key row is key material distributed to a group
    # co-member, and a system row is the server speaking; none of them means
    # these two have ever talked. An expired or destructed message is gone, so
    # it proves nothing either.
    # Both directions, not either. One message from one side is something a
    # stranger can produce on demand, and it says nothing about whether the
    # other person has ever taken part. A message each way is the smallest
    # thing that two people have to do together.
    return await _has_message_from(
        db, sender_id=user_id, recipient_id=peer_id
    ) and await _has_message_from(
        db, sender_id=peer_id, recipient_id=user_id
    )


async def require_direct(
    db: AsyncSession, *, user_id: UUID, peer_id: UUID
) -> None:
    """Both sides of a one-to-one conversation must have agreed.

    A summary contains the other person's words. Letting one side enable it
    alone would mean sending someone else's messages to a third party on
    their behalf — the disclosure the encryption exists to prevent, performed
    from inside the conversation.

    Note the scope is stored from each side's own point of view: this user's
    row names the peer, the peer's row names this user. There is no shared
    conversation id to key on, and inventing one would need a migration for
    every existing message.
    """
    # Before a single consent row is read. Without a conversation there is
    # nobody whose words could be sent, and the refusal below would otherwise
    # name a person the caller has never spoken to.
    if not await has_direct_relationship(db, user_id=user_id, peer_id=peer_id):
        raise NoDirectRelationship()

    missing: list[str] = []

    if not await has_consent(
        db, user_id=user_id, scope_type=AiScopeType.DIRECT, scope_id=peer_id
    ):
        missing.append(str(user_id))

    if not await has_consent(
        db, user_id=peer_id, scope_type=AiScopeType.DIRECT, scope_id=user_id
    ):
        missing.append(str(peer_id))

    if missing:
        raise AiConsentMissing(missing=missing, total=2)


async def require_membership(
    db: AsyncSession, *, group_id: UUID, user_id: UUID
) -> list[UUID]:
    """The group's member ids, refusing a caller who is not among them.

    Consent state is a membership list: who is in the group, and which of
    them have not agreed yet. Returned to someone outside the group it is the
    roster, which the group's own routes keep to members, so the caller is
    checked before any of it is read.
    """
    member_ids = list(
        (
            await db.scalars(
                select(GroupMember.user_id).where(
                    GroupMember.group_id == group_id
                )
            )
        ).all()
    )
    if user_id not in member_ids:
        raise NotAMember()
    return member_ids


async def require_group(
    db: AsyncSession, *, group_id: UUID, user_id: UUID
) -> None:
    """Every current member must have agreed, and the caller must be one.

    Strict on purpose. A group summary contains everyone's words, so anyone
    who has not agreed would be having their messages sent onward by other
    people's choice. The practical effect is that group AI is rarely
    available, which is the honest consequence rather than a flaw to design
    around.

    `user_id` is the person asking. Without it the refusal names everyone who
    has not agreed yet, which hands a non-member the roster.
    """
    member_ids = await require_membership(
        db, group_id=group_id, user_id=user_id
    )

    consented = set(
        (
            await db.scalars(
                select(AiConsent.user_id).where(
                    AiConsent.scope_type == AiScopeType.GROUP,
                    AiConsent.scope_id == group_id,
                    AiConsent.revoked_at.is_(None),
                    AiConsent.user_id.in_(member_ids),
                )
            )
        ).all()
    )

    missing = [str(m) for m in member_ids if m not in consented]
    if missing:
        raise AiConsentMissing(missing=missing, total=len(member_ids))


async def missing_names(db: AsyncSession, user_ids: list[str]) -> list[str]:
    """Turns the ids in an AiConsentMissing into names for the interface."""
    if not user_ids:
        return []
    rows = await db.scalars(
        select(User.full_name).where(User.id.in_([UUID(u) for u in user_ids]))
    )
    return list(rows.all())
