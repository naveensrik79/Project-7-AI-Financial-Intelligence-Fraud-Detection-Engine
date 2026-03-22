"""Password validation and reuse checks (F11.7)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import verify_password

if TYPE_CHECKING:
    pass

MIN_LENGTH = 12
PASSWORD_HISTORY_KEEP = 10


def validate_password_strength(password: str) -> None:
    """Raise ValueError with a user-safe message if password is too weak."""
    if not isinstance(password, str) or len(password) < MIN_LENGTH:
        raise ValueError(f"Password must be at least {MIN_LENGTH} characters.")
    if not re.search(r"[A-Z]", password):
        raise ValueError("Password must contain at least one uppercase letter.")
    if not re.search(r"[a-z]", password):
        raise ValueError("Password must contain at least one lowercase letter.")
    if not re.search(r"\d", password):
        raise ValueError("Password must contain at least one digit.")
    if not re.search(r'[!@#$%^&*()_+\-=[\]{};\':"\\|,.<>/?]', password):
        raise ValueError("Password must contain at least one special character.")


async def password_matches_history(session: AsyncSession, *, user_id: str, plain_password: str) -> bool:
    from app.models.password_history import PasswordHistory

    rows = (
        await session.execute(
            select(PasswordHistory).where(PasswordHistory.user_id == user_id).order_by(PasswordHistory.created_at.desc()).limit(PASSWORD_HISTORY_KEEP)
        )
    ).scalars().all()
    for row in rows:
        if verify_password(plain_password, row.password_hash):
            return True
    return False


async def record_password_history(session: AsyncSession, *, user_id: str, password_hash: str) -> None:
    from app.models.password_history import PasswordHistory
    import uuid as _uuid

    uid = _uuid.UUID(str(user_id)) if isinstance(user_id, str) else user_id
    session.add(PasswordHistory(user_id=uid, password_hash=password_hash))
    await session.flush()
    res = await session.execute(
        select(PasswordHistory.id)
        .where(PasswordHistory.user_id == uid)
        .order_by(PasswordHistory.created_at.desc())
        .offset(PASSWORD_HISTORY_KEEP)
    )
    old_ids = [row[0] for row in res.all()]
    if old_ids:
        await session.execute(delete(PasswordHistory).where(PasswordHistory.id.in_(old_ids)))
