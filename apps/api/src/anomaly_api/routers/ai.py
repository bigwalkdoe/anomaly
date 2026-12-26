from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from uuid import UUID

from anomaly_ai import AIService, get_provider
from anomaly_core.models import (
    AISession,
    AISuggestion,
    Engagement,
    RoleName,
    SessionStatus,
    SuggestionStatus,
    User,
)
from anomaly_core.policy import RISKY_PARAM_KEYS
from anomaly_core.rbac import engagement_accessible
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from anomaly_api.deps import CurrentUser, DbSession

router = APIRouter(prefix="/api/ai", tags=["ai"])

# Tools/params that are considered high-risk and require admin approval before use.
RISKY_TOOLS = {
    "sqlmap",
    "sql_injection",
    "brute_force",
    "dos",
    "exploit",
    "reverse_shell",
}


def _risk_level(tool: str, priority: str, params: dict | None) -> str:
    params = params or {}
    if tool in RISKY_TOOLS:
        return "critical"
    if priority == "high" or (RISKY_PARAM_KEYS & set(params)):
        return "high"
    if priority == "medium":
        return "medium"
    return "low"


def _requires_approval(risk_level: str, status: SuggestionStatus) -> bool:
    return status == SuggestionStatus.pending_approval and risk_level in {"high", "critical"}


class SessionCreate(BaseModel):
    title: str = Field(default="AI session", max_length=255)
    objective: str | None = None
    engagement_id: UUID | None = None
    idempotency_key: str | None = None


class SessionResponse(BaseModel):
    id: UUID
    engagement_id: UUID | None = None
    user_id: UUID
    title: str
    objective: str | None = None
    status: str
    provider: str | None = None
    model: str | None = None
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost_usd_cents: int
    request_count: int
    created_at: datetime
    finished_at: datetime | None = None

    model_config = {"from_attributes": True}


class SuggestionResponse(BaseModel):
    id: UUID
    tool: str
    reason: str | None = None
    targets_hint: str | None = None
    params: dict | None = None
    priority: str
    risk_level: str
    status: str
    decided_at: datetime | None = None
    decision_note: str | None = None

    model_config = {"from_attributes": True}


class SessionDetailResponse(SessionResponse):
    suggestions: list[SuggestionResponse] = []


class SuggestToolsRequest(BaseModel):
    objective: str = Field(..., min_length=1)
    context: dict | None = None
    engagement_id: UUID | None = None


@router.post("/suggest-tools")
async def suggest_tools(payload: SuggestToolsRequest, user: CurrentUser, db: DbSession):
    engagement_id = payload.engagement_id
    if engagement_id is not None:
        engagement = await db.get(Engagement, engagement_id)
        if engagement is None or not await engagement_accessible(db, user, engagement):
            # Match existing behavior: avoid leaking existence
            raise HTTPException(status_code=404, detail="Engagement not found")

    svc = AIService(provider=get_provider(), db=db)
    try:
        result = await svc.suggest_tools(
            objective=payload.objective,
            context=payload.context,
            actor_id=getattr(user, "id", None),
            engagement_id=engagement_id,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"AI provider error: {exc}") from exc
    return result


def _get_admin_user(db: DbSession, user: User) -> User | None:
    if any(r.name == RoleName.admin for r in (user.roles or [])):
        return user
    return None


async def _resolve_engagement(
    db: DbSession, engagement_id: UUID | None, user: User
) -> Engagement | None:
    if engagement_id is None:
        return None
    eng = await db.get(Engagement, engagement_id)
    if eng is None or not await engagement_accessible(db, user, eng):
        raise HTTPException(status_code=404, detail="Engagement not found")
    return eng


@router.post("/sessions", response_model=SessionResponse, status_code=201)
async def create_session(
    payload: SessionCreate,
    user: CurrentUser,
    db: DbSession,
):
    key_hash = None
    if payload.idempotency_key:
        key_hash = hashlib.sha256(payload.idempotency_key.encode()).hexdigest()
    if key_hash is not None:
        existing = (
            await db.scalars(
                select(AISession).where(
                    AISession.user_id == user.id,
                    AISession.idempotency_key_hash == key_hash,
                )
            )
        ).first()
        if existing is not None:
            return SessionResponse.model_validate(existing)

    engagement = await _resolve_engagement(db, payload.engagement_id, user)
    session = AISession(
        organization_id=getattr(engagement, "organization_id", None),
        engagement_id=payload.engagement_id,
        user_id=user.id,
        title=payload.title,
        objective=payload.objective,
        status=SessionStatus.active,
        idempotency_key_hash=key_hash,
    )
    db.add(session)
    await db.flush()
    await db.commit()
    return SessionResponse.model_validate(session)


@router.post("/sessions/{session_id}/suggest", response_model=SessionResponse)
async def suggest_in_session(
    session_id: UUID,
    payload: dict,
    user: CurrentUser,
    db: DbSession,
):
    session = await db.get(AISession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    engagement_id = session.engagement_id
    if engagement_id is not None:
        engagement = await db.get(Engagement, engagement_id)
        if engagement is None or not await engagement_accessible(db, user, engagement):
            raise HTTPException(status_code=404, detail="Engagement not found")

    objective = payload.get("objective") or session.objective or ""
    context = payload.get("context")
    svc = AIService(provider=get_provider(), db=db)
    result = await svc.suggest_tools(
        objective=objective,
        context=context,
        actor_id=user.id,
        engagement_id=engagement_id,
    )

    usage = result.get("usage") or {}
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    total_tokens = prompt_tokens + completion_tokens
    # Crude metering: flat per-1M-token pricing placeholder.
    cost_cents = int((prompt_tokens + completion_tokens) / 1_000_000 * 50)

    session.prompt_tokens += prompt_tokens
    session.completion_tokens += completion_tokens
    session.total_tokens += total_tokens
    session.cost_usd_cents += cost_cents
    session.request_count += 1
    if result.get("provider"):
        session.provider = result["provider"]
    if result.get("model"):
        session.model = result["model"]

    for suggestion in result.get("suggestions") or []:
        tool = suggestion.get("tool", "")
        params = suggestion.get("params") or {}
        priority = str(suggestion.get("priority", "medium"))
        risk = _risk_level(tool, priority, params)
        # New suggestions start pending_approval; auto-accept only low/medium risk.
        status = (
            SuggestionStatus.accepted
            if risk in {"low", "medium"}
            else SuggestionStatus.pending_approval
        )
        db.add(
            AISuggestion(
                session_id=session.id,
                tool=tool,
                reason=suggestion.get("reason"),
                targets_hint=suggestion.get("targets_hint"),
                params=params,
                priority=priority,
                risk_level=risk,
                status=status,
            )
        )
    await db.commit()
    return SessionResponse.model_validate(session)


@router.get("/sessions/{session_id}", response_model=SessionDetailResponse)
async def get_session(session_id: UUID, user: CurrentUser, db: DbSession):
    session = await db.get(AISession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    suggestions = (
        await db.scalars(select(AISuggestion).where(AISuggestion.session_id == session.id))
    ).all()
    return SessionDetailResponse(
        **SessionResponse.model_validate(session).model_dump(),
        suggestions=[SuggestionResponse.model_validate(s) for s in suggestions],
    )


class DecideRequest(BaseModel):
    decision: str  # accept | reject
    note: str | None = None


@router.post("/sessions/{session_id}/suggestions/{suggestion_id}/decide")
async def decide_suggestion(
    session_id: UUID,
    suggestion_id: UUID,
    payload: DecideRequest,
    user: CurrentUser,
    db: DbSession,
):
    session = await db.get(AISession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    suggestion = await db.get(AISuggestion, suggestion_id)
    if suggestion is None or suggestion.session_id != session.id:
        raise HTTPException(status_code=404, detail="Suggestion not found")

    if payload.decision == "accept":
        needs_admin = _requires_approval(suggestion.risk_level, suggestion.status) and (
            _get_admin_user(db, user) is None
        )
        if needs_admin:
            raise HTTPException(
                status_code=403,
                detail="Admin approval required for high/critical risk suggestions",
            )
        suggestion.status = SuggestionStatus.accepted
    elif payload.decision == "reject":
        suggestion.status = SuggestionStatus.rejected
    else:
        raise HTTPException(status_code=400, detail="decision must be 'accept' or 'reject'")

    suggestion.decided_by = user.id
    suggestion.decided_at = datetime.now(UTC)
    suggestion.decision_note = payload.note
    await db.commit()
    return SuggestionResponse.model_validate(suggestion)


@router.get("/sessions", response_model=list[SessionResponse])
async def list_sessions(
    user: CurrentUser,
    db: DbSession,
    engagement_id: UUID | None = None,
):
    q = select(AISession).where(AISession.user_id == user.id)
    if engagement_id is not None:
        q = q.where(AISession.engagement_id == engagement_id)
    rows = (await db.scalars(q.order_by(AISession.created_at.desc()))).all()
    return [SessionResponse.model_validate(r) for r in rows]
