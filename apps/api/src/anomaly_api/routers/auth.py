from __future__ import annotations

import logging
import uuid
from typing import Annotated, Any

from anomaly_core.auth import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    revoke_refresh_token,
    rotate_refresh_token,
    store_refresh_token,
    verify_password,
)
from anomaly_core.models import LoginAttempt, MFASecret, Role, RoleName, User
from anomaly_core.rbac import ensure_default_rbac
from anomaly_core.tenancy import get_user_memberships
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select, text

logger = logging.getLogger(__name__)

from anomaly_api.deps import CurrentUser, DbSession, get_optional_user
from anomaly_api.schemas.auth import (
    LoginRequest,
    LoginResponse,
    MembershipResponse,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])

def _set_auth_cookies(response: Response, access: str, refresh: str) -> None:
    response.set_cookie(
        key="anomaly_access_token",
        value=access,
        httponly=True,
        secure=False,
        samesite="lax",
        max_age=15 * 60,
        path="/",
    )
    response.set_cookie(
        key="anomaly_refresh_token",
        value=refresh,
        httponly=True,
        secure=False,
        samesite="lax",
        max_age=7 * 24 * 3600,
        path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie("anomaly_access_token", path="/")
    response.delete_cookie("anomaly_refresh_token", path="/")



# Stable key for the transaction-scoped advisory lock that serializes
# first-user bootstrap across concurrent registration requests.
_BOOTSTRAP_LOCK_KEY = 0x414E4F4D


async def _ensure_roles(db: DbSession) -> None:
    """Seed roles and their default permissions (idempotent, request-scoped)."""
    await ensure_default_rbac(db)


async def _user_response(user: User, db: DbSession) -> UserResponse:
    memberships = await get_user_memberships(db, user)
    return UserResponse(
        id=user.id,
        email=user.email,
        name=user.name,
        roles=[role.name.value for role in user.roles],
        memberships=[
            MembershipResponse(
                organization_id=m.organization_id,
                workspace_id=m.workspace_id,
                role=m.role,
            )
            for m in memberships
        ],
        organizations=list({m.organization_id for m in memberships}),
    )


async def _issue_tokens(db: DbSession, user: User) -> TokenResponse:
    access = create_access_token(user.id, [role.name.value for role in user.roles])
    refresh = create_refresh_token(user.id)
    await store_refresh_token(db, refresh)
    return TokenResponse(access_token=access, refresh_token=refresh)


async def _is_first_user(db: DbSession) -> bool:
    """Return True only for the single request allowed to bootstrap the admin user.

    The count and the insert must be serialized: two concurrent first
    registrations could otherwise both observe an empty user table and both
    become administrators. The advisory lock is transaction-scoped, so it is
    held until this request commits or rolls back.
    """
    user_count = await db.scalar(select(func.count(User.id)))
    if (user_count or 0) > 0:
        return False
    await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _BOOTSTRAP_LOCK_KEY})
    user_count = await db.scalar(select(func.count(User.id)))
    return (user_count or 0) == 0


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    db: DbSession,
    response: Response,
    current_user: Annotated[User | None, Depends(get_optional_user)],
) -> TokenResponse:
    await _ensure_roles(db)
    is_first_user = await _is_first_user(db)

    if not is_first_user and (
        current_user is None or not any(role.name == RoleName.admin for role in current_user.roles)
    ):
        raise HTTPException(status_code=403, detail="Only admins may register users")

    existing = await db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise HTTPException(status_code=409, detail="Email already registered")

    role_name = RoleName.admin if is_first_user else RoleName.pentester
    role = await db.scalar(select(Role).where(Role.name == role_name))
    if role is None:
        raise HTTPException(status_code=500, detail="Role seed missing")

    user = User(
        email=payload.email,
        name=payload.name,
        password_hash=hash_password(payload.password),
        roles=[role],
    )
    db.add(user)
    await db.flush()

    tokens = await _issue_tokens(db, user)
    await db.commit()
    _set_auth_cookies(response, tokens.access_token, tokens.refresh_token)
    return tokens


@router.post("/login", response_model=LoginResponse)
async def login(payload: LoginRequest, db: DbSession, response: Response) -> LoginResponse:
    from datetime import UTC, datetime, timedelta

    user = await db.scalar(select(User).where(User.email == payload.email))
    if user is None or not verify_password(payload.password, user.password_hash):
        # Record failed attempt and check lockout
        attempt = LoginAttempt(
            user_id=user.id if user else None,
            email=payload.email,
            success=False,
        )
        db.add(attempt)
        await db.commit()

        # Check lockout: 5 failed attempts within 15 minutes
        lockout_window = datetime.now(UTC) - timedelta(minutes=15)
        result = await db.execute(
            select(LoginAttempt)
            .where(LoginAttempt.email == payload.email)
            .where(LoginAttempt.success == False)  # noqa: E712
            .where(LoginAttempt.created_at >= lockout_window)
        )
        recent_failures = result.scalars().all()
        if len(recent_failures) > 5:
            raise HTTPException(
                status_code=429,
                detail=(
                    "Account temporarily locked due to too many failed login attempts. "
                    "Try again later."
                ),
            )
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if not user.is_active:
        # Record failed attempt for inactive user too
        attempt = LoginAttempt(
            user_id=user.id,
            email=payload.email,
            success=False,
        )
        db.add(attempt)
        await db.commit()
        raise HTTPException(status_code=401, detail="Inactive user")

    # Record successful attempt
    attempt = LoginAttempt(
        user_id=user.id,
        email=payload.email,
        success=True,
    )
    db.add(attempt)
    await db.commit()

    # Check if MFA is enabled for this user
    result = await db.execute(select(MFASecret).where(MFASecret.user_id == user.id))
    mfa = result.scalar_one_or_none()

    if mfa and mfa.is_enabled:
        # MFA is enabled - require verification
        return LoginResponse(
            mfa_required=True,
            user_id=str(user.id),
        )

    # No MFA - issue tokens directly
    tokens = await _issue_tokens(db, user)
    await db.commit()
    _set_auth_cookies(response, tokens.access_token, tokens.refresh_token)
    return LoginResponse(
        mfa_required=False,
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        token_type=tokens.token_type,
        user_id=str(user.id),
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    request: Request,
    payload: RefreshRequest,
    db: DbSession,
    response: Response,
) -> TokenResponse:
    incoming = payload.refresh_token or request.cookies.get("anomaly_refresh_token")
    if not incoming:
        raise HTTPException(status_code=401, detail="Missing refresh token")
    access, refresh_token = await rotate_refresh_token(db, incoming)
    await db.commit()
    _set_auth_cookies(response, access, refresh_token)
    return TokenResponse(access_token=access, refresh_token=refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    payload: RefreshRequest,
    db: DbSession,
    response: Response,
) -> None:
    incoming = payload.refresh_token or request.cookies.get("anomaly_refresh_token")
    if incoming:
        try:
            token_payload = decode_token(incoming)
            if token_payload.type == "refresh":
                await revoke_refresh_token(db, token_payload)
        except HTTPException:
            # Best-effort logout: token is already invalid/expired.
            logger.debug("logout ignored invalid refresh token")
        except Exception:
            # Best-effort logout: do not block cookie clearing on revoke failures.
            logger.warning("logout token revocation failed", exc_info=True)
    await db.commit()
    _clear_auth_cookies(response)


@router.get("/me", response_model=UserResponse)
async def me(user: CurrentUser, db: DbSession) -> UserResponse:
    return await _user_response(user, db)


@router.get("/verify")
async def verify_token(request: Request, db: DbSession) -> dict[str, Any]:
    """Verify the presented Bearer access token."""
    auth = request.headers.get("authorization") or request.headers.get("Authorization")
    if not auth or not auth.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = auth.split(" ", 1)[1].strip()
    try:
        payload = decode_token(token)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid token") from exc
    if payload.type != "access":
        raise HTTPException(status_code=401, detail="Invalid token type")
    try:
        user_id = uuid.UUID(payload.sub)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid token") from exc
    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="Invalid token")
    return {"valid": True, "user_id": str(user.id)}
