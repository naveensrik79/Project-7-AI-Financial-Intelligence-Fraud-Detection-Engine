from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class RuleCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    category: str
    conditions: dict[str, Any] = Field(default_factory=dict)
    actions: dict[str, Any] = Field(default_factory=dict)
    severity: str
    is_active: bool = True
    priority: int = Field(default=100, ge=0, le=100000)
    hit_count: int = Field(default=0, ge=0)
    false_positive_rate: float | None = Field(default=None, ge=0.0, le=1.0)


class RuleUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    category: str | None = None
    conditions: dict[str, Any] | None = None
    actions: dict[str, Any] | None = None
    severity: str | None = None
    is_active: bool | None = None
    priority: int | None = Field(default=None, ge=0, le=100000)
    hit_count: int | None = Field(default=None, ge=0)
    false_positive_rate: float | None = Field(default=None, ge=0.0, le=1.0)


class RuleToggleRequest(BaseModel):
    is_active: bool


class RuleReorderItem(BaseModel):
    id: str
    priority: int = Field(ge=0, le=100000)


class RuleReorderRequest(BaseModel):
    items: list[RuleReorderItem] = Field(default_factory=list)


class RuleTestRequest(BaseModel):
    model_config = {"extra": "allow"}

    transaction: dict[str, Any] | None = None
    sample: dict[str, Any] | None = None
    lookback_days: int = Field(default=30, ge=1, le=365)
    max_samples: int = Field(default=2000, ge=1, le=50000)

