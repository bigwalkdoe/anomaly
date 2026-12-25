from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from anomaly_core.audit import AuditService
from anomaly_core.models import (
    Engagement,
    Incident,
    IncidentEvent,
    IncidentSeverity,
    IncidentStatus,
    RoleName,
)
from anomaly_core.rbac import engagement_accessible
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from anomaly_api.deps import CurrentUser, DbSession, require_engagement_access
from anomaly_api.tenancy import child_organization_matches_engagement

router = APIRouter(prefix="/api", tags=["incidents"])


# Forward-only incident lifecycle. `closed` is terminal.
ALLOWED_INCIDENT_TRANSITIONS: dict[IncidentStatus, set[IncidentStatus]] = {
    IncidentStatus.open: {
        IncidentStatus.investigating,
        IncidentStatus.contained,
        IncidentStatus.resolved,
    },
    IncidentStatus.investigating: {IncidentStatus.contained, IncidentStatus.resolved},
    IncidentStatus.contained: {IncidentStatus.resolved},
    IncidentStatus.resolved: {IncidentStatus.closed},
    IncidentStatus.closed: set(),
}


def can_transition_incident(current: IncidentStatus, target: IncidentStatus) -> bool:
    return target in ALLOWED_INCIDENT_TRANSITIONS.get(current, set())


class IncidentCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=500)
    description: str = Field(default="")
    severity: str = Field(default="medium")
    finding_id: UUID | None = None
    playbook_id: UUID | None = None


class IncidentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    description: str | None = None
    severity: str | None = None


class IncidentStatusUpdate(BaseModel):
    status: str
    note: str | None = None


class IncidentResponse(BaseModel):
    id: UUID
    engagement_id: UUID
    finding_id: UUID | None = None
    playbook_id: UUID | None = None
    title: str
    description: str
    severity: str
    status: str
    resolved_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class IncidentEventResponse(BaseModel):
    id: UUID
    kind: str
    message: str
    metadata: dict = Field(default_factory=dict)
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


async def _ensure_access(db: DbSession, user, incident: Incident) -> Engagement:
    engagement = await db.get(Engagement, incident.engagement_id)
    if (
        engagement is None
        or not child_organization_matches_engagement(incident, engagement)
        or not await engagement_accessible(db, user, engagement, min_role=RoleName.client_viewer)
    ):
        raise HTTPException(status_code=404, detail="Incident not found")
    return engagement


async def _append_event(
    db: DbSession,
    incident: Incident,
    *,
    kind: str,
    message: str,
    actor_id: UUID | None,
    metadata: dict | None = None,
) -> IncidentEvent:
    event = IncidentEvent(
        incident_id=incident.id,
        author_id=actor_id,
        kind=kind,
        message=message,
        metadata_=metadata or {},
    )
    db.add(event)
    return event


@router.get("/incidents/templates")
async def list_incident_templates(user: CurrentUser, db: DbSession):
    """Defensive response templates (suggested response steps) for common incident types."""
    return {
        "templates": [
            {
                "key": "phishing",
                "title": "Phishing / credential compromise",
                "severity": "high",
                "suggested_steps": [
                    "Contain: reset credentials and revoke sessions.",
                    "Eradicate: remove malicious attachments/forwarding rules.",
                    "Notify: inform affected users and security leadership.",
                ],
            },
            {
                "key": "ransomware",
                "title": "Ransomware / encryption event",
                "severity": "critical",
                "suggested_steps": [
                    "Contain: isolate affected hosts and block C2.",
                    "Eradicate: identify initial access and remove persistence.",
                    "Recover: restore from known-good backups.",
                ],
            },
            {
                "key": "data_breach",
                "title": "Data breach / exfiltration",
                "severity": "critical",
                "suggested_steps": [
                    "Contain: block exfiltration paths and revoke access.",
                    "Assess: scope affected data and individuals.",
                    "Notify: meet legal/regulatory notification obligations.",
                ],
            },
            {
                "key": "ddos",
                "title": "Denial of service",
                "severity": "medium",
                "suggested_steps": [
                    "Contain: enable scrubbing / rate limiting.",
                    "Absorb: scale capacity and upstream mitigation.",
                    "Review: post-incident capacity and tuning.",
                ],
            },
        ]
    }


@router.get("/incidents", response_model=list[IncidentResponse])
async def list_incidents(
    user: Annotated[CurrentUser, Depends(CurrentUser)],
    db: Annotated[DbSession, Depends(DbSession)],
    engagement_id: UUID | None = None,
    status: str | None = None,
):
    stmt = select(Incident)
    if engagement_id is not None:
        stmt = stmt.where(Incident.engagement_id == engagement_id)
    if status is not None:
        stmt = stmt.where(Incident.status == IncidentStatus(status))
    incidents = (await db.scalars(stmt.order_by(Incident.created_at.desc()))).all()
    return [IncidentResponse.model_validate(i) for i in incidents]


@router.post(
    "/engagements/{engagement_id}/incidents",
    response_model=IncidentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_incident(
    engagement: Annotated[
        Engagement, Depends(require_engagement_access("engagement_id", min_role=RoleName.pentester))
    ],
    payload: IncidentCreate,
    user: CurrentUser,
    db: DbSession,
):
    incident = Incident(
        organization_id=getattr(engagement, "organization_id", None),
        engagement_id=engagement.id,
        finding_id=payload.finding_id,
        playbook_id=payload.playbook_id,
        title=payload.title,
        description=payload.description,
        severity=IncidentSeverity(payload.severity),
        reporter_id=user.id,
    )
    db.add(incident)
    await db.flush()
    await _append_event(
        db,
        incident,
        kind="created",
        message=f"Incident '{incident.title}' opened",
        actor_id=user.id,
        metadata={"severity": incident.severity.value},
    )
    await AuditService.log(
        actor_id=user.id,
        action="incident.create",
        resource_type="incident",
        resource_id=incident.id,
        engagement_id=engagement.id,
        organization_id=getattr(engagement, "organization_id", None),
        metadata={"title": incident.title, "severity": incident.severity.value},
        db=db,
    )
    await db.commit()
    await db.refresh(incident)
    return IncidentResponse.model_validate(incident)


@router.get("/incidents/{incident_id}", response_model=IncidentResponse)
async def get_incident(incident_id: UUID, user: CurrentUser, db: DbSession):
    incident = await _load_incident(db, incident_id)
    await _ensure_access(db, user, incident)
    return IncidentResponse.model_validate(incident)


@router.patch("/incidents/{incident_id}", response_model=IncidentResponse)
async def update_incident(
    incident_id: UUID, payload: IncidentUpdate, user: CurrentUser, db: DbSession
):
    incident = await _load_incident(db, incident_id)
    engagement = await _ensure_access(db, user, incident)
    if not await engagement_accessible(db, user, engagement, min_role=RoleName.pentester):
        raise HTTPException(status_code=403, detail="Forbidden")
    data = payload.model_dump(exclude_unset=True)
    if "title" in data:
        incident.title = data["title"]
    if "description" in data:
        incident.description = data["description"]
    if "severity" in data:
        incident.severity = IncidentSeverity(data["severity"])
    await _append_event(
        db,
        incident,
        kind="updated",
        message="Incident fields updated",
        actor_id=user.id,
        metadata=data,
    )
    await AuditService.log(
        actor_id=user.id,
        action="incident.update",
        resource_type="incident",
        resource_id=incident.id,
        engagement_id=engagement.id,
        organization_id=getattr(engagement, "organization_id", None),
        metadata=data,
        db=db,
    )
    await db.commit()
    await db.refresh(incident)
    return IncidentResponse.model_validate(incident)


@router.post("/incidents/{incident_id}/status", response_model=IncidentResponse)
async def transition_incident(
    incident_id: UUID, payload: IncidentStatusUpdate, user: CurrentUser, db: DbSession
):
    incident = await _load_incident(db, incident_id)
    engagement = await _ensure_access(db, user, incident)
    if not await engagement_accessible(db, user, engagement, min_role=RoleName.pentester):
        raise HTTPException(status_code=403, detail="Forbidden")
    target = IncidentStatus(payload.status)
    if not can_transition_incident(incident.status, target):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot transition from {incident.status.value} to {target.value}",
        )
    incident.status = target
    if target in (IncidentStatus.resolved, IncidentStatus.closed):
        incident.resolved_at = datetime.now(UTC)
    note = payload.note or f"Status changed to {target.value}"
    await _append_event(
        db,
        incident,
        kind="status_change",
        message=note,
        actor_id=user.id,
        metadata={"from": incident.status.value, "to": target.value},
    )
    await AuditService.log(
        actor_id=user.id,
        action="incident.status_transition",
        resource_type="incident",
        resource_id=incident.id,
        engagement_id=engagement.id,
        organization_id=getattr(engagement, "organization_id", None),
        metadata={"from": payload.status, "to": target.value},
        db=db,
    )
    await db.commit()
    await db.refresh(incident)
    return IncidentResponse.model_validate(incident)


@router.get("/incidents/{incident_id}/timeline", response_model=list[IncidentEventResponse])
async def incident_timeline(incident_id: UUID, user: CurrentUser, db: DbSession):
    incident = await _load_incident(db, incident_id)
    await _ensure_access(db, user, incident)
    events = (
        await db.scalars(
            select(IncidentEvent)
            .where(IncidentEvent.incident_id == incident_id)
            .order_by(IncidentEvent.created_at)
        )
    ).all()
    return [IncidentEventResponse.model_validate(e) for e in events]


async def _load_incident(db: DbSession, incident_id: UUID) -> Incident:
    incident = await db.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return incident
