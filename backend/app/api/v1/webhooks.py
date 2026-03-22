from __future__ import annotations

import asyncio
import datetime
import hashlib
import hmac
import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal
from app.core.access_control import ensure_webhooks_read, ensure_webhooks_write
from app.db.database import get_db
from app.models.webhook import Webhook

router = APIRouter()


@router.get("")
async def list_webhooks(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_webhooks_read(principal)
    query = select(Webhook).order_by(Webhook.created_at.desc())
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    total_i = int(total or 0)
    offset = (page - 1) * page_size
    rows = (await session.execute(query.offset(offset).limit(page_size))).scalars().all()
    items = [
        {
            "id": str(w.id),
            "name": w.name,
            "url": w.url,
            "events": list(w.events or []),
            "is_active": w.is_active,
            "last_triggered_at": w.last_triggered_at.isoformat() if w.last_triggered_at else None,
            "failure_count": int(w.failure_count or 0),
            "created_at": w.created_at.isoformat() if w.created_at else None,
        }
        for w in rows
    ]
    pages = max(1, (total_i + page_size - 1) // page_size)
    return {"items": items, "total": total_i, "page": page, "pages": pages}


@router.post("")
async def create_webhook(
    payload: dict[str, Any],
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_webhooks_write(principal)
    try:
        events = payload.get("events") or []
        if not isinstance(events, list):
            raise ValueError("events must be a list")
        w = Webhook(
            name=str(payload["name"]),
            url=str(payload["url"]),
            events=events,
            secret=str(payload["secret"]),
            is_active=bool(payload.get("is_active", True)),
            failure_count=int(payload.get("failure_count", 0)),
            created_by=None,
        )
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Invalid payload: {e}")
    session.add(w)
    await session.commit()
    return {"id": str(w.id)}


@router.put("/{id}")
async def update_webhook(
    id: str,
    payload: dict[str, Any],
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_webhooks_write(principal)
    w = await session.scalar(select(Webhook).where(Webhook.id == id))
    if not w:
        raise HTTPException(status_code=404, detail="Webhook not found")
    for field in ["name", "url", "is_active", "failure_count"]:
        if field in payload:
            setattr(w, field, payload[field])
    if "events" in payload:
        w.events = payload["events"]
    if "secret" in payload:
        w.secret = payload["secret"]
    await session.commit()
    return {"status": "ok"}


@router.delete("/{id}")
async def delete_webhook(
    id: str,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_webhooks_write(principal)
    w = await session.scalar(select(Webhook).where(Webhook.id == id))
    if not w:
        raise HTTPException(status_code=404, detail="Webhook not found")
    w.is_active = False
    await session.commit()
    return {"status": "deleted"}


@router.post("/{id}/test")
async def test_webhook(
    id: str,
    payload: Optional[dict[str, Any]] = None,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_webhooks_write(principal)
    w = await session.scalar(select(Webhook).where(Webhook.id == id))
    if not w:
        raise HTTPException(status_code=404, detail="Webhook not found")
    
    event_payload: dict[str, Any] = payload or {"event": "test", "webhook_id": str(w.id)}
    body_bytes = json.dumps(event_payload, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode("utf-8")

    secret_bytes = (w.secret or "").encode("utf-8")
    signature = hmac.new(secret_bytes, body_bytes, hashlib.sha256).hexdigest()
    headers = {"Content-Type": "application/json", "X-FinShield-Signature": signature}

    max_retries = 5
    delay_s = 1

    import httpx

    success = False
    last_err: str | None = None
    async with httpx.AsyncClient(timeout=10) as client:
        for attempt in range(1, max_retries + 1):
            try:
                resp = await client.post(w.url, content=body_bytes, headers=headers)
                if 200 <= resp.status_code < 300:
                    success = True
                    break
                last_err = f"HTTP {resp.status_code}: {resp.text[:200]}"
            except Exception as e:
                last_err = str(e)

            if attempt < max_retries:
                await asyncio.sleep(delay_s)
                delay_s = min(delay_s * 2, 30)

    if success:
        w.failure_count = 0
        w.last_triggered_at = datetime.datetime.now(datetime.timezone.utc)
        await session.commit()
        return {"status": "ok", "webhook_id": str(w.id)}

    w.failure_count = int(w.failure_count or 0) + 1
    await session.commit()
    return {"status": "failed", "webhook_id": str(w.id), "error": last_err or "delivery failed"}

