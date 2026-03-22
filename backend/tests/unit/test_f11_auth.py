"""F11: password policy, API key format, access helpers (no DB)."""

from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException

from app.core.access_control import (
    _scope_allows,
    ensure_alert_mutate,
    ensure_case_mutate,
    ensure_transaction_write,
)
from app.core.password_policy import validate_password_strength
from app.models.case import Case, CasePriority, CaseStatus
from app.models.fraud_alert import AlertSeverity, AlertStatus, AlertType, FraudAlert
from app.services.api_key_service import parse_api_key_header


def test_validate_password_strength_ok() -> None:
    validate_password_strength("GoodPass1!xtra")


def test_validate_password_strength_too_short() -> None:
    with pytest.raises(ValueError):
        validate_password_strength("short")


def test_validate_password_strength_missing_classes() -> None:
    with pytest.raises(ValueError):
        validate_password_strength("alllowercaseonly")


def test_parse_api_key_header() -> None:
    assert parse_api_key_header(None) is None
    assert parse_api_key_header("wrong") is None
    raw = "fsk.550e8400-e29b-41d4-a716-446655440000.secretpart"
    parsed = parse_api_key_header(raw)
    assert parsed is not None
    uid, secret = parsed
    assert str(uid) == "550e8400-e29b-41d4-a716-446655440000"
    assert secret == "secretpart"


def test_scope_allows_star() -> None:
    p = {"auth": "api_key", "scopes": ["*"]}
    assert _scope_allows(p, "transactions:read")


def _alert_assigned_to(uid: uuid.UUID | None) -> FraudAlert:
    return FraudAlert(
        id=uuid.uuid4(),
        transaction_id=uuid.uuid4(),
        entity_id=None,
        alert_type=AlertType.rule_trigger,
        severity=AlertSeverity.medium,
        status=AlertStatus.open,
        title="t",
        description="d",
        assigned_to=uid,
    )


def test_investigator_can_mutate_own_alert() -> None:
    me = uuid.uuid4()
    ensure_alert_mutate({"auth": "jwt", "role": "investigator", "id": str(me)}, _alert_assigned_to(me))


def test_investigator_can_mutate_unassigned_alert() -> None:
    me = uuid.uuid4()
    ensure_alert_mutate({"auth": "jwt", "role": "investigator", "id": str(me)}, _alert_assigned_to(None))


def test_investigator_cannot_mutate_others_alert() -> None:
    me = uuid.uuid4()
    other = uuid.uuid4()
    with pytest.raises(HTTPException) as exc:
        ensure_alert_mutate({"auth": "jwt", "role": "investigator", "id": str(me)}, _alert_assigned_to(other))
    assert exc.value.status_code == 403


def _case_assigned_to(uid: uuid.UUID | None) -> Case:
    return Case(
        id=uuid.uuid4(),
        case_number="CASE-TEST-001",
        title="t",
        description=None,
        status=CaseStatus.open,
        priority=CasePriority.low,
        assigned_to=uid,
        total_amount_at_risk=None,
        alert_ids=[],
        timeline=[],
        findings=None,
        created_by=uuid.uuid4(),
        closed_at=None,
    )


def test_investigator_can_mutate_own_case() -> None:
    me = uuid.uuid4()
    ensure_case_mutate({"auth": "jwt", "role": "investigator", "id": str(me)}, _case_assigned_to(me))


def test_investigator_cannot_mutate_others_case() -> None:
    me = uuid.uuid4()
    other = uuid.uuid4()
    with pytest.raises(HTTPException) as exc:
        ensure_case_mutate({"auth": "jwt", "role": "investigator", "id": str(me)}, _case_assigned_to(other))
    assert exc.value.status_code == 403


def test_viewer_cannot_write_transactions() -> None:
    with pytest.raises(HTTPException) as exc:
        ensure_transaction_write({"auth": "jwt", "role": "viewer", "id": str(uuid.uuid4())})
    assert exc.value.status_code == 403
