from app.models.entity import RiskLevel
from app.services.risk_scoring_service import RiskThresholds, classify_risk


def test_classify_risk_default_boundaries():
    t = RiskThresholds(low_max=0.3, medium_max=0.6, high_max=0.8)
    assert classify_risk(0.0, t) == RiskLevel.low
    assert classify_risk(0.29, t) == RiskLevel.low
    assert classify_risk(0.3, t) == RiskLevel.medium
    assert classify_risk(0.59, t) == RiskLevel.medium
    assert classify_risk(0.6, t) == RiskLevel.high
    assert classify_risk(0.79, t) == RiskLevel.high
    assert classify_risk(0.8, t) == RiskLevel.critical
    assert classify_risk(1.0, t) == RiskLevel.critical


def test_classify_risk_custom_boundaries():
    t = RiskThresholds(low_max=0.2, medium_max=0.5, high_max=0.7)
    assert classify_risk(0.2, t) == RiskLevel.medium
    assert classify_risk(0.5, t) == RiskLevel.high
    assert classify_risk(0.7, t) == RiskLevel.critical

