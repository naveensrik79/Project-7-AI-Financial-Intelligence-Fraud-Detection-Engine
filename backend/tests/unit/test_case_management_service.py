import datetime

import pytest

from app.models.case import CaseStatus
from app.services.case_management_service import (
    aggregate_alert_evidence,
    compute_case_statistics_from_rows,
    parse_findings,
    serialize_findings,
    sort_timeline_events,
    validate_transition,
)


def test_validate_transition_allows_close_from_open():
    validate_transition(current=CaseStatus.open, new=CaseStatus.closed_confirmed_fraud)
    validate_transition(current=CaseStatus.open, new=CaseStatus.closed_false_positive)


def test_validate_transition_rejects_open_to_pending_review():
    with pytest.raises(ValueError):
        validate_transition(current=CaseStatus.open, new=CaseStatus.pending_review)


def test_sort_timeline_events_chronological():
    t0 = "2026-01-01T00:00:00Z"
    t1 = "2026-01-02T00:00:00Z"
    timeline = [
        {"at": t1, "action": "b", "details": "x"},
        {"at": t0, "action": "a", "details": "y"},
    ]
    sorted_t = sort_timeline_events(timeline)
    assert sorted_t[0]["action"] == "a"
    assert sorted_t[1]["action"] == "b"


def test_serialize_parse_findings_json_roundtrip():
    s = serialize_findings(
        findings_text="fraud evidence",
        outcome_reason="pattern match",
        confirmed_fraud=True,
        fraud_evidence_summary="top features",
    )
    parsed = parse_findings(s)
    assert parsed["findings"] == "fraud evidence"
    assert parsed["outcome_reason"] == "pattern match"
    assert parsed["confirmed_fraud"] is True
    assert parsed["fraud_evidence_summary"] == "top features"


def test_parse_findings_backward_compat_free_text():
    parsed = parse_findings("plain text")
    assert parsed["findings"] == "plain text"


def test_aggregate_alert_evidence_shallow_merge():
    out = aggregate_alert_evidence(
        [
            {"id": "a1", "evidence": {"k1": 1, "shared": "x"}},
            {"id": "a2", "evidence": {"k2": 2, "shared": "y"}},
        ]
    )
    assert len(out["alerts"]) == 2
    assert out["merged"]["k1"] == 1
    assert out["merged"]["k2"] == 2
    # Shallow merge: later alert overrides key.
    assert out["merged"]["shared"] == "y"


def test_compute_case_statistics_from_rows():
    created0 = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)
    closed0 = datetime.datetime(2026, 1, 3, tzinfo=datetime.timezone.utc)
    created1 = datetime.datetime(2026, 1, 5, tzinfo=datetime.timezone.utc)
    closed1 = datetime.datetime(2026, 1, 6, tzinfo=datetime.timezone.utc)

    stats = compute_case_statistics_from_rows(
        [
            {"status": CaseStatus.open.value, "created_at": created0, "closed_at": None},
            {"status": CaseStatus.closed_confirmed_fraud.value, "created_at": created0, "closed_at": closed0},
            {"status": CaseStatus.closed_false_positive.value, "created_at": created1, "closed_at": closed1},
        ]
    )
    assert stats["open_count"] == 1
    assert stats["closed_count"] == 2
    assert stats["confirmed_fraud_rate"] == 0.5
    # (2 days + 1 day) / 2 = 1.5 days = 129600s
    assert abs(stats["avg_resolution_time_seconds"] - 129600.0) < 0.001

