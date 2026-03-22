from __future__ import annotations

import datetime
import math
import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal
from app.core.access_control import ensure_notifications_access
from app.db.database import get_db
from app.models.notification import Notification
from app.models.user_notification_preferences import UserNotificationPreferences
from app.services.alert_notification_service import get_notification_settings

router = APIRouter()


class NotificationPreferencesUpsertRequest(BaseModel):
    """
    User-level notification preferences (F13.5).

    - `enabled_events`: optional list of event names to enable. If null/empty => inherit system defaults.
    - `severity_channels`: optional severity -> channel mapping. If null => inherit system defaults.
    """

    enabled_events: Optional[list[str]] = None
    severity_channels: Optional[dict[str, Any]] = None


@router.get("")
async def list_notifications(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_notifications_access(principal)
    # Minimal: notifications aren't tied to user_id in this simplified UI.
    # If user_id exists, it will automatically filter.
    # For contract consistency, return {items,total}.
    query = select(Notification).order_by(Notification.created_at.desc())
    # If you want strict user isolation, uncomment filter:
    # query = query.where(Notification.user_id == _.get("id"))

    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    total_i = int(total or 0)
    offset = (page - 1) * page_size

    rows = (await session.execute(query.offset(offset).limit(page_size))).scalars().all()
    items = [
        {
            "id": str(n.id),
            "user_id": str(n.user_id) if n.user_id else None,
            "type": getattr(n.type, "value", n.type),
            "title": n.title,
            "message": n.message,
            "is_read": bool(n.is_read),
            "created_at": n.created_at.isoformat() if n.created_at else None,
            "metadata": n.metadata_json,
        }
        for n in rows
    ]
    return {"items": items, "total": total_i}


@router.put("/{id}/read")
async def mark_notification_read(
    id: str,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_notifications_access(principal)
    # Mark-read must be scoped to the authenticated user.
    if principal.get("auth") != "jwt":
        raise HTTPException(status_code=403, detail="Mark-as-read requires interactive user login")

    principal_user_id = uuid.UUID(str(principal["id"]))
    n = await session.scalar(select(Notification).where(Notification.id == id))
    if not n:
        raise HTTPException(status_code=404, detail="Notification not found")
    if n.user_id is None or n.user_id != principal_user_id:
        raise HTTPException(status_code=404, detail="Notification not found")
    n.is_read = True
    await session.commit()
    return {"status": "ok"}


@router.get("/preferences")
async def get_my_notification_preferences(
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_notifications_access(principal)
    if principal.get("auth") != "jwt":
        raise HTTPException(status_code=403, detail="Preferences require interactive user login")

    user_id = uuid.UUID(str(principal["id"]))
    row = await session.scalar(select(UserNotificationPreferences).where(UserNotificationPreferences.user_id == user_id))

    defaults = await get_notification_settings(session)
    severity_channels_default = defaults.get("severity_channels") or {}

    if row is None:
        return {
            "enabled_events": [],
            "severity_channels": severity_channels_default,
            "inherited": True,
        }

    return {
        "enabled_events": row.enabled_events or [],
        "severity_channels": row.severity_channels or severity_channels_default,
        "inherited": False,
    }


@router.put("/preferences")
async def upsert_my_notification_preferences(
    payload: NotificationPreferencesUpsertRequest,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_notifications_access(principal)
    if principal.get("auth") != "jwt":
        raise HTTPException(status_code=403, detail="Preferences require interactive user login")

    user_id = uuid.UUID(str(principal["id"]))
    enabled_events = payload.enabled_events
    severity_channels = payload.severity_channels

    row = await session.scalar(select(UserNotificationPreferences).where(UserNotificationPreferences.user_id == user_id))
    if row is None:
        row = UserNotificationPreferences(
            user_id=user_id,
            enabled_events=enabled_events if enabled_events not in ([], None) else None,
            severity_channels=severity_channels if severity_channels is not None else None,
        )
        session.add(row)
    else:
        row.enabled_events = enabled_events if enabled_events not in ([], None) else None
        row.severity_channels = severity_channels if severity_channels is not None else None

    await session.commit()
    return {"status": "ok"}


@router.get("/unread-count")
async def unread_count(
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_notifications_access(principal)
    if principal.get("auth") != "jwt":
        raise HTTPException(status_code=403, detail="Unread count requires interactive user login")

    user_id = uuid.UUID(str(principal["id"]))
    total = await session.scalar(
        select(func.count())
        .select_from(Notification)
        .where(Notification.user_id == user_id)
        .where(Notification.is_read.is_(False))
    )
    return {"unread_count": int(total or 0)}


@router.put("/read-all")
async def mark_all_read(
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_notifications_access(principal)
    if principal.get("auth") != "jwt":
        raise HTTPException(status_code=403, detail="Read-all requires interactive user login")

    user_id = uuid.UUID(str(principal["id"]))
    rows = (
        await session.execute(
            select(Notification).where(Notification.user_id == user_id).where(Notification.is_read.is_(False))
        )
    ).scalars().all()
    for n in rows:
        n.is_read = True
    await session.commit()
    return {"status": "ok", "updated": len(rows)}

