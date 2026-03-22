from __future__ import annotations

import importlib.metadata
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db

router = APIRouter()

_APP_VERSION = "1.0.0"


@router.get("")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/detailed")
async def health_detailed(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    components: dict[str, Any] = {}

    # Database connectivity check
    db_status = "ok"
    db_detail: str | None = None
    try:
        await session.execute(text("SELECT 1"))
        db_status = "ok"
    except Exception as exc:
        db_status = "error"
        db_detail = str(exc)

    components["database"] = {"status": db_status, **({"detail": db_detail} if db_detail else {})}

    # ML model check — count active models
    ml_status = "ok"
    ml_active_count = 0
    ml_detail: str | None = None
    try:
        from sqlalchemy import select, func
        from app.models.ml_model import MLModel, MLModelStatus
        ml_active_count = int(
            await session.scalar(
                select(func.count(MLModel.id)).where(MLModel.status == MLModelStatus.active)
            ) or 0
        )
        if ml_active_count == 0:
            ml_status = "degraded"
            ml_detail = "No active ML models found"
    except Exception as exc:
        ml_status = "error"
        ml_detail = str(exc)

    components["ml_models"] = {
        "status": ml_status,
        "active_count": ml_active_count,
        **({"detail": ml_detail} if ml_detail else {}),
    }

    # Overall status: "error" if any component is error, "degraded" if any is degraded, else "ok"
    statuses = [c["status"] for c in components.values()]
    if "error" in statuses:
        overall = "error"
    elif "degraded" in statuses:
        overall = "degraded"
    else:
        overall = "ok"

    return {
        "status": overall,
        "version": _APP_VERSION,
        "components": components,
    }

