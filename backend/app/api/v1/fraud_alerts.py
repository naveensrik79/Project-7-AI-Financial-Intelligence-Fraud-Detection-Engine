from __future__ import annotations

import asyncio
import datetime
import math
import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal
from app.core.access_control import (
    ensure_alert_assign,
    ensure_alert_mutate,
    ensure_alert_read,
)
from app.db.database import get_db
from app.models.fraud_alert import FraudAlert, AlertSeverity, AlertStatus, AlertType
from app.models.case import Case
from app.models.entity import Entity
from app.models.ml_model import MLModel, MLModelStatus, MLModelType
from app.models.notification import Notification, NotificationType
from app.models.transaction import Transaction, TransactionStatus
from app.models.user import User, UserRole
from app.streaming.websocket_manager import sio
from app.ml.onnx_inference import OnnxFraudInferenceService
from app.services.alert_notification_service import dispatch_alert_event
from app.services.risk_scoring_service import recompute_entity_risk
from app.services.webhook_dispatch_service import WebhookDispatchService

router = APIRouter()


def _enum_to_value(v: Any) -> Any:
    return getattr(v, "value", v)


def _serialize_alert(a: FraudAlert) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "transaction_id": str(a.transaction_id) if a.transaction_id else None,
        "entity_id": str(a.entity_id) if a.entity_id else None,
        "alert_type": _enum_to_value(a.alert_type),
        "severity": _enum_to_value(a.severity),
        "status": _enum_to_value(a.status),
        "title": a.title,
        "description": a.description,
        "confidence_score": float(a.confidence_score) if a.confidence_score is not None else None,
        "rule_id": str(a.rule_id) if a.rule_id else None,
        "model_id": str(a.model_id) if a.model_id else None,
        "evidence": a.evidence,
        "assigned_to": str(a.assigned_to) if a.assigned_to else None,
        "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
        "resolution_notes": a.resolution_notes,
        "created_at": a.created_at.isoformat() if a.created_at else None,
    }


async def _compute_and_store_alert_explainability(
    *,
    alert: FraudAlert,
    session: AsyncSession,
    force: bool = False,
) -> None:
    """
    Compute and persist SHAP explainability for a fraud alert.
    - force=False: compute only when missing and not previously attempted.
    - force=True: always recompute.
    """
    evidence: dict[str, Any] = alert.evidence if isinstance(alert.evidence, dict) else {}
    shap_top = evidence.get("shap_top_features")
    shap_attempted = evidence.get("shap_attempted")
    should_compute = force or not (isinstance(shap_top, list) and len(shap_top) > 0) and shap_attempted is not True
    if not should_compute:
        return

    tx = None
    if alert.transaction_id:
        tx = await session.scalar(select(Transaction).where(Transaction.id == alert.transaction_id))
    if tx is None:
        return

    ent = None
    ent_id = alert.entity_id or tx.source_entity_id
    if ent_id:
        ent = await session.scalar(select(Entity).where(Entity.id == ent_id))
    if ent is None:
        return

    model = await session.scalar(
        select(MLModel)
        .where(MLModel.status == MLModelStatus.active)
        .where(MLModel.model_type == MLModelType.fraud_classifier)
        .limit(1)
    )
    if model is None:
        return

    top = await OnnxFraudInferenceService.try_infer(
        session=session,
        tx=tx,
        entity=ent,
        model=model,
        compute_top_features=True,
        top_k=10,
    )
    if top is None:
        return

    payload = [
        {
            "name": x.name,
            "value": x.value,
            "delta_probability": x.delta_probability,
        }
        for x in top.top_features
    ]
    evidence["shap_attempted"] = True
    evidence["shap_explanation_method"] = top.explanation_method
    if top.explanation_method == "shap":
        evidence["shap_top_features"] = payload
        if top.shap_feature_keys and top.shap_values:
            evidence["shap_values"] = {k: v for k, v in zip(top.shap_feature_keys, top.shap_values)}
    else:
        evidence["top_features"] = payload
    alert.evidence = evidence
    await session.commit()


@router.get("")
async def list_fraud_alerts(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    status: Optional[str] = None,
    severity: Optional[str] = None,
    alert_type: Optional[str] = None,
    assigned_to: Optional[str] = None,
    date_from: Optional[datetime.datetime] = None,
    date_to: Optional[datetime.datetime] = None,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_alert_read(principal)
    query = select(FraudAlert)

    if status:
        try:
            query = query.where(FraudAlert.status == AlertStatus(status))
        except Exception:
            pass
    if severity:
        try:
            query = query.where(FraudAlert.severity == AlertSeverity(severity))
        except Exception:
            pass
    if alert_type:
        try:
            query = query.where(FraudAlert.alert_type == AlertType(alert_type))
        except Exception:
            pass
    if assigned_to:
        query = query.where(FraudAlert.assigned_to == assigned_to)
    if date_from:
        query = query.where(FraudAlert.created_at >= date_from)
    if date_to:
        query = query.where(FraudAlert.created_at <= date_to)

    count_q = select(func.count()).select_from(query.subquery())
    total = await session.scalar(count_q)
    total = int(total or 0)
    pages = max(1, math.ceil(total / page_size))
    offset = (page - 1) * page_size

    rows = (await session.execute(query.order_by(FraudAlert.created_at.desc()).offset(offset).limit(page_size))).scalars().all()

    items = [_serialize_alert(a) for a in rows]

    return {"items": items, "total": total, "page": page, "pages": pages}


@router.get("/statistics")
async def fraud_alert_statistics(
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_alert_read(principal)
    total = await session.scalar(select(func.count()).select_from(FraudAlert))
    by_status = (await session.execute(select(FraudAlert.status, func.count()).group_by(FraudAlert.status))).all()
    by_severity = (await session.execute(select(FraudAlert.severity, func.count()).group_by(FraudAlert.severity))).all()
    return {
        "total": int(total or 0),
        "by_status": {str(s.value if hasattr(s, "value") else s): int(c) for s, c in by_status},
        "by_severity": {str(s.value if hasattr(s, "value") else s): int(c) for s, c in by_severity},
    }


@router.get("/workload")
async def fraud_alert_workload(
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_alert_read(principal)
    rows = (
        await session.execute(
            select(FraudAlert.assigned_to, func.count())
            .where(FraudAlert.status.in_([AlertStatus.open, AlertStatus.investigating, AlertStatus.escalated]))
            .group_by(FraudAlert.assigned_to)
        )
    ).all()
    user_ids = [uid for uid, _ in rows if uid is not None]
    users = []
    if user_ids:
        users = (await session.execute(select(User).where(User.id.in_(user_ids)))).scalars().all()
    by_id = {u.id: u for u in users}
    items = []
    for uid, cnt in rows:
        if uid is None:
            items.append({"assigned_to": None, "analyst_name": "Unassigned", "open_alerts": int(cnt)})
        else:
            u = by_id.get(uid)
            analyst_name = f"{u.first_name} {u.last_name}".strip() if u else str(uid)
            items.append({"assigned_to": str(uid), "analyst_name": analyst_name, "open_alerts": int(cnt)})
    items.sort(key=lambda x: int(x["open_alerts"]), reverse=True)
    return {"items": items}


@router.get("/{id}")
async def get_fraud_alert(
    id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_alert_read(principal)
    a = await session.scalar(select(FraudAlert).where(FraudAlert.id == id))
    if not a:
        raise HTTPException(status_code=404, detail="Fraud alert not found")

    # On-demand SHAP computation (F2.6) when explanation data is missing.
    try:
        # Isolate explainability failures from the request transaction so a failed
        # model/schema query does not poison subsequent reads in this endpoint.
        async with session.begin_nested():
            await _compute_and_store_alert_explainability(alert=a, session=session, force=False)
    except Exception:
        # Explanation failures should never block the UI.
        pass

    tx = await session.scalar(select(Transaction).where(Transaction.id == a.transaction_id)) if a.transaction_id else None
    entity_id = a.entity_id or (tx.source_entity_id if tx else None)
    ent = await session.scalar(select(Entity).where(Entity.id == entity_id)) if entity_id else None
    historical_rows = (
        await session.execute(
            select(FraudAlert)
            .where(FraudAlert.entity_id == entity_id)
            .where(FraudAlert.id != a.id)
            .order_by(FraudAlert.created_at.desc())
            .limit(10)
        )
    ).scalars().all() if entity_id else []
    similar_rows = (
        await session.execute(
            select(Transaction)
            .where(Transaction.source_entity_id == tx.source_entity_id)
            .where(Transaction.id != tx.id)
            .order_by(Transaction.created_at.desc())
            .limit(10)
        )
    ).scalars().all() if tx else []

    payload = _serialize_alert(a)
    payload["transaction_details"] = (
        {
            "id": str(tx.id),
            "external_id": tx.external_id,
            "amount": float(tx.amount) if tx.amount is not None else None,
            "currency": tx.currency,
            "channel": _enum_to_value(tx.channel),
            "status": _enum_to_value(tx.status),
            "fraud_score": float(tx.fraud_score) if tx.fraud_score is not None else None,
            "risk_level": _enum_to_value(tx.risk_level),
            "country_code": tx.country_code,
            "processed_at": tx.processed_at.isoformat() if tx.processed_at else None,
            "created_at": tx.created_at.isoformat() if tx.created_at else None,
        }
        if tx
        else None
    )
    payload["entity_risk_profile"] = (
        {
            "entity_id": str(ent.id),
            "name": ent.name,
            "entity_type": _enum_to_value(ent.entity_type),
            "risk_score": float(ent.risk_score) if ent.risk_score is not None else None,
            "risk_level": _enum_to_value(ent.risk_level),
            "kyc_status": _enum_to_value(ent.kyc_status),
            "is_watchlisted": bool(ent.is_watchlisted),
        }
        if ent
        else None
    )
    payload["historical_alerts"] = [_serialize_alert(x) for x in historical_rows]
    payload["similar_transactions"] = [
        {
            "id": str(t.id),
            "amount": float(t.amount) if t.amount is not None else None,
            "currency": t.currency,
            "channel": _enum_to_value(t.channel),
            "status": _enum_to_value(t.status),
            "fraud_score": float(t.fraud_score) if t.fraud_score is not None else None,
            "created_at": t.created_at.isoformat() if t.created_at else None,
        }
        for t in similar_rows
    ]
    return payload


@router.post("/{id}/recompute-shap")
async def recompute_alert_shap(
    id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    alert = await session.scalar(select(FraudAlert).where(FraudAlert.id == id))
    if not alert:
        raise HTTPException(status_code=404, detail="Fraud alert not found")
    ensure_alert_mutate(principal, alert)

    try:
        await _compute_and_store_alert_explainability(alert=alert, session=session, force=True)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to recompute SHAP: {e}")

    evidence = alert.evidence if isinstance(alert.evidence, dict) else {}
    return {
        "status": "ok",
        "alert_id": str(alert.id),
        "shap_explanation_method": evidence.get("shap_explanation_method"),
        "shap_top_features_count": (
            len(evidence.get("shap_top_features"))
            if isinstance(evidence.get("shap_top_features"), list)
            else 0
        ),
    }


@router.post("/{id}/create-case")
async def create_case_from_alert(
    id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    a = await session.scalar(select(FraudAlert).where(FraudAlert.id == id))
    if not a:
        raise HTTPException(status_code=404, detail="Fraud alert not found")
    ensure_alert_mutate(principal, a)

    # Minimal case creation: generate a deterministic-ish case_number.
    # A full implementation would use CASE-YYYYMMDD-XXXX generation logic.
    case_number = f"CASE-{datetime.datetime.utcnow().strftime('%Y%m%d')}-{str(a.id)[:4].upper()}"

    c = Case(
        case_number=case_number,
        title=a.title,
        description=a.description,
        status="open",
        priority="high",
        assigned_to=a.assigned_to,
        alert_ids=[a.id],
        timeline=[],
        findings=None,
        created_by=principal.get("id"),
    )
    session.add(c)
    await session.commit()
    return {"case_id": str(c.id)}


@router.post("/create-case")
async def create_case_from_alerts(
    payload: dict[str, Any],
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    alert_ids = payload.get("alert_ids") if isinstance(payload, dict) else None
    if not isinstance(alert_ids, list) or not alert_ids:
        raise HTTPException(status_code=422, detail="alert_ids is required")
    rows = (
        await session.execute(select(FraudAlert).where(FraudAlert.id.in_(alert_ids)))
    ).scalars().all()
    if not rows:
        raise HTTPException(status_code=404, detail="No alerts found")
    for row in rows:
        ensure_alert_mutate(principal, row)
    case_number = f"CASE-{datetime.datetime.utcnow().strftime('%Y%m%d')}-{str(rows[0].id)[:4].upper()}"
    c = Case(
        case_number=case_number,
        title=payload.get("title") or f"Investigation: {len(rows)} linked alerts",
        description=payload.get("description") or "Case created from multiple fraud alerts",
        status="open",
        priority="high",
        assigned_to=rows[0].assigned_to,
        alert_ids=[r.id for r in rows],
        timeline=[],
        findings=None,
        created_by=principal.get("id"),
    )
    session.add(c)
    await session.commit()
    return {"case_id": str(c.id), "alert_count": len(rows)}


@router.put("/{id}/status")
async def update_alert_status(
    id: uuid.UUID,
    payload: dict[str, Any],
    principal: dict[str, Any] = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
):
    a = await session.scalar(select(FraudAlert).where(FraudAlert.id == id))
    if not a:
        raise HTTPException(status_code=404, detail="Fraud alert not found")
    ensure_alert_mutate(principal, a)

    new_status = payload.get("status") or payload.get("alert_status")
    if not new_status:
        raise HTTPException(status_code=422, detail="status is required")

    try:
        a.status = AlertStatus(new_status)
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Invalid status: {e}")

    await session.commit()
    try:
        await sio.emit(
            "alert_updated",
            {"id": str(a.id), "status": a.status.value, "assigned_to": str(a.assigned_to) if a.assigned_to else None},
            namespace="/alerts",
        )
    except Exception:
        pass
    return {"status": "ok", "alert_id": str(a.id), "new_status": a.status.value}


@router.put("/{id}/assign")
async def assign_alert(
    id: uuid.UUID,
    payload: dict[str, Any],
    principal: dict[str, Any] = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
):
    a = await session.scalar(select(FraudAlert).where(FraudAlert.id == id))
    if not a:
        raise HTTPException(status_code=404, detail="Fraud alert not found")
    ensure_alert_assign(principal, a)

    assigned_to = payload.get("assigned_to")
    if assigned_to is None:
        raise HTTPException(status_code=422, detail="assigned_to is required")
    a.assigned_to = assigned_to
    await session.commit()
    try:
        await sio.emit(
            "alert_updated",
            {"id": str(a.id), "status": a.status.value, "assigned_to": str(a.assigned_to) if a.assigned_to else None},
            namespace="/alerts",
        )
    except Exception:
        pass
    return {"status": "ok", "alert_id": str(a.id), "assigned_to": str(a.assigned_to) if a.assigned_to else None}


@router.post("/{id}/escalate")
async def escalate_alert(
    id: uuid.UUID,
    payload: dict[str, Any],
    principal: dict[str, Any] = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
):
    a = await session.scalar(select(FraudAlert).where(FraudAlert.id == id))
    if not a:
        raise HTTPException(status_code=404, detail="Fraud alert not found")
    ensure_alert_mutate(principal, a)

    a.status = AlertStatus.escalated
    reason = payload.get("reason") or payload.get("notes") or payload.get("resolution_notes")
    if not reason:
        raise HTTPException(status_code=422, detail="reason is required")
    if reason:
        # Store escalation context in evidence (non-destructive).
        evidence = a.evidence or {}
        if isinstance(evidence, dict):
            evidence["escalation_reason"] = reason
            a.evidence = evidence
    # Notify senior users (admin + investigator) for escalation visibility.
    senior_rows = (
        await session.execute(
            select(User)
            .where(User.role.in_([UserRole.admin.value, UserRole.investigator.value]))
            .where(User.is_active.is_(True))
        )
    ).scalars().all()
    for u in senior_rows:
        session.add(
            Notification(
                user_id=u.id,
                type=NotificationType.fraud_alert,
                title=f"Escalated alert: {a.title}",
                message=f"Alert {a.id} escalated. Reason: {reason}",
                metadata_json={"alert_id": str(a.id), "severity": _enum_to_value(a.severity), "reason": reason},
            )
        )
    await session.commit()
    try:
        await dispatch_alert_event(session=session, alert=a, event="escalated", escalation_reason=reason)
        await session.commit()
    except Exception:
        pass

    # Runtime webhook: fraud alert escalation (F13.4/F13.6/F13.7).
    try:
        asyncio.create_task(
            WebhookDispatchService.dispatch(
                event="fraud_alert.escalated",
                data={
                    "alert_id": str(a.id),
                    "transaction_id": str(a.transaction_id) if a.transaction_id else None,
                    "entity_id": str(a.entity_id) if a.entity_id else None,
                    "severity": str(a.severity.value if hasattr(a.severity, "value") else a.severity),
                    "status": str(a.status.value if hasattr(a.status, "value") else a.status),
                    "title": a.title,
                    "escalation_reason": reason,
                },
            )
        )
    except Exception:
        pass
    try:
        await sio.emit(
            "alert_updated",
            {"id": str(a.id), "status": a.status.value, "severity": _enum_to_value(a.severity)},
            namespace="/alerts",
        )
    except Exception:
        pass
    return {"status": "ok", "alert_id": str(a.id), "new_status": a.status.value}


@router.post("/{id}/resolve")
async def resolve_alert(
    id: uuid.UUID,
    payload: dict[str, Any],
    principal: dict[str, Any] = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
):
    a = await session.scalar(select(FraudAlert).where(FraudAlert.id == id))
    if not a:
        raise HTTPException(status_code=404, detail="Fraud alert not found")
    ensure_alert_mutate(principal, a)

    resolution = payload.get("resolution") or payload.get("status")
    resolution_notes = payload.get("resolution_notes") or payload.get("notes") or payload.get("resolutionNote")
    if not resolution:
        raise HTTPException(status_code=422, detail="resolution/status is required")

    try:
        resolved_status = AlertStatus(resolution)
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Invalid resolution status: {e}")

    if resolved_status == AlertStatus.resolved_fraud and not resolution_notes:
        raise HTTPException(status_code=422, detail="resolution_notes is mandatory for confirmed fraud")

    a.status = resolved_status
    a.resolution_notes = resolution_notes
    a.resolved_at = datetime.datetime.now(datetime.timezone.utc)
    a.resolved_by = principal.get("id")
    await session.commit()

    # Lightly update the linked transaction status for false positives.
    try:
        tx = await session.scalar(select(Transaction).where(Transaction.id == a.transaction_id))
        if tx and resolved_status == AlertStatus.resolved_false_positive:
            tx.status = TransactionStatus.completed
        if tx:
            ent_id = a.entity_id or tx.source_entity_id
            if ent_id:
                ent = await session.scalar(select(Entity).where(Entity.id == ent_id))
                if ent is not None:
                    await recompute_entity_risk(
                        session=session,
                        entity=ent,
                        reason=f"alert_resolution:{resolved_status.value}",
                        transaction_id=str(tx.id),
                    )
        await session.commit()
    except Exception:
        # Keep resolve successful even if transaction update fails.
        pass

    try:
        await sio.emit(
            "alert_updated",
            {
                "id": str(a.id),
                "title": a.title,
                "severity": a.severity.value if hasattr(a.severity, "value") else a.severity,
                "status": a.status.value if hasattr(a.status, "value") else a.status,
                "transaction_id": str(a.transaction_id) if a.transaction_id else None,
                "entity_id": str(a.entity_id) if a.entity_id else None,
            },
            namespace="/alerts",
        )
    except Exception:
        pass

    # Runtime webhook: fraud alert resolved (F13.4/F13.6/F13.7).
    try:
        event_name = (
            "fraud_alert.resolved_fraud"
            if resolved_status == AlertStatus.resolved_fraud
            else "fraud_alert.resolved_false_positive"
            if resolved_status == AlertStatus.resolved_false_positive
            else "fraud_alert.resolved"
        )
        asyncio.create_task(
            WebhookDispatchService.dispatch(
                event=event_name,
                data={
                    "alert_id": str(a.id),
                    "transaction_id": str(a.transaction_id) if a.transaction_id else None,
                    "entity_id": str(a.entity_id) if a.entity_id else None,
                    "severity": str(a.severity.value if hasattr(a.severity, "value") else a.severity),
                    "status": str(a.status.value if hasattr(a.status, "value") else a.status),
                    "title": a.title,
                    "resolution_notes": a.resolution_notes,
                },
            )
        )
    except Exception:
        pass

    return {"status": "ok", "alert_id": str(a.id), "new_status": a.status.value}


@router.post("/bulk-actions")
async def fraud_alert_bulk_actions(
    payload: dict[str, Any],
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    action = payload.get("action")
    alert_ids = payload.get("alert_ids")
    if action not in {"assign", "resolve", "dismiss"}:
        raise HTTPException(status_code=422, detail="action must be assign|resolve|dismiss")
    if not isinstance(alert_ids, list) or not alert_ids:
        raise HTTPException(status_code=422, detail="alert_ids is required")
    rows = (await session.execute(select(FraudAlert).where(FraudAlert.id.in_(alert_ids)))).scalars().all()
    if not rows:
        return {"status": "ok", "updated": 0}

    updated = 0
    for a in rows:
        if action == "assign":
            ensure_alert_assign(principal, a)
            assigned_to = payload.get("assigned_to")
            if not assigned_to:
                raise HTTPException(status_code=422, detail="assigned_to is required for assign")
            a.assigned_to = assigned_to
            updated += 1
        elif action == "resolve":
            ensure_alert_mutate(principal, a)
            resolution = payload.get("resolution") or "resolved_false_positive"
            notes = payload.get("resolution_notes")
            resolved_status = AlertStatus(resolution)
            if resolved_status == AlertStatus.resolved_fraud and not notes:
                raise HTTPException(status_code=422, detail="resolution_notes is mandatory for confirmed fraud")
            a.status = resolved_status
            a.resolution_notes = notes
            a.resolved_by = principal.get("id")
            a.resolved_at = datetime.datetime.now(datetime.timezone.utc)
            updated += 1
        elif action == "dismiss":
            ensure_alert_mutate(principal, a)
            a.status = AlertStatus.dismissed
            a.resolved_by = principal.get("id")
            a.resolved_at = datetime.datetime.now(datetime.timezone.utc)
            updated += 1
    await session.commit()
    try:
        for a in rows:
            await sio.emit(
                "alert_updated",
                {"id": str(a.id), "status": a.status.value, "assigned_to": str(a.assigned_to) if a.assigned_to else None},
                namespace="/alerts",
            )
    except Exception:
        pass
    return {"status": "ok", "updated": updated}

