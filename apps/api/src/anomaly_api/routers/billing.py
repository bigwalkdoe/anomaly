from __future__ import annotations

from uuid import UUID

from anomaly_core.billing import (
    QuotaExceeded,
    check_quota,
    get_or_create_subscription,
    usage_for,
)
from anomaly_core.models import (
    Membership,
    Plan,
    RoleName,
    Subscription,
    SubscriptionStatus,
    UsageRecord,
    User,
)
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from anomaly_api.deps import CurrentUser, DbSession

router = APIRouter(prefix="/api/billing", tags=["billing"])


class SubscriptionCreate(BaseModel):
    organization_id: UUID
    plan_code: str = Field(..., min_length=1, max_length=32)


class ValidateRequest(BaseModel):
    organization_id: UUID
    metric: str
    quantity: int = Field(default=1, ge=1)


class SubscriptionResponse(BaseModel):
    id: UUID
    organization_id: UUID
    plan_code: str
    status: str
    trial_ends_at: object | None = None
    current_period_end: object | None = None
    limits: dict


class UsageItem(BaseModel):
    metric: str
    used: int
    limit: int
    remaining: int


async def _require_org_access(db: DbSession, user: User, organization_id: UUID) -> None:
    if any(r.name == RoleName.admin for r in (user.roles or [])):
        return
    member = (
        await db.scalar(
            select(Membership).where(
                Membership.user_id == user.id,
                Membership.organization_id == organization_id,
            )
        )
    )
    if member is None:
        raise HTTPException(status_code=403, detail="Not a member of this organization")


async def _subscription_with_plan(db: DbSession, organization_id: UUID) -> tuple[Subscription, Plan]:
    sub, plan = await get_or_create_subscription(db, organization_id)
    return sub, plan


@router.get("/plans", response_model=list[dict])
async def list_plans(user: CurrentUser, db: DbSession):
    from anomaly_core.billing import seed_plans

    await seed_plans(db)
    await db.commit()
    plans = (await db.scalars(select(Plan).order_by(Plan.price_cents))).all()
    return [
        {
            "code": p.code,
            "name": p.name,
            "price_cents": p.price_cents,
            "max_engagements": p.max_engagements,
            "max_runs": p.max_runs,
            "max_ai_tokens": p.max_ai_tokens,
        }
        for p in plans
    ]


@router.get("/subscription", response_model=SubscriptionResponse)
async def get_subscription(
    user: CurrentUser,
    db: DbSession,
    organization_id: UUID = Query(...),
):
    await _require_org_access(db, user, organization_id)
    sub, plan = await _subscription_with_plan(db, organization_id)
    return SubscriptionResponse(
        id=sub.id,
        organization_id=sub.organization_id,
        plan_code=sub.plan_code,
        status=sub.status.value if hasattr(sub.status, "value") else str(sub.status),
        trial_ends_at=sub.trial_ends_at,
        current_period_end=sub.current_period_end,
        limits={
            "engagements": plan.max_engagements,
            "runs": plan.max_runs,
            "ai_tokens": plan.max_ai_tokens,
        },
    )


@router.post("/subscription", response_model=SubscriptionResponse, status_code=status.HTTP_201_CREATED)
async def create_or_upgrade_subscription(
    payload: SubscriptionCreate,
    user: CurrentUser,
    db: DbSession,
):
    await _require_org_access(db, user, payload.organization_id)
    plan = await db.scalar(select(Plan).where(Plan.code == payload.plan_code))
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found")
    sub, _ = await get_or_create_subscription(db, payload.organization_id)
    sub.plan_code = plan.code
    sub.status = SubscriptionStatus.active
    await db.commit()
    fresh, fresh_plan = await _subscription_with_plan(db, payload.organization_id)
    return SubscriptionResponse(
        id=fresh.id,
        organization_id=fresh.organization_id,
        plan_code=fresh.plan_code,
        status=fresh.status.value if hasattr(fresh.status, "value") else str(fresh.status),
        trial_ends_at=fresh.trial_ends_at,
        current_period_end=fresh.current_period_end,
        limits={
            "engagements": fresh_plan.max_engagements,
            "runs": fresh_plan.max_runs,
            "ai_tokens": fresh_plan.max_ai_tokens,
        },
    )


@router.post("/subscription/cancel")
async def cancel_subscription(
    user: CurrentUser,
    db: DbSession,
    organization_id: UUID = Query(...),
):
    await _require_org_access(db, user, organization_id)
    sub = (
        await db.scalars(
            select(Subscription).where(Subscription.organization_id == organization_id)
        )
    ).first()
    if sub is None:
        raise HTTPException(status_code=404, detail="No subscription")
    sub.status = SubscriptionStatus.cancelled
    await db.commit()
    return {"status": "cancelled", "plan_code": sub.plan_code}


@router.get("/usage", response_model=list[UsageItem])
async def get_usage(
    user: CurrentUser,
    db: DbSession,
    organization_id: UUID = Query(...),
):
    await _require_org_access(db, user, organization_id)
    _, plan = await get_or_create_subscription(db, organization_id)
    limits = {
        "engagements": plan.max_engagements,
        "runs": plan.max_runs,
        "ai_tokens": plan.max_ai_tokens,
    }
    items = []
    for metric, limit in limits.items():
        used = await usage_for(db, organization_id, metric)
        remaining = 0 if _is_unlimited(limit) else max(0, limit - used)
        items.append(UsageItem(metric=metric, used=used, limit=limit, remaining=remaining))
    return items


def _is_unlimited(limit: int) -> bool:
    return limit <= 0


@router.post("/validate")
async def validate_usage(payload: ValidateRequest, user: CurrentUser, db: DbSession):
    await _require_org_access(db, user, payload.organization_id)
    try:
        allowed, used, limit = await check_quota(
            db, payload.organization_id, payload.metric, payload.quantity
        )
    except QuotaExceeded as exc:
        return {
            "allowed": False,
            "metric": exc.metric,
            "used": exc.used,
            "limit": exc.limit,
            "remaining": 0,
        }
    return {
        "allowed": allowed,
        "metric": payload.metric,
        "used": used,
        "limit": limit,
        "remaining": 0 if _is_unlimited(limit) else max(0, limit - used),
    }
