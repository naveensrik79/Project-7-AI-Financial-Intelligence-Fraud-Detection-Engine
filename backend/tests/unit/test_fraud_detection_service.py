from __future__ import annotations

from types import SimpleNamespace

from app.models.transaction import Channel, TransactionStatus, RiskLevel as TxRiskLevel
from app.services.fraud_detection_service import FraudDetectionService
from app.services.risk_scoring_service import RiskThresholds


def test_score_transaction_pass_low_risk() -> None:
    tx = SimpleNamespace(
        fraud_score=0.1,
        status=TransactionStatus.completed,
        amount=100.0,
        channel=Channel.online,
    )
    res = FraudDetectionService.score_transaction(tx)
    assert res.status == TransactionStatus.completed
    assert res.risk_level == TxRiskLevel.low
    assert res.alert_created is False


def test_score_transaction_flagged_high_risk_band() -> None:
    tx = SimpleNamespace(
        fraud_score=0.7,
        status=TransactionStatus.flagged,
        amount=5_000.0,
        channel=Channel.wire,
    )
    res = FraudDetectionService.score_transaction(tx)
    assert res.status == TransactionStatus.flagged
    assert res.risk_level in {TxRiskLevel.high, TxRiskLevel.medium}
    assert res.alert_created is True


def test_score_transaction_flagged_high_risk_band_string_status() -> None:
    # Ingest payloads may provide raw strings instead of TransactionStatus enum values.
    tx = SimpleNamespace(
        fraud_score=0.7,
        status="flagged",
        amount=5_000.0,
        channel=Channel.wire,
    )
    res = FraudDetectionService.score_transaction(tx)
    assert res.status == TransactionStatus.flagged
    assert res.alert_created is True


def test_score_transaction_blocked_critical_band() -> None:
    tx = SimpleNamespace(
        fraud_score=1.0,
        status=TransactionStatus.flagged,
        amount=100_000.0,
        channel=Channel.wire,
    )
    res = FraudDetectionService.score_transaction(tx)
    assert res.status == TransactionStatus.blocked
    assert res.risk_level == TxRiskLevel.critical
    assert res.alert_severity.value == "critical"


def test_score_transaction_auto_block_threshold_overrides() -> None:
    # Overall score (~0.465) would normally fall into the flagged/medium-high region.
    # With auto_block_threshold=0.45, we force blocked/critical regardless of the tier boundaries.
    tx = SimpleNamespace(
        fraud_score=0.7,
        status=TransactionStatus.completed,
        amount=5_000.0,
        channel=Channel.wire,
    )
    res = FraudDetectionService.score_transaction(tx, auto_block_threshold=0.45)
    assert res.status == TransactionStatus.blocked
    assert res.risk_level == TxRiskLevel.critical
    assert res.alert_severity.value == "critical"
    assert res.alert_created is True
    assert res.alert_type.value == "rule_trigger"


def test_score_transaction_with_features_respects_custom_thresholds() -> None:
    # Construct a deterministic overall score:
    # - tx.status=completed => rule_score=0.2
    # - ml_score=0 (fraud_score=0)
    # - velocity/behavioral/network proxies=0 via features
    # => overall = 0.22 * rule_score = 0.22 * 0.2 = 0.044
    tx = SimpleNamespace(
        fraud_score=0.0,
        status=TransactionStatus.completed,
        amount=1_000.0,
        channel=Channel.online,
    )
    features = {
        "entity_count_24h": 0.0,
        "entity_sum_amount_24h": 0.0,
        "amount_zscore": 0.0,
        "is_new_device": 0.0,
        "net_in_degree_proxy_30d": 0.0,
        "net_out_degree_proxy_30d": 0.0,
    }

    # overall (0.044) should be in the "high" band:
    #   low_max=0.01, medium_max=0.03, high_max=0.05 => high if >=0.03 and <0.05
    thresholds = RiskThresholds(low_max=0.01, medium_max=0.03, high_max=0.05)

    res = FraudDetectionService.score_transaction_with_features(
        tx=tx,
        features=features,
        thresholds=thresholds,
    )

    assert res.status == TransactionStatus.flagged
    assert res.risk_level == TxRiskLevel.high
    assert res.alert_severity.value == "high"
    assert res.alert_created is False


def test_score_transaction_with_features_string_status_respects_custom_thresholds() -> None:
    # Same deterministic setup as the enum-based test, but tx.status is a raw string.
    tx = SimpleNamespace(
        fraud_score=0.0,
        status="completed",
        amount=1_000.0,
        channel=Channel.online,
    )
    features = {
        "entity_count_24h": 0.0,
        "entity_sum_amount_24h": 0.0,
        "amount_zscore": 0.0,
        "is_new_device": 0.0,
        "net_in_degree_proxy_30d": 0.0,
        "net_out_degree_proxy_30d": 0.0,
    }
    thresholds = RiskThresholds(low_max=0.01, medium_max=0.03, high_max=0.05)
    res = FraudDetectionService.score_transaction_with_features(
        tx=tx,
        features=features,
        thresholds=thresholds,
    )
    assert res.status == TransactionStatus.flagged
    assert res.risk_level == TxRiskLevel.high
    assert res.alert_severity.value == "high"
    assert res.alert_created is False


def test_score_transaction_with_features_auto_block_override_forces_blocked_critical() -> None:
    # Reuse the deterministic overall score (~0.044) from the previous test.
    tx = SimpleNamespace(
        fraud_score=0.0,
        status=TransactionStatus.completed,
        amount=1_000.0,
        channel=Channel.online,
    )
    features = {
        "entity_count_24h": 0.0,
        "entity_sum_amount_24h": 0.0,
        "amount_zscore": 0.0,
        "is_new_device": 0.0,
        "net_in_degree_proxy_30d": 0.0,
        "net_out_degree_proxy_30d": 0.0,
    }
    thresholds = RiskThresholds(low_max=0.01, medium_max=0.03, high_max=0.05)

    # Below computed overall => should remain non-blocked.
    res = FraudDetectionService.score_transaction_with_features(
        tx=tx,
        features=features,
        thresholds=thresholds,
        auto_block_threshold=0.1,
    )
    assert res.status == TransactionStatus.flagged
    assert res.risk_level == TxRiskLevel.high
    assert res.alert_created is False

    # Above? No: we set auto_block_threshold below computed overall => should force blocked/critical.
    res2 = FraudDetectionService.score_transaction_with_features(
        tx=tx,
        features=features,
        thresholds=thresholds,
        auto_block_threshold=0.043,
    )
    assert res2.status == TransactionStatus.blocked
    assert res2.risk_level == TxRiskLevel.critical
    assert res2.alert_severity.value == "critical"
    assert res2.alert_created is True
    assert res2.alert_type.value == "rule_trigger"

