from __future__ import annotations

from typing import Any, Optional

from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access_control import require_jwt_only
from app.core.jwt import decode_token
from app.db.database import get_db
from app.models.user import User
from app.services.api_key_service import ApiKeyService


async def get_current_principal(
    session: AsyncSession = Depends(get_db),
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> dict[str, Any]:
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1]
        try:
            payload = decode_token(token)
        except ValueError:
            raise HTTPException(status_code=401, detail="Invalid or expired token")

        if payload.get("type") != "access":
            raise HTTPException(status_code=401, detail="Invalid access token")

        user_id = payload.get("sub")
        if not user_id:
            raise HTTPException(status_code=401, detail="Invalid access token claims")

        user = await session.scalar(select(User).where(User.id == user_id))
        if not user or not getattr(user, "is_active", True):
            raise HTTPException(status_code=401, detail="User not found or inactive")

        return {
            "auth": "jwt",
            "id": str(user.id),
            "email": user.email,
            "role": str(user.role.value if hasattr(user.role, "value") else user.role),
            "scopes": [],
            "api_key_id": None,
        }

    if x_api_key:
        key_row = await ApiKeyService.verify(session, raw_key=x_api_key)
        if not key_row:
            raise HTTPException(status_code=401, detail="Invalid or expired API key")
        owner = await session.scalar(select(User).where(User.id == key_row.user_id, User.is_active.is_(True)))
        if not owner:
            raise HTTPException(status_code=401, detail="API key owner inactive")

        return {
            "auth": "api_key",
            "id": str(owner.id),
            "email": owner.email,
            "role": str(owner.role.value if hasattr(owner.role, "value") else owner.role),
            "scopes": list(key_row.scopes or []),
            "api_key_id": str(key_row.id),
        }

    raise HTTPException(status_code=401, detail="Missing authentication")


async def get_current_jwt_user(principal: dict[str, Any] = Depends(get_current_principal)) -> dict[str, Any]:
    require_jwt_only(principal)
    return principal


async def get_current_user(principal: dict[str, Any] = Depends(get_current_principal)) -> dict[str, str]:
    """Backward-compatible shape; accepts JWT or API key (same as principal)."""
    return {
        "id": str(principal["id"]),
        "email": str(principal.get("email") or ""),
        "role": str(principal.get("role") or "viewer"),
    }


def require_roles(*roles: str):
    """Require interactive JWT user with one of the given roles (API keys are rejected)."""

    allowed = {r.lower() for r in roles}

    async def _dep(principal: dict[str, Any] = Depends(get_current_principal)) -> dict[str, Any]:
        require_jwt_only(principal)
        user_role = (principal.get("role") or "").lower()
        if user_role not in allowed:
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return principal

    return _dep
