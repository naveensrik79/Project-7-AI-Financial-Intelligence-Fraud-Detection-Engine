"""Local ML model registry — tracks active models and artifact paths."""
from __future__ import annotations
from typing import Any, Optional
import structlog

logger = structlog.get_logger(__name__)

_active_models: dict[str, Any] = {}


async def get_active_model(model_type: str, session: Any) -> Optional[Any]:
    """Return the active model of given type from DB."""
    from app.models.ml_model import MLModel, MLModelStatus, MLModelType
    from sqlalchemy import select
    try:
        mt = MLModelType(model_type)
        return await session.scalar(
            select(MLModel)
            .where(MLModel.status == MLModelStatus.active)
            .where(MLModel.model_type == mt)
            .limit(1)
        )
    except Exception:
        return None


async def list_active_models(session: Any) -> list[dict[str, Any]]:
    """Return all active models."""
    from app.models.ml_model import MLModel, MLModelStatus
    from sqlalchemy import select
    rows = (
        await session.execute(select(MLModel).where(MLModel.status == MLModelStatus.active))
    ).scalars().all()
    return [
        {
            "id": str(m.id),
            "name": m.name,
            "model_type": m.model_type.value if hasattr(m.model_type, "value") else str(m.model_type),
            "version": m.version,
            "artifact_path": m.artifact_path,
            "metrics": m.metrics,
        }
        for m in rows
    ]
