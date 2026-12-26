from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import UUID as SAUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from anomaly_core.db import Base

if TYPE_CHECKING:
    from .engagement import Engagement
    from .user import User


class SessionStatus(StrEnum):
    active = "active"
    completed = "completed"
    aborted = "aborted"


class SuggestionStatus(StrEnum):
    pending_approval = "pending_approval"
    accepted = "accepted"
    rejected = "rejected"


class AISession(Base):
    __tablename__ = "ai_sessions"

    __table_args__ = (
        UniqueConstraint(
            "engagement_id", "user_id", "idempotency_key_hash", name="uq_ai_session_idem"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        SAUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        SAUUID(as_uuid=True), nullable=True, index=True
    )
    engagement_id: Mapped[uuid.UUID | None] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("engagements.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="AI session")
    objective: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[SessionStatus] = mapped_column(default=SessionStatus.active, nullable=False)
    provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    prompt_tokens: Mapped[int] = mapped_column(default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(default=0, nullable=False)
    # Estimated cost in USD cents (per 1M tokens * rate), computed from usage.
    cost_usd_cents: Mapped[int] = mapped_column(default=0, nullable=False)
    request_count: Mapped[int] = mapped_column(default=0, nullable=False)
    idempotency_key_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    engagement: Mapped[Engagement | None] = relationship("Engagement", lazy="selectin")
    user: Mapped[User] = relationship("User", lazy="selectin")
    suggestions: Mapped[list[AISuggestion]] = relationship(
        "AISuggestion", back_populates="session", cascade="all, delete-orphan"
    )


class AISuggestion(Base):
    __tablename__ = "ai_suggestions"

    id: Mapped[uuid.UUID] = mapped_column(
        SAUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("ai_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tool: Mapped[str] = mapped_column(String(255), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    targets_hint: Mapped[str | None] = mapped_column(String(500), nullable=True)
    params: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="medium")
    # risk_level: low | medium | high | critical
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False, default="medium")
    # Requires admin approval when risk_level in {"high","critical"} or status pending_approval.
    status: Mapped[SuggestionStatus] = mapped_column(
        default=SuggestionStatus.pending_approval, nullable=False
    )
    decided_by: Mapped[uuid.UUID | None] = mapped_column(SAUUID(as_uuid=True), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )

    session: Mapped[AISession] = relationship("AISession", back_populates="suggestions")


# Re-import StrEnum already imported; ensure Any unused removal is fine.
