"""The two entry routes must reach the same decision about the same group.

There are two ways into a group. The controlled-entry route
(POST /groups/{id}/entry-request) reads join_mode, the ban list and the
verification form. The older route (POST /groups/{id}/join) carried its own,
smaller set of checks and read the legacy `join_approval_required` boolean,
which set_join_mode keeps as `join_mode == REQUEST_APPROVAL`. For an
INVITE_ONLY group that boolean is False - the same value an open group
carries - so the older route admitted anyone holding the group's id, without
an invite, past the ban list and past the form (IL-DE-003).

These tests drive both routes against the same group in every join mode and
assert they agree, which is the test that would have caught it.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import select

from app.api.routes import group_entry, groups as groups_route
from app.core.database import get_db
from app.core.security import create_access_token
from app.models import (
    Group,
    GroupBan,
    VerificationForm,
    VerificationFormField,
    GroupJoinMode,
    GroupJoinRequest,
    GroupMember,
    GroupRole,
    PlatformBan,
    User,
    UserSession,
)
from tests.conftest import requires_db

pytestmark = [requires_db, pytest.mark.asyncio]

#: What set_join_mode writes, so a group built directly in a test carries the
#: same legacy boolean a real group would.
LEGACY_BOOLEAN = {
    GroupJoinMode.OPEN: False,
    GroupJoinMode.REQUEST_APPROVAL: True,
    GroupJoinMode.INVITE_ONLY: False,
}


@pytest_asyncio.fixture
async def world(db):
    app = FastAPI()
    app.include_router(groups_route.router, prefix="/api/v1")
    app.include_router(group_entry.router, prefix="/api/v1")

    async def database():
        yield db
        await db.flush()

    app.dependency_overrides[get_db] = database

    headers: dict[str, dict[str, str]] = {}

    async def make_user(name: str) -> User:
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
        headers[name] = {
            "Authorization": "Bearer "
            + create_access_token(user.id, user.token_version, user.role, session.id)
        }
        return user

    async def make_group(name: str, mode: GroupJoinMode) -> Group:
        group = Group(
            name=name,
            group_type="task_force",
            join_mode=mode,
            join_approval_required=LEGACY_BOOLEAN[mode],
        )
        db.add(group)
        await db.flush()
        return group

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield {
            "db": db,
            "client": client,
            "headers": headers,
            "make_user": make_user,
            "make_group": make_group,
        }


async def post(world, who: str, path: str, **kwargs):
    # Both routes take a body model, so an empty JSON object is the "no
    # message, no answers" request rather than a malformed one.
    kwargs.setdefault("json", {})
    return await world["client"].post(
        "/api/v1" + path, headers=world["headers"].get(who, {}), **kwargs
    )


async def _member(world, group_id, user_id):
    return await world["db"].scalar(
        select(GroupMember).where(
            GroupMember.group_id == group_id, GroupMember.user_id == user_id
        )
    )


async def _request(world, group_id, user_id):
    return await world["db"].scalar(
        select(GroupJoinRequest).where(
            GroupJoinRequest.group_id == group_id,
            GroupJoinRequest.user_id == user_id,
        )
    )


# ── The two routes agree in every join mode ─────────────────────────────────

@pytest.mark.parametrize(
    "mode",
    [GroupJoinMode.OPEN, GroupJoinMode.REQUEST_APPROVAL, GroupJoinMode.INVITE_ONLY],
)
async def test_both_routes_reach_the_same_decision(world, mode):
    await world["make_user"]("legacy")
    await world["make_user"]("controlled")
    group = await world["make_group"](f"parity-{mode.value}", mode)

    legacy = await post(world, "legacy", f"/groups/{group.id}/join")
    controlled = await post(world, "controlled", f"/groups/{group.id}/entry-request")

    assert legacy.status_code == controlled.status_code, (
        f"{mode.value}: /join said {legacy.status_code} and /entry-request said "
        f"{controlled.status_code} for the same group"
    )

    legacy_member = await _member(
        world, group.id, (await _user_by_name(world, "legacy")).id
    )
    controlled_member = await _member(
        world, group.id, (await _user_by_name(world, "controlled")).id
    )
    assert (legacy_member is not None) == (controlled_member is not None), (
        f"{mode.value}: one route created a membership and the other did not"
    )

    legacy_request = await _request(
        world, group.id, (await _user_by_name(world, "legacy")).id
    )
    controlled_request = await _request(
        world, group.id, (await _user_by_name(world, "controlled")).id
    )
    assert (legacy_request is not None) == (controlled_request is not None)
    if legacy_request is not None and controlled_request is not None:
        assert legacy_request.status == controlled_request.status


async def _user_by_name(world, name: str) -> User:
    return await world["db"].scalar(
        select(User).where(User.full_name == name)
    )


# ── The specific bypass, named ──────────────────────────────────────────────

async def test_an_invite_only_group_admits_nobody_through_either_route(world):
    """Before the fix the older route let this through: INVITE_ONLY maps to
    join_approval_required = False, which the older route read as "open"."""
    await world["make_user"]("stranger")
    group = await world["make_group"]("invite-only", GroupJoinMode.INVITE_ONLY)

    response = await post(world, "stranger", f"/groups/{group.id}/join")

    assert response.status_code == 403
    assert await _member(
        world, group.id, (await _user_by_name(world, "stranger")).id
    ) is None
    assert await _request(
        world, group.id, (await _user_by_name(world, "stranger")).id
    ) is None


async def test_a_banned_user_is_refused_by_either_route(world):
    banned_legacy = await world["make_user"]("banned-legacy")
    banned_controlled = await world["make_user"]("banned-controlled")
    open_group = await world["make_group"]("bans", GroupJoinMode.OPEN)
    world["db"].add_all([
        GroupBan(group_id=open_group.id, user_id=banned_legacy.id,
                 banned_by_id=banned_legacy.id, reason="test",
                 is_permanent=True),
        GroupBan(group_id=open_group.id, user_id=banned_controlled.id,
                 banned_by_id=banned_controlled.id, reason="test",
                 is_permanent=True),
    ])
    await world["db"].flush()

    legacy = await post(world, "banned-legacy", f"/groups/{open_group.id}/join")
    controlled = await post(
        world, "banned-controlled", f"/groups/{open_group.id}/entry-request"
    )

    assert legacy.status_code == controlled.status_code == 403
    assert await _member(world, open_group.id, banned_legacy.id) is None
    assert await _member(world, open_group.id, banned_controlled.id) is None


async def test_an_open_group_still_joins_directly_and_bumps_the_epoch(world):
    """The legitimate path the older route exists for, unchanged."""
    await world["make_user"]("joiner")
    group = await world["make_group"]("open-group", GroupJoinMode.OPEN)
    epoch_before = group.members_epoch

    response = await post(world, "joiner", f"/groups/{group.id}/join")

    assert response.status_code == 201
    member = await _member(
        world, group.id, (await _user_by_name(world, "joiner")).id
    )
    assert member is not None
    assert member.role == GroupRole.MEMBER
    await world["db"].refresh(group)
    assert group.members_epoch > epoch_before


async def test_a_request_approval_group_still_creates_a_pending_request(world):
    await world["make_user"]("requester")
    group = await world["make_group"]("approval-group", GroupJoinMode.REQUEST_APPROVAL)

    response = await post(world, "requester", f"/groups/{group.id}/join")

    assert response.status_code == 201
    req = await _request(
        world, group.id, (await _user_by_name(world, "requester")).id
    )
    assert req is not None and req.status == "pending"
    assert await _member(
        world, group.id, (await _user_by_name(world, "requester")).id
    ) is None


# ── A form-gated group answers both routes the same way ─────────────────────

async def test_a_form_gated_group_answers_422_on_both_routes(world):
    """The older route sends no answers at all. It used to reach
    validate_answers with None and return 500 - a crash where the caller is
    owed a field-error response. Both routes must refuse identically."""
    creator = await world["make_user"]("legacy-form")
    await world["make_user"]("controlled-form")
    form = VerificationForm(name="entry form", created_by_id=creator.id)
    world["db"].add(form)
    await world["db"].flush()
    world["db"].add(VerificationFormField(
        form_id=form.id, field_type="text_short", label="Why do you want in?",
        is_required=True, order_index=0,
    ))
    await world["db"].flush()
    group = await world["make_group"]("form-group", GroupJoinMode.REQUEST_APPROVAL)
    group.verification_form_id = form.id
    await world["db"].flush()

    legacy = await post(world, "legacy-form", f"/groups/{group.id}/join")
    controlled = await post(
        world, "controlled-form", f"/groups/{group.id}/entry-request"
    )

    assert legacy.status_code == 422, legacy.text
    assert controlled.status_code == 422, controlled.text
    assert legacy.json()["detail"]["field_errors"]


# ── The legacy create route must store the mode it was asked for ────────────

async def test_the_legacy_create_route_stores_the_mode_it_was_asked_for(world):
    """IL-DE-004. The route only knows the legacy boolean; left to the column
    default every group it created was request_approval, so a client asking
    for an open group silently got a gated one."""
    await world["make_user"]("creator")

    opened = await post(
        world, "creator", "/groups",
        json={"name": "legacy open", "join_approval_required": False},
    )
    gated = await post(
        world, "creator", "/groups",
        json={"name": "legacy gated", "join_approval_required": True},
    )
    assert opened.status_code == 201 and gated.status_code == 201

    open_group = await world["db"].scalar(
        select(Group).where(Group.name == "legacy open")
    )
    gated_group = await world["db"].scalar(
        select(Group).where(Group.name == "legacy gated")
    )
    assert open_group.join_approval_required is False
    assert open_group.join_mode == GroupJoinMode.OPEN
    assert gated_group.join_approval_required is True
    assert gated_group.join_mode == GroupJoinMode.REQUEST_APPROVAL


# ── The paths Muse asked about: platform ban, expiry, rejection, rejoin ─────

async def test_a_platform_banned_user_is_refused_by_either_route(world):
    banned_legacy = await world["make_user"]("pb-legacy")
    banned_controlled = await world["make_user"]("pb-controlled")
    group = await world["make_group"]("platform-bans", GroupJoinMode.OPEN)
    world["db"].add_all([
        PlatformBan(user_id=banned_legacy.id, reason="test"),
        PlatformBan(user_id=banned_controlled.id, reason="test"),
    ])
    await world["db"].flush()

    legacy = await post(world, "pb-legacy", f"/groups/{group.id}/join")
    controlled = await post(world, "pb-controlled", f"/groups/{group.id}/entry-request")

    assert legacy.status_code == controlled.status_code == 403
    assert await _member(world, group.id, banned_legacy.id) is None
    assert await _member(world, group.id, banned_controlled.id) is None


async def test_an_expired_request_does_not_block_a_fresh_one_on_either_route(world):
    legacy_user = await world["make_user"]("exp-legacy")
    controlled_user = await world["make_user"]("exp-controlled")
    group = await world["make_group"]("expiry", GroupJoinMode.REQUEST_APPROVAL)
    past = datetime.now(timezone.utc) - timedelta(days=30)
    world["db"].add_all([
        GroupJoinRequest(group_id=group.id, user_id=legacy_user.id,
                         status="pending", expires_at=past),
        GroupJoinRequest(group_id=group.id, user_id=controlled_user.id,
                         status="pending", expires_at=past),
    ])
    await world["db"].flush()

    legacy = await post(world, "exp-legacy", f"/groups/{group.id}/join")
    controlled = await post(world, "exp-controlled", f"/groups/{group.id}/entry-request")

    assert legacy.status_code == controlled.status_code == 201
    for user in (legacy_user, controlled_user):
        req = await _request(world, group.id, user.id)
        assert req.status == "pending"


async def test_a_rejected_user_follows_allow_rejoin_on_either_route(world):
    closed_legacy = await world["make_user"]("rej-legacy")
    closed_controlled = await world["make_user"]("rej-controlled")
    open_legacy = await world["make_user"]("rej2-legacy")
    open_controlled = await world["make_user"]("rej2-controlled")

    closed = await world["make_group"]("no-rejoin", GroupJoinMode.REQUEST_APPROVAL)
    closed.allow_rejoin = False
    reopened = await world["make_group"]("allow-rejoin", GroupJoinMode.REQUEST_APPROVAL)
    reopened.allow_rejoin = True
    world["db"].add_all([
        GroupJoinRequest(group_id=closed.id, user_id=closed_legacy.id, status="rejected"),
        GroupJoinRequest(group_id=closed.id, user_id=closed_controlled.id, status="rejected"),
        GroupJoinRequest(group_id=reopened.id, user_id=open_legacy.id, status="rejected"),
        GroupJoinRequest(group_id=reopened.id, user_id=open_controlled.id, status="rejected"),
    ])
    await world["db"].flush()

    blocked_legacy = await post(world, "rej-legacy", f"/groups/{closed.id}/join")
    blocked_controlled = await post(world, "rej-controlled", f"/groups/{closed.id}/entry-request")
    assert blocked_legacy.status_code == blocked_controlled.status_code == 403

    allowed_legacy = await post(world, "rej2-legacy", f"/groups/{reopened.id}/join")
    allowed_controlled = await post(world, "rej2-controlled", f"/groups/{reopened.id}/entry-request")
    assert allowed_legacy.status_code == allowed_controlled.status_code == 201


async def test_the_request_keeps_the_message_answers_expiry_and_form(world):
    """Both routes must leave the same record behind: the message the person
    wrote, the answers validated against the form that was active, a snapshot
    of that form, and an expiry."""
    await world["make_user"]("recorder-legacy")
    await world["make_user"]("recorder-controlled")
    creator = await world["make_user"]("form-owner")
    form = VerificationForm(name="entry form", created_by_id=creator.id)
    world["db"].add(form)
    await world["db"].flush()
    field = VerificationFormField(
        form_id=form.id, field_type="text_short", label="Why?",
        is_required=True, order_index=0,
    )
    world["db"].add(field)
    await world["db"].flush()
    group = await world["make_group"]("records", GroupJoinMode.REQUEST_APPROVAL)
    group.verification_form_id = form.id
    await world["db"].flush()

    # The older route sends no answers, so it is refused on a form-gated group;
    # the newer one sends them and must store exactly what was asked.
    refused = await post(world, "recorder-legacy", f"/groups/{group.id}/join")
    assert refused.status_code == 422
    accepted = await post(
        world, "recorder-controlled", f"/groups/{group.id}/entry-request",
        json={"message": "please", "answers": {str(field.id): "because"}},
    )
    assert accepted.status_code == 201

    req = await _request(
        world, group.id, (await _user_by_name(world, "recorder-controlled")).id
    )
    assert req.message == "please"
    assert req.answers == {str(field.id): "because"}
    assert req.form_id == form.id
    assert req.expires_at is not None
    assert req.status == "pending"
