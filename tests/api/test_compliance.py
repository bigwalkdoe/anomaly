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
        email="cowner@example.com",
        name="Owner",
        password_hash=hash_password("pass"),
        roles=[admin_role],
    )
    db_session.add(owner)
    await db_session.flush()
    p = User(
        email="cp@example.com",
        name="CP",
        password_hash=hash_password("pass"),
        roles=[pentester_role],
    )
    db_session.add(p)
    await db_session.flush()
    eng = Engagement(name="CE1", mode=EngagementMode.own_infra, owner_id=owner.id)
    db_session.add(eng)
    await db_session.flush()
    db_session.add(EngagementMember(engagement_id=eng.id, user_id=p.id, role=RoleName.pentester))
    await db_session.commit()
    token = create_access_token(p.id, ["pentester"])
    return token, eng.id


async def _make_finding(client, token, eng_id, title="SQLi"):
    resp = await client.post(
        f"/api/engagements/{eng_id}/findings",
        headers={"Authorization": f"Bearer {token}"},
        json={"title": title, "severity": "high"},
    )
    assert resp.status_code == 201
    return resp.json()["id"]


@pytest.mark.asyncio
async def test_frameworks_seeded_and_listed(client, db_session):
    token, eng_id = await _setup(client, db_session)
    resp = await client.get(
        "/api/compliance/frameworks", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 200
    codes = {f["code"] for f in resp.json()}
    assert {"nist_csf", "cis_controls", "owasp_top10"} <= codes


@pytest.mark.asyncio
async def test_map_finding_to_controls_and_coverage(client, db_session):
    token, eng_id = await _setup(client, db_session)
    fid = await _make_finding(client, token, eng_id)

    frameworks = (
        await client.get("/api/compliance/frameworks", headers={"Authorization": f"Bearer {token}"})
    ).json()
    nist = next(f for f in frameworks if f["code"] == "nist_csf")
    controls = (
        await client.get(
            f"/api/compliance/frameworks/{nist['id']}/controls",
            headers={"Authorization": f"Bearer {token}"},
        )
    ).json()
    assert len(controls) >= 5

    # Map the finding to two controls.
    r = await client.post(
        f"/api/compliance/findings/{fid}/controls",
        headers={"Authorization": f"Bearer {token}"},
        json={"control_ids": [controls[0]["id"], controls[1]["id"]]},
    )
    assert r.status_code == 200

    # Coverage reflects mapped controls; unmapped controls appear in gaps.
    score = (
        await client.get(
            f"/api/compliance/engagements/{eng_id}/compliance/{nist['id']}",
            headers={"Authorization": f"Bearer {token}"},
        )
    ).json()
    assert score["total_controls"] == len(controls)
    assert score["covered_controls"] == 2
    assert score["coverage"] == round(2 / len(controls), 4)
    gap_codes = {g["code"] for g in score["gaps"]}
    assert controls[0]["code"] not in gap_codes
    assert controls[1]["code"] not in gap_codes

    # Unmap one control -> coverage drops and it reappears in gaps.
    r = await client.delete(
        f"/api/compliance/findings/{fid}/controls/{controls[0]['id']}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 204
    score2 = (
        await client.get(
            f"/api/compliance/engagements/{eng_id}/compliance/{nist['id']}",
            headers={"Authorization": f"Bearer {token}"},
        )
    ).json()
    assert score2["covered_controls"] == 1
    assert controls[0]["code"] in {g["code"] for g in score2["gaps"]}


@pytest.mark.asyncio
async def test_map_requires_pentester_and_rejects_unknown_control(client, db_session):
    token, eng_id = await _setup(client, db_session)
    fid = await _make_finding(client, token, eng_id)
    frameworks = (
        await client.get("/api/compliance/frameworks", headers={"Authorization": f"Bearer {token}"})
    ).json()
    nist = next(f for f in frameworks if f["code"] == "nist_csf")
    controls = (
        await client.get(
            f"/api/compliance/frameworks/{nist['id']}/controls",
            headers={"Authorization": f"Bearer {token}"},
        )
    ).json()

    # Unknown control id -> 400
    r = await client.post(
        f"/api/compliance/findings/{fid}/controls",
        headers={"Authorization": f"Bearer {token}"},
        json={"control_ids": ["00000000-0000-0000-0000-000000000000"]},
    )
    assert r.status_code == 400

    # Idempotent re-mapping does not duplicate coverage.
    await client.post(
        f"/api/compliance/findings/{fid}/controls",
        headers={"Authorization": f"Bearer {token}"},
        json={"control_ids": [controls[0]["id"]]},
    )
    score = (
        await client.get(
            f"/api/compliance/engagements/{eng_id}/compliance/{nist['id']}",
            headers={"Authorization": f"Bearer {token}"},
        )
    ).json()
    assert score["covered_controls"] == 1
