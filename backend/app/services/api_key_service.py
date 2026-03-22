"""Create and verify API keys (hashed at rest). Format: fsk.<uuid>.<secret>."""

from __future__ import annotations

import datetime
import secrets
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password, verify_password
from app.models.api_key import ApiKey
from app.models.user import User


def parse_api_key_header(raw: str | None) -> tuple[uuid.UUID, str] | None:
    if not raw or not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s.startswith("fsk."):
        return None
    parts = s.split(".", 2)
    if len(parts) != 3:
        return None
    _, id_part, secret = parts
    try:
        key_id = uuid.UUID(id_part)
    except ValueError:
        return None
    if not secret:
        return None
    return key_id, secret


class ApiKeyService:
    @staticmethod
    async def verify(session: AsyncSession, *, raw_key: str) -> ApiKey | None:
        parsed = parse_api_key_header(raw_key)
        if not parsed:
            return None
        key_id, secret = parsed
        row = await session.scalar(select(ApiKey).where(ApiKey.id == key_id))
        if not row or row.revoked_at is not None:
            return None
        now = datetime.datetime.now(datetime.timezone.utc)
        if row.expires_at and row.expires_at < now:
            return None
        if not verify_password(secret, row.key_hash):
            return None
        owner = await session.scalar(select(User).where(User.id == row.user_id, User.is_active.is_(True)))
        if not owner:
            return None
        return row

    @staticmethod
    async def create(
        session: AsyncSession,
        *,
        owner_user_id: uuid.UUID,
        name: str,
        scopes: list[str],
        created_by: uuid.UUID | None,
    ) -> tuple[str, ApiKey]:
        secret = secrets.token_urlsafe(32)
        key_hash = hash_password(secret)
        prefix = secret[:12]
        row = ApiKey(
            user_id=owner_user_id,
            name=name.strip()[:255],
            key_prefix=prefix,
            key_hash=key_hash,
            scopes=list(scopes),
            created_by=created_by,
        )
        session.add(row)
        await session.flush()
        plaintext = f"fsk.{row.id}.{secret}"
        return plaintext, row

    @staticmethod
    async def list_for_user(session: AsyncSession, *, owner_user_id: uuid.UUID) -> list[ApiKey]:
        q = select(ApiKey).where(ApiKey.user_id == owner_user_id).order_by(ApiKey.created_at.desc())
        return list((await session.scalars(q)).all())

    @staticmethod
    async def revoke(session: AsyncSession, *, key_id: uuid.UUID, owner_user_id: uuid.UUID) -> bool:
        row = await session.scalar(select(ApiKey).where(ApiKey.id == key_id, ApiKey.user_id == owner_user_id))
        if not row:
            return False
        row.revoked_at = datetime.datetime.now(datetime.timezone.utc)
        await session.commit()
        return True

    @staticmethod
    def serialize_public(row: ApiKey) -> dict[str, Any]:
        return {
            "id": str(row.id),
            "name": row.name,
            "key_prefix": row.key_prefix,
            "scopes": list(row.scopes or []),
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "revoked_at": row.revoked_at.isoformat() if row.revoked_at else None,
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        }
