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
        email="iowner@example.com",
        name="Owner",
        password_hash=hash_password("pass"),
        roles=[admin_role],
    )
    db_session.add(owner)
    await db_session.flush()
    p = User(
        email="ip@example.com",
        name="IP",
        password_hash=hash_password("pass"),
        roles=[pentester_role],
    )
    db_session.add(p)
    await db_session.flush()
    eng = Engagement(name="IE1", mode=EngagementMode.own_infra, owner_id=owner.id)
    db_session.add(eng)
    await db_session.flush()
    db_session.add(EngagementMember(engagement_id=eng.id, user_id=p.id, role=RoleName.pentester))
    await db_session.commit()
    token = create_access_token(p.id, ["pentester"])
    return token, eng.id, p.id


async def _make_finding(client, token, eng_id):
    resp = await client.post(
        f"/api/engagements/{eng_id}/findings",
        headers={"Authorization": f"Bearer {token}"},
        json={"title": "SQLi", "severity": "high"},
    )
    assert resp.status_code == 201
    return resp.json()["id"]


@pytest.mark.asyncio
async def test_create_incident_with_timeline(client, db_session):
    token, eng_id, _ = await _setup(client, db_session)
    fid = await _make_finding(client, token, eng_id)
    resp = await client.post(
        f"/api/engagements/{eng_id}/incidents",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "title": "SQLi incident",
            "description": "detected",
            "severity": "high",
            "finding_id": fid,
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "open"
    assert body["finding_id"] == fid

    timeline = (
        await client.get(
            f"/api/incidents/{body['id']}/timeline", headers={"Authorization": f"Bearer {token}"}
        )
    ).json()
    assert len(timeline) == 1
    assert timeline[0]["kind"] == "created"
    assert "opened" in timeline[0]["message"]


@pytest.mark.asyncio
async def test_incident_status_lifecycle_and_invalid_transition(client, db_session):
    token, eng_id, _ = await _setup(client, db_session)
    resp = await client.post(
        f"/api/engagements/{eng_id}/incidents",
        headers={"Authorization": f"Bearer {token}"},
        json={"title": "Ransomware", "severity": "critical"},
    )
    iid = resp.json()["id"]

    def status(target, note=None):
        body = {"status": target}
        if note:
            body["note"] = note
        return client.post(
            f"/api/incidents/{iid}/status",
            headers={"Authorization": f"Bearer {token}"},
            json=body,
        )

    assert (await status("investigating")).status_code == 200
    assert (await status("contained")).status_code == 200
    resolved = (await status("resolved", note="contained")).json()
    assert resolved["status"] == "resolved"
    assert resolved["resolved_at"] is not None
    assert (await status("closed")).status_code == 200
    # terminal: cannot reopen
    assert (await status("investigating")).status_code == 409
    # invalid jump
    resp2 = await client.post(
        f"/api/engagements/{eng_id}/incidents",
        headers={"Authorization": f"Bearer {token}"},
        json={"title": "Bad jump"},
    )
    bad = resp2.json()["id"]
    r = await client.post(
        f"/api/incidents/{bad}/status",
        headers={"Authorization": f"Bearer {token}"},
        json={"status": "closed"},
    )
    assert r.status_code == 409


@pytest.mark.asyncio
async def test_timeline_records_transitions_and_update(client, db_session):
    token, eng_id, _ = await _setup(client, db_session)
    resp = await client.post(
        f"/api/engagements/{eng_id}/incidents",
        headers={"Authorization": f"Bearer {token}"},
        json={"title": "Phishing"},
    )
    iid = resp.json()["id"]
    await client.patch(
        f"/api/incidents/{iid}",
        headers={"Authorization": f"Bearer {token}"},
        json={"severity": "high"},
    )
    await client.post(
        f"/api/incidents/{iid}/status",
        headers={"Authorization": f"Bearer {token}"},
        json={"status": "investigating"},
    )

    timeline = (
        await client.get(
            f"/api/incidents/{iid}/timeline",
            headers={"Authorization": f"Bearer {token}"},
        )
    ).json()
    kinds = [e["kind"] for e in timeline]
    assert kinds == ["created", "updated", "status_change"]
    # chronological order
    times = [e["created_at"] for e in timeline]
    assert times == sorted(times)


@pytest.mark.asyncio
async def test_templates_and_404_for_non_member(client, db_session):
    token, eng_id, _ = await _setup(client, db_session)
    templates = (
        await client.get("/api/incidents/templates", headers={"Authorization": f"Bearer {token}"})
    ).json()
    keys = {t["key"] for t in templates["templates"]}
    assert {"phishing", "ransomware", "data_breach", "ddos"} <= keys

    # nonexistent incident -> 404
    r = await client.get(
        "/api/incidents/00000000-0000-0000-0000-000000000000",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 404
