from __future__ import annotations

from typing import Any, Dict, Optional

from pydantic import BaseModel, ConfigDict, Field, constr, conint, confloat

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal
from app.core.access_control import ensure_settings_read, ensure_settings_write
from app.db.database import get_db
from app.models.system_setting import SystemSetting
from app.services.alert_notification_service import get_notification_settings
from app.services.risk_scoring_service import get_risk_thresholds

router = APIRouter()


class _BaseSettingsModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class RiskThresholdsUpdate(_BaseSettingsModel):
    low_max: confloat(ge=0.0, le=1.0) = 0.3
    medium_max: confloat(ge=0.0, le=1.0) = 0.6
    high_max: confloat(ge=0.0, le=1.0) = 0.8


class FeatureFlagsUpdate(_BaseSettingsModel):
    ml_enabled: bool = True
    rules_enabled: bool = True
    integrations_enabled: bool = False


class AlertAutoAssignmentUpdate(_BaseSettingsModel):
    enabled: bool = False
    assignee_roles: list[constr(strip_whitespace=True, min_length=1)] = Field(default_factory=lambda: ["analyst"])


class DataRetentionUpdate(_BaseSettingsModel):
    # Days to retain each table (if omitted => defaults).
    transactions_days: conint(ge=0) = 90
    fraud_alerts_days: conint(ge=0) = 90
    risk_scores_days: conint(ge=0) = 180
    rule_execution_logs_days: conint(ge=0) = 180
    audit_logs_days: conint(ge=0) = 365
    notifications_days: conint(ge=0) = 180


class RateLimitingUpdate(_BaseSettingsModel):
    auth_rpm: conint(ge=1) = 100
    data_rpm: conint(ge=1) = 1000

    # Fixed window in seconds (used by the rate limiter implementation).
    window_seconds: conint(ge=10, le=3600) = 60


class SettingsUpdatePayload(_BaseSettingsModel):
    risk_thresholds: Optional[RiskThresholdsUpdate] = None
    auto_block_threshold: Optional[confloat(ge=0.0, le=1.0)] = None
    alert_auto_assignment: Optional[AlertAutoAssignmentUpdate] = None
    data_retention: Optional[DataRetentionUpdate] = None
    rate_limiting: Optional[RateLimitingUpdate] = None
    feature_flags: Optional[FeatureFlagsUpdate] = None
    notifications: Optional[dict[str, Any]] = None


async def _get_system_setting_json(
    session: AsyncSession,
    *,
    key: str,
    default_value: Any,
) -> Any:
    row = await session.scalar(select(SystemSetting).where(SystemSetting.key == key))
    if not row:
        return default_value
    return row.value if isinstance(row.value, dict) else default_value


async def _upsert_system_setting_json(
    session: AsyncSession,
    *,
    key: str,
    value: Any,
) -> None:
    row = await session.scalar(select(SystemSetting).where(SystemSetting.key == key))
    if row is None:
        session.add(SystemSetting(key=key, value=value))
    else:
        row.value = value


@router.get("")
async def get_settings(
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> Dict[str, Any]:
    ensure_settings_read(principal)

    # Defaults + persisted overrides (stored in system_settings; safe defaults apply when unset).
    notif = await get_notification_settings(session)
    thresholds = await get_risk_thresholds(session)

    auto_block_row = await session.scalar(select(SystemSetting).where(SystemSetting.key == "auto_block_threshold"))
    auto_block_threshold: float = 0.8
    if auto_block_row is not None:
        raw_val = getattr(auto_block_row, "value", None)
        if isinstance(raw_val, (int, float)):
            auto_block_threshold = float(raw_val)

    feature_flags = await _get_system_setting_json(
        session,
        key="feature_flags",
        default_value={"ml_enabled": True, "rules_enabled": True, "integrations_enabled": False},
    )
    if not isinstance(feature_flags, dict):
        feature_flags = {"ml_enabled": True, "rules_enabled": True, "integrations_enabled": False}

    alert_auto_assignment = await _get_system_setting_json(
        session,
        key="alert_auto_assignment",
        default_value={"enabled": False, "assignee_roles": ["analyst"]},
    )
    if not isinstance(alert_auto_assignment, dict):
        alert_auto_assignment = {"enabled": False, "assignee_roles": ["analyst"]}

    data_retention = await _get_system_setting_json(
        session,
        key="data_retention",
        default_value=DataRetentionUpdate().model_dump(),
    )
    if not isinstance(data_retention, dict):
        data_retention = DataRetentionUpdate().model_dump()

    rate_limiting = await _get_system_setting_json(
        session,
        key="rate_limiting",
        default_value=RateLimitingUpdate().model_dump(),
    )
    if not isinstance(rate_limiting, dict):
        rate_limiting = RateLimitingUpdate().model_dump()

    return {
        "risk_thresholds": {
            "low_max": thresholds.low_max,
            "medium_max": thresholds.medium_max,
            "high_max": thresholds.high_max,
        },
        "feature_flags": feature_flags,
        "notifications": notif,
        "alert_auto_assignment": alert_auto_assignment,
        "data_retention": data_retention,
        "rate_limiting": rate_limiting,
        # Note: currently returned as raw float.
        "auto_block_threshold": float(auto_block_threshold),
    }


@router.put("")
async def update_settings(
    payload: SettingsUpdatePayload,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> Dict[str, Any]:
    ensure_settings_write(principal)

    # Persist known settings keys (others rejected via Pydantic).
    updated: dict[str, Any] = {}

    if payload.risk_thresholds is not None:
        updated["risk_thresholds"] = payload.risk_thresholds.model_dump()
        await _upsert_system_setting_json(session, key="risk_thresholds", value=updated["risk_thresholds"])

    if payload.auto_block_threshold is not None:
        updated["auto_block_threshold"] = float(payload.auto_block_threshold)
        await _upsert_system_setting_json(session, key="auto_block_threshold", value=updated["auto_block_threshold"])

    if payload.alert_auto_assignment is not None:
        updated["alert_auto_assignment"] = payload.alert_auto_assignment.model_dump()
        await _upsert_system_setting_json(
            session,
            key="alert_auto_assignment",
            value=updated["alert_auto_assignment"],
        )

    if payload.data_retention is not None:
        updated["data_retention"] = payload.data_retention.model_dump()
        await _upsert_system_setting_json(session, key="data_retention", value=updated["data_retention"])

    if payload.rate_limiting is not None:
        updated["rate_limiting"] = payload.rate_limiting.model_dump()
        await _upsert_system_setting_json(session, key="rate_limiting", value=updated["rate_limiting"])

    if payload.feature_flags is not None:
        updated["feature_flags"] = payload.feature_flags.model_dump()
        await _upsert_system_setting_json(session, key="feature_flags", value=updated["feature_flags"])

    if payload.notifications is not None:
        updated["notifications"] = payload.notifications
        await _upsert_system_setting_json(session, key="notifications", value=payload.notifications)

    await session.commit()
    return {"status": "ok", "updated": updated}

