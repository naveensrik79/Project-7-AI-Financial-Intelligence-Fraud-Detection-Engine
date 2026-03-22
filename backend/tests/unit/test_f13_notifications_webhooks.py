from __future__ import annotations

import asyncio
import datetime
import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass
from typing import Any, Callable
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.models.notification import NotificationType
from app.models.user import UserRole
from app.models.webhook import Webhook
from app.services.alert_notification_service import dispatch_alert_event
from app.services.feature_flag_service import FeatureFlagService, FeatureFlags
from app.services.webhook_dispatch_service import WebhookDispatchService


class _FakeScalars:
    def __init__(self, items: list[Any]):
        self._items = items

    def all(self) -> list[Any]:
        return self._items


class _FakeExecuteResult:
    def __init__(self, items: list[Any]):
        self._items = items

    def scalars(self) -> _FakeScalars:
        return _FakeScalars(self._items)


class FakeSession:
    def __init__(self, *, recipients: list[Any] | None = None, webhooks: list[Any] | None = None) -> None:
        self._recipients = recipients or []
        self._webhooks = webhooks or []
        self.added: list[Any] = []
        self.commits = 0

    async def execute(self, *_args: Any, **_kwargs: Any) -> _FakeExecuteResult:
        # We only need to support the statements used by the services under test.
        if self._webhooks:
            return _FakeExecuteResult(self._webhooks)
        return _FakeExecuteResult(self._recipients)

    def add(self, obj: Any) -> None:
        self.added.append(obj)

    async def commit(self) -> None:
        self.commits += 1


@pytest.fixture(autouse=True)
def _enable_integrations_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_feature_flags(_session: Any) -> FeatureFlags:
        return FeatureFlags(ml_enabled=True, rules_enabled=True, integrations_enabled=True)

    monkeypatch.setattr(FeatureFlagService, "get_feature_flags", fake_feature_flags)


@dataclass
class DummyUser:
    id: uuid.UUID
    email: str
    phone: str | None
    role: UserRole = UserRole.admin
    is_active: bool = True


@pytest.mark.asyncio
async def test_webhook_signature_header_is_deterministic(monkeypatch: pytest.MonkeyPatch) -> None:
    event = "system.model_prediction"
    data = {"transaction_id": str(uuid.uuid4()), "overall_score": 0.95}
    secret = "sekret"

    webhook = Webhook(
        name="w1",
        url="https://example.invalid/webhook",
        events=[event],
        secret=secret,
        is_active=True,
        failure_count=0,
        created_by=None,
    )
    webhook.id = uuid.uuid4()  # ensure stable id

    session = FakeSession(webhooks=[webhook])

    captured: dict[str, Any] = {}

    class DummyResponse:
        status_code = 200
        text = ""

    class DummyClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "DummyClient":
            return self

        async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
            return None

        async def post(self, url: str, *, content: bytes, headers: dict[str, str]) -> DummyResponse:  # type: ignore[override]
            captured["url"] = url
            captured["headers"] = headers
            captured["content"] = content
            return DummyResponse()

    monkeypatch.setattr(WebhookDispatchService, "MAX_RETRIES", 5)
    monkeypatch.setattr(
        "app.services.webhook_dispatch_service.httpx.AsyncClient",
        DummyClient,
    )

    await WebhookDispatchService.dispatch(event=event, data=data, session=session, timeout_s=0.1)

    request_body = {"event": event, "data": data}
    expected_body_bytes = json.dumps(
        request_body,
        separators=(",", ":"),
        sort_keys=True,
        ensure_ascii=False,
    ).encode("utf-8")
    expected_sig = hmac.new(secret.encode("utf-8"), expected_body_bytes, hashlib.sha256).hexdigest()

    assert captured["headers"][WebhookDispatchService.SIGNATURE_HEADER] == expected_sig
    assert captured["content"] == expected_body_bytes
    assert webhook.failure_count == 0
    assert session.commits == 1


@pytest.mark.asyncio
async def test_webhook_retry_backoff_and_failure_count_success(monkeypatch: pytest.MonkeyPatch) -> None:
    event = "system.rule_execution"
    data = {"transaction_id": str(uuid.uuid4())}

    webhook = Webhook(
        name="w1",
        url="https://example.invalid/webhook",
        events=[event],
        secret="sekret",
        is_active=True,
        failure_count=0,
        created_by=None,
    )

    session = FakeSession(webhooks=[webhook])

    sleep_calls: list[float] = []
    async def fake_sleep(d: float) -> None:
        sleep_calls.append(d)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    class DummyResponse:
        def __init__(self, status_code: int) -> None:
            self.status_code = status_code
            self.text = "err"

    call_count = {"n": 0}

    class DummyClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "DummyClient":
            return self

        async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
            return None

        async def post(self, url: str, *, content: bytes, headers: dict[str, str]) -> DummyResponse:  # type: ignore[override]
            call_count["n"] += 1
            # Fail twice, succeed on third attempt.
            return DummyResponse(500 if call_count["n"] < 3 else 200)

    monkeypatch.setattr(
        "app.services.webhook_dispatch_service.httpx.AsyncClient",
        DummyClient,
    )

    await WebhookDispatchService.dispatch(event=event, data=data, session=session, timeout_s=0.1)

    assert call_count["n"] == 3
    assert sleep_calls == [1, 2]
    assert webhook.failure_count == 0
    assert session.commits == 1


@pytest.mark.asyncio
async def test_webhook_retry_backoff_and_failure_count_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    event = "system.alert_created"
    data = {"transaction_id": str(uuid.uuid4())}

    webhook = Webhook(
        name="w1",
        url="https://example.invalid/webhook",
        events=[event],
        secret="sekret",
        is_active=True,
        failure_count=0,
        created_by=None,
    )

    session = FakeSession(webhooks=[webhook])

    sleep_calls: list[float] = []

    async def fake_sleep(d: float) -> None:
        sleep_calls.append(d)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    class DummyResponse:
        status_code = 500
        text = "err"

    class DummyClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "DummyClient":
            return self

        async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
            return None

        async def post(self, url: str, *, content: bytes, headers: dict[str, str]) -> DummyResponse:  # type: ignore[override]
            return DummyResponse()

    monkeypatch.setattr(
        "app.services.webhook_dispatch_service.httpx.AsyncClient",
        DummyClient,
    )

    await WebhookDispatchService.dispatch(event=event, data=data, session=session, timeout_s=0.1)

    # MAX_RETRIES=5 => attempts 1..5, sleeps after attempts 1..4 (since attempt<MAX_RETRIES).
    assert sleep_calls == [1, 2, 4, 8]
    assert webhook.failure_count == 1
    assert session.commits == 1


@pytest.mark.asyncio
async def test_dispatch_alert_event_respects_user_preferences(monkeypatch: pytest.MonkeyPatch) -> None:
    # Patch notification defaults to allow email+sms at the system level.
    import app.services.alert_notification_service as notif_module

    async def fake_get_notification_settings(_session: Any) -> dict[str, Any]:
        return {
            "channels": {"websocket": True, "in_app": True, "email": True, "sms": True},
            "severity_channels": {
                "high": {"in_app": True, "email": True, "sms": True},
                "critical": {"in_app": True, "email": True, "sms": True},
            },
            "roles_to_notify": ["admin"],
            "email_from": "alerts@finshield.local",
        }

    monkeypatch.setattr(notif_module, "get_notification_settings", fake_get_notification_settings)

    # Patch user preferences loader to return per-user settings.
    async def fake_load_prefs(_session: Any, *, user_ids: list[object]) -> dict[object, dict[str, Any] | None]:
        # Disable in_app + email, enable sms only for high severity.
        enabled_events = ["new_alert"]
        severity_channels = {"high": {"in_app": False, "email": False, "sms": True}}
        return {user_ids[0]: {"enabled_events": enabled_events, "severity_channels": severity_channels}}

    monkeypatch.setattr(notif_module, "_load_user_notification_preferences", fake_load_prefs)

    spool_email_calls: list[str] = []
    spool_sms_calls: list[str] = []
    monkeypatch.setattr(notif_module, "_spool_email", lambda *, to_email, subject, body: spool_email_calls.append(to_email))
    monkeypatch.setattr(notif_module, "_spool_sms", lambda *, to_number, body: spool_sms_calls.append(to_number))

    # Fake session returning a single recipient user.
    user_id = uuid.uuid4()
    recipient = DummyUser(id=user_id, email="u1@test.local", phone="+1555123456")
    session = FakeSession(recipients=[recipient])

    alert = SimpleNamespace(
        id=uuid.uuid4(),
        title="Test Alert",
        severity="high",
        status="open",
        alert_type="rule_trigger",
        transaction_id=None,
        entity_id=None,
    )

    await notif_module.dispatch_alert_event(session=session, alert=alert, event="new_alert")

    # in_app disabled => no Notification added
    assert len(session.added) == 0
    # email disabled => no email spool
    assert spool_email_calls == []
    # sms enabled => sms spool occurs
    assert spool_sms_calls == ["+1555123456"]

