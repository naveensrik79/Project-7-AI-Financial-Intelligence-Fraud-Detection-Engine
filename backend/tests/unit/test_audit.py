from __future__ import annotations

import asyncio
import datetime
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies import get_current_principal, get_current_user
from app.api.router import api_router
from app.api.v1.audit import _build_audit_filter_clauses
from app.core.access_control import ensure_audit_read
from app.db.database import get_db
from app.ml.feature_engineering import FeatureEngineeringResult
from app.models.audit_log import AuditLog
from app.models.fraud_alert import AlertSeverity, AlertStatus, AlertType
from app.models.rule import Rule, RuleCategory, RuleSeverity
from app.models.transaction import Channel, TransactionStatus, TransactionType
from app.models.entity import Entity, EntityType
from app.models.ml_model import MLModel, MLModelStatus, MLModelType
from app.ml.onnx_inference import InferenceTopFeature, OnnxInferenceResult
from app.services.audit_service import AuditService
from app.services.fraud_detection_service import FraudDetectionService
from app.services.risk_scoring_service import RiskThresholds
from app.services.rules_engine_service import RulesEngineService


class _FakeExecuteResult:
    def __init__(self, items: list[Any]):
        self._items = items

    def scalars(self) -> "_FakeExecuteResult":
        return self

    def all(self) -> list[Any]:
        return self._items


class FakeSession:
    def __init__(self, *, scalar_value: Any = 0, execute_items: list[Any] | None = None):
        self.scalar_value = scalar_value
        self.execute_items = execute_items or []
        self.added: list[Any] = []

    async def scalar(self, *_args: Any, **_kwargs: Any) -> Any:
        return self.scalar_value

    async def execute(self, *_args: Any, **_kwargs: Any) -> Any:
        return _FakeExecuteResult(self.execute_items)

    def add(self, obj: Any) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        # Simulate id defaults for append-only / immutable behavior.
        for o in self.added:
            if hasattr(o, "id") and getattr(o, "id", None) is None:
                setattr(o, "id", uuid.uuid4())

    async def commit(self) -> None:
        return None

    def begin_nested(self) -> "FakeSession":
        return self

    async def __aenter__(self) -> "FakeSession":
        return self

    async def __aexit__(self, *_args: Any) -> None:
        return None


def _utc(dt: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(dt.replace("Z", "+00:00"))


def test_build_audit_filter_clauses_full_set() -> None:
    user_id = uuid.uuid4()
    resource_id = uuid.uuid4()
    date_from = _utc("2026-03-01T00:00:00Z")
    date_to = _utc("2026-03-02T00:00:00Z")

    clauses = _build_audit_filter_clauses(
        user_id=user_id,
        action="read:transactions",
        resource_type="transactions",
        resource_id=resource_id,
        date_from=date_from,
        date_to=date_to,
    )

    # user_id, action, resource_type, resource_id, created_at>=, created_at<=
    assert len(clauses) == 6

    left_keys = {getattr(c.left, "key", None) for c in clauses}
    assert "user_id" in left_keys
    assert "action" in left_keys
    assert "resource_type" in left_keys
    assert "resource_id" in left_keys
    assert "created_at" in left_keys


def test_audit_service_sanitizes_details() -> None:
    fake = FakeSession()
    when = _utc("2026-03-01T12:34:56Z")
    other = uuid.uuid4()

    asyncio.run(
        AuditService.log_system_audit(
            fake,
            action="system.test",
            resource_type="transaction",
            resource_id=uuid.uuid4(),
            details={"when": when, "other_uuid": other},
            commit=False,
        )
    )

    assert len(fake.added) == 1
    audit = fake.added[0]
    assert isinstance(audit, AuditLog)
    assert audit.user_id is None
    assert audit.details is not None
    assert audit.details["when"] == when.isoformat()
    assert audit.details["other_uuid"] == str(other)


def test_audit_endpoints_rbac_protected() -> None:
    app = FastAPI()
    app.include_router(api_router, prefix="/api/v1")

    async def override_get_db():
        yield FakeSession()

    def _principal(role: str) -> dict[str, Any]:
        return {
            "auth": "jwt",
            "id": str(uuid.uuid4()),
            "email": "user@test.local",
            "role": role,
            "scopes": [],
            "api_key_id": None,
        }

    # viewer should be blocked by ensure_audit_read
    async def _get_principal_viewer() -> dict[str, Any]:
        return _principal("viewer")

    app.dependency_overrides[get_current_principal] = _get_principal_viewer
    app.dependency_overrides[get_db] = override_get_db

    client = TestClient(app)
    res = client.get("/api/v1/audit?page=1&page_size=10")
    assert res.status_code == 403


def test_rules_engine_audit_hook_called(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run() -> None:
        # Patch audit logger and force rule match.
        from app.services import audit_service as audit_service_module

        audit_mock = AsyncMock()
        monkeypatch.setattr(audit_service_module.AuditService, "log_system_audit", audit_mock)

        from app.services import rules_engine_service as rules_engine_module

        monkeypatch.setattr(rules_engine_module, "evaluate_rule_conditions", lambda *_args, **_kwargs: True)

        tx = SimpleNamespace(
            id=uuid.uuid4(),
            processed_at=_utc("2026-03-01T10:00:00Z"),
            amount=1000.0,
            fraud_score=0.1,
            risk_level=None,
            status=TransactionStatus.completed,
            channel=Channel.online,
            transaction_type=TransactionType.payment,
            country_code="US",
            merchant_category_code="1234",
        )
        entity = SimpleNamespace(
            id=uuid.uuid4(),
            country_code="US",
            kyc_status=None,
            risk_score=0.1,
            created_at=_utc("2026-01-01T00:00:00Z"),
        )

        rule = Rule(
            id=uuid.uuid4(),
            name="r1",
            description=None,
            category=RuleCategory.velocity,
            conditions={"type": "velocity"},
            actions={"create_alert": True, "flag_for_review": True},
            severity=RuleSeverity.high,
            is_active=True,
            priority=100,
            hit_count=0,
            false_positive_rate=None,
            created_by=None,
            created_at=_utc("2026-01-01T00:00:00Z"),
        )
        fake_session = FakeSession(execute_items=[rule])

        await RulesEngineService.evaluate_active_rules(
            session=fake_session,
            tx=tx,  # type: ignore[arg-type]
            entity=entity,  # type: ignore[arg-type]
            features=None,
            persist_metrics=False,
        )

        assert audit_mock.await_count >= 1
        assert any(call.kwargs.get("action") == "system.rule_execution" for call in audit_mock.await_args_list)

    asyncio.run(run())


def test_fraud_detection_audit_hooks_called(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run() -> None:
        # Patch audit logger.
        from app.services import audit_service as audit_service_module

        audit_mock = AsyncMock()
        monkeypatch.setattr(audit_service_module.AuditService, "log_system_audit", audit_mock)

        # Patch feature engineering and risk thresholds.
        import app.services.fraud_detection_service as fds_module

        async def fake_build_feature_vector(*_args: Any, **_kwargs: Any) -> FeatureEngineeringResult:
            return FeatureEngineeringResult(features={"amount_zscore": 0.0}, feature_order=["amount_zscore"])

        monkeypatch.setattr(fds_module, "build_feature_vector", fake_build_feature_vector)

        async def fake_get_risk_thresholds(_session: Any) -> RiskThresholds:
            return RiskThresholds(low_max=0.3, medium_max=0.6, high_max=0.8)

        monkeypatch.setattr(fds_module, "get_risk_thresholds", fake_get_risk_thresholds)

        # Patch ONNX inference to always return valid probabilities.
        import app.ml.onnx_inference as onnx_module

        async def fake_try_infer(*_args: Any, model: MLModel, **_kwargs: Any) -> OnnxInferenceResult:
            fraud_prob = {
                MLModelType.fraud_classifier: 0.9,
                MLModelType.anomaly_detector: 0.2,
                MLModelType.behavioral_profiler: 0.1,
                MLModelType.risk_scorer: 0.8,
            }.get(model.model_type, 0.5)
            return OnnxInferenceResult(
                model_id=str(model.id),
                model_version=model.version,
                model_type=str(model.model_type.value if hasattr(model.model_type, "value") else model.model_type),
                fraud_probability=float(fraud_prob),
                top_features=[],
                explanation_method="permutation",
            )

        monkeypatch.setattr(onnx_module.OnnxFraudInferenceService, "try_infer", fake_try_infer)

        # Patch rules evaluation so we don't need full rule engine for this test.
        from app.services import rules_engine_service as rules_engine_module

        fake_rules_eval = rules_engine_module.RulesEvaluationResult(
            rule_score=0.8,
            matched_rule_ids=[str(uuid.uuid4())],
            actions_taken=["create_alert"],
            risk_score_adjustment=0.0,
            created_alerts=[],
        )

        async def fake_evaluate_active_rules(*_args: Any, **_kwargs: Any) -> rules_engine_module.RulesEvaluationResult:
            return fake_rules_eval

        monkeypatch.setattr(rules_engine_module.RulesEngineService, "evaluate_active_rules", fake_evaluate_active_rules)

        # Patch scoring to guarantee alert_created True.
        def fake_score_transaction_with_features(*_args: Any, **_kwargs: Any) -> Any:
            from app.services.fraud_detection_service import FraudScoreResult
            from app.models.transaction import RiskLevel as TxRiskLevel

            return FraudScoreResult(
                overall_score=0.95,
                component_scores={"ml_score": 0.9, "rule_score": 0.7, "velocity_score": 0.1, "behavioral_score": 0.1, "network_score": 0.1},
                risk_factors=["t"],
                risk_level=TxRiskLevel.critical,
                status=TransactionStatus.blocked,
                alert_created=True,
                alert_severity=AlertSeverity.critical,
                alert_type=AlertType.rule_trigger,
            )

        monkeypatch.setattr(fds_module.FraudDetectionService, "score_transaction_with_features", staticmethod(fake_score_transaction_with_features))

        # Patch websocket emits and alert notifications to be no-ops.
        monkeypatch.setattr(fds_module.sio, "emit", AsyncMock())
        monkeypatch.setattr(fds_module, "dispatch_alert_event", AsyncMock())

        # Fake session with sequential model returns.
        classifier = MLModel(
            id=uuid.uuid4(),
            name="c",
            model_type=MLModelType.fraud_classifier,
            version="1",
            status=MLModelStatus.active,
            framework="xgb",
            metrics={},
            parameters={"input_features": ["amount_zscore"]},
            artifact_path="ml-models/fraud-classifier-1.onnx",
            training_dataset_info=None,
            promoted_at=None,
            promoted_by=None,
        )
        anomaly = MLModel(
            id=uuid.uuid4(),
            name="a",
            model_type=MLModelType.anomaly_detector,
            version="1",
            status=MLModelStatus.active,
            framework="iforest",
            metrics={},
            parameters={"input_features": ["amount_zscore"]},
            artifact_path="ml-models/anomaly-detector-1.onnx",
            training_dataset_info=None,
            promoted_at=None,
            promoted_by=None,
        )
        behavioral = MLModel(
            id=uuid.uuid4(),
            name="b",
            model_type=MLModelType.behavioral_profiler,
            version="1",
            status=MLModelStatus.active,
            framework="nn",
            metrics={},
            parameters={"input_features": ["amount_zscore"]},
            artifact_path="ml-models/behavioral-profiler-1.onnx",
            training_dataset_info=None,
            promoted_at=None,
            promoted_by=None,
        )
        risk = MLModel(
            id=uuid.uuid4(),
            name="r",
            model_type=MLModelType.risk_scorer,
            version="1",
            status=MLModelStatus.active,
            framework="xgb",
            metrics={},
            parameters={"input_features": ["amount_zscore"]},
            artifact_path="ml-models/risk-scorer-1.onnx",
            training_dataset_info=None,
            promoted_at=None,
            promoted_by=None,
        )

        class SeqSession(FakeSession):
            def __init__(self) -> None:
                super().__init__(scalar_value=None, execute_items=[])
                self._scalar_seq = [classifier, anomaly, behavioral, risk]

            async def scalar(self, *_args: Any, **_kwargs: Any) -> Any:
                return self._scalar_seq.pop(0) if self._scalar_seq else None

        session = SeqSession()
        entity = SimpleNamespace(id=uuid.uuid4(), risk_score=0.1, risk_level=None, is_watchlisted=False, created_at=_utc("2026-01-01T00:00:00Z"))
        tx = SimpleNamespace(
            id=uuid.uuid4(),
            external_id="tx-x",
            source_entity_id=entity.id,
            destination_entity_id=None,
            amount=100.0,
            currency="USD",
            transaction_type=TransactionType.payment,
            channel=Channel.online,
            status=TransactionStatus.flagged,
            risk_level=None,
            fraud_score=0.1,
            processed_at=_utc("2026-03-01T10:00:00Z"),
            created_at=_utc("2026-03-01T10:00:00Z"),
            country_code="US",
            merchant_category_code="1234",
            merchant_category_code_hash=None,
            merchant_category_code_risk=None,
        )

        await FraudDetectionService.process_ingest(session, tx=tx, entity=entity)  # type: ignore[arg-type]

        actions = [call.kwargs.get("action") for call in audit_mock.await_args_list]
        assert "system.model_prediction" in actions
        assert "system.alert_created" in actions

    asyncio.run(run())

