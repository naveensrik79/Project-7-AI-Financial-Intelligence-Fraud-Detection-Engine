from __future__ import annotations

import datetime
import json
import os
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.fraud_alert import AlertSeverity, FraudAlert
from app.models.notification import Notification, NotificationType
from app.models.system_setting import SystemSetting
from app.models.user import User, UserRole
from app.models.user_notification_preferences import UserNotificationPreferences
from app.services.feature_flag_service import FeatureFlagService


def _default_notification_settings() -> dict[str, Any]:
    return {
        "channels": {
            "websocket": True,
            "in_app": True,
            "email": False,
            "sms": False,
        },
        "severity_channels": {
            "low": {"in_app": True, "email": False, "sms": False},
            "medium": {"in_app": True, "email": False, "sms": False},
            "high": {"in_app": True, "email": True, "sms": False},
            "critical": {"in_app": True, "email": True, "sms": True},
        },
        # Who should receive operational notifications for alert events.
        "roles_to_notify": ["admin", "investigator"],
        # For email/sms outbox routing in dev; in prod wire to providers.
        "email_from": os.getenv("ALERT_EMAIL_FROM", "alerts@finshield.local"),
    }


async def get_notification_settings(session: AsyncSession) -> dict[str, Any]:
    row = await session.scalar(select(SystemSetting).where(SystemSetting.key == "notifications"))
    base = _default_notification_settings()
    if row and isinstance(row.value, dict):
        # shallow merge is enough for our schema shape
        base.update(row.value)
        if isinstance(row.value.get("channels"), dict):
            base["channels"].update(row.value["channels"])
        if isinstance(row.value.get("severity_channels"), dict):
            base["severity_channels"].update(row.value["severity_channels"])
    return base


def _severity_value(sev: AlertSeverity | str) -> str:
    return getattr(sev, "value", sev)  # type: ignore[return-value]


def _email_outbox_dir() -> Path:
    # Keep consistent with existing report email outbox behavior.
    # Use backend/email_outbox in repo root for easy inspection.
    root = Path(__file__).resolve().parents[2]
    return root / "email_outbox"


def _sms_outbox_dir() -> Path:
    root = Path(__file__).resolve().parents[2]
    return root / "sms_outbox"


def _spool_email(*, to_email: str, subject: str, body: str) -> None:
    d = _email_outbox_dir()
    d.mkdir(parents=True, exist_ok=True)
    ts = datetime.datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    safe = to_email.replace("@", "_at_")
    p = d / f"{safe}_{ts}.eml"
    msg = "\r\n".join(
        [
            f"From: alerts@finshield.local",
            f"To: {to_email}",
            f"Subject: {subject}",
            "Content-Type: text/plain; charset=utf-8",
            "",
            body,
            "",
        ]
    )
    p.write_text(msg, encoding="utf-8")


def _spool_sms(*, to_number: str, body: str) -> None:
    d = _sms_outbox_dir()
    d.mkdir(parents=True, exist_ok=True)
    ts = datetime.datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    safe = "".join([c for c in to_number if c.isalnum() or c in {"+", "_"}]) or "unknown"
    p = d / f"{safe}_{ts}.txt"
    p.write_text(body, encoding="utf-8")


def _user_contact_stub(user: User) -> tuple[str | None, str | None]:
    # Email exists on User; phone isn’t stored in User model yet.
    email = user.email if user.email else None
    phone = getattr(user, "phone", None)
    return email, phone


async def _load_user_notification_preferences(
    session: AsyncSession, *, user_ids: list[object]
) -> dict[object, dict[str, Any] | None]:
    if not user_ids:
        return {}
    rows = (
        await session.execute(
            select(UserNotificationPreferences).where(UserNotificationPreferences.user_id.in_(user_ids))
        )
    ).scalars().all()
    out: dict[object, dict[str, Any] | None] = {}
    for r in rows:
        out[r.user_id] = {
            "enabled_events": r.enabled_events,
            "severity_channels": r.severity_channels,
        }
    return out


async def dispatch_alert_event(
    *,
    session: AsyncSession,
    alert: FraudAlert,
    event: str,
    escalation_reason: str | None = None,
) -> None:
    """
    Dispatch notifications for an alert event.
    - in-app: persists `notifications` rows
    - email/sms: spools to outbox directories by default
    """
    settings = await get_notification_settings(session)
    flags = FeatureFlagService.get_feature_flags(session)
    # Avoid breaking notification dispatch if flags can't be loaded.
    try:
        flags = await flags
    except Exception:
        from app.services.feature_flag_service import FeatureFlags

        flags = FeatureFlags()
    sev = _severity_value(alert.severity)
    default_sev_cfg = (settings.get("severity_channels") or {}).get(sev) or {}
    channels = settings.get("channels") or {}

    roles = settings.get("roles_to_notify") or ["admin", "investigator"]
    role_values: list[str] = []
    for r in roles:
        try:
            role_values.append(UserRole(r).value)
        except Exception:
            continue

    recipients = (
        await session.execute(
            select(User).where(User.is_active.is_(True)).where(User.role.in_(role_values))
        )
    ).scalars().all()

    recipient_ids = [u.id for u in recipients if u.id is not None]
    user_prefs = await _load_user_notification_preferences(session, user_ids=recipient_ids)

    title = f"Alert {event}: {alert.title}"
    message = f"Alert {str(alert.id)} ({sev}) event={event}."
    if escalation_reason:
        message += f" Reason: {escalation_reason}"

    meta = {
        "event": event,
        "alert_id": str(alert.id),
        "severity": sev,
        "status": getattr(alert.status, "value", alert.status),
        "transaction_id": str(alert.transaction_id) if alert.transaction_id else None,
        "entity_id": str(alert.entity_id) if alert.entity_id else None,
    }
    if escalation_reason:
        meta["escalation_reason"] = escalation_reason

    # For email/sms we spool to disk unless you later wire to providers.
    # This keeps behavior deterministic and testable in dev.
    for u in recipients:
        pref = user_prefs.get(u.id)
        enabled_events = (pref.get("enabled_events") if pref else None) if pref is not None else None
        severity_channels = (pref.get("severity_channels") if pref else None) if pref is not None else None

        # If user has an explicit enabled event list, gate on it.
        event_allowed = True
        if isinstance(enabled_events, list) and len(enabled_events) > 0:
            event_allowed = event in enabled_events
        if not event_allowed:
            continue

        sev_cfg_user = default_sev_cfg
        if isinstance(severity_channels, dict):
            sev_cfg_user = severity_channels.get(sev, default_sev_cfg) or default_sev_cfg

        enable_in_app = bool(channels.get("in_app")) and bool(sev_cfg_user.get("in_app", True))
        enable_email = bool(channels.get("email")) and bool(sev_cfg_user.get("email", False))
        enable_sms = bool(channels.get("sms")) and bool(sev_cfg_user.get("sms", False))

        # F14.7: if integrations are disabled, suppress external delivery (email/sms).
        if not getattr(flags, "integrations_enabled", False):
            enable_email = False
            enable_sms = False

        if enable_in_app:
            session.add(
                Notification(
                    user_id=u.id,
                    type=NotificationType.fraud_alert,
                    title=title,
                    message=message,
                    metadata_json=meta,
                )
            )

        email, phone = _user_contact_stub(u)
        if enable_email and email:
            _spool_email(to_email=email, subject=title, body=message + "\n\n" + json.dumps(meta, indent=2))
        if enable_sms and phone:
            _spool_sms(to_number=phone, body=message)

