from __future__ import annotations

import json

import pytest
from anomaly_ai.providers import AIResponse
from anomaly_core.auth import create_access_token, hash_password
from anomaly_core.models import (
    Engagement,
    EngagementMember,
    EngagementMode,
    Role,
    RoleName,
    User,
)
from sqlalchemy import select


class FakeProvider:
    name = "fake"

    def __init__(self, payload: dict):
        self.payload = payload
        self.calls = 0

    async def complete(self, messages, **kwargs):  # noqa: ANN001
        self.calls += 1
        return AIResponse(
            content=json.dumps(self.payload),
            model="fake-model",
            usage={"prompt_tokens": 100, "completion_tokens": 50},
        )


async def _setup(client, db_session):
    admin_role = await db_session.scalar(select(Role).where(Role.name == RoleName.admin))
    pentester_role = await db_session.scalar(select(Role).where(Role.name == RoleName.pentester))
    if admin_role is None:
        admin_role = Role(name=RoleName.admin, description="admin")
        db_session.add(admin_role)
    if pentester_role is None:
        pentester_role = Role(name=RoleName.pentester, description="pentester")
        db_session.add(pentester_role)
    await db_session.flush()
    owner = User(
        email="aiowner@example.com",
        name="Owner",
        password_hash=hash_password("pass"),
        roles=[admin_role],
    )
    db_session.add(owner)
    await db_session.flush()
    p = User(
        email="ai@example.com",
        name="User",
        password_hash=hash_password("pass"),
        roles=[pentester_role],
    )
    db_session.add(p)
    await db_session.flush()
    eng = Engagement(name="AI1", mode=EngagementMode.own_infra, owner_id=owner.id)
    db_session.add(eng)
    await db_session.flush()
    db_session.add(EngagementMember(engagement_id=eng.id, user_id=p.id, role=RoleName.pentester))
    await db_session.commit()
    token = create_access_token(p.id, ["pentester"])
    admin_token = create_access_token(owner.id, ["admin"])
    return token, admin_token, eng.id


def _patch_provider(monkeypatch, payload):
    import anomaly_api.routers.ai as ai_router

    monkeypatch.setattr(ai_router, "get_provider", lambda: FakeProvider(payload))


@pytest.mark.asyncio
async def test_session_create_and_suggest_metering(client, db_session, monkeypatch):
    _patch_provider(
        monkeypatch,
        {
            "suggestions": [
                {
                    "tool": "nmap",
                    "reason": "recon",
                    "params": {"targets": ["1.2.3.4"]},
                    "priority": "low",
                },
                {
                    "tool": "sqlmap",
                    "reason": "test sqli",
                    "params": {"targets": ["1.2.3.4"], "allow_risky_options": True},
                    "priority": "high",
                },
            ],
            "notes": "ok",
        },
    )
    token, _admin, eng_id = await _setup(client, db_session)
    h = {"Authorization": f"Bearer {token}"}

    r = await client.post(
        "/api/ai/sessions",
        headers=h,
        json={"title": "Recon", "objective": "enumerate", "engagement_id": str(eng_id)},
    )
    assert r.status_code == 201
    sid = r.json()["id"]
    assert r.json()["total_tokens"] == 0

    r = await client.post(
        f"/api/ai/sessions/{sid}/suggest",
        headers=h,
        json={"objective": "enumerate"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["prompt_tokens"] == 100
    assert body["completion_tokens"] == 50
    assert body["total_tokens"] == 150
    assert body["request_count"] == 1

    # session detail shows suggestions with risk levels
    r = await client.get(f"/api/ai/sessions/{sid}", headers=h)
    assert r.status_code == 200
    sups = {s["tool"]: s for s in r.json()["suggestions"]}
    assert sups["nmap"]["status"] == "accepted"  # low risk auto-accept
    assert sups["sqlmap"]["status"] == "pending_approval"  # high risk
    assert sups["sqlmap"]["risk_level"] == "critical"


@pytest.mark.asyncio
async def test_high_risk_requires_admin_approval(client, db_session, monkeypatch):
    _patch_provider(
        monkeypatch,
        {
            "suggestions": [{"tool": "sqlmap", "params": {"targets": ["x"]}, "priority": "high"}],
            "notes": None,
        },
    )
    token, admin_token, eng_id = await _setup(client, db_session)
    h = {"Authorization": f"Bearer {token}"}
    sid = (
        await client.post("/api/ai/sessions", headers=h, json={"engagement_id": str(eng_id)})
    ).json()["id"]
    await client.post(f"/api/ai/sessions/{sid}/suggest", headers=h, json={})

    # pentester cannot accept a critical-risk suggestion
    sug_id = (await client.get(f"/api/ai/sessions/{sid}", headers=h)).json()["suggestions"][0]["id"]
    r = await client.post(
        f"/api/ai/sessions/{sid}/suggestions/{sug_id}/decide",
        headers=h,
        json={"decision": "accept"},
    )
    assert r.status_code == 403

    # admin can accept
    r = await client.post(
        f"/api/ai/sessions/{sid}/suggestions/{sug_id}/decide",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"decision": "accept", "note": "approved"},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "accepted"
    assert r.json()["decision_note"] == "approved"


@pytest.mark.asyncio
async def test_reject_suggestion(client, db_session, monkeypatch):
    _patch_provider(
        monkeypatch,
        {
            "suggestions": [{"tool": "sqlmap", "params": {"targets": ["x"]}, "priority": "high"}],
            "notes": None,
        },
    )
    token, _admin, eng_id = await _setup(client, db_session)
    h = {"Authorization": f"Bearer {token}"}
    sid = (
        await client.post("/api/ai/sessions", headers=h, json={"engagement_id": str(eng_id)})
    ).json()["id"]
    await client.post(f"/api/ai/sessions/{sid}/suggest", headers=h, json={})
    sug_id = (await client.get(f"/api/ai/sessions/{sid}", headers=h)).json()["suggestions"][0]["id"]
    r = await client.post(
        f"/api/ai/sessions/{sid}/suggestions/{sug_id}/decide",
        headers=h,
        json={"decision": "reject"},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "rejected"


@pytest.mark.asyncio
async def test_idempotent_session_creation(client, db_session, monkeypatch):
    _patch_provider(monkeypatch, {"suggestions": [], "notes": None})
    token, _admin, eng_id = await _setup(client, db_session)
    h = {"Authorization": f"Bearer {token}"}
    r1 = await client.post(
        "/api/ai/sessions", headers=h, json={"engagement_id": str(eng_id), "idempotency_key": "k1"}
    )
    r2 = await client.post(
        "/api/ai/sessions", headers=h, json={"engagement_id": str(eng_id), "idempotency_key": "k1"}
    )
    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r1.json()["id"] == r2.json()["id"]


@pytest.mark.asyncio
async def test_list_sessions_filters_by_engagement(client, db_session, monkeypatch):
    _patch_provider(monkeypatch, {"suggestions": [], "notes": None})
    token, _admin, eng_id = await _setup(client, db_session)
    h = {"Authorization": f"Bearer {token}"}
    await client.post("/api/ai/sessions", headers=h, json={"engagement_id": str(eng_id)})
    r = await client.get(f"/api/ai/sessions?engagement_id={eng_id}", headers=h)
    assert r.status_code == 200
    assert len(r.json()) == 1
