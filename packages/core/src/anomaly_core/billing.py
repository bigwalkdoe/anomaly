from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from anomaly_core.models import (
    Plan,
    Subscription,
    SubscriptionStatus,
    UsageRecord,
)

DEFAULT_PLANS = {
    "free": {
        "name": "Free",
        "price_cents": 0,
        "max_engagements": 1,
        "max_runs": 5,
        "max_ai_tokens": 100_000,
    },
    "pro": {
        "name": "Pro",
        "price_cents": 4900,
        "max_engagements": 25,
        "max_runs": 500,
        "max_ai_tokens": 2_000_000,
    },
    "enterprise": {
        "name": "Enterprise",
        "price_cents": 49900,
        "max_engagements": 0,  # unlimited
        "max_runs": 0,
        "max_ai_tokens": 0,
    },
}


class QuotaExceeded(Exception):
    def __init__(self, metric: str, limit: int, used: int):
        self.metric = metric
        self.limit = limit
        self.used = used
        super().__init__(f"Quota exceeded for {metric}: used {used}/{limit}")


def _period(now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    return f"{now.year}-{now.month:02d}"


def _is_unlimited(value: int) -> bool:
    return value <= 0


async def seed_plans(db: AsyncSession) -> None:
    existing = set((await db.scalars(select(Plan.code))).all())
    for code, spec in DEFAULT_PLANS.items():
        if code in existing:
            continue
        db.add(
            Plan(
                code=code,
                name=spec["name"],
                price_cents=spec["price_cents"],
                max_engagements=spec["max_engagements"],
                max_runs=spec["max_runs"],
                max_ai_tokens=spec["max_ai_tokens"],
                features={},
            )
        )
    await db.flush()


async def get_or_create_subscription(
    db: AsyncSession, organization_id: UUID, *, trial_days: int = 14
) -> tuple[Subscription, Plan]:
    sub = (
        await db.scalars(
            select(Subscription).where(Subscription.organization_id == organization_id)
        )
    ).first()
    if sub is None:
        # Default to free plan on creation; callers can upgrade.
        plan = await db.scalar(select(Plan).where(Plan.code == "free"))
        if plan is None:
            await seed_plans(db)
            plan = await db.scalar(select(Plan).where(Plan.code == "free"))
        from datetime import timedelta

        sub = Subscription(
            organization_id=organization_id,
            plan_code=plan.code,
            status=SubscriptionStatus.trial,
            trial_ends_at=datetime.now(UTC) + timedelta(days=trial_days),
        )
        db.add(sub)
        await db.flush()
    plan = await db.scalar(select(Plan).where(Plan.code == sub.plan_code))
    if plan is None:
        await seed_plans(db)
        plan = await db.scalar(select(Plan).where(Plan.code == sub.plan_code))
    return sub, plan


async def usage_for(
    db: AsyncSession, organization_id: UUID, metric: str, period: str | None = None
) -> int:
    period = period or _period()
    from sqlalchemy import func

    total = await db.scalar(
        select(func.sum(UsageRecord.quantity)).where(
            UsageRecord.organization_id == organization_id,
            UsageRecord.metric == metric,
            UsageRecord.period == period,
        )
    )
    return int(total or 0)


async def record_usage(
    db: AsyncSession,
    organization_id: UUID,
    metric: str,
    quantity: int,
    period: str | None = None,
) -> None:
    period = period or _period()
    from sqlalchemy import select

    rec = (
        await db.scalars(
            select(UsageRecord).where(
                UsageRecord.organization_id == organization_id,
                UsageRecord.metric == metric,
                UsageRecord.period == period,
            )
        )
    ).first()
    if rec is None:
        rec = UsageRecord(
            organization_id=organization_id, metric=metric, period=period, quantity=0
        )
        db.add(rec)
        await db.flush()
    rec.quantity += int(quantity)
    await db.flush()


async def check_quota(
    db: AsyncSession,
    organization_id: UUID,
    metric: str,
    requested: int = 1,
    period: str | None = None,
) -> tuple[bool, int, int]:
    """Returns (allowed, used, limit). Raises QuotaExceeded if not allowed."""
    _, plan = await get_or_create_subscription(db, organization_id)
    limit = {
        "engagements": plan.max_engagements,
        "runs": plan.max_runs,
        "ai_tokens": plan.max_ai_tokens,
    }.get(metric, 0)
    if _is_unlimited(limit):
        return True, 0, limit
    used = await usage_for(db, organization_id, metric, period)
    if used + requested > limit:
        raise QuotaExceeded(metric, limit, used)
    return True, used, limit
