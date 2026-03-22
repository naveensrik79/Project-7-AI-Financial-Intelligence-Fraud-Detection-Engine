from __future__ import annotations

import math
import base64
import csv
import io
import json
import uuid
from typing import Any, Optional
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal
from app.core.access_control import ensure_audit_read
from app.db.database import get_db
from app.models.audit_log import AuditLog

router = APIRouter()


def _build_audit_filter_clauses(
    *,
    user_id: uuid.UUID | None = None,
    action: str | None = None,
    resource_type: str | None = None,
    resource_id: uuid.UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> list[Any]:
    clauses: list[Any] = []
    if user_id:
        clauses.append(AuditLog.user_id == user_id)
    if action:
        clauses.append(AuditLog.action == action)
    if resource_type:
        clauses.append(AuditLog.resource_type == resource_type)
    if resource_id:
        clauses.append(AuditLog.resource_id == resource_id)
    if date_from:
        clauses.append(AuditLog.created_at >= date_from)
    if date_to:
        clauses.append(AuditLog.created_at <= date_to)
    return clauses


@router.get("")
async def list_audit_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    user_id: Optional[uuid.UUID] = Query(default=None),
    action: Optional[str] = Query(default=None),
    resource_type: Optional[str] = Query(default=None),
    resource_id: Optional[uuid.UUID] = Query(default=None),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_audit_read(principal)
    query = select(AuditLog).order_by(AuditLog.created_at.desc())
    for c in _build_audit_filter_clauses(
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        date_from=date_from,
        date_to=date_to,
    ):
        query = query.where(c)
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    total_i = int(total or 0)
    offset = (page - 1) * page_size

    rows = (await session.execute(query.offset(offset).limit(page_size))).scalars().all()
    items = [
        {
            "id": str(a.id),
            "user_id": str(a.user_id) if a.user_id else None,
            "action": a.action,
            "resource_type": a.resource_type,
            "resource_id": str(a.resource_id) if a.resource_id else None,
            "details": a.details,
            "ip_address": str(a.ip_address) if a.ip_address else None,
            "user_agent": a.user_agent,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in rows
    ]
    return {"items": items, "total": total_i, "page": page, "pages": max(1, math.ceil(total_i / page_size))}


@router.get("/export")
async def export_audit_logs(
    format: str = Query("csv"),
    max_records: int = Query(5000, ge=1, le=20000),
    user_id: Optional[uuid.UUID] = Query(default=None),
    action: Optional[str] = Query(default=None),
    resource_type: Optional[str] = Query(default=None),
    resource_id: Optional[uuid.UUID] = Query(default=None),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_audit_read(principal)
    """
    Export audit logs as csv/json (contract-first for frontend download).
    """
    fmt = format.lower()
    if fmt not in {"csv", "json"}:
        raise HTTPException(status_code=422, detail="format must be csv or json")

    query = select(AuditLog).order_by(AuditLog.created_at.desc())
    for c in _build_audit_filter_clauses(
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        date_from=date_from,
        date_to=date_to,
    ):
        query = query.where(c)
    query = query.limit(max_records)
    rows = (await session.execute(query)).scalars().all()

    items = [
        {
            "id": str(a.id),
            "user_id": str(a.user_id) if a.user_id else None,
            "action": a.action,
            "resource_type": a.resource_type,
            "resource_id": str(a.resource_id) if a.resource_id else None,
            "details": a.details,
            "ip_address": str(a.ip_address) if a.ip_address else None,
            "user_agent": a.user_agent,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in rows
    ]

    ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    filename = f"audit_export_{ts}.{fmt}"

    if fmt == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "id",
                "user_id",
                "action",
                "resource_type",
                "resource_id",
                "details",
                "ip_address",
                "user_agent",
                "created_at",
            ]
        )
        for it in items:
            writer.writerow(
                [
                    it["id"],
                    it["user_id"],
                    it["action"],
                    it["resource_type"],
                    it["resource_id"],
                    json.dumps(it["details"], ensure_ascii=False) if it["details"] is not None else "",
                    it["ip_address"],
                    it["user_agent"],
                    it["created_at"],
                ]
            )
        csv_text = output.getvalue()
        base64_content = base64.b64encode(csv_text.encode("utf-8")).decode("utf-8")
        content_type = "text/csv"
    else:
        json_text = json.dumps({"items": items, "total": len(items)}, ensure_ascii=False)
        base64_content = base64.b64encode(json_text.encode("utf-8")).decode("utf-8")
        content_type = "application/json"

    return {
        "status": "success",
        "filename": filename,
        "content_type": content_type,
        "base64_content": base64_content,
        "payload": {"returned": len(items), "format": fmt},
    }

