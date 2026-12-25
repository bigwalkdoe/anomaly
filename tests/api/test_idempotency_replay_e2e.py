from __future__ import annotations

import pytest
from anomaly_core.auth import create_access_token, hash_password
from anomaly_core.models import (
    AuditLog,
    Engagement,
    EngagementMember,
    EngagementMode,
    EngagementStatus,
    Role,
    RoleName,
    Run,
    Scope,
    ScopeEntry,
    ScopeEntryKind,
    User,
)
from sqlalchemy import select


async def _seed(db_session, email: str, role: RoleName):
    r = await db_session.scalar(select(Role).where(Role.name == role))
    if r is None:
        r = Role(name=role, description=role.value)
        db_session.add(r)
        await db_session.flush()
    u = User(
        email=email,
        name=email.split("@")[0],
        password_hash=hash_password("pass"),
        roles=[r],
    )
    db_session.add(u)
    await db_session.flush()
    return u, r


@pytest.mark.asyncio
async def test_idempotency_replay_returns_original_run_with_audit(client, db_session):
    """Idempotency-Key retry: 202 + idempotent_replay, same run id, one enqueue,
    one replay audit."""
    owner, _ = await _seed(db_session, "e2e-idem-owner@example.com", RoleName.admin)
    pt, _ = await _seed(db_session, "e2e-idem-pt@example.com", RoleName.pentester)

    eng = Engagement(
        name="Idem E2E",
        mode=EngagementMode.own_infra,
        owner_id=owner.id,
        status=EngagementStatus.approved,
    )
    db_session.add(eng)
    await db_session.flush()
    db_session.add(
        EngagementMember(engagement_id=eng.id, user_id=pt.id, role=RoleName.pentester)
    )
    scope = Scope(engagement_id=eng.id)
    db_session.add(scope)
    await db_session.flush()
    db_session.add(
        ScopeEntry(
            scope_id=scope.id,
            kind=ScopeEntryKind.in_,
            target_value="allowed.test",
        )
    )
    await db_session.commit()

    token = create_access_token(pt.id, [RoleName.pentester.value])
    headers = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": "e2e-idem-key-1",
    }
    body = {"tool": "stub", "targets": ["allowed.test"]}

    first = await client.post(
        f"/api/engagements/{eng.id}/runs", headers=headers, json=body
    )
    second = await client.post(
        f"/api/engagements/{eng.id}/runs", headers=headers, json=body
    )

    assert first.status_code == 202, first.text
    assert second.status_code == 202, second.text
    assert first.json()["id"] == second.json()["id"]
    assert first.json()["idempotent_replay"] is False
    assert second.json()["idempotent_replay"] is True

    runs = (
        await db_session.scalars(select(Run).where(Run.engagement_id == eng.id))
    ).all()
    assert len(runs) == 1, "no duplicate run should be created"

    enqueues = (
        await db_session.scalars(
            select(AuditLog).where(AuditLog.action == "run.enqueue")
        )
    ).all()
    assert len(enqueues) == 1, "exactly one enqueue audit"

    replay = await db_session.scalar(
        select(AuditLog).where(AuditLog.action == "run.idempotent_replay")
    )
    assert replay is not None, "expected a run.idempotent_replay audit entry"
    assert "e2e-idem-key-1" not in str(replay.metadata), "raw key must not be stored"
    assert replay.metadata["idempotency_key_hash"] == (
        "1844f176485e0f13cd84fde92ff64bcda1ccd589940570a56623ca62832002fe"
    )
