"""User administration endpoints (F11.6 session revoke)."""

from __future__ import annotations

import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_roles
from app.core.security import hash_password
from app.core.password_policy import validate_password_strength, record_password_history
from app.db.database import get_db
from app.models.user import User, UserRole
from app.services.auth_service import AuthService

router = APIRouter()


class CreateUserRequest(BaseModel):
    email: str
    password: str
    first_name: str
    last_name: str
    role: Optional[str] = "viewer"


class UpdateUserRequest(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    role: Optional[str] = None
    is_active: Optional[bool] = None
    phone: Optional[str] = None


@router.get("")
async def list_users(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    session: AsyncSession = Depends(get_db),
    _: dict[str, Any] = Depends(require_roles("admin")),
) -> dict[str, Any]:
    total = await session.scalar(select(func.count()).select_from(User))
    total_i = int(total or 0)
    offset = (page - 1) * page_size
    rows = (
        await session.execute(
            select(User).order_by(User.created_at.desc()).offset(offset).limit(page_size)
        )
    ).scalars().all()
    items = [
        {
            "id": str(u.id),
            "email": u.email,
            "first_name": u.first_name,
            "last_name": u.last_name,
            "role": (u.role.value if hasattr(u.role, "value") else u.role),
            "is_active": bool(u.is_active),
            "mfa_enabled": bool(u.mfa_enabled),
            "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        for u in rows
    ]
    pages = max(1, (total_i + page_size - 1) // page_size)
    return {"items": items, "total": total_i, "page": page, "pages": pages}


@router.post("/{user_id}/sessions/revoke")
async def revoke_user_sessions(
    user_id: str,
    session: AsyncSession = Depends(get_db),
    _: dict[str, Any] = Depends(require_roles("admin")),
) -> dict[str, Any]:
    try:
        uid = uuid.UUID(user_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid user id")
    user = await session.scalar(select(User).where(User.id == uid))
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    n = await AuthService.revoke_all_sessions(session, user_id=uid)
    return {"status": "ok", "revoked_refresh_tokens": int(n)}


@router.post("")
async def create_user(
    payload: CreateUserRequest,
    session: AsyncSession = Depends(get_db),
    _: dict[str, Any] = Depends(require_roles("admin")),
) -> dict[str, Any]:
    try:
        validate_password_strength(payload.password)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    existing = await session.scalar(select(User).where(User.email == payload.email))
    if existing:
        raise HTTPException(status_code=409, detail="Email already exists")

    role_str = (payload.role or "viewer").lower()
    # Validate role value
    valid_roles = {r.value for r in UserRole}
    if role_str not in valid_roles:
        raise HTTPException(status_code=422, detail=f"Invalid role '{role_str}'. Must be one of: {sorted(valid_roles)}")

    pw_hash = hash_password(payload.password)
    user = User(
        email=str(payload.email),
        password_hash=pw_hash,
        first_name=payload.first_name,
        last_name=payload.last_name,
        role=UserRole(role_str),
        is_active=True,
    )
    session.add(user)
    await session.flush()
    await record_password_history(session, user_id=str(user.id), password_hash=pw_hash)
    await session.commit()

    return {
        "id": str(user.id),
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "role": user.role.value if hasattr(user.role, "value") else user.role,
        "is_active": bool(user.is_active),
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


@router.put("/{user_id}")
async def update_user(
    user_id: str,
    payload: UpdateUserRequest,
    session: AsyncSession = Depends(get_db),
    _: dict[str, Any] = Depends(require_roles("admin")),
) -> dict[str, Any]:
    try:
        uid = uuid.UUID(user_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid user id")

    user = await session.scalar(select(User).where(User.id == uid))
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if payload.first_name is not None:
        user.first_name = payload.first_name
    if payload.last_name is not None:
        user.last_name = payload.last_name
    if payload.phone is not None:
        user.phone = payload.phone
    if payload.is_active is not None:
        user.is_active = payload.is_active
    if payload.role is not None:
        role_str = payload.role.lower()
        valid_roles = {r.value for r in UserRole}
        if role_str not in valid_roles:
            raise HTTPException(status_code=422, detail=f"Invalid role '{role_str}'. Must be one of: {sorted(valid_roles)}")
        user.role = UserRole(role_str)

    await session.commit()

    return {
        "id": str(user.id),
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "role": user.role.value if hasattr(user.role, "value") else user.role,
        "is_active": bool(user.is_active),
        "phone": user.phone,
        "mfa_enabled": bool(user.mfa_enabled),
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


@router.delete("/{user_id}")
async def deactivate_user(
    user_id: str,
    session: AsyncSession = Depends(get_db),
    current_admin: dict[str, Any] = Depends(require_roles("admin")),
) -> dict[str, Any]:
    try:
        uid = uuid.UUID(user_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid user id")

    # Prevent self-deactivation
    if str(uid) == current_admin.get("id"):
        raise HTTPException(status_code=400, detail="Cannot deactivate your own account")

    user = await session.scalar(select(User).where(User.id == uid))
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if not user.is_active:
        return {"status": "already_inactive", "user_id": user_id}

    user.is_active = False
    await session.flush()
    # Revoke all active sessions for this user
    await AuthService.revoke_all_sessions(session, user_id=uid)
    await session.commit()

    return {"status": "deactivated", "user_id": user_id}
