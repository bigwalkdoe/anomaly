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
        email="aowner@example.com",
        name="Owner",
        password_hash=hash_password("pass"),
        roles=[admin_role],
    )
    db_session.add(owner)
    await db_session.flush()
    p = User(
        email="a@example.com",
        name="Pentester",
        password_hash=hash_password("pass"),
        roles=[pentester_role],
    )
    db_session.add(p)
    await db_session.flush()
    eng = Engagement(name="AE1", mode=EngagementMode.own_infra, owner_id=owner.id)
    db_session.add(eng)
    await db_session.flush()
    db_session.add(EngagementMember(engagement_id=eng.id, user_id=p.id, role=RoleName.pentester))
    await db_session.commit()
    token = create_access_token(p.id, ["pentester"])
    return token, eng.id


async def _create_asset(client, token, eng_id, payload):
    return await client.post(
        f"/api/engagements/{eng_id}/assets",
        headers={"Authorization": f"Bearer {token}"},
        json=payload,
    )


@pytest.mark.asyncio
async def test_create_and_list_assets(client, db_session):
    token, eng_id = await _setup(client, db_session)
    resp = await _create_asset(
        client,
        token,
        eng_id,
        {
            "ip": "10.0.0.1",
            "hostname": "web01",
            "port": 443,
            "service": "https",
            "version": "2.4",
            "protocol": "tcp",
            "tags": ["prod"],
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["ip"] == "10.0.0.1"
    assert body["port"] == 443
    assert body["service"] == "https"
    assert body["tags"] == ["prod"]

    listing = (
        await client.get(
            f"/api/engagements/{eng_id}/assets", headers={"Authorization": f"Bearer {token}"}
        )
    ).json()
    assert len(listing) == 1
    assert listing[0]["id"] == body["id"]


@pytest.mark.asyncio
async def test_asset_search_filters(client, db_session):
    token, eng_id = await _setup(client, db_session)
    await _create_asset(
        client,
        token,
        eng_id,
        {"ip": "10.0.0.1", "hostname": "web01", "port": 443, "service": "https"},
    )
    await _create_asset(
        client,
        token,
        eng_id,
        {"ip": "10.0.0.2", "hostname": "db01", "port": 5432, "service": "postgres"},
    )
    listing = (
        await client.get(
            f"/api/engagements/{eng_id}/assets?service=postgres",
            headers={"Authorization": f"Bearer {token}"},
        )
    ).json()
    assert len(listing) == 1
    assert listing[0]["service"] == "postgres"


@pytest.mark.asyncio
async def test_asset_update_and_delete(client, db_session):
    token, eng_id = await _setup(client, db_session)
    resp = await _create_asset(client, token, eng_id, {"ip": "10.0.0.1", "hostname": "web01"})
    assert resp.status_code == 201
    aid = resp.json()["id"]
    r = await client.patch(
        f"/api/assets/{aid}",
        headers={"Authorization": f"Bearer {token}"},
        json={"service": "web", "version": "1.0"},
    )
    assert r.status_code == 200
    assert r.json()["service"] == "web"
    assert r.json()["version"] == "1.0"
    r = await client.delete(f"/api/assets/{aid}", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 204
    r = await client.get(f"/api/assets/{aid}", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_asset_requires_auth(client, db_session):
    resp = await client.get("/api/engagements/00000000-0000-0000-0000-000000000000/assets")
    assert resp.status_code in (401, 403)


@pytest.mark.asyncio
async def test_discover_assets_from_targets(client, db_session):
    token, eng_id = await _setup(client, db_session)
    resp = await client.post(
        f"/api/engagements/{eng_id}/assets/discover",
        headers={"Authorization": f"Bearer {token}"},
        params={"targets": "10.0.0.1:22, example.com:443"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) >= 2
    ips = {a["ip"] for a in body if a["ip"]}
    assert "10.0.0.1" in ips
    hosts = {a["hostname"] for a in body}
    assert "example.com" in hosts
    # idempotent: second call creates nothing new
    resp2 = await client.post(
        f"/api/engagements/{eng_id}/assets/discover",
        headers={"Authorization": f"Bearer {token}"},
        params={"targets": "10.0.0.1:22, example.com:443"},
    )
    assert resp2.status_code == 200
    ids = {a["id"] for a in resp2.json()}
    assert ids == {a["id"] for a in body}
