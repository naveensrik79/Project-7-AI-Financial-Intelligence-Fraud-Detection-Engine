from __future__ import annotations

import asyncio
import datetime
import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entity import Entity, RiskLevel as EntityRiskLevel
from app.models.transaction import Transaction, TransactionStatus, RiskLevel as TxRiskLevel
from app.models.fraud_alert import FraudAlert, AlertSeverity, AlertStatus, AlertType
from app.models.risk_score import RiskScore
from app.models.ml_model import MLModel, MLModelStatus, MLModelType
from app.models.system_setting import SystemSetting
from app.streaming.websocket_manager import sio
from app.ml.onnx_inference import OnnxFraudInferenceService
from app.ml.feature_engineering import build_feature_vector
from app.services.rules_engine_service import RulesEngineService
from app.services.alert_notification_service import dispatch_alert_event
from app.services.risk_scoring_service import RiskThresholds, classify_risk, get_risk_thresholds
from app.services.audit_service import AuditService
from app.services.webhook_dispatch_service import WebhookDispatchService
from app.services.alert_auto_assignment_service import AlertAutoAssignmentService
from app.services.feature_flag_service import FeatureFlagService, FeatureFlags

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FraudScoreResult:
    overall_score: float
    component_scores: Dict[str, float]
    risk_factors: List[str]
    risk_level: TxRiskLevel
    status: TransactionStatus
    alert_created: bool
    alert_severity: AlertSeverity
    alert_type: AlertType


class FraudDetectionService:
    """Transaction scoring + persistence.

    This implementation follows PRD decision thresholds:
    - <0.3 PASS
    - 0.3-0.6 FLAG (review)
    - 0.6-0.8 ALERT (high)
    - >=0.8 BLOCK + ALERT (critical)
    """

    LOW_MAX = 0.3
    MEDIUM_MAX = 0.6
    HIGH_MAX = 0.8

    @staticmethod
    def score_transaction(
        tx: Transaction,
        *,
        auto_block_threshold: float | None = None,
    ) -> FraudScoreResult:
        ml_score = float(tx.fraud_score) if tx.fraud_score is not None else 0.0
        tx_status_val = str(tx.status.value if hasattr(tx.status, "value") else tx.status)

        # Rules-only signals (contract-first placeholder).
        # Boost rules-driven signal for already-flagged transactions so
        # composite scoring can reach the "blocked" decision band.
        rule_score = 0.9 if tx_status_val == TransactionStatus.flagged.value else 0.2
        amount_score = 0.4 if tx.amount is not None and float(tx.amount) >= 10000 else 0.1
        channel_score = 0.25 if str(tx.channel.value if hasattr(tx.channel, "value") else tx.channel) in {"wire"} else 0.1

        # Component scores (normalize-ish to 0..1).
        component_scores = {
            "ml_score": max(0.0, min(1.0, ml_score)),
            "rule_score": max(0.0, min(1.0, rule_score)),
            "velocity_score": 0.1,
            "behavioral_score": 0.1,
            "network_score": 0.1,
        }

        # Weighted aggregation.
        overall = 0.55 * component_scores["ml_score"] + 0.35 * component_scores["rule_score"] + 0.10 * max(
            component_scores["velocity_score"], component_scores["behavioral_score"], component_scores["network_score"]
        )
        overall = max(0.0, min(1.0, float(overall)))

        if overall >= FraudDetectionService.HIGH_MAX:
            status = TransactionStatus.blocked
            risk_level = TxRiskLevel.critical
            alert_severity = AlertSeverity.critical
        elif overall >= FraudDetectionService.MEDIUM_MAX:
            status = TransactionStatus.flagged
            risk_level = TxRiskLevel.high
            alert_severity = AlertSeverity.high
        elif overall >= FraudDetectionService.LOW_MAX:
            status = TransactionStatus.flagged
            risk_level = TxRiskLevel.medium
            alert_severity = AlertSeverity.medium
        else:
            status = TransactionStatus.completed
            risk_level = TxRiskLevel.low
            alert_severity = AlertSeverity.low

        # Optional auto-block override (F14.2): force "blocked/critical" if overall crosses the threshold.
        if auto_block_threshold is not None and overall >= float(auto_block_threshold):
            status = TransactionStatus.blocked
            risk_level = TxRiskLevel.critical
            alert_severity = AlertSeverity.critical

        alert_created = status == TransactionStatus.blocked or overall >= FraudDetectionService.MEDIUM_MAX
        alert_type = AlertType.rule_trigger if status == TransactionStatus.blocked else AlertType.ml_detection

        risk_factors = []
        if ml_score >= 0.5:
            risk_factors.append("ml_score_high")
        if tx_status_val == TransactionStatus.flagged.value:
            risk_factors.append("flagged_input_status")
        if tx.amount is not None and float(tx.amount) >= 10000:
            risk_factors.append("high_amount")

        return FraudScoreResult(
            overall_score=overall,
            component_scores=component_scores,
            risk_factors=risk_factors,
            risk_level=risk_level,
            status=status,
            alert_created=alert_created,
            alert_severity=alert_severity,
            alert_type=alert_type,
        )

    @staticmethod
    def _clamp01(v: float) -> float:
        return max(0.0, min(1.0, v))

    @staticmethod
    def score_transaction_with_features(
        tx: Transaction,
        features: dict[str, float],
        anomaly_score: float | None = None,
        behavioral_model_score: float | None = None,
        rule_score_override: float | None = None,
        risk_score_adjustment: float = 0.0,
        entity_history_score: float = 0.0,
        watchlist_score: float = 0.0,
        thresholds: RiskThresholds | None = None,
        *,
        auto_block_threshold: float | None = None,
    ) -> FraudScoreResult:
        """
        Feature-aware scoring used during ingest (F2.2/F2.3/F2.4).

        Unit tests still validate the simpler `score_transaction` contract.
        """
        ml_score = float(tx.fraud_score) if tx.fraud_score is not None else 0.0
        tx_status_val = str(tx.status.value if hasattr(tx.status, "value") else tx.status)
        is_flagged_input = tx_status_val == TransactionStatus.flagged.value

        # Rules-only signals (preserve existing behavior):
        rule_score = (
            FraudDetectionService._clamp01(float(rule_score_override))
            if rule_score_override is not None
            else (0.9 if is_flagged_input else 0.2)
        )

        # Velocity / behavioral / network scores from features.
        count_24h = float(features.get("entity_count_24h", 0.0))
        sum_24h = float(features.get("entity_sum_amount_24h", 0.0))
        velocity_score = FraudDetectionService._clamp01(count_24h / 20.0) * 0.6 + FraudDetectionService._clamp01(sum_24h / 50000.0) * 0.4

        z = float(features.get("amount_zscore", 0.0))
        is_new_device = float(features.get("is_new_device", 0.0))
        behavioral_score = FraudDetectionService._clamp01(abs(z) / 3.0) * 0.7 + FraudDetectionService._clamp01(is_new_device) * 0.3
        if anomaly_score is not None:
            # Blend anomaly model output into behavioral deviation score.
            behavioral_score = FraudDetectionService._clamp01(behavioral_score * 0.7 + FraudDetectionService._clamp01(anomaly_score) * 0.3)
        if behavioral_model_score is not None:
            behavioral_score = FraudDetectionService._clamp01(behavioral_score * 0.7 + FraudDetectionService._clamp01(behavioral_model_score) * 0.3)

        net_in = float(features.get("net_in_degree_proxy_30d", 0.0))
        net_out = float(features.get("net_out_degree_proxy_30d", 0.0))
        network_score = FraudDetectionService._clamp01((net_in + net_out) / 50.0)

        component_scores = {
            "ml_score": FraudDetectionService._clamp01(ml_score),
            "rule_score": FraudDetectionService._clamp01(rule_score),
            "velocity_score": FraudDetectionService._clamp01(velocity_score),
            "behavioral_score": FraudDetectionService._clamp01(behavioral_score),
            "network_score": FraudDetectionService._clamp01(network_score),
            "entity_history_score": FraudDetectionService._clamp01(entity_history_score),
            "watchlist_score": FraudDetectionService._clamp01(watchlist_score),
        }

        overall = (
            0.42 * component_scores["ml_score"]
            + 0.22 * component_scores["rule_score"]
            + 0.10 * component_scores["velocity_score"]
            + 0.10 * component_scores["behavioral_score"]
            + 0.08 * component_scores["network_score"]
            + 0.04 * component_scores["entity_history_score"]
            + 0.04 * component_scores["watchlist_score"]
        )
        if risk_score_adjustment:
            overall += float(risk_score_adjustment)
        overall = max(0.0, min(1.0, float(overall)))
        t = thresholds or RiskThresholds(FraudDetectionService.LOW_MAX, FraudDetectionService.MEDIUM_MAX, FraudDetectionService.HIGH_MAX)
        classified = classify_risk(overall, t)
        if classified == EntityRiskLevel.critical:
            status, risk_level, alert_severity = (
                TransactionStatus.blocked,
                TxRiskLevel.critical,
                AlertSeverity.critical,
            )
        elif classified == EntityRiskLevel.high:
            status, risk_level, alert_severity = TransactionStatus.flagged, TxRiskLevel.high, AlertSeverity.high
        elif classified == EntityRiskLevel.medium:
            status, risk_level, alert_severity = TransactionStatus.flagged, TxRiskLevel.medium, AlertSeverity.medium
        else:
            status, risk_level, alert_severity = TransactionStatus.completed, TxRiskLevel.low, AlertSeverity.low

        # Optional auto-block override (F14.2): force "blocked/critical" if overall crosses the threshold.
        if auto_block_threshold is not None and overall >= float(auto_block_threshold):
            status, risk_level, alert_severity = TransactionStatus.blocked, TxRiskLevel.critical, AlertSeverity.critical

        alert_created = status == TransactionStatus.blocked or overall >= FraudDetectionService.MEDIUM_MAX
        alert_type = AlertType.rule_trigger if status == TransactionStatus.blocked else AlertType.ml_detection

        risk_factors: list[str] = []
        if ml_score >= 0.5:
            risk_factors.append("ml_score_high")
        if is_flagged_input:
            risk_factors.append("flagged_input_status")
        if tx.amount is not None and float(tx.amount) >= 10000:
            risk_factors.append("high_amount")
        if abs(z) >= 2:
            risk_factors.append("behavioral_amount_deviation")
        if is_new_device >= 1:
            risk_factors.append("new_device")
        if (net_in + net_out) >= 20:
            risk_factors.append("network_high_degree")
        if anomaly_score is not None and anomaly_score >= 0.7:
            risk_factors.append("anomaly_detected")
        if behavioral_model_score is not None and behavioral_model_score >= 0.7:
            risk_factors.append("behavioral_model_flag")
        if watchlist_score >= 1:
            risk_factors.append("watchlist_match")
        if entity_history_score >= 0.7:
            risk_factors.append("entity_history_high")

        return FraudScoreResult(
            overall_score=overall,
            component_scores=component_scores,
            risk_factors=risk_factors,
            risk_level=risk_level,
            status=status,
            alert_created=alert_created,
            alert_severity=alert_severity,
            alert_type=alert_type,
        )

    @staticmethod
    def _entity_risk_level(score: float) -> EntityRiskLevel:
        if score >= FraudDetectionService.HIGH_MAX:
            return EntityRiskLevel.critical
        if score >= FraudDetectionService.MEDIUM_MAX:
            return EntityRiskLevel.high
        if score >= FraudDetectionService.LOW_MAX:
            return EntityRiskLevel.medium
        return EntityRiskLevel.low

    @staticmethod
    async def process_ingest(session: AsyncSession, *, tx: Transaction, entity: Entity) -> Tuple[RiskScore | None, FraudAlert | None]:
        # Best-effort ONNX inference (F2.1/F2.9):
        # - If an active ONNX artifact exists and the input schema matches,
        #   we overwrite `tx.fraud_score` before scoring.
        # - If not, we fall back to whatever `tx.fraud_score` was provided.
        flags: FeatureFlags = FeatureFlags()
        try:
            flags = await FeatureFlagService.get_feature_flags(session)
        except Exception:
            # Best-effort: default feature flags if loading fails.
            pass
        ml_inference = None
        anomaly_inference = None
        behavioral_inference = None
        risk_scorer_inference = None
        rules_eval = None
        features_res = None

        # IMPORTANT: Ensure the transaction INSERT is executed before we create a SAVEPOINT.
        # Otherwise, a rollback to this savepoint during best-effort inference can remove the
        # pending `transactions` row, causing the API to return an id that doesn't exist.
        await session.flush()

        try:
            # Isolate best-effort feature engineering + inference from aborting
            # the outer ingestion transaction. If any DB error occurs here,
            # rolling back to a savepoint keeps the rest of ingestion usable.
            async with session.begin_nested():
                # Feature engineering for velocity/behavior/network proxies.
                features_res = await build_feature_vector(session=session, tx=tx, entity=entity)
                classifier_prob = None

                # F14.7: gate ML inference.
                if flags.ml_enabled:
                    classifier = await session.scalar(
                        select(MLModel)
                        .where(MLModel.status == MLModelStatus.active)
                        .where(MLModel.model_type == MLModelType.fraud_classifier)
                        .limit(1)
                    )
                    if classifier is not None:
                        ml_inference = await OnnxFraudInferenceService.try_infer(
                            session=session,
                            tx=tx,
                            entity=entity,
                            model=classifier,
                            features_res=features_res,
                            compute_top_features=False,
                        )
                    classifier_prob = float(ml_inference.fraud_probability) if ml_inference is not None else None

                    # Also try an active ONNX anomaly detector (F2.2) if present.
                    anomaly_model = await session.scalar(
                        select(MLModel)
                        .where(MLModel.status == MLModelStatus.active)
                        .where(MLModel.model_type == MLModelType.anomaly_detector)
                        .limit(1)
                    )
                    if anomaly_model is not None:
                        anomaly_inference = await OnnxFraudInferenceService.try_infer(
                            session=session,
                            tx=tx,
                            entity=entity,
                            model=anomaly_model,
                            features_res=features_res,
                            compute_top_features=False,
                        )

                    behavioral_model = await session.scalar(
                        select(MLModel)
                        .where(MLModel.status == MLModelStatus.active)
                        .where(MLModel.model_type == MLModelType.behavioral_profiler)
                        .limit(1)
                    )
                    if behavioral_model is not None:
                        behavioral_inference = await OnnxFraudInferenceService.try_infer(
                            session=session,
                            tx=tx,
                            entity=entity,
                            model=behavioral_model,
                            features_res=features_res,
                            compute_top_features=False,
                        )

                    risk_model = await session.scalar(
                        select(MLModel)
                        .where(MLModel.status == MLModelStatus.active)
                        .where(MLModel.model_type == MLModelType.risk_scorer)
                        .limit(1)
                    )
                    if risk_model is not None:
                        risk_scorer_inference = await OnnxFraudInferenceService.try_infer(
                            session=session,
                            tx=tx,
                            entity=entity,
                            model=risk_model,
                            features_res=features_res,
                            compute_top_features=False,
                        )

                    # Blend ML classifier and risk scorer into the transaction fraud score.
                    risk_prob = float(risk_scorer_inference.fraud_probability) if risk_scorer_inference is not None else None
                    if classifier_prob is not None and risk_prob is not None:
                        tx.fraud_score = 0.5 * classifier_prob + 0.5 * risk_prob
                    elif risk_prob is not None:
                        tx.fraud_score = risk_prob
                    elif classifier_prob is not None:
                        tx.fraud_score = classifier_prob

                # F14.7: gate rules evaluation.
                if flags.rules_enabled:
                    rules_eval = await RulesEngineService.evaluate_active_rules(
                        session=session,
                        tx=tx,
                        entity=entity,
                        features=features_res.features if features_res is not None else None,
                        # Best-effort scoring should not persist heavy rule telemetry here;
                        # persisting logs can fail due to schema/config mismatches and
                        # (with asyncpg) may still poison the outer transaction.
                        persist_metrics=False,
                    )
        except Exception:
            # Never fail ingestion if inference isn't available.
            logger.exception("process_ingest best-effort inference/rules evaluation failed")
            ml_inference = None
            features_res = None
            anomaly_inference = None
            behavioral_inference = None
            risk_scorer_inference = None
            rules_eval = None

        # Score using feature-aware component scores when feature engineering succeeded.
        thresholds = await get_risk_thresholds(session)
        auto_block_row = await session.scalar(select(SystemSetting).where(SystemSetting.key == "auto_block_threshold"))
        auto_block_threshold: float = 0.8
        if auto_block_row is not None and isinstance(getattr(auto_block_row, "value", None), (int, float)):
            auto_block_threshold = float(auto_block_row.value)
        history_rows = (
            await session.execute(
                select(RiskScore).where(RiskScore.entity_id == entity.id).order_by(RiskScore.created_at.desc()).limit(20)
            )
        ).scalars().all()
        entity_history_score = (
            sum(float(r.overall_score) for r in history_rows) / len(history_rows)
            if history_rows
            else float(entity.risk_score or 0.0)
        )
        watchlist_score = 1.0 if bool(entity.is_watchlisted) else 0.0
        if features_res is not None:
            result = FraudDetectionService.score_transaction_with_features(
                tx,
                features_res.features,
                anomaly_score=(anomaly_inference.fraud_probability if anomaly_inference is not None else None),
                behavioral_model_score=(behavioral_inference.fraud_probability if behavioral_inference is not None else None),
                rule_score_override=(rules_eval.rule_score if rules_eval is not None else None),
                risk_score_adjustment=(rules_eval.risk_score_adjustment if rules_eval is not None else 0.0),
                entity_history_score=entity_history_score,
                watchlist_score=watchlist_score,
                thresholds=thresholds,
                auto_block_threshold=auto_block_threshold,
            )
        else:
            result = FraudDetectionService.score_transaction(tx, auto_block_threshold=auto_block_threshold)

        # System audit: persist model prediction summary (F12.2).
        # Best-effort only; audit failures must never block ingest.
        try:
            await AuditService.log_system_audit(
                session,
                action="system.model_prediction",
                resource_type="transaction",
                resource_id=tx.id,
                details={
                    "classifier": (
                        {
                            "model_id": ml_inference.model_id,
                            "model_version": ml_inference.model_version,
                            "model_type": ml_inference.model_type,
                            "fraud_probability": float(ml_inference.fraud_probability),
                        }
                        if ml_inference is not None
                        else None
                    ),
                    "anomaly_detector": (
                        {
                            "model_id": anomaly_inference.model_id,
                            "model_version": anomaly_inference.model_version,
                            "model_type": anomaly_inference.model_type,
                            "anomaly_score": float(anomaly_inference.fraud_probability),
                        }
                        if anomaly_inference is not None
                        else None
                    ),
                    "behavioral_profiler": (
                        {
                            "model_id": behavioral_inference.model_id,
                            "model_version": behavioral_inference.model_version,
                            "model_type": behavioral_inference.model_type,
                            "behavioral_score": float(behavioral_inference.fraud_probability),
                        }
                        if behavioral_inference is not None
                        else None
                    ),
                    "risk_scorer": (
                        {
                            "model_id": risk_scorer_inference.model_id,
                            "model_version": risk_scorer_inference.model_version,
                            "model_type": risk_scorer_inference.model_type,
                            "risk_score_output": float(risk_scorer_inference.fraud_probability),
                        }
                        if risk_scorer_inference is not None
                        else None
                    ),
                    "decision": {
                        "overall_score": float(result.overall_score),
                        "risk_level": str(result.risk_level.value if hasattr(result.risk_level, "value") else result.risk_level),
                        "status": str(result.status.value if hasattr(result.status, "value") else result.status),
                        "alert_created": bool(result.alert_created),
                        "alert_severity": str(
                            result.alert_severity.value
                            if hasattr(result.alert_severity, "value")
                            else result.alert_severity
                        ),
                        "alert_type": str(result.alert_type.value if hasattr(result.alert_type, "value") else result.alert_type),
                    },
                },
                commit=False,
            )
        except Exception:
            logger.exception("process_ingest system audit (model_prediction) failed")
            pass

        # System webhook: model prediction (F13.4/F13.6/F13.7).
        # Best-effort: never block ingest.
        try:
            if flags.integrations_enabled:
                asyncio.create_task(
                    WebhookDispatchService.dispatch(
                        event="system.model_prediction",
                        data={
                            "transaction_id": str(tx.id),
                            "overall_score": float(result.overall_score),
                            "risk_level": str(result.risk_level.value if hasattr(result.risk_level, "value") else result.risk_level),
                            "status": str(result.status.value if hasattr(result.status, "value") else result.status),
                            "alert_created": bool(result.alert_created),
                            "alert_severity": str(
                                result.alert_severity.value
                                if hasattr(result.alert_severity, "value")
                                else result.alert_severity
                            ),
                            "alert_type": str(result.alert_type.value if hasattr(result.alert_type, "value") else result.alert_type),
                            "classifier": (
                                {
                                    "model_id": ml_inference.model_id,
                                    "model_version": ml_inference.model_version,
                                    "model_type": ml_inference.model_type,
                                    "fraud_probability": float(ml_inference.fraud_probability),
                                }
                                if ml_inference is not None
                                else None
                            ),
                            "anomaly_detector": (
                                {
                                    "model_id": anomaly_inference.model_id,
                                    "model_version": anomaly_inference.model_version,
                                    "model_type": anomaly_inference.model_type,
                                    "anomaly_score": float(anomaly_inference.fraud_probability),
                                }
                                if anomaly_inference is not None
                                else None
                            ),
                            "behavioral_profiler": (
                                {
                                    "model_id": behavioral_inference.model_id,
                                    "model_version": behavioral_inference.model_version,
                                    "model_type": behavioral_inference.model_type,
                                    "behavioral_score": float(behavioral_inference.fraud_probability),
                                }
                                if behavioral_inference is not None
                                else None
                            ),
                            "risk_scorer": (
                                {
                                    "model_id": risk_scorer_inference.model_id,
                                    "model_version": risk_scorer_inference.model_version,
                                    "model_type": risk_scorer_inference.model_type,
                                    "risk_score_output": float(risk_scorer_inference.fraud_probability),
                                }
                                if risk_scorer_inference is not None
                                else None
                            ),
                        },
                    )
                )
        except Exception:
            pass

        # Update decision outputs on the transaction.
        tx.fraud_score = result.component_scores["ml_score"]
        tx.risk_level = result.risk_level
        tx.status = result.status

        # Persist risk score history.
        risk_row = RiskScore(
            entity_id=entity.id,
            transaction_id=tx.id,
            overall_score=result.overall_score,
            component_scores=result.component_scores,
            risk_factors=result.risk_factors,
            model_version=(
                f"onnx:{ml_inference.model_type}:{ml_inference.model_version}"
                if ml_inference is not None
                else "rules-only"
            ),
            explanation=(
                f"Composite score using ONNX fraud_probability={ml_inference.fraud_probability:.4f}."
                if ml_inference is not None
                else "Composite risk score computed via rules-only placeholder."
            ),
            created_at=datetime.datetime.now(datetime.timezone.utc),
        )
        session.add(risk_row)

        alert_row: FraudAlert | None = None
        if result.alert_created:
            alert_row = FraudAlert(
                transaction_id=tx.id,
                entity_id=entity.id,
                alert_type=result.alert_type,
                severity=result.alert_severity,
                status=AlertStatus.open,
                title="Fraud suspicion detected",
                description=f"Transaction scored {result.overall_score:.4f} (threshold-based decision).",
                confidence_score=result.overall_score,
                evidence={
                    "component_scores": result.component_scores,
                    "risk_factors": result.risk_factors,
                    "matched_rule_ids": (rules_eval.matched_rule_ids if rules_eval is not None else []),
                    "rule_actions_taken": (rules_eval.actions_taken if rules_eval is not None else []),
                    "ml_inference": (
                        {
                            "model_id": ml_inference.model_id,
                            "model_version": ml_inference.model_version,
                            "model_type": ml_inference.model_type,
                            "fraud_probability": ml_inference.fraud_probability,
                        }
                        if ml_inference is not None
                        else None
                    ),
                    "anomaly_inference": (
                        {
                            "model_id": anomaly_inference.model_id,
                            "model_version": anomaly_inference.model_version,
                            "model_type": anomaly_inference.model_type,
                            "anomaly_score": anomaly_inference.fraud_probability,
                        }
                        if anomaly_inference is not None
                        else None
                    ),
                    "behavioral_inference": (
                        {
                            "model_id": behavioral_inference.model_id,
                            "model_version": behavioral_inference.model_version,
                            "model_type": behavioral_inference.model_type,
                            "behavioral_score": behavioral_inference.fraud_probability,
                        }
                        if behavioral_inference is not None
                        else None
                    ),
                    "risk_scorer_inference": (
                        {
                            "model_id": risk_scorer_inference.model_id,
                            "model_version": risk_scorer_inference.model_version,
                            "model_type": risk_scorer_inference.model_type,
                            "risk_score": risk_scorer_inference.fraud_probability,
                        }
                        if risk_scorer_inference is not None
                        else None
                    ),
                    # We'll only compute expensive explanation data if an alert is created.
                    # - SHAP: `shap_top_features`
                    # - Fallback: `top_features` (permutation impacts)
                    "shap_top_features": [],
                    "shap_attempted": False,
                    "shap_explanation_method": None,
                    "top_features": [],
                },
                assigned_to=None,
                resolved_by=None,
                resolved_at=None,
                resolution_notes=None,
                created_at=datetime.datetime.now(datetime.timezone.utc),
            )

            # F14.3: optionally assign this alert to an analyst (round-robin).
            try:
                await AlertAutoAssignmentService.assign_if_enabled(session=session, alert=alert_row)
            except Exception:
                logger.exception("process_ingest alert auto-assignment failed")
                # Auto-assignment must not block ingest.
                pass
            session.add(alert_row)

            # Best-effort explainability (F2.6):
            # compute a small "top features" list using permutation importance
            # over the ONNX input features.
            try:
                if ml_inference is not None:
                    # Re-run inference but with top-feature computation enabled.
                    # If schema mismatch exists, try_infer will return None and we keep empty list.
                    classifier = await session.scalar(
                        select(MLModel)
                        .where(MLModel.status == MLModelStatus.active)
                        .where(MLModel.model_type == MLModelType.fraud_classifier)
                        .limit(1)
                    )
                    if classifier is not None:
                        top = await OnnxFraudInferenceService.try_infer(
                            session=session,
                            tx=tx,
                            entity=entity,
                            model=classifier,
                            features_res=features_res,
                            compute_top_features=True,
                            top_k=10,
                        )
                        if top is not None:
                            payload = [
                                {
                                    "name": x.name,
                                    "value": x.value,
                                    # Keep legacy field name so frontend doesn't need change for "impact".
                                    "delta_probability": x.delta_probability,
                                }
                                for x in top.top_features
                            ]
                            alert_row.evidence["shap_attempted"] = True
                            alert_row.evidence["shap_explanation_method"] = top.explanation_method
                            if top.explanation_method == "shap":
                                alert_row.evidence["shap_top_features"] = payload
                                if top.shap_feature_keys and top.shap_values:
                                    alert_row.evidence["shap_values"] = {
                                        k: v for k, v in zip(top.shap_feature_keys, top.shap_values)
                                    }
                            else:
                                alert_row.evidence["top_features"] = payload
            except Exception:
                logger.exception("process_ingest system audit (alert_created) failed")
                pass

            # Update tx status for blocked already set above.

        # Update entity risk profile.
        entity.risk_score = max(0.0, min(1.0, float(result.overall_score)))
        entity.risk_level = FraudDetectionService._entity_risk_level(result.overall_score)
        session.add(entity)

        # Ensure PKs like FraudAlert.id are assigned before websocket emits.
        # Without flush, defaults may still be pending and emitted payloads
        # can contain `id: "None"`, breaking the UI dedupe logic.
        await session.flush()

        # System audit: automated alert creation (F12.2).
        if alert_row is not None:
            try:
                await AuditService.log_system_audit(
                    session,
                    action="system.alert_created",
                    resource_type="fraud_alert",
                    resource_id=alert_row.id,
                    details={
                        "transaction_id": tx.id,
                        "severity": str(alert_row.severity.value if hasattr(alert_row.severity, "value") else alert_row.severity),
                        "status": str(alert_row.status.value if hasattr(alert_row.status, "value") else alert_row.status),
                        "alert_type": str(alert_row.alert_type.value if hasattr(alert_row.alert_type, "value") else alert_row.alert_type),
                        "title": alert_row.title,
                        "confidence_score": float(alert_row.confidence_score)
                        if getattr(alert_row, "confidence_score", None) is not None
                        else None,
                    },
                    commit=False,
                )
            except Exception:
                pass

            # System webhook: automated alert creation (F13.4/F13.6/F13.7).
            try:
                if flags.integrations_enabled:
                    asyncio.create_task(
                        WebhookDispatchService.dispatch(
                            event="fraud_alert.created",
                            data={
                                "alert_id": str(alert_row.id),
                                "transaction_id": str(tx.id),
                                "entity_id": str(alert_row.entity_id) if alert_row.entity_id else None,
                                "severity": str(alert_row.severity.value if hasattr(alert_row.severity, "value") else alert_row.severity),
                                "status": str(alert_row.status.value if hasattr(alert_row.status, "value") else alert_row.status),
                                "alert_type": str(alert_row.alert_type.value if hasattr(alert_row.alert_type, "value") else alert_row.alert_type),
                                "title": alert_row.title,
                                "confidence_score": float(alert_row.confidence_score)
                                if alert_row.confidence_score is not None
                                else None,
                            },
                        )
                    )
            except Exception:
                pass

        # Real-time notifications to the dashboard.
        try:
            await sio.emit(
                "new_transaction",
                {
                    "id": str(tx.id),
                    "external_id": tx.external_id,
                    "source_entity_id": str(tx.source_entity_id) if tx.source_entity_id else None,
                    "destination_entity_id": str(tx.destination_entity_id) if tx.destination_entity_id else None,
                    "amount": float(tx.amount) if tx.amount is not None else None,
                    "currency": tx.currency,
                    "transaction_type": tx.transaction_type.value if hasattr(tx.transaction_type, "value") else tx.transaction_type,
                    "channel": tx.channel.value if hasattr(tx.channel, "value") else tx.channel,
                    "status": tx.status.value if hasattr(tx.status, "value") else tx.status,
                    "risk_level": tx.risk_level.value if hasattr(tx.risk_level, "value") else tx.risk_level,
                    "fraud_score": float(tx.fraud_score) if tx.fraud_score is not None else None,
                    "processed_at": tx.processed_at.isoformat() if tx.processed_at else None,
                    "country_code": tx.country_code,
                    "merchant_category_code": tx.merchant_category_code,
                },
                namespace="/transactions",
            )
            if alert_row is not None:
                await sio.emit(
                    "new_alert",
                    {
                        "id": str(alert_row.id),
                        "title": alert_row.title,
                        "severity": alert_row.severity.value if hasattr(alert_row.severity, "value") else alert_row.severity,
                        "status": alert_row.status.value if hasattr(alert_row.status, "value") else alert_row.status,
                        "transaction_id": str(alert_row.transaction_id) if alert_row.transaction_id else None,
                        "entity_id": str(alert_row.entity_id) if alert_row.entity_id else None,
                    },
                    namespace="/alerts",
                )
        except Exception:
            # Do not fail ingestion if websocket delivery fails.
            pass

        # Channel notifications (F4.9): in-app + email/sms outbox depending on settings.
        if alert_row is not None:
            try:
                if flags.integrations_enabled:
                    await dispatch_alert_event(session=session, alert=alert_row, event="new_alert")
            except Exception:
                logger.exception("process_ingest notification dispatch failed")
                pass

        return risk_row, alert_row

