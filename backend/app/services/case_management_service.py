from __future__ import annotations

import datetime
import json
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.models.case import CaseStatus


CASE_CLOSED_STATUSES: set[CaseStatus] = {
    CaseStatus.closed_confirmed_fraud,
    CaseStatus.closed_false_positive,
}


ALLOWED_TRANSITIONS: dict[CaseStatus, set[CaseStatus]] = {
    # Close is always allowed as the final step from any non-closed state.
    CaseStatus.open: {CaseStatus.in_progress, CaseStatus.closed_confirmed_fraud, CaseStatus.closed_false_positive},
    CaseStatus.in_progress: {
        CaseStatus.pending_review,
        CaseStatus.escalated,
        CaseStatus.closed_confirmed_fraud,
        CaseStatus.closed_false_positive,
    },
    CaseStatus.pending_review: {CaseStatus.escalated, CaseStatus.closed_confirmed_fraud, CaseStatus.closed_false_positive},
    CaseStatus.escalated: {CaseStatus.closed_confirmed_fraud, CaseStatus.closed_false_positive},
    CaseStatus.closed_confirmed_fraud: set(),
    CaseStatus.closed_false_positive: set(),
}


def validate_transition(*, current: CaseStatus, new: CaseStatus) -> None:
    allowed = ALLOWED_TRANSITIONS.get(current, set())
    if new not in allowed:
        raise ValueError(f"Invalid status transition: {current.value} -> {new.value}")


def sort_timeline_events(timeline: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def _parse_at(evt: dict[str, Any]) -> float:
        at = evt.get("at")
        if not at:
            return 0.0
        if isinstance(at, datetime.datetime):
            return at.timestamp()
        try:
            # Accept ISO 8601 strings
            return datetime.datetime.fromisoformat(str(at).replace("Z", "+00:00")).timestamp()
        except Exception:
            return 0.0

    return sorted(list(timeline or []), key=_parse_at)


def serialize_findings(
    *,
    findings_text: str,
    outcome_reason: str | None = None,
    confirmed_fraud: bool | None = None,
    fraud_evidence_summary: str | None = None,
) -> str:
    payload: dict[str, Any] = {"findings": findings_text}
    if outcome_reason is not None:
        payload["outcome_reason"] = outcome_reason
    if confirmed_fraud is not None:
        payload["confirmed_fraud"] = confirmed_fraud
    if fraud_evidence_summary is not None:
        payload["fraud_evidence_summary"] = fraud_evidence_summary
    return json.dumps(payload, ensure_ascii=False)


def parse_findings(findings_value: str | None) -> dict[str, Any]:
    if not findings_value:
        return {}
    try:
        parsed = json.loads(findings_value)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    # Backward compatibility: old DB rows may be plain free-text.
    return {"findings": findings_value}


def aggregate_alert_evidence(alerts: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """
    Combine evidence from linked alerts into a single payload.

    DB model for Case does not have a dedicated evidence column,
    so we aggregate on read for F6.2/F6.6 UI needs.
    """
    alerts_out: list[dict[str, Any]] = []
    merged: dict[str, Any] = {}
    for a in alerts or []:
        aid = a.get("id")
        ev = a.get("evidence")
        alerts_out.append({"alert_id": aid, "evidence": ev})
        if isinstance(ev, dict):
            # Shallow merge: keep alert-local detail under `alerts`.
            merged.update(ev)
    return {"alerts": alerts_out, "merged": merged}


def compute_case_statistics_from_rows(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    rows_list = list(rows or [])
    closed_rows = [r for r in rows_list if r.get("status") in {s.value for s in CASE_CLOSED_STATUSES}]
    closed_total = len(closed_rows)
    confirmed_total = len([r for r in closed_rows if r.get("status") == CaseStatus.closed_confirmed_fraud.value])
    open_total = len(rows_list) - closed_total

    # Average resolution time requires closed_at and created_at.
    dur_secs: list[float] = []
    for r in closed_rows:
        created_at = r.get("created_at")
        closed_at = r.get("closed_at")
        if not created_at or not closed_at:
            continue
        if isinstance(created_at, datetime.datetime) and isinstance(closed_at, datetime.datetime):
            dur_secs.append((closed_at - created_at).total_seconds())
        else:
            try:
                c1 = datetime.datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
                c2 = datetime.datetime.fromisoformat(str(closed_at).replace("Z", "+00:00"))
                dur_secs.append((c2 - c1).total_seconds())
            except Exception:
                continue

    avg_resolution_time_seconds = sum(dur_secs) / len(dur_secs) if dur_secs else 0.0
    confirmed_fraud_rate = (confirmed_total / closed_total) if closed_total else 0.0
    return {
        "total": len(rows_list),
        "open_count": int(open_total),
        "closed_count": int(closed_total),
        "avg_resolution_time_seconds": float(avg_resolution_time_seconds),
        "confirmed_fraud_rate": float(confirmed_fraud_rate),
    }

