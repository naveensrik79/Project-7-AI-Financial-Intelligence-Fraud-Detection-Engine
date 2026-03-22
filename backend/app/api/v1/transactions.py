from __future__ import annotations

import math
import base64
import csv
import io
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal
from app.core.access_control import ensure_transaction_read, ensure_transaction_write
from app.db.database import get_db
from app.models.transaction import Transaction, TransactionStatus, RiskLevel
from app.models.risk_score import RiskScore
from app.models.fraud_alert import FraudAlert
from app.models.entity import Entity
from app.services.fraud_detection_service import FraudDetectionService
from app.services.watchlist_service import screen_entity as screen_entity_watchlist

router = APIRouter()


def _enum_to_value(v: Any) -> Any:
    # SQLAlchemy Enum values come back as Enum instances (or strings depending on backend).
    return getattr(v, "value", v)


@router.get("")
async def list_transactions(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    sort_by: str = Query("processed_at"),
    sort_order: str = Query("desc"),
    status: Optional[str] = None,
    risk_level: Optional[str] = None,
    min_amount: Optional[float] = None,
    max_amount: Optional[float] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    q: Optional[str] = None,
    entity_id: Optional[str] = None,
    channel: Optional[str] = None,
    country_code: Optional[str] = None,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_transaction_read(principal)
    query = select(Transaction)

    if status:
        try:
            query = query.where(Transaction.status == TransactionStatus(status))
        except Exception:
            pass
    if risk_level:
        try:
            query = query.where(Transaction.risk_level == RiskLevel(risk_level))
        except Exception:
            # Ignore invalid enum values from client.
            pass
    if min_amount is not None:
        query = query.where(Transaction.amount >= min_amount)
    if max_amount is not None:
        query = query.where(Transaction.amount <= max_amount)

    if date_from:
        dt_from = datetime.fromisoformat(date_from)
        if dt_from.tzinfo is None:
            dt_from = dt_from.replace(tzinfo=timezone.utc)
        query = query.where(Transaction.processed_at >= dt_from)

    if date_to:
        dt_to = datetime.fromisoformat(date_to)
        if dt_to.tzinfo is None:
            dt_to = dt_to.replace(tzinfo=timezone.utc)
        # If client sends a date-only string (YYYY-MM-DD), include the full day.
        if len(date_to) == 10:
            dt_next = dt_to + timedelta(days=1)
            query = query.where(Transaction.processed_at < dt_next)
        else:
            query = query.where(Transaction.processed_at <= dt_to)

    if q:
        pattern = f"%{q}%"
        query = query.where(
            or_(
                Transaction.external_id.ilike(pattern),
                Transaction.description.ilike(pattern),
                Transaction.merchant_category_code.ilike(pattern),
            )
        )
    if entity_id:
        try:
            ent_uuid = uuid.UUID(entity_id)
            query = query.where(
                or_(
                    Transaction.source_entity_id == ent_uuid,
                    Transaction.destination_entity_id == ent_uuid,
                )
            )
        except Exception:
            # If entity_id isn't a UUID, fall back to no entity filtering.
            pass
    if channel:
        query = query.where(Transaction.channel == channel)
    if country_code:
        query = query.where(Transaction.country_code == country_code)

    sort_col = getattr(Transaction, sort_by, None)
    if sort_col is None:
        sort_col = Transaction.processed_at

    if sort_order.lower() == "asc":
        query = query.order_by(sort_col.asc())
    else:
        query = query.order_by(sort_col.desc())

    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    total = int(total or 0)
    pages = max(1, math.ceil(total / page_size))
    offset = (page - 1) * page_size

    query = query.offset(offset).limit(page_size)
    rows = (await session.execute(query)).scalars().all()

    items = []
    for t in rows:
        items.append(
            {
                "id": str(t.id),
                "external_id": t.external_id,
                "source_entity_id": str(t.source_entity_id),
                "destination_entity_id": str(t.destination_entity_id) if t.destination_entity_id else None,
                "amount": float(t.amount) if t.amount is not None else None,
                "currency": t.currency,
                "transaction_type": _enum_to_value(t.transaction_type),
                "channel": _enum_to_value(t.channel),
                "status": _enum_to_value(t.status),
                "merchant_category_code": t.merchant_category_code,
                "description": t.description,
                "ip_address": t.ip_address,
                "device_fingerprint": t.device_fingerprint,
                "geolocation_lat": float(t.geolocation_lat) if t.geolocation_lat is not None else None,
                "geolocation_lng": float(t.geolocation_lng) if t.geolocation_lng is not None else None,
                "country_code": t.country_code,
                "card_present": t.card_present,
                "fraud_score": float(t.fraud_score) if t.fraud_score is not None else None,
                "risk_level": _enum_to_value(t.risk_level),
                "processed_at": t.processed_at.isoformat() if t.processed_at else None,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
        )

    return {"items": items, "total": total, "page": page, "pages": pages}


@router.get("/export")
async def export_transactions_wrapper(
    format: str = "csv",
    sort_by: str = Query("processed_at"),
    sort_order: str = Query("desc"),
    status: Optional[str] = None,
    risk_level: Optional[str] = None,
    min_amount: Optional[float] = None,
    max_amount: Optional[float] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    q: Optional[str] = None,
    entity_id: Optional[str] = None,
    channel: Optional[str] = None,
    country_code: Optional[str] = None,
    max_records: int = Query(5000, ge=1, le=20000),
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_transaction_read(principal)
    # Workaround for FastAPI/Starlette route ordering:
    # keep `GET /transactions/export` explicitly above `GET /transactions/{id}`.
    return await export_transactions(
        format=format,
        sort_by=sort_by,
        sort_order=sort_order,
        status=status,
        risk_level=risk_level,
        min_amount=min_amount,
        max_amount=max_amount,
        date_from=date_from,
        date_to=date_to,
        q=q,
        entity_id=entity_id,
        channel=channel,
        country_code=country_code,
        max_records=max_records,
        session=session,
        principal=principal,
    )


@router.get("/{id}")
async def get_transaction(
    id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_transaction_read(principal)
    t = await session.scalar(select(Transaction).where(Transaction.id == id))
    if not t:
        raise HTTPException(status_code=404, detail="Transaction not found")

    source_entity = None
    destination_entity = None
    if t.source_entity_id:
        source_entity = await session.scalar(select(Entity).where(Entity.id == t.source_entity_id))
    if t.destination_entity_id:
        destination_entity = await session.scalar(select(Entity).where(Entity.id == t.destination_entity_id))

    latest_risk = await session.scalar(
        select(RiskScore)
        .where(RiskScore.transaction_id == t.id)
        .order_by(RiskScore.created_at.desc())
        .limit(1)
    )

    alert_rows = (
        await session.execute(
            select(FraudAlert)
            .where(FraudAlert.transaction_id == t.id)
            .order_by(FraudAlert.created_at.desc())
            .limit(20)
        )
    ).scalars().all()

    def _format_entity(e: Entity | None) -> dict[str, Any] | None:
        if not e:
            return None
        return {
            "id": str(e.id),
            "external_id": e.external_id,
            "entity_type": e.entity_type.value if hasattr(e.entity_type, "value") else e.entity_type,
            "name": e.name,
            "country_code": e.country_code,
            "risk_score": float(e.risk_score) if e.risk_score is not None else None,
            "risk_level": e.risk_level.value if hasattr(e.risk_level, "value") else e.risk_level,
            "kyc_status": e.kyc_status.value if hasattr(e.kyc_status, "value") else e.kyc_status,
            "is_watchlisted": bool(e.is_watchlisted) if e.is_watchlisted is not None else False,
        }

    def _format_alert(a: FraudAlert) -> dict[str, Any]:
        return {
            "id": str(a.id),
            "title": a.title,
            "description": a.description,
            "alert_type": a.alert_type.value if hasattr(a.alert_type, "value") else a.alert_type,
            "severity": a.severity.value if hasattr(a.severity, "value") else a.severity,
            "status": a.status.value if hasattr(a.status, "value") else a.status,
            "confidence_score": float(a.confidence_score) if a.confidence_score is not None else None,
            "rule_id": str(a.rule_id) if a.rule_id else None,
            "model_id": str(a.model_id) if a.model_id else None,
            "assigned_to": str(a.assigned_to) if a.assigned_to else None,
            "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }

    latest_risk_block = None
    if latest_risk is not None:
        latest_risk_block = {
            "id": str(latest_risk.id),
            "entity_id": str(latest_risk.entity_id) if latest_risk.entity_id else None,
            "transaction_id": str(latest_risk.transaction_id) if latest_risk.transaction_id else None,
            "overall_score": float(latest_risk.overall_score),
            "component_scores": latest_risk.component_scores,
            "risk_factors": latest_risk.risk_factors,
            "model_version": latest_risk.model_version,
            "explanation": latest_risk.explanation,
            "created_at": latest_risk.created_at.isoformat() if latest_risk.created_at else None,
        }

    return {
        "id": str(t.id),
        "external_id": t.external_id,
        "source_entity_id": str(t.source_entity_id),
        "destination_entity_id": str(t.destination_entity_id) if t.destination_entity_id else None,
        "amount": float(t.amount) if t.amount is not None else None,
        "currency": t.currency,
        "transaction_type": _enum_to_value(t.transaction_type),
        "channel": _enum_to_value(t.channel),
        "status": _enum_to_value(t.status),
        "merchant_category_code": t.merchant_category_code,
        "description": t.description,
        "ip_address": str(t.ip_address) if t.ip_address is not None else None,
        "device_fingerprint": t.device_fingerprint,
        "geolocation_lat": float(t.geolocation_lat) if t.geolocation_lat is not None else None,
        "geolocation_lng": float(t.geolocation_lng) if t.geolocation_lng is not None else None,
        "country_code": t.country_code,
        "card_present": t.card_present,
        "fraud_score": float(t.fraud_score) if t.fraud_score is not None else None,
        "risk_level": _enum_to_value(t.risk_level),
        "processed_at": t.processed_at.isoformat() if t.processed_at else None,
        "created_at": t.created_at.isoformat() if t.created_at else None,

        # F1.6: risk breakdown, alerts, and entity context.
        "latest_risk_score": latest_risk_block,
        "alerts": [_format_alert(a) for a in alert_rows],
        "source_entity": _format_entity(source_entity),
        "destination_entity": _format_entity(destination_entity),
    }


@router.post("")
async def ingest_transaction(
    payload: dict[str, Any],
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_transaction_write(principal)
    # Minimal ingest: persist transaction if required fields exist.
    required = {"external_id", "source_entity_id", "amount", "currency", "transaction_type", "channel", "status", "processed_at"}
    if not required.issubset(payload.keys()):
        raise HTTPException(status_code=422, detail=f"Missing fields: {sorted(required - payload.keys())}")

    try:
        t = Transaction(
            external_id=str(payload["external_id"]),
            source_entity_id=payload["source_entity_id"],
            destination_entity_id=payload.get("destination_entity_id"),
            amount=payload["amount"],
            currency=str(payload["currency"]),
            transaction_type=payload["transaction_type"],
            channel=payload["channel"],
            status=payload["status"],
            merchant_category_code=payload.get("merchant_category_code"),
            description=payload.get("description"),
            ip_address=payload.get("ip_address"),
            device_fingerprint=payload.get("device_fingerprint"),
            geolocation_lat=payload.get("geolocation_lat"),
            geolocation_lng=payload.get("geolocation_lng"),
            country_code=payload.get("country_code"),
            card_present=payload.get("card_present"),
            fraud_score=payload.get("fraud_score"),
            risk_level=payload.get("risk_level"),
            processed_at=datetime.fromisoformat(str(payload["processed_at"])),
            created_at=datetime.fromisoformat(str(payload.get("created_at", payload["processed_at"]))),
        )
        # Validate source entity exists.
        entity = await session.scalar(select(Entity).where(Entity.id == t.source_entity_id))
        if not entity:
            raise HTTPException(status_code=422, detail="source_entity_id not found")

        session.add(t)
        await session.flush()
        await screen_entity_watchlist(session=session, entity=entity, threshold=0.8, transaction_id=t.id, create_alerts=True)
        if t.destination_entity_id:
            dest = await session.scalar(select(Entity).where(Entity.id == t.destination_entity_id))
            if dest:
                await screen_entity_watchlist(session=session, entity=dest, threshold=0.8, transaction_id=t.id, create_alerts=True)

        await FraudDetectionService.process_ingest(session, tx=t, entity=entity)
        await session.commit()
    except Exception as e:
        if isinstance(e, HTTPException):
            raise
        raise HTTPException(status_code=400, detail=f"Failed to ingest transaction: {e}")

    return {"created": 1, "id": str(t.id)}


@router.post("/batch")
async def ingest_batch(
    body: dict[str, Any],
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_transaction_write(principal)
    txns = body.get("transactions", [])
    if not isinstance(txns, list):
        raise HTTPException(status_code=422, detail="transactions must be a list")

    created = 0
    errors: list[Any] = []

    # Use an outer transaction + per-record SAVEPOINTs so one bad record
    # doesn't discard successfully ingested rows.
    async with session.begin():
        for payload in txns:
            try:
                async with session.begin_nested():
                    required = {
                        "external_id",
                        "source_entity_id",
                        "amount",
                        "currency",
                        "transaction_type",
                        "channel",
                        "status",
                        "processed_at",
                    }
                    if not required.issubset(payload.keys()):
                        raise HTTPException(
                            status_code=422,
                            detail=f"Missing fields: {sorted(required - payload.keys())}",
                        )

                    t = Transaction(
                        external_id=str(payload["external_id"]),
                        source_entity_id=payload["source_entity_id"],
                        destination_entity_id=payload.get("destination_entity_id"),
                        amount=payload["amount"],
                        currency=str(payload["currency"]),
                        transaction_type=payload["transaction_type"],
                        channel=payload["channel"],
                        status=payload["status"],
                        merchant_category_code=payload.get("merchant_category_code"),
                        description=payload.get("description"),
                        ip_address=payload.get("ip_address"),
                        device_fingerprint=payload.get("device_fingerprint"),
                        geolocation_lat=payload.get("geolocation_lat"),
                        geolocation_lng=payload.get("geolocation_lng"),
                        country_code=payload.get("country_code"),
                        card_present=payload.get("card_present"),
                        fraud_score=payload.get("fraud_score"),
                        risk_level=payload.get("risk_level"),
                        processed_at=datetime.fromisoformat(str(payload["processed_at"])),
                        created_at=datetime.fromisoformat(str(payload.get("created_at", payload["processed_at"]))),
                    )

                    # Validate source entity exists.
                    entity = await session.scalar(select(Entity).where(Entity.id == t.source_entity_id))
                    if not entity:
                        raise HTTPException(status_code=422, detail="source_entity_id not found")

                    session.add(t)
                    await session.flush()
                    await screen_entity_watchlist(session=session, entity=entity, threshold=0.8, transaction_id=t.id, create_alerts=True)
                    if t.destination_entity_id:
                        dest = await session.scalar(select(Entity).where(Entity.id == t.destination_entity_id))
                        if dest:
                            await screen_entity_watchlist(session=session, entity=dest, threshold=0.8, transaction_id=t.id, create_alerts=True)

                    await FraudDetectionService.process_ingest(session, tx=t, entity=entity)
                    created += 1
            except HTTPException as e:
                errors.append({"error": e.detail, "payload": payload})
                continue

    return {"created": created, "errors": errors}


@router.get("/{id}/risk-scores")
async def risk_scores_for_transaction(
    id: str,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_transaction_read(principal)
    rows = (await session.execute(select(RiskScore).where(RiskScore.transaction_id == id).order_by(RiskScore.created_at.desc()).limit(20))).scalars().all()
    return [
        {
            "id": str(r.id),
            "entity_id": str(r.entity_id),
            "transaction_id": str(r.transaction_id) if r.transaction_id else None,
            "overall_score": float(r.overall_score),
            "model_version": r.model_version,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.get("/{id}/alerts")
async def alerts_for_transaction(
    id: str,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_transaction_read(principal)
    rows = (await session.execute(select(FraudAlert).where(FraudAlert.transaction_id == id).order_by(FraudAlert.created_at.desc()).limit(50))).scalars().all()
    return [
        {"id": str(a.id), "title": a.title, "severity": _enum_to_value(a.severity), "status": _enum_to_value(a.status), "created_at": a.created_at.isoformat() if a.created_at else None}
        for a in rows
    ]


@router.get("/{id}/similar")
async def similar_transactions(
    id: str,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    """Lightweight similarity search (same entity, channel, amount band, 30d window)."""
    ensure_transaction_read(principal)
    try:
        import uuid as _uuid

        tx_id = _uuid.UUID(id)
    except Exception:
        return {"items": [], "total": 0}

    target = await session.scalar(select(Transaction).where(Transaction.id == tx_id))
    if not target:
        return {"items": [], "total": 0}

    if target.amount is None or target.processed_at is None:
        return {"items": [], "total": 0}

    from datetime import timedelta

    amount = float(target.amount)
    low = amount * 0.9
    high = amount * 1.1
    t_from = target.processed_at - timedelta(days=30)
    t_to = target.processed_at + timedelta(days=30)

    q = (
        select(Transaction)
        .where(Transaction.id != target.id)
        .where(Transaction.source_entity_id == target.source_entity_id)
        .where(Transaction.currency == target.currency)
        .where(Transaction.transaction_type == target.transaction_type)
        .where(Transaction.channel == target.channel)
        .where(Transaction.amount >= low)
        .where(Transaction.amount <= high)
        .where(Transaction.processed_at >= t_from)
        .where(Transaction.processed_at <= t_to)
        .order_by(func.abs(Transaction.amount - target.amount).asc())
        .limit(10)
    )

    rows = (await session.execute(q)).scalars().all()
    items = [
        {
            "id": str(r.id),
            "external_id": r.external_id,
            "amount": float(r.amount) if r.amount is not None else None,
            "currency": r.currency,
            "transaction_type": _enum_to_value(r.transaction_type),
            "channel": _enum_to_value(r.channel),
            "status": _enum_to_value(r.status),
            "risk_level": _enum_to_value(r.risk_level),
            "fraud_score": float(r.fraud_score) if r.fraud_score is not None else None,
            "processed_at": r.processed_at.isoformat() if r.processed_at else None,
        }
        for r in rows
    ]

    return {"items": items, "total": len(items)}


@router.post("/search")
async def search_transactions(
    body: dict[str, Any],
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    # Minimal search contract; full text/complex filters can be added later.
    # Accept same filters as GET /transactions but via POST body.
    return await list_transactions(
        session=session,
        page=int(body.get("page", 1)),
        page_size=int(body.get("page_size", 20)),
        sort_by=str(body.get("sort_by", "processed_at")),
        sort_order=str(body.get("sort_order", "desc")),
        status=body.get("status"),
        risk_level=body.get("risk_level"),
        min_amount=body.get("min_amount"),
        max_amount=body.get("max_amount"),
        date_from=body.get("date_from"),
        date_to=body.get("date_to"),
        q=body.get("q"),
        entity_id=body.get("entity_id"),
        channel=body.get("channel"),
        country_code=body.get("country_code"),
        principal=principal,
    )


@router.get("/export_deprecated")
async def export_transactions(
    format: str = "csv",
    sort_by: str = Query("processed_at"),
    sort_order: str = Query("desc"),
    status: Optional[str] = None,
    risk_level: Optional[str] = None,
    min_amount: Optional[float] = None,
    max_amount: Optional[float] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    q: Optional[str] = None,
    entity_id: Optional[str] = None,
    channel: Optional[str] = None,
    country_code: Optional[str] = None,
    max_records: int = Query(5000, ge=1, le=20000),
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_transaction_read(principal)
    # Export with applied filters for Task F1.7.
    if format.lower() not in {"csv", "json"}:
        raise HTTPException(status_code=422, detail="format must be csv or json")

    base_query = select(Transaction)
    query = base_query

    if status:
        try:
            query = query.where(Transaction.status == TransactionStatus(status))
        except Exception:
            pass
    if risk_level:
        try:
            query = query.where(Transaction.risk_level == RiskLevel(risk_level))
        except Exception:
            pass
    if min_amount is not None:
        query = query.where(Transaction.amount >= min_amount)
    if max_amount is not None:
        query = query.where(Transaction.amount <= max_amount)

    if date_from:
        dt_from = datetime.fromisoformat(date_from)
        if dt_from.tzinfo is None:
            dt_from = dt_from.replace(tzinfo=timezone.utc)
        query = query.where(Transaction.processed_at >= dt_from)
    if date_to:
        dt_to = datetime.fromisoformat(date_to)
        if dt_to.tzinfo is None:
            dt_to = dt_to.replace(tzinfo=timezone.utc)
        if len(date_to) == 10:
            dt_next = dt_to + timedelta(days=1)
            query = query.where(Transaction.processed_at < dt_next)
        else:
            query = query.where(Transaction.processed_at <= dt_to)

    if q:
        pattern = f"%{q}%"
        query = query.where(
            or_(
                Transaction.external_id.ilike(pattern),
                Transaction.description.ilike(pattern),
                Transaction.merchant_category_code.ilike(pattern),
            )
        )

    if entity_id:
        try:
            ent_uuid = uuid.UUID(entity_id)
            query = query.where(
                or_(
                    Transaction.source_entity_id == ent_uuid,
                    Transaction.destination_entity_id == ent_uuid,
                )
            )
        except Exception:
            pass
    if channel:
        query = query.where(Transaction.channel == channel)

    if country_code:
        query = query.where(Transaction.country_code == country_code)

    sort_col = getattr(Transaction, sort_by, None)
    if sort_col is None:
        sort_col = Transaction.processed_at
    query = query.order_by(sort_col.asc() if sort_order.lower() == "asc" else sort_col.desc())

    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    total = int(total or 0)

    query = query.limit(max_records)
    rows = (await session.execute(query)).scalars().all()

    items: list[dict[str, Any]] = []
    for t in rows:
        items.append(
            {
                "id": str(t.id),
                "external_id": t.external_id,
                "source_entity_id": str(t.source_entity_id),
                "destination_entity_id": str(t.destination_entity_id) if t.destination_entity_id else None,
                "amount": float(t.amount) if t.amount is not None else None,
                "currency": t.currency,
                "transaction_type": _enum_to_value(t.transaction_type),
                "channel": _enum_to_value(t.channel),
                "status": _enum_to_value(t.status),
                "merchant_category_code": t.merchant_category_code,
                "description": t.description,
                "ip_address": str(t.ip_address) if t.ip_address is not None else None,
                "country_code": t.country_code,
                "fraud_score": float(t.fraud_score) if t.fraud_score is not None else None,
                "risk_level": _enum_to_value(t.risk_level),
                "processed_at": t.processed_at.isoformat() if t.processed_at else None,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
        )

    report_ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    filename = f"transactions_export_{report_ts}.{format.lower()}"

    if format.lower() == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "id",
                "external_id",
                "source_entity_id",
                "destination_entity_id",
                "amount",
                "currency",
                "transaction_type",
                "channel",
                "status",
                "risk_level",
                "country_code",
                "fraud_score",
                "processed_at",
                "created_at",
            ]
        )
        for it in items:
            writer.writerow(
                [
                    it.get("id"),
                    it.get("external_id"),
                    it.get("source_entity_id"),
                    it.get("destination_entity_id"),
                    it.get("amount"),
                    it.get("currency"),
                    it.get("transaction_type"),
                    it.get("channel"),
                    it.get("status"),
                    it.get("risk_level"),
                    it.get("country_code"),
                    it.get("fraud_score"),
                    it.get("processed_at"),
                    it.get("created_at"),
                ]
            )
        csv_text = output.getvalue()
        base64_content = base64.b64encode(csv_text.encode("utf-8")).decode("utf-8")
        content_type = "text/csv"
    else:
        json_text = json.dumps({"items": items, "total": total}, ensure_ascii=False)
        base64_content = base64.b64encode(json_text.encode("utf-8")).decode("utf-8")
        content_type = "application/json"

    return {
        "status": "success",
        "filename": filename,
        "content_type": content_type,
        "base64_content": base64_content,
        "payload": {"total": total, "returned": len(items), "format": format.lower()},
    }

