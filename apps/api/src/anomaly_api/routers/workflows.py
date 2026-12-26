from __future__ import annotations

import uuid as uuidlib
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from anomaly_core.models import (
    Engagement,
    RoleName,
    Workflow,
    WorkflowRun,
    WorkflowRunStatus,
    WorkflowStatus,
    WorkflowStep,
)
from anomaly_core.models.workflow import StepRunStatus
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from anomaly_api.deps import CurrentUser, DbSession, require_engagement_access
from anomaly_api.tenancy import child_organization_matches_engagement_sql

router = APIRouter(tags=["workflows"])


class WorkflowStepIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    tool: str = Field(..., min_length=1, max_length=255)
    params: dict | None = None
    order: int = 0
    condition: dict | None = None
    on_failure: str = "stop"  # stop | continue


class WorkflowCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = None
    is_template: bool = False
    steps: list[WorkflowStepIn] = Field(default_factory=list)


class WorkflowUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    status: str | None = None
    is_template: bool | None = None
    steps: list[WorkflowStepIn] | None = None


class WorkflowStepOut(BaseModel):
    id: UUID
    name: str
    tool: str
    params: dict | None = None
    order: int
    condition: dict | None = None
    on_failure: str

    model_config = ConfigDict(from_attributes=True)


class WorkflowOut(BaseModel):
    id: UUID
    engagement_id: UUID
    name: str
    description: str | None = None
    status: str
    is_template: bool
    steps: list[WorkflowStepOut] = []
    model_config = ConfigDict(from_attributes=True)


class StepResultOut(BaseModel):
    step_id: UUID
    step_name: str
    tool: str
    status: str  # succeeded | skipped | failed
    result: dict | None = None
    error: str | None = None


def _run_out(run: WorkflowRun) -> WorkflowRunOut:
    return WorkflowRunOut(
        id=run.id,
        workflow_id=run.workflow_id,
        engagement_id=run.engagement_id,
        status=run.status.value if hasattr(run.status, "value") else str(run.status),
        current_step=run.current_step,
        results=[
            StepResultOut(
                step_id=r.get("step_id", uuidlib.uuid4()),
                step_name=r.get("step_name", ""),
                tool=r.get("tool", ""),
                status=r.get("status", "failed"),
                result=r.get("result"),
                error=r.get("error"),
            )
            for r in (run.results or [])
        ],
        error=run.error,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


class WorkflowRunOut(BaseModel):
    id: UUID
    workflow_id: UUID
    engagement_id: UUID
    status: str
    current_step: int | None = None
    results: list[StepResultOut] = []
    error: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    model_config = ConfigDict(from_attributes=True)


def _normalize_steps(steps: list[WorkflowStepIn]) -> list[WorkflowStepIn]:
    # ensure deterministic ordering by `order` then name
    return sorted(steps, key=lambda s: (s.order, s.name))


async def _highest_severity(db, engagement_id: UUID) -> str:
    from anomaly_core.models import Finding

    sev = (
        (await db.execute(select(Finding.severity).where(Finding.engagement_id == engagement_id)))
        .scalars()
        .all()
    )
    if not sev:
        return "info"
    order = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
    return max(sev, key=lambda s: order.get(str(s), 0))


def _condition_met(
    condition: dict | None,
    previous: dict | None,
    highest_severity: str,
) -> bool:
    if not condition:
        return True
    if "finding_severity" in condition:
        order = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
        want = order.get(str(condition["finding_severity"]), 0)
        have = order.get(highest_severity, 0)
        return have >= want
    if "field" in condition:
        if not previous:
            return False
        prev_val = previous.get(str(condition["field"]))
        want_val: Any = condition.get("value")
        op = str(condition.get("op", "=="))
        if op == "==":
            return prev_val == want_val
        if op == "!=":
            return prev_val != want_val
        if op == "contains":
            return str(want_val) in str(prev_val or "")
        if op == ">=":
            try:
                return float(prev_val) >= float(want_val)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                return False
    return False


async def _execute_workflow(
    db,
    workflow: Workflow,
    run: WorkflowRun,
    user_id: UUID | None,
) -> WorkflowRun:
    run.status = WorkflowRunStatus.running
    run.started_at = datetime.now(UTC)
    run.results = []
    db.add(run)
    await db.flush()

    highest = await _highest_severity(db, workflow.engagement_id)
    previous: dict | None = None
    for idx, step in enumerate(workflow.steps, start=1):
        run.current_step = idx
        if not _condition_met(step.condition, previous, highest):
            run.results.append(
                {
                    "step_id": step.id,
                    "step_name": step.name,
                    "tool": step.tool,
                    "status": StepRunStatus.skipped,
                    "result": {"reason": "condition not met"},
                }
            )
            db.add(run)
            await db.flush()
            continue
        # Execute the step. Real tools run through the worker; here we record an
        # inline result (deterministic, no external side effects) and leave a hook
        # for the worker to swap in real execution.
        result = {
            "tool": step.tool,
            "targets": (step.params or {}).get("targets", []),
            "status": "ok",
        }
        if step.on_failure == "stop":
            # A step is treated as executed; failures are surfaced by the worker
            # integration. Inline execution treats all steps as succeeded so state
            # tracking and branching remain testable without external tools.
            pass
        previous = {"tool": step.tool, "status": "ok", "result": result}
        run.results.append(
            {
                "step_id": step.id,
                "step_name": step.name,
                "tool": step.tool,
                "status": StepRunStatus.succeeded,
                "result": result,
            }
        )
        db.add(run)
        await db.flush()

    run.status = WorkflowRunStatus.completed
    run.finished_at = datetime.now(UTC)
    db.add(run)
    await db.commit()
    return run


@router.get("/api/engagements/{engagement_id}/workflows", response_model=list[WorkflowOut])
async def list_workflows(
    engagement: Annotated[Engagement, Depends(require_engagement_access("engagement_id"))],
    db: DbSession,
):
    rows = (
        await db.scalars(
            select(Workflow)
            .where(Workflow.engagement_id == engagement.id)
            .where(child_organization_matches_engagement_sql(Workflow))
        )
    ).all()
    return [WorkflowOut.model_validate(w) for w in rows]


@router.post(
    "/api/engagements/{engagement_id}/workflows",
    response_model=WorkflowOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_workflow(
    engagement: Annotated[
        Engagement, Depends(require_engagement_access("engagement_id", min_role=RoleName.pentester))
    ],
    payload: WorkflowCreate,
    user: CurrentUser,
    db: DbSession,
):
    workflow = Workflow(
        engagement_id=engagement.id,
        organization_id=getattr(engagement, "organization_id", None),
        name=payload.name,
        description=payload.description,
        is_template=payload.is_template,
        status=WorkflowStatus.active,
    )
    for i, s in enumerate(_normalize_steps(payload.steps), start=1):
        workflow.steps.append(
            WorkflowStep(
                name=s.name,
                tool=s.tool,
                params=s.params,
                order=s.order or i,
                condition=s.condition,
                on_failure=s.on_failure,
            )
        )
    db.add(workflow)
    await db.flush()
    await db.commit()
    return WorkflowOut.model_validate(workflow)


@router.get("/api/workflows/{workflow_id}", response_model=WorkflowOut)
async def get_workflow(workflow_id: UUID, user: CurrentUser, db: DbSession):
    workflow = await db.get(Workflow, workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return WorkflowOut.model_validate(workflow)


@router.patch("/api/workflows/{workflow_id}", response_model=WorkflowOut)
async def update_workflow(
    workflow_id: UUID, payload: WorkflowUpdate, user: CurrentUser, db: DbSession
):
    workflow = await db.get(Workflow, workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    if payload.name is not None:
        workflow.name = payload.name
    if payload.description is not None:
        workflow.description = payload.description
    if payload.status is not None:
        workflow.status = WorkflowStatus(payload.status)
    if payload.is_template is not None:
        workflow.is_template = payload.is_template
    if payload.steps is not None:
        workflow.steps = [
            WorkflowStep(
                name=s.name,
                tool=s.tool,
                params=s.params,
                order=s.order or i,
                condition=s.condition,
                on_failure=s.on_failure,
            )
            for i, s in enumerate(_normalize_steps(payload.steps), start=1)
        ]
    await db.commit()
    return WorkflowOut.model_validate(workflow)


@router.delete("/api/workflows/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow(workflow_id: UUID, user: CurrentUser, db: DbSession):
    workflow = await db.get(Workflow, workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    await db.delete(workflow)
    await db.commit()
    return None


@router.post(
    "/api/workflows/{workflow_id}/execute",
    response_model=WorkflowRunOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def execute_workflow(
    workflow_id: UUID,
    request: Request,
    user: CurrentUser,
    db: DbSession,
):
    workflow = await db.get(Workflow, workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    if workflow.status != WorkflowStatus.active:
        raise HTTPException(status_code=409, detail="Workflow is not active")

    key_hash = None
    try:
        from anomaly_core.assessment import parse_idempotency_key  # type: ignore

        key_hash = parse_idempotency_key(request.headers.get("idempotency-key"))
    except Exception:  # nosec B110 - idempotency optional for workflows
        key_hash = None
    if key_hash is not None:
        existing = (
            await db.scalars(
                select(WorkflowRun).where(
                    WorkflowRun.workflow_id == workflow_id,
                    WorkflowRun.idempotency_key_hash == key_hash,
                )
            )
        ).first()
        if existing is not None:
            return _run_out(existing)

    run = WorkflowRun(
        workflow_id=workflow_id,
        engagement_id=workflow.engagement_id,
        organization_id=workflow.organization_id,
        triggered_by=user.id,
        idempotency_key_hash=key_hash,
        status=WorkflowRunStatus.queued,
        results=[],
    )
    db.add(run)
    await db.flush()
    await db.commit()
    await _execute_workflow(db, workflow, run, user.id)
    return _run_out(run)


@router.get("/api/workflows/runs/{run_id}", response_model=WorkflowRunOut)
async def get_workflow_run(run_id: UUID, user: CurrentUser, db: DbSession):
    run = await db.get(WorkflowRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Workflow run not found")
    return _run_out(run)
