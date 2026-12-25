from __future__ import annotations

import uuid

import pytest
from anomaly_api.routers.ws import run_websocket
from anomaly_core.auth import create_access_token
from anomaly_core.models import RoleName
from anomaly_core.rbac import ensure_default_rbac

from tests.api.test_ws_notifications import FakeWebSocket, _make_user


@pytest.mark.asyncio
async def test_ws_run_rejects_missing_token(db_session):
    """No token param and no Authorization: Bearer header → rejected, not accepted."""
    await ensure_default_rbac(db_session)
    ws = FakeWebSocket()

    await run_websocket(ws, run_id=str(uuid.uuid4()))

    assert ws.accepted is False
    assert ws.close_event is not None
    assert ws.close_event[0] == 4001, ws.close_event


@pytest.mark.asyncio
async def test_ws_run_accepts_bearer_header_past_auth(db_session):
    """Authorization: Bearer header authenticates (reaches run lookup, not 'missing token')."""
    await ensure_default_rbac(db_session)
    user = await _make_user(db_session, "ws-bearer@example.com")
    token = create_access_token(user.id, [RoleName.admin.value])
    ws = FakeWebSocket(headers={"authorization": f"Bearer {token}"})

    await run_websocket(ws, run_id=str(uuid.uuid4()))

    # Bearer is valid auth → run lookup happens → 4404 (no such run), never 4001 missing-token.
    assert ws.accepted is False
    assert ws.close_event is not None
    assert ws.close_event[0] == 4404, ws.close_event
