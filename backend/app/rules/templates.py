from __future__ import annotations

from typing import Any, Dict, List


def get_rule_templates() -> List[Dict[str, Any]]:
    # Templates match the JSON shape consumed by evaluate_rule_conditions().
    return [
        {
            "name": "Card Testing - Rapid Low-Value Attempts",
            "category": "velocity",
            "severity": "high",
            "conditions": {
                "all": [
                    {"max_amount": 25},
                    {"velocity_count_1h": 12},
                    {"rapid_succession_count_5m_min": 6},
                ]
            },
            "actions": {"create_alert": True, "flag_for_review": True, "alert_type": "rule_trigger"},
        },
        {
            "name": "Account Takeover - New Device + High Amount",
            "category": "device",
            "severity": "critical",
            "conditions": {
                "all": [
                    {"min_amount": 5000},
                    {"is_new_device": True},
                    {"entity_kyc_in": ["verified", "pending"]},
                ]
            },
            "actions": {
                "create_alert": True,
                "flag_for_review": True,
                "adjust_risk_score": 0.2,
                "notify_team": True,
                "alert_type": "rule_trigger",
            },
        },
        {
            "name": "Money Mule - Cross-Border Structured Amounts",
            "category": "pattern",
            "severity": "high",
            "conditions": {
                "all": [
                    {"cross_border": True},
                    {"structured_amount_pattern": True},
                    {"velocity_count_24h": 8},
                ]
            },
            "actions": {
                "create_alert": True,
                "flag_for_review": True,
                "adjust_risk_score": 0.15,
                "trigger_webhook": True,
                "alert_type": "rule_trigger",
            },
        },
        {
            "name": "First-Party Fraud - Weekend High-Risk Behavior",
            "category": "custom",
            "severity": "medium",
            "conditions": {
                "all": [
                    {"weekend_only": True},
                    {"entity_risk_score_min": 0.6},
                    {"hour_between": [0, 6]},
                    {"field": "amount", "operator": ">", "value": 800},
                ]
            },
            "actions": {"create_alert": True, "flag_for_review": True, "alert_type": "rule_trigger"},
        },
        {
            "name": "Blocked Country",
            "category": "geography",
            "severity": "high",
            "conditions": {"country_code_in": ["KP", "IR", "SY"]},
            "actions": {
                "create_alert": True,
                "block_transaction": True,
                "notify_team": True,
                "alert_type": "rule_trigger",
            },
        },
    ]

