from __future__ import annotations

import hashlib

import pytest
from anomaly_core.auth import create_access_token, hash_password
from anomaly_core.models import (
    Engagement,
    EngagementMember,
    EngagementMode,
    Evidence,
    EvidenceType,
    Role,
    RoleName,
    Run,
    RunStatus,
    User,
)
from sqlalchemy import select


async def _seed_admin(db_session, email: str = "admin@example.com") -> User:
    admin_role = await db_session.scalar(select(Role).where(Role.name == RoleName.admin))
    if admin_role is None:
        admin_role = Role(name=RoleName.admin, description="admin")
        db_session.add(admin_role)
        await db_session.flush()
    admin = User(
        email=email,
        name="Admin",
        password_hash=hash_password("pass"),
        roles=[admin_role],
    )
    db_session.add(admin)
    await db_session.flush()
    return admin


@pytest.mark.asyncio
async def test_list_evidence(client, db_session):
    admin = await _seed_admin(db_session)
    await db_session.commit()
    token = create_access_token(admin.id, ["admin"])
    resp = await client.get("/api/evidence", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_evidence_integrity_includes_provenance(client, db_session):
    admin = await _seed_admin(db_session, email="ev-admin@example.com")
    eng = Engagement(name="EvEng", mode=EngagementMode.own_infra, owner_id=admin.id)
    db_session.add(eng)
    await db_session.flush()
    db_session.add(EngagementMember(engagement_id=eng.id, user_id=admin.id, role=RoleName.admin))
    run = Run(engagement_id=eng.id, user_id=admin.id, tool="nmap", status=RunStatus.succeeded)
    db_session.add(run)
    await db_session.flush()
    ev = Evidence(
        engagement_id=eng.id,
        run_id=run.id,
        type=EvidenceType.log,
        storage_key="logs/test.txt",
        sha256="a" * 64,
        collector="worker",
        tool="nmap",
        metadata={"sha256": "a" * 64, "collector": "worker", "tool": "nmap"},
    )
    db_session.add(ev)
    await db_session.commit()

    token = create_access_token(admin.id, ["admin"])
    headers = {"Authorization": f"Bearer {token}"}
    resp = await client.get(f"/api/evidence/{ev.id}/integrity", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == str(ev.id)
    assert body["sha256"] == "a" * 64
    assert body["verified"] is True or body["recorded"] is True
    prov = body["provenance"]
    assert prov["engagement_id"] == str(eng.id)
    assert prov["run_id"] == str(run.id)
    assert prov["collector"] == "worker"
    assert prov["tool"] == "nmap"
    assert prov["storage_key"] == "logs/test.txt"


@pytest.mark.asyncio
async def test_evidence_integrity_detects_tampered_metadata_checksum(client, db_session):
    admin = await _seed_admin(db_session, email="ev-tamper@example.com")
    eng = Engagement(name="TamperEng", mode=EngagementMode.own_infra, owner_id=admin.id)
    db_session.add(eng)
    await db_session.flush()
    db_session.add(EngagementMember(engagement_id=eng.id, user_id=admin.id, role=RoleName.admin))
    run = Run(engagement_id=eng.id, user_id=admin.id, tool="nmap", status=RunStatus.succeeded)
    db_session.add(run)
    await db_session.flush()
    ev = Evidence(
        engagement_id=eng.id,
        run_id=run.id,
        type=EvidenceType.log,
        storage_key="logs/tampered.txt",
        sha256="a" * 64,
        collector="worker",
        tool="nmap",
        metadata={
            "sha256": "b" * 64,
            "stdout": "hello",
            "stderr": "",
            "collector": "worker",
            "tool": "nmap",
        },
    )
    db_session.add(ev)
    await db_session.commit()

    token = create_access_token(admin.id, ["admin"])
    resp = await client.get(
        f"/api/evidence/{ev.id}/integrity", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["verified"] is False
    assert body["verification"] == "inconsistent"
    assert body["sha256"] == "a" * 64
    assert body["metadata_sha256"] == "b" * 64


class _FakeMinioObject:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self.closed = False
        self.released = False

    def read(self) -> bytes:
        return self._data

    def close(self) -> None:
        self.closed = True

    def release_conn(self) -> None:
        self.released = True


class _FakeMinioClient:
    def __init__(self, data: bytes, expected_bucket: str, expected_object: str) -> None:
        self._data = data
        self._expected_bucket = expected_bucket
        self._expected_object = expected_object
        self.last_obj: _FakeMinioObject | None = None

    def get_object(self, bucket: str, object_name: str) -> _FakeMinioObject:
        assert bucket == self._expected_bucket
        assert object_name == self._expected_object
        self.last_obj = _FakeMinioObject(self._data)
        return self.last_obj


async def _seed_upload_evidence(
    db_session, *, stored_bytes: bytes, email_suffix: str
):
    admin = await _seed_admin(db_session, email=f"objstore-{email_suffix}@example.com")
    eng = Engagement(
        name=f"Object Store Eng {email_suffix}",
        mode=EngagementMode.own_infra,
        owner_id=admin.id,
    )
    db_session.add(eng)
    await db_session.flush()
    db_session.add(
        EngagementMember(engagement_id=eng.id, user_id=admin.id, role=RoleName.admin)
    )
    sha = hashlib.sha256(stored_bytes).hexdigest()
    ev = Evidence(
        engagement_id=eng.id,
        type=EvidenceType.log,
        storage_key=f"anomaly-evidence/{email_suffix}.bin",
        sha256=sha,
        collector="upload",
        metadata={
            "sha256": sha,
            "collector": "upload",
            "bucket": "anomaly-evidence",
            "object_name": f"{email_suffix}.bin",
        },
    )
    db_session.add(ev)
    await db_session.commit()
    return admin, ev


@pytest.mark.asyncio
async def test_evidence_integrity_verifies_object_store_checksum(
    client, db_session, monkeypatch
):
    stored = b"stored evidence bytes"
    admin, ev = await _seed_upload_evidence(
        db_session, stored_bytes=stored, email_suffix="match"
    )
    fake = _FakeMinioClient(stored, "anomaly-evidence", "match.bin")
    monkeypatch.setattr("anomaly_api.routers.upload.get_minio_client", lambda: fake)

    resp = await client.get(
        f"/api/evidence/{ev.id}/integrity",
        headers={"Authorization": f"Bearer {create_access_token(admin.id, ['admin'])}"},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["verified"] is True
    assert body["verification"] == "match"
    assert body["storage_verification"] == "object_store"
    assert body["computed_sha256"] == hashlib.sha256(stored).hexdigest()
    assert fake.last_obj is not None
    assert fake.last_obj.closed is True
    assert fake.last_obj.released is True


@pytest.mark.asyncio
async def test_evidence_integrity_detects_object_store_tampering(
    client, db_session, monkeypatch
):
    stored = b"original evidence bytes"
    admin, ev = await _seed_upload_evidence(
        db_session, stored_bytes=stored, email_suffix="tampered"
    )
    tampered = b"tampered evidence bytes"
    fake = _FakeMinioClient(tampered, "anomaly-evidence", "tampered.bin")
    monkeypatch.setattr("anomaly_api.routers.upload.get_minio_client", lambda: fake)

    resp = await client.get(
        f"/api/evidence/{ev.id}/integrity",
        headers={"Authorization": f"Bearer {create_access_token(admin.id, ['admin'])}"},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["verified"] is False
    assert body["verification"] == "mismatch"
    assert body["storage_verification"] == "object_store"
    assert body["computed_sha256"] == hashlib.sha256(tampered).hexdigest()
