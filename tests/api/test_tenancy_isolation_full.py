from __future__ import annotations

import hashlib

import pytest
from anomaly_core.auth import create_access_token, hash_password
from anomaly_core.models import (
    Engagement,
    EngagementMember,
    EngagementMode,
    EngagementStatus,
    Membership,
    Organization,
    Role,
    RoleName,
    Run,
    RunStatus,
    Scope,
    ScopeEntry,
    Tag,
    User,
)
from anomaly_core.rbac import ensure_default_rbac
from anomaly_core.runner import FakeRunner, RunResult
from anomaly_worker.executor import execute_run
from sqlalchemy import select


async def _role(db_session, name: RoleName) -> Role:
    role = await db_session.scalar(select(Role).where(Role.name == name))
    if role is None:
        role = Role(name=name, description=name.value)
        db_session.add(role)
        await db_session.flush()
    return role


async def _user(db_session, email: str, role_name: RoleName = RoleName.admin) -> User:
    role = await _role(db_session, role_name)
    user = User(
        email=email,
        name=email,
        password_hash=hash_password("pass"),
        roles=[role],
    )
    db_session.add(user)
    await db_session.flush()
    return user


def _headers(user: User, role: str = "admin") -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id, [role])}"}


async def _org(db_session, name: str, slug: str) -> Organization:
    org = Organization(name=name, slug=slug)
    db_session.add(org)
    await db_session.flush()
    return org


@pytest.mark.asyncio
async def test_non_admin_engagement_listing_requires_org_membership(client, db_session):
    pentester = await _user(
        db_session, "list-pentester@example.com", RoleName.pentester
    )
    org_a = await _org(db_session, "List Org A", "list-org-a")
    org_b = await _org(db_session, "List Org B", "list-org-b")
    db_session.add(Membership(user_id=pentester.id, organization_id=org_a.id, role="member"))

    eng_a = Engagement(
        name="List Eng A",
        mode=EngagementMode.own_infra,
        owner_id=pentester.id,
        organization_id=org_a.id,
    )
    eng_b = Engagement(
        name="List Eng B",
        mode=EngagementMode.own_infra,
        owner_id=pentester.id,
        organization_id=org_b.id,
    )
    eng_legacy = Engagement(
        name="List Eng Legacy",
        mode=EngagementMode.own_infra,
        owner_id=pentester.id,
        organization_id=None,
    )
    db_session.add_all([eng_a, eng_b, eng_legacy])
    await db_session.flush()
    for engagement in (eng_a, eng_b, eng_legacy):
        db_session.add(
            EngagementMember(
                engagement_id=engagement.id, user_id=pentester.id, role=RoleName.pentester
            )
        )
    await db_session.commit()

    headers = _headers(pentester, RoleName.pentester.value)
    legacy = await client.get("/api/engagements", headers=headers)
    assert legacy.status_code == 200
    legacy_ids = {e["id"] for e in legacy.json()}
    assert str(eng_a.id) in legacy_ids
    assert str(eng_legacy.id) in legacy_ids
    assert str(eng_b.id) not in legacy_ids

    v1 = await client.get("/api/v1/engagements", headers=headers)
    assert v1.status_code == 200
    v1_ids = {e["id"] for e in v1.json()["data"]}
    assert str(eng_a.id) in v1_ids
    assert str(eng_legacy.id) in v1_ids
    assert str(eng_b.id) not in v1_ids


@pytest.mark.asyncio
async def test_non_admin_without_org_membership_sees_only_unscoped_engagements(
    client, db_session
):
    pentester = await _user(
        db_session, "no-org-pentester@example.com", RoleName.pentester
    )
    org = await _org(db_session, "No Org Membership Org", "no-org-membership")
    org_eng = Engagement(
        name="Hidden Org Engagement",
        mode=EngagementMode.own_infra,
        owner_id=pentester.id,
        organization_id=org.id,
    )
    legacy_eng = Engagement(
        name="Visible Legacy Engagement",
        mode=EngagementMode.own_infra,
        owner_id=pentester.id,
        organization_id=None,
    )
    db_session.add_all([org_eng, legacy_eng])
    await db_session.flush()
    for engagement in (org_eng, legacy_eng):
        db_session.add(
            EngagementMember(
                engagement_id=engagement.id, user_id=pentester.id, role=RoleName.pentester
            )
        )
    await db_session.commit()

    headers = _headers(pentester, RoleName.pentester.value)
    for path in ("/api/engagements", "/api/v1/engagements"):
        resp = await client.get(path, headers=headers)
        assert resp.status_code == 200, path
        payload = resp.json()
        rows = payload if isinstance(payload, list) else payload["data"]
        ids = {row["id"] for row in rows}
        assert str(legacy_eng.id) in ids, path
        assert str(org_eng.id) not in ids, path


@pytest.mark.asyncio
async def test_api_keys_tags_uploads_and_ws_are_tenant_isolated(client, db_session, monkeypatch):
    await ensure_default_rbac(db_session)
    admin_a = await _user(db_session, "full-admin-a@example.com")
    admin_b = await _user(db_session, "full-admin-b@example.com")
    org_a = await _org(db_session, "Full Org A", "full-org-a")
    org_b = await _org(db_session, "Full Org B", "full-org-b")
    db_session.add(Membership(user_id=admin_a.id, organization_id=org_a.id, role="owner"))
    db_session.add(Membership(user_id=admin_b.id, organization_id=org_b.id, role="owner"))

    eng_b = Engagement(
        name="Full Eng B",
        mode=EngagementMode.own_infra,
        owner_id=admin_b.id,
        organization_id=org_b.id,
        status=EngagementStatus.approved,
    )
    db_session.add(eng_b)
    await db_session.flush()
    db_session.add(
        EngagementMember(engagement_id=eng_b.id, user_id=admin_b.id, role=RoleName.admin)
    )
    run_b = Run(
        organization_id=org_b.id,
        engagement_id=eng_b.id,
        user_id=admin_b.id,
        tool="stub",
        params={"targets": ["example.com"]},
        status=RunStatus.queued,
    )
    db_session.add(run_b)
    await db_session.commit()

    headers_a = _headers(admin_a)
    headers_b = _headers(admin_b)

    # API keys: user-scoped, never listable/deletable by another user.
    created = await client.post(
        "/api/api-keys", headers=headers_a, json={"name": "A key", "scopes": "*"}
    )
    assert created.status_code == 201
    key_id = created.json()["id"]
    listed_b = await client.get("/api/api-keys", headers=headers_b)
    assert listed_b.status_code == 200
    assert all(item["id"] != key_id for item in listed_b.json())
    assert (
        await client.delete(f"/api/api-keys/{key_id}", headers=headers_b)
    ).status_code == 404
    assert (
        await client.patch(f"/api/api-keys/{key_id}/revoke", headers=headers_b)
    ).status_code == 404

    # Tags: admin-created tags are scoped to organization memberships.
    tag_b = Tag(name="tenant-b-tag", color="#111", organization_id=org_b.id)
    db_session.add(tag_b)
    await db_session.commit()
    tags_a = await client.get("/api/tags", headers=headers_a)
    assert tags_a.status_code == 200
    assert all(tag["name"] != "tenant-b-tag" for tag in tags_a.json())
    forbidden_create = await client.post(
        "/api/tags",
        headers=headers_a,
        json={"name": "hijack", "color": "#222", "organization_id": str(org_b.id)},
    )
    assert forbidden_create.status_code == 403

    # Upload into another tenant's engagement is hidden as 404.
    from tests.api.test_upload import _FakeMinio

    monkeypatch.setattr("anomaly_api.routers.upload.get_minio_client", lambda: _FakeMinio())
    upload = await client.post(
        f"/api/upload/engagements/{eng_b.id}",
        headers=headers_a,
        files={"file": ("x.txt", b"hello", "text/plain")},
    )
    assert upload.status_code == 404

    # Run websocket subscription hides cross-tenant runs as 4404.
    from anomaly_api.routers.ws import run_websocket

    from tests.api.test_ws_notifications import FakeWebSocket

    ws = FakeWebSocket()
    await run_websocket(ws, run_id=str(run_b.id), token=create_access_token(admin_a.id, ["admin"]))
    assert ws.accepted is False
    assert ws.close_event is not None
    assert ws.close_event[0] == 4404


@pytest.mark.asyncio
async def test_worker_executor_propagates_engagement_org_context(db_session):
    org = await _org(db_session, "Worker Org", "worker-org")
    admin = await _user(db_session, "worker-admin@example.com")
    db_session.add(Membership(user_id=admin.id, organization_id=org.id, role="owner"))
    engagement = Engagement(
        organization_id=org.id,
        name="Worker Engagement",
        mode=EngagementMode.own_infra,
        owner_id=admin.id,
        status=EngagementStatus.approved,
    )
    db_session.add(engagement)
    await db_session.flush()
    db_session.add(
        EngagementMember(engagement_id=engagement.id, user_id=admin.id, role=RoleName.admin)
    )
    scope = Scope(engagement_id=engagement.id)
    db_session.add(scope)
    await db_session.flush()
    db_session.add(ScopeEntry(scope_id=scope.id, kind="in", target_value="example.com"))
    run = Run(
        organization_id=org.id,
        engagement_id=engagement.id,
        user_id=admin.id,
        tool="stub",
        params={"targets": ["example.com"]},
        status=RunStatus.queued,
    )
    db_session.add(run)
    await db_session.commit()

    await execute_run(
        db_session,
        run.id,
        runner=FakeRunner(result=RunResult(exit_code=0, stdout="worker output")),
    )

    from anomaly_core.models import AuditLog, Evidence

    evidence = await db_session.scalar(select(Evidence).where(Evidence.run_id == run.id))
    assert evidence is not None
    assert evidence.organization_id == org.id
    assert evidence.metadata["organization_id"] == str(org.id)
    assert evidence.sha256 == hashlib.sha256(b"worker output\n").hexdigest()
    audit = await db_session.scalar(
        select(AuditLog).where(
            AuditLog.action == "run.complete", AuditLog.resource_id == run.id
        )
    )
    assert audit is not None
    assert audit.organization_id == org.id
