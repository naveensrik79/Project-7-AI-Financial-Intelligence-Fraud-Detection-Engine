"""Bootstrap demo rows for ML Registry when the database is empty."""

from __future__ import annotations

import datetime
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ml_model import MLModel, MLModelStatus, MLModelType

_DEMO_SPECS: list[dict[str, Any]] = [
    {
        "name": "FraudClassifier",
        "model_type": MLModelType.fraud_classifier,
        "version": "2.0.0",
        "status": MLModelStatus.active,
        "framework": "xgboost",
        "metrics": {"accuracy": 0.98, "precision": 0.85, "recall": 0.89, "f1": 0.87},
        "artifact_path": "ml-models/fraud-classifier-2.0.0.onnx",
    },
    {
        "name": "AnomalyDetector",
        "model_type": MLModelType.anomaly_detector,
        "version": "1.1.0",
        "status": MLModelStatus.active,
        "framework": "isolation-forest",
        "metrics": {"accuracy": 0.95, "precision": 0.75, "recall": 0.8, "f1": 0.77},
        "artifact_path": "ml-models/anomaly-detector-1.1.0.onnx",
    },
    {
        "name": "RiskScorer",
        "model_type": MLModelType.risk_scorer,
        "version": "1.0.0",
        "status": MLModelStatus.validating,
        "framework": "onnx",
        "metrics": {"accuracy": 0.91, "precision": 0.82, "recall": 0.84, "f1": 0.83},
        "artifact_path": "ml-models/risk-scorer-1.0.0.onnx",
    },
]


async def ensure_demo_ml_models(session: AsyncSession) -> dict[str, object]:
    """
    Insert canonical demo models for any missing (name, version) pairs.
    Idempotent — safe to call from UI or seed.
    """
    rows = (await session.execute(select(MLModel.name, MLModel.version))).all()
    existing = {f"{n}:{v}" for n, v in rows}

    now = datetime.datetime.now(datetime.timezone.utc)
    inserted = 0
    for spec in _DEMO_SPECS:
        key = f"{spec['name']}:{spec['version']}"
        if key in existing:
            continue
        session.add(
            MLModel(
                id=uuid.uuid4(),
                name=spec["name"],
                model_type=spec["model_type"],
                version=spec["version"],
                status=spec["status"],
                framework=spec["framework"],
                metrics=spec["metrics"],
                parameters={},
                artifact_path=spec["artifact_path"],
                training_dataset_info={"note": "demo"},
                promoted_at=now if spec["status"] == MLModelStatus.active else None,
                promoted_by=None,
            )
        )
        inserted += 1

    if inserted:
        await session.commit()

    new_total = await session.scalar(select(func.count()).select_from(MLModel))
    return {
        "status": "ok",
        "inserted": inserted,
        "total": int(new_total or 0),
        "message": f"Inserted {inserted} demo model row(s). Total in registry: {int(new_total or 0)}.",
    }
