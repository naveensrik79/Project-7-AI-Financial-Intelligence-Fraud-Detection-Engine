from __future__ import annotations

import asyncio
import datetime as dt
import json
import uuid
from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog


def _to_iso8601(v: Any) -> Any:
    if isinstance(v, (dt.datetime,)):
        if v.tzinfo is None:
            v = v.replace(tzinfo=dt.timezone.utc)
        return v.isoformat()
    if isinstance(v, (dt.date,)):
        return dt.datetime.combine(v, dt.time.min, tzinfo=dt.timezone.utc).isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, bytes):
        # Avoid logging raw bytes; represent deterministically.
        return v.decode("utf-8", errors="replace")
    return v


def _sanitize_details(details: Any) -> dict[str, Any] | None:
    if details is None:
        return None
    if not isinstance(details, dict):
        # Ensure we always persist JSON object shape.
        try:
            details = {"value": details}
        except Exception:
            return None

    sanitized: dict[str, Any] = {}
    for k, v in details.items():
        key = str(k)
        sanitized[key] = _to_iso8601(v)

    # Validate JSON serializability without leaking non-serializable objects.
    try:
        json.dumps(sanitized, ensure_ascii=False)
    except TypeError:
        # Drop un-serializable payload rather than failing the request.
        return None
    return sanitized


class AuditService:
    @staticmethod
    async def log_audit(
        session: AsyncSession,
        *,
        request: Request,
        principal: dict[str, Any],
        action: str,
        resource_type: str,
        resource_id: uuid.UUID | None = None,
        details: dict[str, Any] | None = None,
        commit: bool = False,
    ) -> None:
        user_id_raw = principal.get("id") or principal.get("user_id")
        user_id = None
        if user_id_raw:
            try:
                user_id = uuid.UUID(str(user_id_raw))
            except Exception:
                user_id = None

        ip = None
        try:
            ip = request.client.host if request.client else None
        except Exception:
            ip = None

        user_agent = request.headers.get("user-agent")

        audit = AuditLog(
            user_id=user_id,
            action=str(action),
            resource_type=str(resource_type),
            resource_id=resource_id,
            details=_sanitize_details(details),
            ip_address=ip,
            user_agent=user_agent,
        )
        session.add(audit)
        if commit:
            await session.commit()

    @staticmethod
    async def log_system_audit(
        session: AsyncSession,
        *,
        action: str,
        resource_type: str,
        resource_id: uuid.UUID | None = None,
        details: dict[str, Any] | None = None,
        ip: str | None = None,
        user_agent: str | None = None,
        commit: bool = False,
    ) -> None:
        audit = AuditLog(
            user_id=None,
            action=str(action),
            resource_type=str(resource_type),
            resource_id=resource_id,
            details=_sanitize_details(details),
            ip_address=ip,
            user_agent=user_agent,
        )
        session.add(audit)
        if commit:
            await session.commit()

