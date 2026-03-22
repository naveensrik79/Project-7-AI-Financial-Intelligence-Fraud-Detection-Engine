"""Rule action handlers — what happens when a rule is triggered."""
from __future__ import annotations
from enum import Enum
from typing import Any


class RuleAction(str, Enum):
    flag = "flag"
    block = "block"
    create_alert = "create_alert"
    notify = "notify"
    webhook = "webhook"
    adjust_risk = "adjust_risk"


def get_action_description(action: str) -> str:
    descriptions = {
        "flag": "Transaction flagged for review",
        "block": "Transaction blocked",
        "create_alert": "Fraud alert created",
        "notify": "Team notification sent",
        "webhook": "Webhook triggered",
        "adjust_risk": "Risk score adjusted",
    }
    return descriptions.get(action, action)


def build_action_result(actions: list[str], rule_name: str, tx_id: str) -> dict[str, Any]:
    return {
        "rule_name": rule_name,
        "transaction_id": tx_id,
        "actions_executed": actions,
        "descriptions": [get_action_description(a) for a in actions],
    }
