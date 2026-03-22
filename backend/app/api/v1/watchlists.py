from __future__ import annotations

import csv
import io
import math
import json
import base64
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal
from app.core.access_control import (
    ensure_admin_jwt,
    ensure_watchlists_read,
    ensure_watchlists_write,
)
from app.db.database import get_db
from app.models.watchlist import Watchlist, WatchlistType
from app.models.entity import Entity
from app.models.watchlist_screening_hit import WatchlistScreeningHit
from app.services.watchlist_service import (
    bulk_screen_entities,
    screen_entity as service_screen_entity,
    screen_name_against_watchlists,
    sync_external_sanctions,
)

router = APIRouter()


def _enum_to_value(v: Any) -> Any:
    return getattr(v, "value", v)


@router.get("")
async def list_watchlists(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    q: Optional[str] = None,
    list_type: Optional[str] = None,
    source: Optional[str] = None,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_watchlists_read(principal)
    query = select(Watchlist)
    if q:
        p = f"%{q.strip()}%"
        query = query.where(or_(Watchlist.list_name.ilike(p), Watchlist.entity_name.ilike(p), Watchlist.source.ilike(p)))
    if list_type:
        try:
            query = query.where(Watchlist.list_type == WatchlistType(list_type))
        except Exception:
            pass
    if source:
        query = query.where(Watchlist.source.ilike(f"%{source.strip()}%"))
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    total_i = int(total or 0)
    pages = max(1, math.ceil(total_i / page_size))
    offset = (page - 1) * page_size

    rows = (await session.execute(query.order_by(Watchlist.created_at.desc()).offset(offset).limit(page_size))).scalars().all()
    items = [
        {
            "id": str(w.id),
            "list_name": w.list_name,
            "list_type": _enum_to_value(w.list_type),
            "entity_name": w.entity_name,
            "entity_identifiers": w.entity_identifiers,
            "source": w.source,
            "match_score": float(w.match_score) if w.match_score is not None else None,
            "is_active": w.is_active,
            "expires_at": w.expires_at.isoformat() if w.expires_at else None,
            "created_at": w.created_at.isoformat() if w.created_at else None,
        }
        for w in rows
    ]
    return {"items": items, "total": total_i, "page": page, "pages": pages}


@router.post("")
async def add_watchlist_entry(
    payload: dict[str, Any],
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_watchlists_write(principal)
    try:
        w = Watchlist(
            list_name=str(payload["list_name"]),
            list_type=WatchlistType(payload["list_type"]),
            entity_name=str(payload["entity_name"]),
            entity_identifiers=payload.get("entity_identifiers") or {},
            source=str(payload.get("source") or "manual"),
            match_score=payload.get("match_score"),
            is_active=bool(payload.get("is_active", True)),
            expires_at=payload.get("expires_at"),
        )
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Invalid payload: {e}")
    session.add(w)
    await session.commit()
    return {"id": str(w.id)}


@router.put("/{id}")
async def update_watchlist_entry(
    id: str,
    payload: dict[str, Any],
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_watchlists_write(principal)
    w = await session.scalar(select(Watchlist).where(Watchlist.id == id))
    if not w:
        raise HTTPException(status_code=404, detail="Watchlist entry not found")
    if "list_name" in payload:
        w.list_name = str(payload["list_name"])
    if "entity_name" in payload:
        w.entity_name = str(payload["entity_name"])
    if "entity_identifiers" in payload:
        w.entity_identifiers = payload.get("entity_identifiers") or {}
    if "source" in payload:
        w.source = str(payload["source"])
    if "match_score" in payload:
        w.match_score = payload.get("match_score")
    if "is_active" in payload:
        w.is_active = bool(payload.get("is_active"))
    if "list_type" in payload:
        try:
            w.list_type = WatchlistType(payload["list_type"])
        except Exception as e:
            raise HTTPException(status_code=422, detail=f"Invalid list_type: {e}")
    await session.commit()
    return {"status": "ok"}


@router.delete("/{id}")
async def delete_watchlist_entry(
    id: str,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_watchlists_write(principal)
    w = await session.scalar(select(Watchlist).where(Watchlist.id == id))
    if not w:
        raise HTTPException(status_code=404, detail="Watchlist entry not found")
    session.delete(w)
    await session.commit()
    return {"status": "deleted"}


@router.post("/screen")
async def screen_entity(
    payload: dict[str, Any],
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_watchlists_read(principal)
    entity_id = payload.get("entity_id")
    name = payload.get("name")
    threshold = payload.get("match_threshold")
    try:
        threshold_f = float(threshold) if threshold is not None else 0.8
    except Exception:
        threshold_f = 0.8
    entity_row = None
    if entity_id:
        e = await session.scalar(select(Entity).where(Entity.id == entity_id))
        if not e:
            raise HTTPException(status_code=404, detail="Entity not found")
        name = e.name
        entity_row = e

    if not name:
        raise HTTPException(status_code=422, detail="name or entity_id is required")

    if entity_row is not None:
        matches = await service_screen_entity(
            session=session,
            entity=entity_row,
            threshold=threshold_f,
            transaction_id=None,
            create_alerts=False,
        )
    else:
        matches = await screen_name_against_watchlists(
            session=session,
            source_name=str(name),
            threshold=threshold_f,
            entity_id=None,
            transaction_id=None,
            create_alerts=False,
        )
    await session.commit()
    return {"matches": matches[:20], "threshold": threshold_f}


@router.post("/bulk-screen")
async def bulk_screen(
    payload: dict[str, Any],
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_watchlists_read(principal)
    threshold = payload.get("match_threshold")
    limit = payload.get("limit")
    try:
        threshold_f = float(threshold) if threshold is not None else 0.8
    except Exception:
        threshold_f = 0.8
    try:
        limit_i = int(limit) if limit is not None else 500
    except Exception:
        limit_i = 500
    limit_i = max(1, min(5000, limit_i))
    out = await bulk_screen_entities(session=session, threshold=threshold_f, limit=limit_i)
    await session.commit()
    out["threshold"] = threshold_f
    out["limit"] = limit_i
    return out


@router.post("/sync-external")
async def sync_external(
    payload: dict[str, Any],
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_admin_jwt(principal)
    source = str(payload.get("source") or "").strip().lower()
    if source not in {"ofac", "un", "eu"}:
        raise HTTPException(status_code=422, detail="source must be one of: ofac, un, eu")
    replace_existing = bool(payload.get("replace_existing", False))
    out = await sync_external_sanctions(session=session, source=source, replace_existing=replace_existing)
    await session.commit()
    return {"status": "ok", **out}


@router.post("/import")
async def import_watchlists(
    payload: dict[str, Any],
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_watchlists_write(principal)
    # Contract-first placeholder: expect payload {csv_base64?: string, csv_text?: string}
    csv_text = payload.get("csv_text")
    if not csv_text or not isinstance(csv_text, str):
        raise HTTPException(status_code=422, detail="csv_text is required (string)")

    buf = io.StringIO(csv_text)
    reader = csv.DictReader(buf)
    created = 0
    for row in reader:
        w = Watchlist(
            list_name=row.get("list_name") or "Imported",
            list_type=WatchlistType(row.get("list_type") or "custom"),
            entity_name=row.get("entity_name") or "",
            entity_identifiers={k: v for k, v in row.items() if k not in {"list_name", "list_type", "entity_name"}},
            source=row.get("source") or "import",
            match_score=row.get("match_score"),
            is_active=True,
        )
        if not w.entity_name:
            continue
        session.add(w)
        created += 1
    await session.commit()
    return {"status": "imported", "created": created}


@router.get("/export")
async def export_watchlists(
    format: str = Query("csv"),
    max_records: int = Query(5000, ge=1, le=20000),
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_watchlists_read(principal)
    rows = (await session.execute(select(Watchlist).order_by(Watchlist.created_at.desc()).limit(max_records))).scalars().all()
    fmt = (format or "csv").lower()
    if fmt == "json":
        payload = [
            {
                "id": str(w.id),
                "list_name": w.list_name,
                "list_type": _enum_to_value(w.list_type),
                "entity_name": w.entity_name,
                "entity_identifiers": w.entity_identifiers,
                "source": w.source,
                "match_score": float(w.match_score) if w.match_score is not None else None,
                "is_active": bool(w.is_active),
                "expires_at": w.expires_at.isoformat() if w.expires_at else None,
                "created_at": w.created_at.isoformat() if w.created_at else None,
            }
            for w in rows
        ]
        b = json.dumps(payload, indent=2).encode("utf-8")
        return {
            "status": "ok",
            "filename": "watchlists_export.json",
            "content_type": "application/json",
            "base64_content": base64.b64encode(b).decode("utf-8"),
        }

    out = io.StringIO()
    writer = csv.DictWriter(
        out,
        fieldnames=[
            "id",
            "list_name",
            "list_type",
            "entity_name",
            "entity_identifiers",
            "source",
            "match_score",
            "is_active",
            "expires_at",
            "created_at",
        ],
    )
    writer.writeheader()
    for w in rows:
        writer.writerow(
            {
                "id": str(w.id),
                "list_name": w.list_name,
                "list_type": _enum_to_value(w.list_type),
                "entity_name": w.entity_name,
                "entity_identifiers": json.dumps(w.entity_identifiers or {}),
                "source": w.source,
                "match_score": float(w.match_score) if w.match_score is not None else "",
                "is_active": bool(w.is_active),
                "expires_at": w.expires_at.isoformat() if w.expires_at else "",
                "created_at": w.created_at.isoformat() if w.created_at else "",
            }
        )
    b = out.getvalue().encode("utf-8")
    return {
        "status": "ok",
        "filename": "watchlists_export.csv",
        "content_type": "text/csv",
        "base64_content": base64.b64encode(b).decode("utf-8"),
    }


@router.get("/hits")
async def list_watchlist_hits(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    entity_id: Optional[str] = None,
    watchlist_id: Optional[str] = None,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_watchlists_read(principal)
    q = select(WatchlistScreeningHit)
    if entity_id:
        q = q.where(WatchlistScreeningHit.entity_id == entity_id)
    if watchlist_id:
        q = q.where(WatchlistScreeningHit.watchlist_id == watchlist_id)
    total = await session.scalar(select(func.count()).select_from(q.subquery()))
    offset = (page - 1) * page_size
    rows = (await session.execute(q.order_by(WatchlistScreeningHit.created_at.desc()).offset(offset).limit(page_size))).scalars().all()
    items = [
        {
            "id": str(h.id),
            "entity_id": str(h.entity_id) if h.entity_id else None,
            "transaction_id": str(h.transaction_id) if h.transaction_id else None,
            "watchlist_id": str(h.watchlist_id),
            "source_name": h.source_name,
            "matched_name": h.matched_name,
            "match_score": float(h.match_score),
            "threshold_used": float(h.threshold_used),
            "confidence_score": float(h.confidence_score),
            "details": h.details,
            "created_at": h.created_at.isoformat() if h.created_at else None,
        }
        for h in rows
    ]
    return {"items": items, "total": int(total or 0), "page": page}

