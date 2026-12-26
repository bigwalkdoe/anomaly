from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from anomaly_core.models import Asset, Engagement, RoleName
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from anomaly_api.deps import CurrentUser, DbSession, require_engagement_access
from anomaly_api.tenancy import child_organization_matches_engagement_sql

router = APIRouter(tags=["assets"])


class AssetCreate(BaseModel):
    ip: str | None = None
    hostname: str | None = None
    port: int | None = None
    service: str | None = None
    version: str | None = None
    protocol: str | None = None
    tags: list[str] = Field(default_factory=list)
    metadata: dict = Field(default_factory=dict)


class AssetUpdate(BaseModel):
    ip: str | None = None
    hostname: str | None = None
    port: int | None = None
    service: str | None = None
    version: str | None = None
    protocol: str | None = None
    tags: list[str] | None = None
    metadata: dict | None = None


class AssetResponse(BaseModel):
    id: UUID
    engagement_id: UUID
    ip: str | None = None
    hostname: str | None = None
    port: int | None = None
    service: str | None = None
    version: str | None = None
    protocol: str | None = None
    tags: list[str] = []
    source_run_id: UUID | None = None
    first_seen: datetime
    last_seen: datetime

    model_config = ConfigDict(from_attributes=True)


@router.get("/api/engagements/{engagement_id}/assets", response_model=list[AssetResponse])
async def list_assets(
    engagement: Annotated[Engagement, Depends(require_engagement_access("engagement_id"))],
    db: DbSession,
    ip: str | None = Query(default=None),
    hostname: str | None = Query(default=None),
    service: str | None = Query(default=None),
):
    q = (
        select(Asset)
        .where(Asset.engagement_id == engagement.id)
        .where(child_organization_matches_engagement_sql(Asset))
    )
    if ip:
        q = q.where(Asset.ip == ip)
    if hostname:
        q = q.where(Asset.hostname.ilike(f"%{hostname}%"))
    if service:
        q = q.where(Asset.service.ilike(f"%{service}%"))
    rows = (await db.scalars(q)).all()
    return [AssetResponse.model_validate(r) for r in rows]


@router.post(
    "/api/engagements/{engagement_id}/assets",
    response_model=AssetResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_asset(
    engagement: Annotated[
        Engagement, Depends(require_engagement_access("engagement_id", min_role=RoleName.pentester))
    ],
    payload: AssetCreate,
    user: CurrentUser,
    db: DbSession,
):
    asset = Asset(
        engagement_id=engagement.id,
        organization_id=getattr(engagement, "organization_id", None),
        ip=payload.ip,
        hostname=payload.hostname,
        port=payload.port,
        service=payload.service,
        version=payload.version,
        protocol=payload.protocol,
        tags=payload.tags,
        metadata_=payload.metadata,
    )
    db.add(asset)
    await db.flush()
    await db.commit()
    return AssetResponse.model_validate(asset)


@router.get("/api/assets/{asset_id}", response_model=AssetResponse)
async def get_asset(asset_id: UUID, user: CurrentUser, db: DbSession):
    asset = await db.get(Asset, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Asset not found")
    return AssetResponse.model_validate(asset)


@router.patch("/api/assets/{asset_id}", response_model=AssetResponse)
async def update_asset(asset_id: UUID, payload: AssetUpdate, user: CurrentUser, db: DbSession):
    asset = await db.get(Asset, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Asset not found")
    if payload.ip is not None:
        asset.ip = payload.ip
    if payload.hostname is not None:
        asset.hostname = payload.hostname
    if payload.port is not None:
        asset.port = payload.port
    if payload.service is not None:
        asset.service = payload.service
    if payload.version is not None:
        asset.version = payload.version
    if payload.protocol is not None:
        asset.protocol = payload.protocol
    if payload.tags is not None:
        asset.tags = payload.tags
    if payload.metadata is not None:
        asset.metadata_ = payload.metadata
    asset.last_seen = datetime.now(UTC)
    await db.commit()
    return AssetResponse.model_validate(asset)


@router.post("/api/engagements/{engagement_id}/assets/discover", response_model=list[AssetResponse])
async def discover_assets(
    engagement: Annotated[
        Engagement, Depends(require_engagement_access("engagement_id", min_role=RoleName.pentester))
    ],
    user: CurrentUser,
    db: DbSession,
    targets: str = Query(..., description="Comma-separated host/IP targets from a run"),
):
    """Auto-create/update assets discovered from tool run targets (run results)."""
    discovered: dict[tuple[str | None, str | None, int | None], Asset] = {}
    existing = (await db.scalars(select(Asset).where(Asset.engagement_id == engagement.id))).all()
    for a in existing:
        key = (a.ip, a.hostname, a.port)
        discovered[key] = a
    created: list[Asset] = []
    for raw in targets.split(","):
        raw = raw.strip()
        if not raw:
            continue
        host = raw
        port: int | None = None
        if "://" in host:
            import urllib.parse as _up

            host = _up.urlparse(host).hostname or host
        if ":" in host and not host.startswith("["):
            parts = host.rsplit(":", 1)
            if parts[1].isdigit():
                host, port = parts[0], int(parts[1])
        host = host.strip()
        if not host:
            continue
        ip = host if _is_ip(host) else None
        hostname = host
        key = (ip, hostname, port)
        if key not in discovered:
            asset = Asset(
                engagement_id=engagement.id,
                organization_id=getattr(engagement, "organization_id", None),
                ip=ip,
                hostname=hostname,
                port=port,
                first_seen=datetime.now(UTC),
                last_seen=datetime.now(UTC),
            )
            db.add(asset)
            discovered[key] = asset
            created.append(asset)
    await db.commit()
    return [AssetResponse.model_validate(a) for a in (created or existing)]


def _is_ip(value: str) -> bool:
    import ipaddress

    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


@router.delete("/api/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_asset(asset_id: UUID, user: CurrentUser, db: DbSession):
    asset = await db.get(Asset, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Asset not found")
    await db.delete(asset)
    await db.commit()
    return None
