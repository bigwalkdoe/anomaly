from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy import UUID as SAUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from anomaly_core.db import Base

if TYPE_CHECKING:
    from .tenancy import Organization


class SubscriptionStatus(StrEnum):
    trial = "trial"
    active = "active"
    cancelled = "cancelled"
    past_due = "past_due"


class BillingPeriod(StrEnum):
    monthly = "monthly"
    yearly = "yearly"


class Plan(Base):
    __tablename__ = "plans"

    code: Mapped[str] = mapped_column(String(32), primary_key=True)  # free|pro|enterprise
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(JSON, nullable=True)
    price_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    billing_period: Mapped[BillingPeriod] = mapped_column(
        default=BillingPeriod.monthly, nullable=False
    )
    max_engagements: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )  # 0 = unlimited
    max_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_ai_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    features: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class Subscription(Base):
    __tablename__ = "subscriptions"

    __table_args__ = (UniqueConstraint("organization_id", name="uq_subscription_organization"),)

    id: Mapped[uuid.UUID] = mapped_column(
        SAUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    plan_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    status: Mapped[SubscriptionStatus] = mapped_column(
        default=SubscriptionStatus.trial, nullable=False
    )
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    current_period_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )

    organization: Mapped[Organization] = relationship("Organization", lazy="selectin")
    plan: Mapped[Plan] = relationship(
        "Plan",
        primaryjoin="foreign(Subscription.plan_code) == Plan.code",
        lazy="selectin",
        viewonly=True,
    )


class UsageRecord(Base):
    __tablename__ = "usage_records"

    __table_args__ = (
        UniqueConstraint("organization_id", "metric", "period", name="uq_usage_org_metric_period"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        SAUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        SAUUID(as_uuid=True), nullable=False, index=True
    )
    metric: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )  # engagements|runs|ai_tokens
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    period: Mapped[str] = mapped_column(String(16), nullable=False)  # YYYY-MM
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
