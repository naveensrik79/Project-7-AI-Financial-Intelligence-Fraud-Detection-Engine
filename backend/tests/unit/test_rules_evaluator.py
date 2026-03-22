from __future__ import annotations

from app.rules.evaluator import evaluate_rule_conditions


def test_evaluate_rule_amount_min_max() -> None:
    tx = {"amount": 1500, "channel": "wire", "status": "flagged", "country_code": "US"}
    assert evaluate_rule_conditions({"min_amount": 1000, "max_amount": 2000}, tx) is True
    assert evaluate_rule_conditions({"min_amount": 1600}, tx) is False
    assert evaluate_rule_conditions({"max_amount": 1200}, tx) is False


def test_evaluate_rule_nested_any_all() -> None:
    tx = {"amount": 500, "channel": "wire", "status": "completed", "country_code": "KP"}

    conditions = {
        "all": [
            {"min_amount": 400},
            {"any": [{"channel_in": ["ach"]}, {"channel_in": ["wire"]}]},
            {"country_code_in": ["KP", "IR"]},
        ]
    }

    assert evaluate_rule_conditions(conditions, tx) is True


def test_evaluate_rule_unknown_leaf_fails_closed() -> None:
    tx = {"amount": 1000, "channel": "wire"}
    assert evaluate_rule_conditions({"unknown_key": 123}, tx) is False


def test_evaluate_rule_generic_field_operator_leaf() -> None:
    tx = {"amount": 2500, "entity_risk_score": 0.75, "status": "completed"}
    assert evaluate_rule_conditions({"field": "amount", "operator": ">", "value": 2000}, tx) is True
    assert evaluate_rule_conditions({"field": "amount", "operator": "between", "value": [2000, 3000]}, tx) is True
    assert evaluate_rule_conditions({"field": "status", "operator": "in", "value": ["completed", "flagged"]}, tx) is True
    assert evaluate_rule_conditions({"field": "entity_risk_score", "operator": "<", "value": 0.5}, tx) is False


def test_evaluate_rule_velocity_time_and_device_conditions() -> None:
    tx = {
        "velocity_count_1h": 12,
        "velocity_count_24h": 40,
        "hour_of_day": 2,
        "is_weekend": True,
        "is_new_device": True,
        "is_cross_border": True,
        "entity_kyc_status": "verified",
        "entity_account_age_days": 180,
        "entity_risk_score": 0.8,
        "rapid_succession_count_5m": 7,
        "is_round_amount": True,
        "is_structured_amount": True,
    }
    conditions = {
        "all": [
            {"velocity_count_1h": 10},
            {"velocity_count_24h": 30},
            {"hour_between": [0, 5]},
            {"weekend_only": True},
            {"is_new_device": True},
            {"cross_border": True},
            {"entity_kyc_in": ["verified"]},
            {"entity_account_age_days_min": 90},
            {"entity_risk_score_min": 0.6},
            {"rapid_succession_count_5m_min": 6},
            {"round_amount": True},
            {"structured_amount_pattern": True},
        ]
    }
    assert evaluate_rule_conditions(conditions, tx) is True

