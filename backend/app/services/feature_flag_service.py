from __future__ import annotations

import dataclasses
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.system_setting import SystemSetting


@dataclasses.dataclass(frozen=True)
class FeatureFlags:
    ml_enabled: bool = True
    rules_enabled: bool = True
    integrations_enabled: bool = False


class FeatureFlagService:
    """
    F14.7: Feature flags (backed by system_settings JSON).

    Default values match `GET /settings` default payload.
    """

    _KEY = "feature_flags"

    @staticmethod
    async def get_feature_flags(session: AsyncSession) -> FeatureFlags:
        row = await session.scalar(select(SystemSetting).where(SystemSetting.key == FeatureFlagService._KEY))
        raw = getattr(row, "value", None) if row is not None else None
        if not isinstance(raw, dict):
            return FeatureFlags()

        def _bool(k: str, default: bool) -> bool:
            v = raw.get(k, default)
            if isinstance(v, bool):
                return v
            if isinstance(v, (int, float)):
                return bool(v)
            if isinstance(v, str):
                return v.strip().lower() in {"1", "true", "yes", "y", "on"}
            return default

        return FeatureFlags(
            ml_enabled=_bool("ml_enabled", True),
            rules_enabled=_bool("rules_enabled", True),
            integrations_enabled=_bool("integrations_enabled", False),
        )

