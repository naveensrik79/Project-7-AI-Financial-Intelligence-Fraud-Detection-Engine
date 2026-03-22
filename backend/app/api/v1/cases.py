from __future__ import annotations

import datetime
import math
import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal
from app.core.access_control import (
    ensure_case_assign,
    ensure_case_create,
    ensure_case_mutate,
    ensure_case_read,
)
from app.db.database import get_db
from app.models.case import Case, CasePriority, CaseStatus
from app.models.fraud_alert import FraudAlert
from app.models.transaction import Transaction
from app.models.entity import Entity
from app.schemas.cases import (
    CaseAssignRequest,
    CaseCloseRequest,
    CaseCreateRequest,
    CaseStatusUpdateRequest,
    CaseTimelineEventRequest,
    CaseUpdateRequest,
)
from app.services.case_management_service import (
    CASE_CLOSED_STATUSES,
    aggregate_alert_evidence,
    compute_case_statistics_from_rows,
    parse_findings,
    sort_timeline_events,
    serialize_findings,
    validate_transition,
)

router = APIRouter()


@router.get("")
async def list_cases(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    status: Optional[str] = None,
    priority: Optional[str] = None,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_case_read(principal)
    query = select(Case)
    if status:
        try:
            query = query.where(Case.status == CaseStatus(status))
        except Exception:
            pass
    if priority:
        try:
            query = query.where(Case.priority == CasePriority(priority))
        except Exception:
            pass

    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    total_i = int(total or 0)
    pages = max(1, math.ceil(total_i / page_size))
    offset = (page - 1) * page_size

    rows = (await session.execute(query.order_by(Case.created_at.desc()).offset(offset).limit(page_size))).scalars().all()
    items = [
        {
            "id": str(c.id),
            "case_number": c.case_number,
            "title": c.title,
            "description": c.description,
            "status": c.status.value if hasattr(c.status, "value") else c.status,
            "priority": c.priority.value if hasattr(c.priority, "value") else c.priority,
        }
        for c in rows
    ]
    return {"items": items, "total": total_i, "page": page, "pages": pages}


@router.get("/{id}/detail")
async def case_detail(
    id: str,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_case_read(principal)
    c = await session.scalar(select(Case).where(Case.id == id))
    if not c:
        raise HTTPException(status_code=404, detail="Case not found")

    alert_ids = c.alert_ids or []

    # Timeline must be chronological for UI.
    timeline = sort_timeline_events(c.timeline or [])

    linked_alerts: list[dict[str, Any]] = []
    evidence_agg_input: list[dict[str, Any]] = []
    tx_ids: list[str] = []
    entity_ids: set[str] = set()

    alerts: list[FraudAlert] = []
    if alert_ids:
        alerts = (await session.execute(select(FraudAlert).where(FraudAlert.id.in_(alert_ids)))).scalars().all()

    for a in alerts:
        linked_alerts.append(
            {
                "id": str(a.id),
                "title": a.title,
                "severity": a.severity.value if hasattr(a.severity, "value") else a.severity,
                "status": a.status.value if hasattr(a.status, "value") else a.status,
                "alert_type": a.alert_type.value if hasattr(a.alert_type, "value") else a.alert_type,
                "confidence_score": float(a.confidence_score) if a.confidence_score is not None else None,
                "rule_id": str(a.rule_id) if a.rule_id else None,
                "model_id": str(a.model_id) if a.model_id else None,
                "transaction_id": str(a.transaction_id) if a.transaction_id else None,
                "entity_id": str(a.entity_id) if a.entity_id else None,
            }
        )
        evidence_agg_input.append({"id": str(a.id), "evidence": a.evidence})
        if a.transaction_id:
            tx_ids.append(str(a.transaction_id))
        if a.entity_id:
            entity_ids.add(str(a.entity_id))

    # Resolve linked transactions.
    linked_txs: list[dict[str, Any]] = []
    tx_rows: list[Transaction] = []
    if tx_ids:
        tx_rows = (await session.execute(select(Transaction).where(Transaction.id.in_(tx_ids)))).scalars().all()
        for t in tx_rows:
            linked_txs.append(
                {
                    "id": str(t.id),
                    "external_id": t.external_id,
                    "amount": float(t.amount) if t.amount is not None else None,
                    "currency": t.currency,
                    "status": t.status.value if hasattr(t.status, "value") else t.status,
                    "risk_level": t.risk_level.value if hasattr(t.risk_level, "value") else t.risk_level,
                    "fraud_score": float(t.fraud_score) if t.fraud_score is not None else None,
                    "channel": t.channel.value if hasattr(t.channel, "value") else t.channel,
                    "source_entity_id": str(t.source_entity_id) if t.source_entity_id else None,
                    "destination_entity_id": str(t.destination_entity_id) if t.destination_entity_id else None,
                    "processed_at": t.processed_at.isoformat() if t.processed_at else None,
                }
            )
            if t.source_entity_id:
                entity_ids.add(str(t.source_entity_id))
            if t.destination_entity_id:
                entity_ids.add(str(t.destination_entity_id))

    # Resolve linked entities.
    linked_entities: list[dict[str, Any]] = []
    ent_rows: list[Entity] = []
    if entity_ids:
        ent_rows = (
            await session.execute(select(Entity).where(Entity.id.in_(list(entity_ids))))
        ).scalars().all()
        for e in ent_rows:
            linked_entities.append(
                {
                    "id": str(e.id),
                    "external_id": e.external_id,
                    "name": e.name,
                    "entity_type": e.entity_type.value if hasattr(e.entity_type, "value") else e.entity_type,
                    "risk_score": float(e.risk_score) if e.risk_score is not None else 0.0,
                    "risk_level": e.risk_level.value if hasattr(e.risk_level, "value") else e.risk_level,
                    "kyc_status": e.kyc_status.value if hasattr(e.kyc_status, "value") else e.kyc_status,
                    "is_watchlisted": bool(e.is_watchlisted),
                }
            )

    evidence = aggregate_alert_evidence(
        [{"id": a["id"], "evidence": a["evidence"]} for a in evidence_agg_input]
    )

    findings_parsed = parse_findings(c.findings)
    return {
        "id": str(c.id),
        "case_number": c.case_number,
        "title": c.title,
        "description": c.description,
        "status": c.status.value if hasattr(c.status, "value") else c.status,
        "priority": c.priority.value if hasattr(c.priority, "value") else c.priority,
        "assigned_to": str(c.assigned_to) if c.assigned_to else None,
        "total_amount_at_risk": float(c.total_amount_at_risk) if c.total_amount_at_risk is not None else None,
        "findings": c.findings,
        "findings_parsed": findings_parsed,
        "timeline": timeline,
        "linked_alerts": linked_alerts,
        "linked_transactions": linked_txs,
        "linked_entities": linked_entities,
        "closed_at": c.closed_at.isoformat() if c.closed_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
        "evidence": evidence,
    }


@router.post("")
async def create_case(
    payload: CaseCreateRequest,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_case_create(principal)
    status = CaseStatus(payload.status)
    priority = CasePriority(payload.priority)

    today_prefix = f"CASE-{datetime.datetime.utcnow().strftime('%Y%m%d')}-"
    existing_today = await session.scalar(
        select(func.count(Case.id)).where(Case.case_number.like(f"{today_prefix}%"))
    )
    seq = int(existing_today or 0) + 1
    case_number = f"{today_prefix}{seq:04d}"

    c = Case(
        case_number=case_number,
        title=payload.title,
        description=payload.description,
        status=status,
        priority=priority,
        assigned_to=payload.assigned_to,
        total_amount_at_risk=payload.total_amount_at_risk,
        alert_ids=payload.alert_ids,
        timeline=payload.timeline or [],
        findings=payload.findings,
        created_by=payload.created_by or principal.get("id"),
    )
    if not (c.timeline or []):
        c.timeline = [
            {
                "at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "action": "case_created",
                "details": c.case_number,
            }
        ]
    session.add(c)
    await session.commit()
    return {"case_id": str(c.id)}


@router.put("/{id}")
async def update_case(
    id: str,
    payload: CaseUpdateRequest,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    c = await session.scalar(select(Case).where(Case.id == id))
    if not c:
        raise HTTPException(status_code=404, detail="Case not found")
    ensure_case_mutate(principal, c)
    data = payload.model_dump(exclude_unset=True)
    for field in ["title", "description", "findings", "assigned_to", "total_amount_at_risk", "timeline", "alert_ids"]:
        if field in data:
            setattr(c, field, data[field])
    if "status" in data:
        c.status = CaseStatus(data["status"])
    if "priority" in data:
        c.priority = CasePriority(data["priority"])
    await session.commit()
    return {"status": "ok"}


@router.put("/{id}/assign")
async def assign_case(
    id: str,
    payload: CaseAssignRequest,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    c = await session.scalar(select(Case).where(Case.id == id))
    if not c:
        raise HTTPException(status_code=404, detail="Case not found")
    ensure_case_assign(principal, c)
    old = str(c.assigned_to) if c.assigned_to else None
    c.assigned_to = payload.assigned_to
    c.timeline = (c.timeline or []) + [
        {
            "at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "action": "assignment_changed",
            "details": f"{old or 'unassigned'} -> {payload.assigned_to or 'unassigned'}",
        }
    ]
    await session.commit()
    return {"status": "ok"}


@router.post("/{id}/timeline")
async def add_timeline_event(
    id: str,
    payload: dict[str, Any],
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    c = await session.scalar(select(Case).where(Case.id == id))
    if not c:
        raise HTTPException(status_code=404, detail="Case not found")
    ensure_case_mutate(principal, c)
    evt_in = payload.get("event") or payload
    evt = CaseTimelineEventRequest(**evt_in)
    at = evt.at or datetime.datetime.now(datetime.timezone.utc).isoformat()
    c.timeline = (c.timeline or []) + [{"at": at, "action": evt.action, "details": evt.details}]
    await session.commit()
    return {"status": "ok"}


@router.put("/{id}/close")
async def close_case(
    id: str,
    payload: CaseCloseRequest,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    c = await session.scalar(select(Case).where(Case.id == id))
    if not c:
        raise HTTPException(status_code=404, detail="Case not found")
    ensure_case_mutate(principal, c)

    new_status = CaseStatus(payload.status)
    validate_transition(current=c.status, new=new_status)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()

    if new_status in CASE_CLOSED_STATUSES:
        findings_serialized = serialize_findings(
            findings_text=payload.findings,
            outcome_reason=payload.outcome_reason,
            confirmed_fraud=payload.confirmed_fraud,
            fraud_evidence_summary=payload.fraud_evidence_summary,
        )
        c.findings = findings_serialized
        c.closed_at = datetime.datetime.now(datetime.timezone.utc)
    else:
        # Backward compatible close endpoint should always close.
        c.findings = payload.findings

    from_status = c.status
    c.status = new_status
    action = "case_closed" if new_status in CASE_CLOSED_STATUSES else "status_changed"
    c.timeline = (c.timeline or []) + [{"at": now, "action": action, "details": f"{from_status.value} -> {new_status.value}"}]

    await session.commit()
    return {"status": "ok", "case_id": str(c.id), "new_status": new_status.value}


@router.put("/{id}/status")
async def update_case_status(
    id: str,
    payload: CaseStatusUpdateRequest,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    c = await session.scalar(select(Case).where(Case.id == id))
    if not c:
        raise HTTPException(status_code=404, detail="Case not found")
    ensure_case_mutate(principal, c)

    new_status = CaseStatus(payload.status)
    validate_transition(current=c.status, new=new_status)
    now_dt = datetime.datetime.now(datetime.timezone.utc)
    now = now_dt.isoformat()

    if new_status in CASE_CLOSED_STATUSES:
        if not payload.findings or not payload.findings.strip():
            raise HTTPException(status_code=422, detail="findings is required when closing a case")

        confirmed = payload.confirmed_fraud
        if confirmed is None:
            confirmed = new_status == CaseStatus.closed_confirmed_fraud

        c.findings = serialize_findings(
            findings_text=payload.findings.strip(),
            outcome_reason=payload.outcome_reason,
            confirmed_fraud=confirmed,
            fraud_evidence_summary=payload.fraud_evidence_summary,
        )
        c.closed_at = now_dt
    else:
        # Non-closed transitions do not require findings.
        if payload.findings is not None:
            c.findings = payload.findings

    from_status = c.status
    c.status = new_status
    c.timeline = (c.timeline or []) + [{"at": now, "action": "status_changed", "details": f"{from_status.value} -> {new_status.value}"}]
    await session.commit()
    return {"status": "ok", "case_id": str(c.id), "new_status": new_status.value}


@router.get("/statistics")
async def case_statistics(
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_case_read(principal)
    rows = (await session.execute(select(Case.status, Case.created_at, Case.closed_at))).all()
    stats = compute_case_statistics_from_rows(
        [
            {
                "status": s.value if hasattr(s, "value") else s,
                "created_at": created_at,
                "closed_at": closed_at,
            }
            for (s, created_at, closed_at) in rows
        ]
    )
    return stats

