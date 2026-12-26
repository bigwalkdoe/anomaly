from __future__ import annotations

import pytest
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
        email="wowner@example.com",
        name="Owner",
        password_hash=hash_password("pass"),
        roles=[admin_role],
    )
    db_session.add(owner)
    await db_session.flush()
    p = User(
        email="w@example.com",
        name="Pentester",
        password_hash=hash_password("pass"),
        roles=[pentester_role],
    )
    db_session.add(p)
    await db_session.flush()
    eng = Engagement(name="WE1", mode=EngagementMode.own_infra, owner_id=owner.id)
    db_session.add(eng)
    await db_session.flush()
    db_session.add(EngagementMember(engagement_id=eng.id, user_id=p.id, role=RoleName.pentester))
    await db_session.commit()
    token = create_access_token(p.id, ["pentester"])
    return token, eng.id


async def _create_workflow(client, token, eng_id, steps, name="wf"):
    return await client.post(
        f"/api/engagements/{eng_id}/workflows",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": name, "steps": steps},
    )


@pytest.mark.asyncio
async def test_create_and_get_workflow(client, db_session):
    token, eng_id = await _setup(client, db_session)
    resp = await _create_workflow(
        client,
        token,
        eng_id,
        [
            {"name": "scan", "tool": "stub", "order": 1},
            {"name": "report", "tool": "stub", "order": 2},
        ],
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "wf"
    assert len(body["steps"]) == 2
    wf_id = body["id"]

    r = await client.get(f"/api/workflows/{wf_id}", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert len(r.json()["steps"]) == 2


@pytest.mark.asyncio
async def test_execute_tracks_state_and_completes(client, db_session):
    token, eng_id = await _setup(client, db_session)
    resp = await _create_workflow(
        client,
        token,
        eng_id,
        [
            {"name": "scan", "tool": "stub", "order": 1},
            {"name": "report", "tool": "stub", "order": 2},
        ],
    )
    wf_id = resp.json()["id"]
    r = await client.post(
        f"/api/workflows/{wf_id}/execute", headers={"Authorization": f"Bearer {token}"}
    )
    assert r.status_code == 202
    run = r.json()
    assert run["status"] == "completed"
    assert len(run["results"]) == 2
    assert [x["status"] for x in run["results"]] == ["succeeded", "succeeded"]
    assert run["current_step"] == 2
    assert run["finished_at"] is not None

    # persisted run
    r2 = await client.get(
        f"/api/workflows/runs/{run['id']}", headers={"Authorization": f"Bearer {token}"}
    )
    assert r2.status_code == 200
    assert r2.json()["status"] == "completed"


@pytest.mark.asyncio
async def test_conditional_branch_skips_step_when_not_met(client, db_session):
    token, eng_id = await _setup(client, db_session)
    # No findings -> highest severity is "info", so a "high"-gated step should skip.
    resp = await _create_workflow(
        client,
        token,
        eng_id,
        [
            {"name": "scan", "tool": "stub", "order": 1},
            {
                "name": "escalate",
                "tool": "stub",
                "order": 2,
                "condition": {"finding_severity": "high"},
            },
        ],
    )
    wf_id = resp.json()["id"]
    r = await client.post(
        f"/api/workflows/{wf_id}/execute", headers={"Authorization": f"Bearer {token}"}
    )
    assert r.status_code == 202
    run = r.json()
    assert run["status"] == "completed"
    statuses = {x["step_name"]: x["status"] for x in run["results"]}
    assert statuses["scan"] == "succeeded"
    assert statuses["escalate"] == "skipped"


@pytest.mark.asyncio
async def test_conditional_branch_runs_when_severity_met(client, db_session):
    token, eng_id = await _setup(client, db_session)
    # Add a high-severity finding
    await client.post(
        f"/api/engagements/{eng_id}/findings",
        headers={"Authorization": f"Bearer {token}"},
        json={"title": "Critical bug", "severity": "high"},
    )
    resp = await _create_workflow(
        client,
        token,
        eng_id,
        [
            {"name": "scan", "tool": "stub", "order": 1},
            {
                "name": "escalate",
                "tool": "stub",
                "order": 2,
                "condition": {"finding_severity": "high"},
            },
        ],
    )
    wf_id = resp.json()["id"]
    r = await client.post(
        f"/api/workflows/{wf_id}/execute", headers={"Authorization": f"Bearer {token}"}
    )
    assert r.status_code == 202
    run = r.json()
    statuses = {x["step_name"]: x["status"] for x in run["results"]}
    assert statuses["escalate"] == "succeeded"


@pytest.mark.asyncio
async def test_field_condition_on_previous_result(client, db_session):
    token, eng_id = await _setup(client, db_session)
    resp = await _create_workflow(
        client,
        token,
        eng_id,
        [
            {"name": "scan", "tool": "stub", "order": 1},
            {
                "name": "followup",
                "tool": "stub",
                "order": 2,
                "condition": {"field": "status", "op": "==", "value": "ok"},
            },
        ],
    )
    wf_id = resp.json()["id"]
    r = await client.post(
        f"/api/workflows/{wf_id}/execute", headers={"Authorization": f"Bearer {token}"}
    )
    assert r.status_code == 202
    run = r.json()
    statuses = {x["step_name"]: x["status"] for x in run["results"]}
    assert statuses["followup"] == "succeeded"


@pytest.mark.asyncio
async def test_execute_inactive_workflow_conflicts(client, db_session):
    token, eng_id = await _setup(client, db_session)
    resp = await _create_workflow(
        client, token, eng_id, [{"name": "s", "tool": "stub", "order": 1}]
    )
    wf_id = resp.json()["id"]
    await client.patch(
        f"/api/workflows/{wf_id}",
        headers={"Authorization": f"Bearer {token}"},
        json={"status": "archived"},
    )
    r = await client.post(
        f"/api/workflows/{wf_id}/execute", headers={"Authorization": f"Bearer {token}"}
    )
    assert r.status_code == 409


@pytest.mark.asyncio
async def test_workflow_requires_auth(client, db_session):
    r = await client.get("/api/engagements/00000000-0000-0000-0000-000000000000/workflows")
    assert r.status_code in (401, 403)
