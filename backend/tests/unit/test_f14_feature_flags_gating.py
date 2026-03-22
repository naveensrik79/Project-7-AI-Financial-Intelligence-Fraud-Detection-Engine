from __future__ import annotations

import datetime
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

import app.services.alert_notification_service as notif_module
import app.services.fraud_detection_service as fd_module
import app.services.webhook_dispatch_service as wh_module
from app.models.transaction import Channel, TransactionStatus, TransactionType, RiskLevel as TxRiskLevel
from app.models.fraud_alert import AlertSeverity, AlertType
from app.models.entity import RiskLevel as EntityRiskLevel
from app.models.fraud_alert import AlertStatus
from app.services.feature_flag_service import FeatureFlagService, FeatureFlags
from app.services.fraud_detection_service import FraudDetectionService, FraudScoreResult
from app.services.risk_scoring_service import RiskThresholds
from app.services.rules_engine_service import RulesEngineService
from app.services.webhook_dispatch_service import WebhookDispatchService
from app.services.alert_notification_service import dispatch_alert_event
from app.ml.onnx_inference import OnnxFraudInferenceService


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
    def __init__(self, *, scalar_value: Any = None, execute_items: list[Any] | None = None, recipients: list[Any] | None = None) -> None:
        self._scalar_value = scalar_value
        self._execute_items = execute_items or []
        self._recipients = recipients or []
        self.added: list[Any] = []

    async def scalar(self, *_args: Any, **_kwargs: Any) -> Any:
        return self._scalar_value

    async def execute(self, *_args: Any, **_kwargs: Any) -> _FakeExecuteResult:
        # For webhook dispatch: return configured items.
        # For other dispatch: ignore and return execute_items.
        return _FakeExecuteResult(self._execute_items)

    def add(self, obj: Any) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        return None


@pytest.mark.asyncio
async def test_integrations_disabled_suppresses_email_and_sms(monkeypatch: pytest.MonkeyPatch) -> None:
    recipient = SimpleNamespace(
        id=uuid.uuid4(),
        role="admin",
        is_active=True,
        email="u1@test.local",
        phone="+1555123456",
    )
    session = FakeSession(execute_items=[recipient])

    async def fake_get_notification_settings(_session: Any) -> dict[str, Any]:
        return {
            "channels": {"websocket": True, "in_app": True, "email": True, "sms": True},
            "severity_channels": {"high": {"in_app": True, "email": True, "sms": True}},
            "roles_to_notify": ["admin"],
            "email_from": "alerts@finshield.local",
        }

    async def fake_load_prefs(*_args: Any, **_kwargs: Any) -> dict[Any, Any]:
        return {}

    # Disable integrations.
    async def fake_feature_flags(_session: Any) -> FeatureFlags:
        return FeatureFlags(ml_enabled=True, rules_enabled=True, integrations_enabled=False)

    monkeypatch.setattr(notif_module, "get_notification_settings", fake_get_notification_settings)
    monkeypatch.setattr(notif_module, "_load_user_notification_preferences", fake_load_prefs)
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

    alert = SimpleNamespace(
        id=uuid.uuid4(),
        title="A",
        severity="high",
        status="open",
        alert_type="rule_trigger",
        transaction_id=None,
        entity_id=None,
    )

    await dispatch_alert_event(session=session, alert=alert, event="new_alert")

    # In-app should still be allowed, but external integrations (email/sms) should be suppressed.
    assert email_calls == []
    assert sms_calls == []
    assert len(session.added) == 1


@pytest.mark.asyncio
async def test_webhook_dispatch_skipped_when_integrations_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_feature_flags(_session: Any) -> FeatureFlags:
        return FeatureFlags(ml_enabled=True, rules_enabled=True, integrations_enabled=False)

    monkeypatch.setattr(FeatureFlagService, "get_feature_flags", fake_feature_flags)

    class SessionThatWouldFailIfUsed(FakeSession):
        async def execute(self, *_args: Any, **_kwargs: Any) -> _FakeExecuteResult:
            raise AssertionError("execute should not be called when integrations are disabled")

    session = SessionThatWouldFailIfUsed()

    http_post = AsyncMock()
    monkeypatch.setattr(wh_module.httpx.AsyncClient, "post", http_post)

    await WebhookDispatchService.dispatch(event="system.model_prediction", data={"x": 1}, session=session, timeout_s=0.1)
    assert http_post.call_count == 0


@pytest.mark.asyncio
async def test_fraud_detection_skips_ml_and_rules_when_flags_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_feature_flags(_session: Any) -> FeatureFlags:
        return FeatureFlags(ml_enabled=False, rules_enabled=False, integrations_enabled=False)

    monkeypatch.setattr(FeatureFlagService, "get_feature_flags", fake_feature_flags)

    try_infer = AsyncMock()
    monkeypatch.setattr(OnnxFraudInferenceService, "try_infer", try_infer)

    eval_rules = AsyncMock()
    monkeypatch.setattr(RulesEngineService, "evaluate_active_rules", eval_rules)

    async def fake_build_feature_vector(*_args: Any, **_kwargs: Any) -> Any:
        return SimpleNamespace(features={})

    monkeypatch.setattr(fd_module, "build_feature_vector", fake_build_feature_vector)

    async def fake_get_risk_thresholds(_session: Any) -> RiskThresholds:
        return RiskThresholds(low_max=0.3, medium_max=0.6, high_max=0.8)

    monkeypatch.setattr(fd_module, "get_risk_thresholds", fake_get_risk_thresholds)

    async def fake_log_system_audit(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(fd_module.AuditService, "log_system_audit", fake_log_system_audit)

    sio_emit = AsyncMock()
    monkeypatch.setattr(fd_module.sio, "emit", sio_emit)

    def fake_score_transaction_with_features(*_args: Any, **_kwargs: Any) -> FraudScoreResult:
        return FraudScoreResult(
            overall_score=0.1,
            component_scores={
                "ml_score": 0.1,
                "rule_score": 0.0,
                "velocity_score": 0.0,
                "behavioral_score": 0.0,
                "network_score": 0.0,
                "entity_history_score": 0.0,
                "watchlist_score": 0.0,
            },
            risk_factors=[],
            risk_level=TxRiskLevel.low,
            status=TransactionStatus.completed,
            alert_created=False,
            alert_severity=AlertSeverity.low,
            alert_type=AlertType.ml_detection,
        )

    monkeypatch.setattr(
        FraudDetectionService,
        "score_transaction_with_features",
        staticmethod(fake_score_transaction_with_features),
    )

    class SeqSession(FakeSession):
        async def scalar(self, *_args: Any, **_kwargs: Any) -> Any:
            # Used by auto_block_threshold lookup.
            return SimpleNamespace(value=0.9)

        async def execute(self, *_args: Any, **_kwargs: Any) -> _FakeExecuteResult:
            # Used by history_rows query.
            return _FakeExecuteResult([])

        def add(self, obj: Any) -> None:
            # Collect adds for debugging if needed.
            self.added.append(obj)

    session = SeqSession()

    now = datetime.datetime.now(datetime.timezone.utc)
    entity = SimpleNamespace(
        id=uuid.uuid4(),
        risk_score=0.0,
        risk_level=EntityRiskLevel.low,
        is_watchlisted=False,
        created_at=now - datetime.timedelta(days=1),
    )
    tx = SimpleNamespace(
        id=uuid.uuid4(),
        external_id="tx-x",
        source_entity_id=entity.id,
        destination_entity_id=None,
        amount=100.0,
        currency="USD",
        transaction_type=TransactionType.payment,
        channel=Channel.online,
        status=TransactionStatus.completed,
        risk_level=TxRiskLevel.low,
        fraud_score=0.0,
        processed_at=now,
        created_at=now,
        country_code="US",
        merchant_category_code="1234",
        merchant_category_code_risk=None,
        merchant_category_code_hash=None,
    )

    await FraudDetectionService.process_ingest(session, tx=tx, entity=entity)  # type: ignore[arg-type]

    assert try_infer.call_count == 0
    assert eval_rules.call_count == 0
    # Webhooks are also gated by integrations_enabled=False => should not call webhook dispatch.
    assert sio_emit.call_count == 1

