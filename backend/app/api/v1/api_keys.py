"""Admin API key management (F11.5)."""

from __future__ import annotations

import datetime
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_roles
from app.db.database import get_db
from app.models.api_key import ApiKey
from app.models.user import User
from app.services.api_key_service import ApiKeyService

router = APIRouter()


class ApiKeyCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    scopes: list[str] = Field(default_factory=list)
    user_id: str | None = Field(
        default=None,
        description="Owner user id; defaults to the authenticated admin.",
    )


@router.post("")
async def create_api_key(
    payload: ApiKeyCreateRequest,
    session: AsyncSession = Depends(get_db),
    admin: dict[str, Any] = Depends(require_roles("admin")),
) -> dict[str, Any]:
    owner_id = uuid.UUID(payload.user_id) if payload.user_id else uuid.UUID(admin["id"])
    owner = await session.scalar(select(User).where(User.id == owner_id, User.is_active.is_(True)))
    if not owner:
        raise HTTPException(status_code=404, detail="Owner user not found")
    plaintext, row = await ApiKeyService.create(
        session,
        owner_user_id=owner_id,
        name=payload.name,
        scopes=[s.strip() for s in payload.scopes if s.strip()],
        created_by=uuid.UUID(admin["id"]),
    )
    await session.commit()
    out = ApiKeyService.serialize_public(row)
    out["key"] = plaintext
    return out


@router.get("")
async def list_api_keys(
    session: AsyncSession = Depends(get_db),
    admin: dict[str, Any] = Depends(require_roles("admin")),
    user_id: str | None = None,
) -> dict[str, Any]:
    if user_id:
        uid = uuid.UUID(user_id)
        if not await session.scalar(select(User).where(User.id == uid)):
            raise HTTPException(status_code=404, detail="User not found")
        rows = await ApiKeyService.list_for_user(session, owner_user_id=uid)
    else:
        rows = list((await session.scalars(select(ApiKey).order_by(ApiKey.created_at.desc()))).all())
    return {"items": [ApiKeyService.serialize_public(r) for r in rows]}


@router.delete("/{key_id}")
async def revoke_api_key(
    key_id: str,
    session: AsyncSession = Depends(get_db),
    _: dict[str, Any] = Depends(require_roles("admin")),
) -> dict[str, str]:
    row = await session.scalar(select(ApiKey).where(ApiKey.id == uuid.UUID(key_id)))
    if not row:
        raise HTTPException(status_code=404, detail="API key not found")
    row.revoked_at = datetime.datetime.now(datetime.timezone.utc)
    await session.commit()
    return {"status": "ok"}
