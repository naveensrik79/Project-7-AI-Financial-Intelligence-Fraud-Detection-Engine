from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.fraud_alert import FraudAlert
from app.models.system_setting import SystemSetting
from app.models.user import User, UserRole


class AlertAutoAssignmentService:
    """
    F14.3: Auto-assign newly created fraud alerts.

    MVP behavior: round-robin across eligible assignees based on a persisted cursor
    stored in `system_settings` (JSON).
    """

    _CONFIG_KEY = "alert_auto_assignment"
    _CURSOR_KEY = "alert_auto_assignment_cursor"

    @staticmethod
    async def assign_if_enabled(session: AsyncSession, *, alert: FraudAlert) -> None:
        if alert.assigned_to is not None:
            return

        config = await AlertAutoAssignmentService._get_json_setting(
            session, key=AlertAutoAssignmentService._CONFIG_KEY
        )
        if not isinstance(config, dict) or config.get("enabled") is not True:
            return

        roles_raw = config.get("assignee_roles") or ["analyst"]
        if not isinstance(roles_raw, list):
            roles_raw = ["analyst"]

        eligible_role_values: list[str] = []
        for r in roles_raw:
            try:
                eligible_role_values.append(UserRole(str(r)).value)
            except Exception:
                # Ignore invalid role strings.
                pass

        if not eligible_role_values:
            return

        eligible_users = (
            await session.execute(
                select(User)
                .where(User.is_active.is_(True))
                .where(User.role.in_(eligible_role_values))
                .order_by(User.id.asc())
            )
        ).scalars().all()

        if not eligible_users:
            return

        cursor = await AlertAutoAssignmentService._get_json_setting(
            session, key=AlertAutoAssignmentService._CURSOR_KEY
        )
        last_idx = -1
        if isinstance(cursor, dict) and cursor.get("last_user_idx") is not None:
            try:
                last_idx = int(cursor["last_user_idx"])
            except Exception:
                last_idx = -1

        next_idx = (last_idx + 1) % len(eligible_users)
        selected = eligible_users[next_idx]

        alert.assigned_to = selected.id

        # Update cursor for next invocation (best-effort; caller controls transaction boundaries).
        await AlertAutoAssignmentService._upsert_json_setting(
            session,
            key=AlertAutoAssignmentService._CURSOR_KEY,
            value={"last_user_idx": int(next_idx)},
        )

    @staticmethod
    async def _get_json_setting(session: AsyncSession, *, key: str) -> Any:
        row = await session.scalar(select(SystemSetting).where(SystemSetting.key == key))
        if not row or not isinstance(getattr(row, "value", None), dict):
            return None
        return row.value

    @staticmethod
    async def _upsert_json_setting(session: AsyncSession, *, key: str, value: Any) -> None:
        row = await session.scalar(select(SystemSetting).where(SystemSetting.key == key))
        if row is None:
            session.add(SystemSetting(key=key, value=value))
            return
        row.value = value

