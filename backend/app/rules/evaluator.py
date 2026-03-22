from __future__ import annotations

from typing import Any, Dict, Mapping


def _get_tx_field(tx: Mapping[str, Any], key: str) -> Any:
    # Allow both raw SQL fields and contract-friendly names.
    return tx.get(key)


def _to_float(v: Any) -> float | None:
    try:
        if v is None:
            return None
        return float(v)
    except Exception:
        return None


def _in_list(value: Any, items: Any) -> bool:
    if not isinstance(items, (list, tuple, set)):
        return False
    return value in set(items)


def _eval_operator(left: Any, op: str, right: Any) -> bool:
    op_n = (op or "").strip().lower()
    if op_n in {"=", "==", "equals"}:
        return left == right
    if op_n in {"!=", "not_equals"}:
        return left != right
    if op_n in {">", "gt"}:
        lf = _to_float(left)
        rf = _to_float(right)
        return lf is not None and rf is not None and lf > rf
    if op_n in {"<", "lt"}:
        lf = _to_float(left)
        rf = _to_float(right)
        return lf is not None and rf is not None and lf < rf
    if op_n in {">=", "gte"}:
        lf = _to_float(left)
        rf = _to_float(right)
        return lf is not None and rf is not None and lf >= rf
    if op_n in {"<=", "lte"}:
        lf = _to_float(left)
        rf = _to_float(right)
        return lf is not None and rf is not None and lf <= rf
    if op_n == "between":
        if not isinstance(right, (list, tuple)) or len(right) != 2:
            return False
        lf = _to_float(left)
        lo = _to_float(right[0])
        hi = _to_float(right[1])
        return lf is not None and lo is not None and hi is not None and lo <= lf <= hi
    if op_n in {"in", "one_of"}:
        return _in_list(left, right)
    if op_n == "not_in":
        return isinstance(right, (list, tuple, set)) and left not in set(right)
    return False


def evaluate_rule_conditions(conditions: Dict[str, Any] | None, tx: Mapping[str, Any]) -> bool:
    """Evaluate rule conditions against a transaction payload.

    This is a contract-first evaluator intended to support common condition JSON shapes.
    Unknown shapes fail closed (return False).
    """

    if not conditions:
        return False

    if "all" in conditions:
        return all(evaluate_rule_conditions(c, tx) for c in conditions.get("all", []) or [])
    if "any" in conditions:
        return any(evaluate_rule_conditions(c, tx) for c in conditions.get("any", []) or [])
    if "and" in conditions:
        return all(evaluate_rule_conditions(c, tx) for c in conditions.get("and", []) or [])
    if "or" in conditions:
        return any(evaluate_rule_conditions(c, tx) for c in conditions.get("or", []) or [])

    # Generic leaf DSL:
    # {"field":"amount","operator":">","value":1000}
    if "field" in conditions and "operator" in conditions:
        field = str(conditions.get("field") or "")
        op = str(conditions.get("operator") or "")
        if "rhs_field" in conditions:
            left = _get_tx_field(tx, field)
            right = _get_tx_field(tx, str(conditions.get("rhs_field") or ""))
            return _eval_operator(left, op, right)
        left = _get_tx_field(tx, field)
        right = conditions.get("value")
        return _eval_operator(left, op, right)

    # Leaf condition support
    # Amount thresholds
    amount = _get_tx_field(tx, "amount")
    if amount is not None and ("min_amount" in conditions or "max_amount" in conditions):
        try:
            v = float(amount)
        except Exception:
            return False
        if "min_amount" in conditions and v < float(conditions["min_amount"]):
            return False
        if "max_amount" in conditions and v > float(conditions["max_amount"]):
            return False

    # Channel membership
    if "channel_in" in conditions:
        allowed = set(conditions.get("channel_in") or [])
        if allowed and _get_tx_field(tx, "channel") not in allowed:
            return False
    if "channels" in conditions:
        allowed = set(conditions.get("channels") or [])
        if allowed and _get_tx_field(tx, "channel") not in allowed:
            return False

    # Status membership
    if "status_in" in conditions:
        allowed = set(conditions.get("status_in") or [])
        if allowed and _get_tx_field(tx, "status") not in allowed:
            return False

    # Geography membership
    if "country_code_in" in conditions:
        allowed = set(conditions.get("country_code_in") or [])
        if allowed and _get_tx_field(tx, "country_code") not in allowed:
            return False

    # Velocity checks (N transactions in T timeframe)
    # expects keys like velocity_count_1h, velocity_count_6h, velocity_count_24h
    for key in ["velocity_count_1h", "velocity_count_6h", "velocity_count_24h", "velocity_count_7d", "velocity_count_30d"]:
        if key in conditions:
            observed = _to_float(_get_tx_field(tx, key))
            required = _to_float(conditions.get(key))
            if observed is None or required is None or observed < required:
                return False

    # Time-based rules
    if "hour_between" in conditions:
        hb = conditions.get("hour_between")
        if not isinstance(hb, (list, tuple)) or len(hb) != 2:
            return False
        hr = _to_float(_get_tx_field(tx, "hour_of_day"))
        lo = _to_float(hb[0])
        hi = _to_float(hb[1])
        if hr is None or lo is None or hi is None or not (lo <= hr <= hi):
            return False
    if "weekend_only" in conditions and bool(conditions.get("weekend_only")):
        is_weekend = bool(_get_tx_field(tx, "is_weekend"))
        if not is_weekend:
            return False

    # Geography cross-border / blocked countries
    if "blocked_countries" in conditions:
        if _get_tx_field(tx, "country_code") in set(conditions.get("blocked_countries") or []):
            return False
    if "cross_border" in conditions:
        expected = bool(conditions.get("cross_border"))
        observed = bool(_get_tx_field(tx, "is_cross_border"))
        if observed != expected:
            return False

    # Entity attributes
    if "entity_kyc_in" in conditions:
        if not _in_list(_get_tx_field(tx, "entity_kyc_status"), conditions.get("entity_kyc_in")):
            return False
    if "entity_account_age_days_min" in conditions:
        observed = _to_float(_get_tx_field(tx, "entity_account_age_days"))
        required = _to_float(conditions.get("entity_account_age_days_min"))
        if observed is None or required is None or observed < required:
            return False
    if "entity_risk_score_min" in conditions:
        observed = _to_float(_get_tx_field(tx, "entity_risk_score"))
        required = _to_float(conditions.get("entity_risk_score_min"))
        if observed is None or required is None or observed < required:
            return False

    # Device/IP rules
    if "is_new_device" in conditions:
        if bool(_get_tx_field(tx, "is_new_device")) != bool(conditions.get("is_new_device")):
            return False
    if "known_bad_ip" in conditions:
        if bool(_get_tx_field(tx, "known_bad_ip")) != bool(conditions.get("known_bad_ip")):
            return False
    if "is_vpn" in conditions:
        if bool(_get_tx_field(tx, "is_vpn")) != bool(conditions.get("is_vpn")):
            return False

    # Pattern rules
    if "round_amount" in conditions:
        expected = bool(conditions.get("round_amount"))
        observed = bool(_get_tx_field(tx, "is_round_amount"))
        if observed != expected:
            return False
    if "rapid_succession_count_5m_min" in conditions:
        observed = _to_float(_get_tx_field(tx, "rapid_succession_count_5m"))
        required = _to_float(conditions.get("rapid_succession_count_5m_min"))
        if observed is None or required is None or observed < required:
            return False
    if "structured_amount_pattern" in conditions:
        expected = bool(conditions.get("structured_amount_pattern"))
        observed = bool(_get_tx_field(tx, "is_structured_amount"))
        if observed != expected:
            return False

    # If no recognized leaf keys exist, be strict.
    recognized = any(
        k in conditions
        for k in [
            "min_amount",
            "max_amount",
            "channel_in",
            "channels",
            "status_in",
            "country_code_in",
            "velocity_count_1h",
            "velocity_count_6h",
            "velocity_count_24h",
            "velocity_count_7d",
            "velocity_count_30d",
            "hour_between",
            "weekend_only",
            "blocked_countries",
            "cross_border",
            "entity_kyc_in",
            "entity_account_age_days_min",
            "entity_risk_score_min",
            "is_new_device",
            "known_bad_ip",
            "is_vpn",
            "round_amount",
            "rapid_succession_count_5m_min",
            "structured_amount_pattern",
        ]
    ) or ("field" in conditions and "operator" in conditions)
    if not recognized and not any(k in conditions for k in ["all", "any", "and", "or"]):
        return False

    return True

