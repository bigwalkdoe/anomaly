from __future__ import annotations

import pytest
from anomaly_core.auth import create_access_token, hash_password
from anomaly_core.models import (
    AuditLog,
    Engagement,
    EngagementMember,
    EngagementMode,
    EngagementStatus,
    Evidence,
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
    return u


@pytest.mark.asyncio
async def test_out_of_scope_assessment_denied_and_audited_without_evidence(
    client, db_session, monkeypatch
):
    """Out-of-scope target: denied before runner execution, policy.denied audit, no evidence/run."""
    monkeypatch.setenv("RUNNER_MODE", "inline")
    owner = await _seed(db_session, "scope-owner@example.com", RoleName.admin)
    pt = await _seed(db_session, "scope-pt@example.com", RoleName.pentester)

    eng = Engagement(
        name="Scope Audit",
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
    headers = {"Authorization": f"Bearer {token}"}

    r = await client.post(
        f"/api/engagements/{eng.id}/runs",
        headers=headers,
        json={"tool": "stub", "targets": ["evil.outside.test"]},
    )
    assert r.status_code == 403, r.text

    # No run row is created for a denied assessment.
    runs = await db_session.scalars(select(Run).where(Run.engagement_id == eng.id))
    assert runs.all() == []

    # policy.denied audit is recorded against the engagement (not a run).
    audit = await db_session.scalar(
        select(AuditLog).where(
            AuditLog.engagement_id == eng.id,
            AuditLog.action == "policy.denied",
        )
    )
    assert audit is not None, "expected a policy.denied audit entry"
    assert audit.metadata["allowed"] is False
    assert audit.metadata["reason"] == "out_of_scope"
    assert audit.metadata["targets"] == ["evil.outside.test"]
    assert audit.metadata["out_of_scope"] == ["evil.outside.test"]
    assert audit.metadata["source"] == "api.legacy"
    # No evidence must be created for a denied run.
    evidence = await db_session.scalar(
        select(Evidence).where(Evidence.engagement_id == eng.id)
    )
    assert evidence is None, "no evidence must be created for a denied run"
