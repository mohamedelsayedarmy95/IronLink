"""A malformed field is a bad frame, not a bad connection.

IL-DE-006 closed the fields themselves; round 8 of the review found that the
sender-key branch never caught the error the new check raises, so a frame with
a non-string content dropped the caller's socket instead of being refused. The
fix is both an explicit catch there and a backstop in the dispatcher, so a
branch added later cannot reopen the same hole. These tests drive the backstop
directly, without a database or a socket.
"""
from __future__ import annotations

from uuid import uuid4

import pytest

from app.api.routes import websocket as ws
from app.services import message_service


class FakeSocket:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_json(self, payload: dict) -> None:
        self.sent.append(payload)


@pytest.mark.asyncio
async def test_a_bad_field_becomes_a_rejection(monkeypatch):
    async def boom(websocket, user_id, connection_id, frame):
        raise message_service.InvalidMessageField("content must be a string")

    monkeypatch.setattr(ws, "_handle_frame", boom)
    socket = FakeSocket()
    frame = {"type": "skdm", "client_ref": "ref_1"}

    await ws._dispatch_frame(socket, uuid4(), "conn-1", frame)

    assert len(socket.sent) == 1
    assert socket.sent[0]["type"] == "error"
    assert socket.sent[0]["detail"] == "content must be a string"
    assert socket.sent[0]["client_ref"] == "ref_1"


@pytest.mark.asyncio
async def test_any_other_failure_still_propagates(monkeypatch):
    async def boom(websocket, user_id, connection_id, frame):
        raise RuntimeError("something else broke")

    monkeypatch.setattr(ws, "_handle_frame", boom)

    with pytest.raises(RuntimeError):
        await ws._dispatch_frame(FakeSocket(), uuid4(), "conn-1", {"type": "text"})


@pytest.mark.asyncio
async def test_the_client_ref_error_is_also_a_rejection(monkeypatch):
    async def boom(websocket, user_id, connection_id, frame):
        raise message_service.InvalidClientRef("client_ref is longer than 64 characters")

    monkeypatch.setattr(ws, "_handle_frame", boom)
    socket = FakeSocket()

    await ws._dispatch_frame(socket, uuid4(), "conn-1", {"type": "reaction"})

    assert socket.sent[0]["type"] == "error"
    assert "client_ref" in socket.sent[0]["detail"]
