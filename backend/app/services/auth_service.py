from __future__ import annotations

import datetime
import os
import secrets
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.jwt import create_token, decode_token
from app.core.security import hash_password, sha256_hex, verify_password
from app.core.totp import totp_verify
from app.models.refresh_token import RefreshToken
from app.models.user import User

LOCKOUT_MAX = int(os.getenv("AUTH_LOCKOUT_MAX_ATTEMPTS", "5"))
LOCKOUT_MINUTES = int(os.getenv("AUTH_LOCKOUT_MINUTES", "30"))


class AuthService:
    @staticmethod
    async def login(session: AsyncSession, *, email: str, password: str) -> dict[str, Any]:
        now = datetime.datetime.now(datetime.timezone.utc)
        q = select(User).where(User.email == email, User.is_active.is_(True))
        user = await session.scalar(q)
        if not user:
            raise ValueError("Invalid credentials")

        if user.locked_until and user.locked_until > now:
            raise ValueError("Invalid credentials")

        if not verify_password(password, user.password_hash):
            user.failed_login_count = int(user.failed_login_count or 0) + 1
            if user.failed_login_count >= LOCKOUT_MAX:
                user.locked_until = now + datetime.timedelta(minutes=LOCKOUT_MINUTES)
            await session.commit()
            raise ValueError("Invalid credentials")

        user.failed_login_count = 0
        user.locked_until = None
        user.last_login_at = now
        await session.commit()

        if user.mfa_enabled and user.mfa_secret:
            mfa_token, _, _ = create_token(subject=str(user.id), role=str(user.role.value), token_type="mfa_pending")
            return {"mfa_required": True, "mfa_token": mfa_token}

        access_token, _, _ = create_token(subject=str(user.id), role=str(user.role.value), token_type="access")
        refresh_token, jti, exp = create_token(subject=str(user.id), role=str(user.role.value), token_type="refresh")
        await AuthService._store_refresh_token(session, user_id=user.id, refresh_token=refresh_token, jti=jti, expires_at=exp)
        return {"access_token": access_token, "refresh_token": refresh_token}

    @staticmethod
    async def complete_mfa_login(session: AsyncSession, *, mfa_token: str, code: str) -> dict[str, Any]:
        payload = decode_token(mfa_token)
        if payload.get("type") != "mfa_pending":
            raise ValueError("Invalid MFA token")
        user_id = payload.get("sub")
        if not user_id:
            raise ValueError("Invalid MFA token claims")
        user = await session.scalar(select(User).where(User.id == user_id, User.is_active.is_(True)))
        if not user or not user.mfa_secret:
            raise ValueError("Invalid MFA state")
        if not totp_verify(user.mfa_secret, code):
            raise ValueError("Invalid MFA code")
        access_token, _, _ = create_token(subject=str(user.id), role=str(user.role.value), token_type="access")
        refresh_token, jti, exp = create_token(subject=str(user.id), role=str(user.role.value), token_type="refresh")
        await AuthService._store_refresh_token(session, user_id=user.id, refresh_token=refresh_token, jti=jti, expires_at=exp)
        return {"access_token": access_token, "refresh_token": refresh_token}

    @staticmethod
    async def issue_full_session(session: AsyncSession, *, user: User) -> dict[str, Any]:
        access_token, _, _ = create_token(subject=str(user.id), role=str(user.role.value), token_type="access")
        refresh_token, jti, exp = create_token(subject=str(user.id), role=str(user.role.value), token_type="refresh")
        await AuthService._store_refresh_token(session, user_id=user.id, refresh_token=refresh_token, jti=jti, expires_at=exp)
        return {"access_token": access_token, "refresh_token": refresh_token}

    @staticmethod
    async def refresh(session: AsyncSession, *, refresh_token: str) -> dict[str, Any]:
        payload = decode_token(refresh_token)
        if payload.get("type") != "refresh":
            raise ValueError("Invalid refresh token")

        jti = payload.get("jti")
        user_id = payload.get("sub")
        if not jti or not user_id:
            raise ValueError("Invalid refresh token claims")

        now = datetime.datetime.now(datetime.timezone.utc)
        rt_q = select(RefreshToken).where(
            RefreshToken.jti == jti,
            RefreshToken.revoked_at.is_(None),
        )
        rt = await session.scalar(rt_q)
        if not rt or (rt.expires_at and rt.expires_at < now):
            raise ValueError("Refresh token revoked or expired")

        user = await session.scalar(select(User).where(User.id == rt.user_id, User.is_active.is_(True)))
        if not user:
            raise ValueError("User not found or inactive")

        access_token, _, _ = create_token(subject=str(user.id), role=str(user.role.value), token_type="access")
        return {"access_token": access_token}

    @staticmethod
    async def logout(session: AsyncSession, *, refresh_token: str) -> dict[str, Any]:
        payload = decode_token(refresh_token)
        if payload.get("type") != "refresh":
            raise ValueError("Invalid refresh token")

        jti = payload.get("jti")
        if not jti:
            raise ValueError("Invalid refresh token claims")

        now = datetime.datetime.now(datetime.timezone.utc)
        await session.execute(update(RefreshToken).where(RefreshToken.jti == jti).values(revoked_at=now))
        await session.commit()
        return {"status": "ok"}

    @staticmethod
    async def revoke_all_sessions(session: AsyncSession, *, user_id: Any) -> int:
        now = datetime.datetime.now(datetime.timezone.utc)
        res = await session.execute(
            update(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)).values(revoked_at=now)
        )
        await session.commit()
        return res.rowcount or 0

    @staticmethod
    async def get_me(session: AsyncSession, *, user_id: str) -> dict[str, Any]:
        user = await session.scalar(select(User).where(User.id == user_id))
        if not user:
            raise ValueError("User not found")
        return {
            "id": str(user.id),
            "email": user.email,
            "role": str(user.role.value),
            "mfa_enabled": bool(user.mfa_enabled),
        }

    @staticmethod
    async def _store_refresh_token(
        session: AsyncSession,
        *,
        user_id: Any,
        refresh_token: str,
        jti: str,
        expires_at: datetime.datetime | None,
    ) -> None:
        token_hash = sha256_hex(refresh_token)
        rt = RefreshToken(user_id=user_id, token_hash=token_hash, jti=jti, expires_at=expires_at)
        session.add(rt)
        await session.commit()
