from __future__ import annotations

from uuid import UUID

from anomaly_core.compliance import compliance_for_engagement, seed_default_frameworks
from anomaly_core.models import (
    ComplianceFramework,
    Control,
    Engagement,
    Finding,
    FindingControlMapping,
    RoleName,
)
from anomaly_core.rbac import engagement_accessible
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from anomaly_api.deps import CurrentUser, DbSession

router = APIRouter(prefix="/api/compliance", tags=["compliance"])


class MappingRequest(BaseModel):
    control_ids: list[UUID] = Field(..., min_length=1)


class ComplianceScoreResponse(BaseModel):
    framework_id: str
    framework: str
    version: str | None = None
    total_controls: int
    covered_controls: int
    coverage: float
    open_findings: int
    gaps: list[dict]


async def _accessible_engagement(db: DbSession, user, engagement_id: UUID) -> Engagement:
    engagement = await db.get(Engagement, engagement_id)
    if engagement is None:
        raise HTTPException(status_code=404, detail="Engagement not found")
    if not await engagement_accessible(db, user, engagement, min_role=RoleName.client_viewer):
        raise HTTPException(status_code=404, detail="Engagement not found")
    return engagement


async def _accessible_finding(db: DbSession, user, finding_id: UUID) -> tuple[Finding, Engagement]:
    finding = await db.get(Finding, finding_id)
    if finding is None:
        raise HTTPException(status_code=404, detail="Finding not found")
    engagement = await db.get(Engagement, finding.engagement_id)
    if engagement is None or not await engagement_accessible(
        db, user, engagement, min_role=RoleName.client_viewer
    ):
        raise HTTPException(status_code=404, detail="Finding not found")
    return finding, engagement


@router.get("/frameworks")
async def list_frameworks(user: CurrentUser, db: DbSession):
    # Seed defaults for the user's default organization (idempotent).
    from anomaly_core.tenancy import get_or_create_default_organization

    org = await get_or_create_default_organization(db, user)
    await seed_default_frameworks(db, org.id)
    frameworks = (
        await db.scalars(
            select(ComplianceFramework).where(
                (ComplianceFramework.organization_id == org.id)
                | (ComplianceFramework.organization_id.is_(None))
            )
        )
    ).all()
    return [
        {
            "id": str(f.id),
            "name": f.name,
            "code": f.code,
            "version": f.version,
            "description": f.description,
        }
        for f in frameworks
    ]


@router.get("/frameworks/{framework_id}/controls")
async def list_controls(framework_id: UUID, user: CurrentUser, db: DbSession):
    framework = await db.get(ComplianceFramework, framework_id)
    if framework is None:
        raise HTTPException(status_code=404, detail="Framework not found")
    controls = (await db.scalars(select(Control).where(Control.framework_id == framework_id))).all()
    return [
        {"id": str(c.id), "code": c.code, "title": c.title, "category": c.category}
        for c in controls
    ]


@router.post("/findings/{finding_id}/controls", response_model=dict)
async def map_finding_to_controls(
    finding_id: UUID, payload: MappingRequest, user: CurrentUser, db: DbSession
):
    """Map a finding to one or more controls (pentester/admin)."""
    finding, engagement = await _accessible_finding(db, user, finding_id)
    if not await engagement_accessible(db, user, engagement, min_role=RoleName.pentester):
        raise HTTPException(status_code=403, detail="Forbidden")
    controls = (await db.scalars(select(Control).where(Control.id.in_(payload.control_ids)))).all()
    if len(controls) != len(payload.control_ids):
        raise HTTPException(status_code=400, detail="One or more controls not found")
    existing = {
        m.control_id
        for m in (
            await db.scalars(
                select(FindingControlMapping).where(FindingControlMapping.finding_id == finding_id)
            )
        ).all()
    }
    for control in controls:
        if control.id in existing:
            continue
        db.add(FindingControlMapping(finding_id=finding_id, control_id=control.id))
    await db.commit()
    return {"mapped": len(payload.control_ids)}


@router.delete(
    "/findings/{finding_id}/controls/{control_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def unmap_finding_from_control(
    finding_id: UUID, control_id: UUID, user: CurrentUser, db: DbSession
):
    finding, engagement = await _accessible_finding(db, user, finding_id)
    if not await engagement_accessible(db, user, engagement, min_role=RoleName.pentester):
        raise HTTPException(status_code=403, detail="Forbidden")
    mapping = await db.scalar(
        select(FindingControlMapping).where(
            FindingControlMapping.finding_id == finding_id,
            FindingControlMapping.control_id == control_id,
        )
    )
    if mapping is not None:
        await db.delete(mapping)
        await db.commit()


@router.get(
    "/engagements/{engagement_id}/compliance/{framework_id}",
    response_model=ComplianceScoreResponse,
)
async def engagement_compliance(
    engagement_id: UUID, framework_id: UUID, user: CurrentUser, db: DbSession
):
    """Compliance coverage and gap analysis for an engagement/framework."""
    engagement = await _accessible_engagement(db, user, engagement_id)
    from anomaly_core.tenancy import get_or_create_default_organization

    # Resolve the engagement's org (or the caller's default org) and ensure defaults exist there.
    org_id = engagement.organization_id
    if org_id is None:
        org = await get_or_create_default_organization(db, user)
        org_id = org.id
    await seed_default_frameworks(db, org_id)
    # Frameworks are taxonomies; the framework definition need not be org-scoped.
    framework = await db.get(ComplianceFramework, framework_id)
    if framework is None:
        raise HTTPException(status_code=404, detail="Framework not found")
    return ComplianceScoreResponse(
        **await compliance_for_engagement(db, engagement_id, framework_id)
    )
