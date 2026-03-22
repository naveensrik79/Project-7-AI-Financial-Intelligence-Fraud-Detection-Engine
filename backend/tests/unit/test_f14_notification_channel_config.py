from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest

import app.services.alert_notification_service as notif_module
from app.models.user import UserRole
from app.services.feature_flag_service import FeatureFlags, FeatureFlagService


class _FakeScalars:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def all(self) -> list[Any]:
        return self._items


class _FakeExecuteResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalars(self) -> _FakeScalars:
        return _FakeScalars(self._items)


class FakeSession:
    def __init__(self, recipients: list[Any]) -> None:
        self._recipients = recipients
        self.added: list[Any] = []

    async def execute(self, *_args: Any, **_kwargs: Any) -> _FakeExecuteResult:
        return _FakeExecuteResult(self._recipients)

    def add(self, obj: Any) -> None:
        self.added.append(obj)


@pytest.mark.asyncio
async def test_dispatch_alert_event_honors_system_notification_channels_and_severity(monkeypatch: pytest.MonkeyPatch) -> None:
    # Setup one active admin recipient.
    recipient = SimpleNamespace(id=uuid.uuid4(), role=UserRole.admin, is_active=True, email="u1@test.local", phone="+1555123456")
    session = FakeSession(recipients=[recipient])

    # System defaults:
    # - high: email only
    # - medium: in_app + sms
    async def fake_get_notification_settings(_session: Any) -> dict[str, Any]:
        return {
            "channels": {"websocket": True, "in_app": True, "email": True, "sms": True},
            "severity_channels": {
                "high": {"in_app": False, "email": True, "sms": False},
                "medium": {"in_app": True, "email": False, "sms": True},
            },
            "roles_to_notify": ["admin"],
            "email_from": "alerts@finshield.local",
        }

    monkeypatch.setattr(notif_module, "get_notification_settings", fake_get_notification_settings)
    async def fake_load_prefs(*_args: Any, **_kwargs: Any) -> dict[Any, Any]:
        return {}

    monkeypatch.setattr(notif_module, "_load_user_notification_preferences", fake_load_prefs)

    async def fake_feature_flags(_session: Any) -> FeatureFlags:
        return FeatureFlags(ml_enabled=True, rules_enabled=True, integrations_enabled=True)

    monkeypatch.setattr(FeatureFlagService, "get_feature_flags", fake_feature_flags)

    email_calls: list[str] = []
    sms_calls: list[str] = []
    monkeypatch.setattr(
        notif_module,
        "_spool_email",
        lambda *, to_email, subject, body: email_calls.append(to_email),
    )
    monkeypatch.setattr(
        notif_module,
        "_spool_sms",
        lambda *, to_number, body: sms_calls.append(to_number),
    )

    # Alert "high": expect email only, no in-app row, no sms.
    alert_high = SimpleNamespace(
        id=uuid.uuid4(),
        title="High Alert",
        severity="high",
        status="open",
        alert_type="rule_trigger",
        transaction_id=None,
        entity_id=None,
    )
    await notif_module.dispatch_alert_event(session=session, alert=alert_high, event="new_alert")

    # Alert "medium": expect in-app notification + sms, no email.
    alert_medium = SimpleNamespace(
        id=uuid.uuid4(),
        title="Medium Alert",
        severity="medium",
        status="open",
        alert_type="rule_trigger",
        transaction_id=None,
        entity_id=None,
    )
    await notif_module.dispatch_alert_event(session=session, alert=alert_medium, event="new_alert")

    assert len(session.added) == 1  # medium => in_app enabled
    assert email_calls == ["u1@test.local"]  # high => email enabled
    assert sms_calls == ["+1555123456"]  # medium => sms enabled

