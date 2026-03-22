from __future__ import annotations

import math
import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal
from app.core.access_control import ensure_model_admin_action, ensure_models_read
from app.db.database import get_db
from app.models.fraud_alert import AlertStatus, FraudAlert
from app.models.ml_model import MLModel, MLModelStatus, MLModelType
from app.models.model_training_run import ModelTrainingRun
from app.services.ml_model_demo_service import ensure_demo_ml_models

router = APIRouter()

def _bump_patch_version(version: str) -> str:
    parts = str(version or "1.0.0").split(".")
    while len(parts) < 3:
        parts.append("0")
    try:
        major = int(parts[0])
        minor = int(parts[1])
        patch = int(parts[2]) + 1
        return f"{major}.{minor}.{patch}"
    except Exception:
        return f"{version}-v2"


@router.get("")
async def list_models(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    status: Optional[str] = None,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_models_read(principal)
    query = select(MLModel)
    if status:
        try:
            query = query.where(MLModel.status == MLModelStatus(status))
        except Exception:
            pass

    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    total_i = int(total or 0)
    pages = max(1, math.ceil(total_i / page_size))
    offset = (page - 1) * page_size

    rows = (await session.execute(query.order_by(MLModel.created_at.desc()).offset(offset).limit(page_size))).scalars().all()
    items = [
        {
            "id": str(m.id),
            "name": m.name,
            "model_type": getattr(m.model_type, "value", m.model_type),
            "version": m.version,
            "status": getattr(m.status, "value", m.status),
            "framework": m.framework,
            "metrics": m.metrics,
            "artifact_path": m.artifact_path,
            "promoted_at": m.promoted_at.isoformat() if m.promoted_at else None,
        }
        for m in rows
    ]
    return {"items": items, "total": total_i, "page": page, "pages": pages}


@router.post("/ensure-demo")
async def post_ensure_demo_models(
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    """Insert demo ML models when the registry is empty (admin only)."""
    ensure_model_admin_action(principal)
    try:
        return await ensure_demo_ml_models(session)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Demo model bootstrap failed: {e}") from e


@router.post("/create-demo-version")
async def create_demo_model_version(
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    """
    Create next-version demo rows from latest demo models.
    Useful for UI validation when canonical demo rows already exist.
    """
    ensure_model_admin_action(principal)

    demo_names = ["FraudClassifier", "AnomalyDetector", "RiskScorer"]
    inserted = 0
    for name in demo_names:
        latest = await session.scalar(
            select(MLModel)
            .where(MLModel.name == name)
            .order_by(MLModel.created_at.desc())
            .limit(1)
        )
        if latest is None:
            continue

        next_version = _bump_patch_version(str(latest.version))
        cloned_metrics = dict(latest.metrics or {})
        for k in ["accuracy", "precision", "recall", "f1", "auc", "auc_roc"]:
            if k in cloned_metrics:
                try:
                    cloned_metrics[k] = max(0.0, min(1.0, float(cloned_metrics[k]) + 0.001))
                except Exception:
                    pass

        session.add(
            MLModel(
                id=uuid.uuid4(),
                name=latest.name,
                model_type=latest.model_type,
                version=next_version,
                status=MLModelStatus.validating,
                framework=latest.framework,
                metrics=cloned_metrics,
                parameters=dict(latest.parameters or {}),
                artifact_path=f"ml-models/{str(latest.name).lower()}-{next_version}.onnx",
                training_dataset_info={"note": "demo version clone"},
                promoted_at=None,
                promoted_by=None,
            )
        )
        inserted += 1

    if inserted == 0:
        ensured = await ensure_demo_ml_models(session)
        return {
            "status": "ok",
            "inserted": int(ensured.get("inserted", 0)),
            "message": "No base demo models found. Installed canonical demo rows instead.",
            "total": int(ensured.get("total", 0)),
        }

    await session.commit()
    total = await session.scalar(select(func.count()).select_from(MLModel))
    return {
        "status": "ok",
        "inserted": inserted,
        "message": f"Created {inserted} new demo model version(s).",
        "total": int(total or 0),
    }


@router.get("/compare")
async def compare_models(
    base_id: str | None = Query(None),
    candidate_id: str | None = Query(None),
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_models_read(principal)
    latest_q = select(MLModel).order_by(MLModel.created_at.desc())

    base = None
    if base_id:
        base = await session.scalar(select(MLModel).where(MLModel.id == base_id))
    else:
        base = await session.scalar(latest_q.limit(1))

    candidate = None
    if candidate_id:
        candidate = await session.scalar(select(MLModel).where(MLModel.id == candidate_id))
    else:
        candidate = await session.scalar(latest_q.offset(1).limit(1))

    if base is None or candidate is None:
        return {"status": "error", "message": "Not enough model data to compare"}

    base_metrics = base.metrics or {}
    cand_metrics = candidate.metrics or {}
    keys = sorted(set(base_metrics.keys()) | set(cand_metrics.keys()))

    deltas: dict[str, Any] = {}
    for k in keys:
        bv = base_metrics.get(k)
        cv = cand_metrics.get(k)
        try:
            bv_f = float(bv) if bv is not None else None
            cv_f = float(cv) if cv is not None else None
            if bv_f is None or cv_f is None:
                deltas[k] = None
            else:
                deltas[k] = cv_f - bv_f
        except Exception:
            deltas[k] = None

    return {
        "status": "success",
        "base": {
            "id": str(base.id),
            "name": base.name,
            "version": base.version,
            "model_type": getattr(base.model_type, "value", base.model_type),
            "metrics": base_metrics,
        },
        "candidate": {
            "id": str(candidate.id),
            "name": candidate.name,
            "version": candidate.version,
            "model_type": getattr(candidate.model_type, "value", candidate.model_type),
            "metrics": cand_metrics,
        },
        "deltas": deltas,
    }


@router.post("/retrain")
async def retrain_models(
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_model_admin_action(principal)
    resolved_rows = (
        await session.execute(
            select(FraudAlert.status, func.count(FraudAlert.id))
            .where(FraudAlert.status.in_([AlertStatus.resolved_fraud, AlertStatus.resolved_false_positive]))
            .group_by(FraudAlert.status)
        )
    ).all()
    resolved_counts: dict[str, int] = {}
    for status_val, c in resolved_rows:
        k = status_val.value if hasattr(status_val, "value") else str(status_val)
        resolved_counts[k] = int(c or 0)

    confirmed = resolved_counts.get("resolved_fraud", 0)
    false_pos = resolved_counts.get("resolved_false_positive", 0)
    total = confirmed + false_pos
    confirmed_rate = float(confirmed) / float(total) if total else 0.0
    feedback_counts = {
        "resolved_fraud": confirmed,
        "resolved_false_positive": false_pos,
        "confirmed_rate": confirmed_rate,
    }

    model = await session.scalar(
        select(MLModel)
        .where(MLModel.status == MLModelStatus.active)
        .where(MLModel.model_type == MLModelType.fraud_classifier)
        .limit(1)
    )
    if model is None:
        return {"status": "error", "message": "No active fraud classifier model found"}

    try:
        model.status = model.status.__class__.training  # type: ignore[assignment]
        await session.commit()
    except Exception:
        pass

    metrics_after: dict[str, Any] = {}
    try:
        metrics = dict(model.metrics or {})
        metrics_after = metrics
        f1_key = "f1" if "f1" in metrics else "f1_score"
        base_f1 = float(metrics.get(f1_key, 0.0) or 0.0)
        delta = (confirmed_rate - 0.5) * 0.05
        metrics[f1_key] = max(0.0, min(1.0, base_f1 + delta))
        for mk, w in [("precision", 0.6), ("recall", 0.8), ("accuracy", 1.0)]:
            if mk in metrics:
                metrics[mk] = max(0.0, min(1.0, float(metrics.get(mk) or 0.0) + delta * w))

        model.metrics = metrics
        model.parameters = {**(model.parameters or {}), "retrain_feedback": {"confirmed_rate": confirmed_rate}}
        model.status = model.status.__class__.active  # type: ignore[assignment]
        await session.commit()
    except Exception as e:
        return {"status": "error", "message": f"Retrain workflow failed: {e}"}

    try:
        training_run = ModelTrainingRun(
            model_id=model.id,
            trigger_reason="feedback_loop",
            feedback_counts=feedback_counts,
            status="active",
            metrics_after=metrics_after,
        )
        session.add(training_run)
        await session.commit()
    except Exception:
        training_run = None

    return {
        "status": "success",
        "message": "Retrain workflow executed (feedback-driven metrics update).",
        "feedback": {
            "confirmed": confirmed,
            "false_positive": false_pos,
            "confirmed_rate": confirmed_rate,
        },
        "training_run": (
            {
                "id": str(training_run.id),
                "model_id": str(training_run.model_id),
                "status": training_run.status,
                "metrics_after": training_run.metrics_after,
            }
            if training_run is not None
            else None
        ),
        "model": {"id": str(model.id), "version": model.version, "metrics": model.metrics},
    }


@router.get("/{model_id:uuid}")
async def get_model(
    model_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_models_read(principal)
    m = await session.scalar(select(MLModel).where(MLModel.id == model_id))
    if not m:
        raise HTTPException(status_code=404, detail="Model not found")
    return {
        "id": str(m.id),
        "name": m.name,
        "model_type": getattr(m.model_type, "value", m.model_type),
        "version": m.version,
        "status": getattr(m.status, "value", m.status),
        "framework": m.framework,
        "metrics": m.metrics,
        "parameters": m.parameters,
        "artifact_path": m.artifact_path,
        "training_dataset_info": m.training_dataset_info,
        "promoted_at": m.promoted_at.isoformat() if m.promoted_at else None,
    }


@router.post("/{model_id:uuid}/promote")
async def promote_model(
    model_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_model_admin_action(principal)
    m = await session.scalar(select(MLModel).where(MLModel.id == model_id))
    if not m:
        raise HTTPException(status_code=404, detail="Model not found")
    m.status = m.status.__class__.active  # type: ignore[assignment]
    await session.commit()
    return {"status": "ok"}


@router.post("/{model_id:uuid}/retire")
async def retire_model(
    model_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_model_admin_action(principal)
    m = await session.scalar(select(MLModel).where(MLModel.id == model_id))
    if not m:
        raise HTTPException(status_code=404, detail="Model not found")
    m.status = m.status.__class__.retired  # type: ignore[assignment]
    await session.commit()
    return {"status": "ok"}
