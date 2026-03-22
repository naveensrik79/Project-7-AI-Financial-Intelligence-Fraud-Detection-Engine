"""Condition type definitions and evaluation helpers for the rules engine."""
from __future__ import annotations
from enum import Enum
from typing import Any


class ConditionOperator(str, Enum):
    gt = "gt"
    gte = "gte"
    lt = "lt"
    lte = "lte"
    eq = "eq"
    neq = "neq"
    in_list = "in"
    not_in = "not_in"
    between = "between"
    contains = "contains"


class ConditionType(str, Enum):
    amount = "amount"
    velocity = "velocity"
    geography = "geography"
    time = "time"
    entity = "entity"
    device = "device"
    pattern = "pattern"
    custom = "custom"


def evaluate_condition(condition_type: str, operator: str, field_value: Any, threshold: Any) -> bool:
    """Generic condition evaluator."""
    try:
        if operator == "gt":
            return float(field_value) > float(threshold)
        if operator == "gte":
            return float(field_value) >= float(threshold)
        if operator == "lt":
            return float(field_value) < float(threshold)
        if operator == "lte":
            return float(field_value) <= float(threshold)
        if operator == "eq":
            return str(field_value) == str(threshold)
        if operator == "neq":
            return str(field_value) != str(threshold)
        if operator == "in":
            return str(field_value) in (threshold if isinstance(threshold, list) else [threshold])
        if operator == "not_in":
            return str(field_value) not in (threshold if isinstance(threshold, list) else [threshold])
        if operator == "between" and isinstance(threshold, list) and len(threshold) == 2:
            return float(threshold[0]) <= float(field_value) <= float(threshold[1])
        if operator == "contains":
            return str(threshold).lower() in str(field_value).lower()
    except (TypeError, ValueError):
        return False
    return False
