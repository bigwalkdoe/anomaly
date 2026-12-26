from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import Enum, StrEnum
from typing import TYPE_CHECKING, Any

from sqlalchemy import UUID as SAUUID
from sqlalchemy import (
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import Enum as SAEnumType
from sqlalchemy.orm import Mapped, mapped_column, relationship

from anomaly_core.db import Base
from anomaly_core.types import JSONType as JSON

if TYPE_CHECKING:
    from .engagement import Engagement


def _enum_values(enum_cls: type[Enum]) -> list[str]:
    return [member.value for member in enum_cls]


class WorkflowStatus(StrEnum):
    active = "active"
    archived = "archived"


class WorkflowRunStatus(StrEnum):
    queued = "queued"
    running = "running"
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"


class StepRunStatus(StrEnum):
    pending = "pending"
    skipped = "skipped"
    succeeded = "succeeded"
    failed = "failed"


class Workflow(Base):
    __tablename__ = "workflows"

    __table_args__ = (
        UniqueConstraint("engagement_id", "name", name="uq_workflow_engagement_name"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        SAUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        SAUUID(as_uuid=True), nullable=True, index=True
    )
    engagement_id: Mapped[uuid.UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("engagements.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[WorkflowStatus] = mapped_column(
        SAEnumType(WorkflowStatus, values_callable=_enum_values),
        default=WorkflowStatus.active,
        nullable=False,
    )
    is_template: Mapped[bool] = mapped_column(default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )

    engagement: Mapped[Engagement] = relationship("Engagement", lazy="selectin")
    steps: Mapped[list[WorkflowStep]] = relationship(
        "WorkflowStep",
        back_populates="workflow",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="WorkflowStep.order",
    )
    runs: Mapped[list[WorkflowRun]] = relationship(
        "WorkflowRun", back_populates="workflow", cascade="all, delete-orphan"
    )


class WorkflowStep(Base):
    __tablename__ = "workflow_steps"

    id: Mapped[uuid.UUID] = mapped_column(
        SAUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    workflow_id: Mapped[uuid.UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("workflows.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    tool: Mapped[str] = mapped_column(String(255), nullable=False)
    params: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    order: Mapped[int] = mapped_column(default=0, nullable=False)
    # Conditional: if true, the step only runs when the previous step's result matches.
    # Structure: {"field": "<step_result_field>", "op": ">=|==|contains", "value": <any>}
    # or {"finding_severity": "high"} to gate on the engagement's highest finding severity.
    condition: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    on_failure: Mapped[str] = mapped_column(
        String(16), default="stop", nullable=False
    )  # stop|continue
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )

    workflow: Mapped[Workflow] = relationship("Workflow", back_populates="steps")


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"

    __table_args__ = (
        UniqueConstraint(
            "workflow_id",
            "idempotency_key_hash",
            name="uq_workflow_run_idempotency",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        SAUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    workflow_id: Mapped[uuid.UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("workflows.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    engagement_id: Mapped[uuid.UUID] = mapped_column(
        SAUUID(as_uuid=True), ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False
    )
    organization_id: Mapped[uuid.UUID | None] = mapped_column(SAUUID(as_uuid=True), nullable=True)
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(SAUUID(as_uuid=True), nullable=True)
    idempotency_key_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    status: Mapped[WorkflowRunStatus] = mapped_column(
        SAEnumType(WorkflowRunStatus, values_callable=_enum_values),
        default=WorkflowRunStatus.queued,
        nullable=False,
        index=True,
    )
    current_step: Mapped[int | None] = mapped_column(default=None, nullable=True)
    results: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )

    workflow: Mapped[Workflow] = relationship("Workflow", back_populates="runs")
