from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class CaseCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    description: Optional[str] = None
    alert_ids: list[str] = Field(default_factory=list)
    status: str = "open"
    priority: str = "high"
    assigned_to: Optional[str] = None
    total_amount_at_risk: Optional[float] = None
    timeline: list[dict[str, Any]] = Field(default_factory=list)

    # Existing DB column is TEXT; we store JSON stringified payload when structured fields exist.
    findings: Optional[str] = None
    created_by: Optional[str] = None


class CaseUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=500)
    description: Optional[str] = None
    assigned_to: Optional[str] = None
    total_amount_at_risk: Optional[float] = None
    alert_ids: Optional[list[str]] = None
    timeline: Optional[list[dict[str, Any]]] = None
    findings: Optional[str] = None
    priority: Optional[str] = None
    status: Optional[str] = None


class CaseAssignRequest(BaseModel):
    assigned_to: Optional[str] = None


class CaseTimelineEventRequest(BaseModel):
    at: Optional[str] = None
    action: str = Field(min_length=1, max_length=200)
    details: Optional[str] = None


class CaseAddTimelineEventRequest(BaseModel):
    event: CaseTimelineEventRequest


class CaseCloseRequest(BaseModel):
    findings: str = Field(min_length=1)
    status: str
    outcome_reason: Optional[str] = None
    confirmed_fraud: Optional[bool] = None
    fraud_evidence_summary: Optional[str] = None


class CaseStatusUpdateRequest(BaseModel):
    status: str = Field(min_length=1)
    # For closed statuses, `findings` is required; for non-closed, it is optional.
    findings: Optional[str] = None
    outcome_reason: Optional[str] = None
    confirmed_fraud: Optional[bool] = None
    fraud_evidence_summary: Optional[str] = None

