"""RBAC helpers for JWT users and scope checks for API keys."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import HTTPException

from app.models.case import Case
from app.models.fraud_alert import FraudAlert

ALL_JWT_ROLES = frozenset({"viewer", "investigator", "analyst", "admin"})
READ_ROLES = ALL_JWT_ROLES
WRITE_ALERT_CASE_ANALYST = frozenset({"analyst", "admin"})
WRITE_RULES_WATCHLIST = frozenset({"analyst", "admin"})
WRITE_MODELS_ADMIN = frozenset({"admin"})
WRITE_SETTINGS_ADMIN = frozenset({"admin"})
WRITE_WEBHOOKS = frozenset({"analyst", "admin"})
WRITE_NOTIFICATIONS = frozenset({"viewer", "investigator", "analyst", "admin"})


def _jwt_role(principal: dict[str, Any]) -> str:
    return (principal.get("role") or "viewer").lower()


def _scopes(principal: dict[str, Any]) -> set[str]:
    raw = principal.get("scopes") or []
    return {str(s).lower() for s in raw}


def _scope_allows(principal: dict[str, Any], needed: str) -> bool:
    s = _scopes(principal)
    if "*" in s or "all" in s:
        return True
    return needed.lower() in s


def ensure_admin_jwt(principal: dict[str, Any]) -> None:
    require_jwt_only(principal)
    if _jwt_role(principal) != "admin":
        raise HTTPException(status_code=403, detail="Admin only")


def require_jwt_only(principal: dict[str, Any]) -> None:
    if principal.get("auth") != "jwt":
        raise HTTPException(status_code=403, detail="This action requires interactive user login")


def ensure_any_jwt(principal: dict[str, Any]) -> None:
    if principal.get("auth") != "jwt":
        raise HTTPException(status_code=403, detail="Invalid authentication for this resource")
    if _jwt_role(principal) not in READ_ROLES:
        raise HTTPException(status_code=403, detail="Insufficient permissions")


def ensure_read(principal: dict[str, Any], *, scope_read: str) -> None:
    if principal.get("auth") == "api_key":
        if not _scope_allows(principal, scope_read):
            raise HTTPException(status_code=403, detail="API key missing required scope")
        return
    ensure_any_jwt(principal)


def ensure_write(principal: dict[str, Any], *, scope_write: str, jwt_roles: frozenset[str]) -> None:
    if principal.get("auth") == "api_key":
        if not _scope_allows(principal, scope_write):
            raise HTTPException(status_code=403, detail="API key missing required scope")
        return
    r = _jwt_role(principal)
    if r not in jwt_roles:
        raise HTTPException(status_code=403, detail="Insufficient permissions")


def ensure_transaction_read(principal: dict[str, Any]) -> None:
    ensure_read(principal, scope_read="transactions:read")


def ensure_transaction_write(principal: dict[str, Any]) -> None:
    if principal.get("auth") == "api_key":
        ensure_write(principal, scope_write="transactions:write", jwt_roles=frozenset())
        return
    r = _jwt_role(principal)
    if r not in frozenset({"investigator", "analyst", "admin"}):
        raise HTTPException(status_code=403, detail="Insufficient permissions")


def ensure_analytics_read(principal: dict[str, Any]) -> None:
    ensure_read(principal, scope_read="analytics:read")


def ensure_analytics_write(principal: dict[str, Any]) -> None:
    ensure_write(
        principal,
        scope_write="analytics:write",
        jwt_roles=frozenset({"investigator", "analyst", "admin"}),
    )


def ensure_risk_read(principal: dict[str, Any]) -> None:
    ensure_read(principal, scope_read="risk:read")


def ensure_risk_write(principal: dict[str, Any]) -> None:
    ensure_write(
        principal,
        scope_write="risk:write",
        jwt_roles=frozenset({"investigator", "analyst", "admin"}),
    )


def ensure_network_read(principal: dict[str, Any]) -> None:
    ensure_read(principal, scope_read="network:read")


def ensure_network_write(principal: dict[str, Any]) -> None:
    ensure_write(
        principal,
        scope_write="network:write",
        jwt_roles=frozenset({"investigator", "analyst", "admin"}),
    )


def ensure_entities_read(principal: dict[str, Any]) -> None:
    ensure_read(principal, scope_read="entities:read")


def ensure_entities_write(principal: dict[str, Any]) -> None:
    ensure_write(
        principal,
        scope_write="entities:write",
        jwt_roles=frozenset({"investigator", "analyst", "admin"}),
    )


def ensure_alert_read(principal: dict[str, Any]) -> None:
    ensure_read(principal, scope_read="alerts:read")


def ensure_alert_assign(principal: dict[str, Any], alert: FraudAlert) -> None:
    """Allow assignment changes: analysts+ always; investigators only on unassigned or own queue."""
    if principal.get("auth") == "api_key":
        ensure_write(principal, scope_write="alerts:write", jwt_roles=frozenset())
        return
    r = _jwt_role(principal)
    if r in WRITE_ALERT_CASE_ANALYST:
        return
    if r == "investigator":
        uid = uuid.UUID(principal["id"])
        if alert.assigned_to is None or alert.assigned_to == uid:
            return
        raise HTTPException(status_code=403, detail="Cannot reassign alerts outside your queue")
    raise HTTPException(status_code=403, detail="Insufficient permissions")


def ensure_alert_mutate(principal: dict[str, Any], alert: FraudAlert) -> None:
    if principal.get("auth") == "api_key":
        ensure_write(principal, scope_write="alerts:write", jwt_roles=frozenset())
        return
    r = _jwt_role(principal)
    if r in WRITE_ALERT_CASE_ANALYST:
        return
    if r == "investigator":
        uid = uuid.UUID(principal["id"])
        if alert.assigned_to is None or alert.assigned_to == uid:
            return
        raise HTTPException(status_code=403, detail="Alert is not assigned to you")
    raise HTTPException(status_code=403, detail="Insufficient permissions")


def ensure_case_read(principal: dict[str, Any]) -> None:
    ensure_read(principal, scope_read="cases:read")


def ensure_case_assign(principal: dict[str, Any], case: Case) -> None:
    if principal.get("auth") == "api_key":
        ensure_write(principal, scope_write="cases:write", jwt_roles=frozenset())
        return
    r = _jwt_role(principal)
    if r in WRITE_ALERT_CASE_ANALYST:
        return
    if r == "investigator":
        uid = uuid.UUID(principal["id"])
        if case.assigned_to is None or case.assigned_to == uid:
            return
        raise HTTPException(status_code=403, detail="Cannot reassign cases outside your queue")
    raise HTTPException(status_code=403, detail="Insufficient permissions")


def ensure_case_create(principal: dict[str, Any]) -> None:
    if principal.get("auth") == "api_key":
        ensure_write(principal, scope_write="cases:write", jwt_roles=frozenset())
        return
    r = _jwt_role(principal)
    if r in frozenset({"investigator", "analyst", "admin"}):
        return
    raise HTTPException(status_code=403, detail="Insufficient permissions")


def ensure_case_mutate(principal: dict[str, Any], case: Case) -> None:
    if principal.get("auth") == "api_key":
        ensure_write(principal, scope_write="cases:write", jwt_roles=frozenset())
        return
    r = _jwt_role(principal)
    if r in WRITE_ALERT_CASE_ANALYST:
        return
    if r == "investigator":
        uid = uuid.UUID(principal["id"])
        if case.assigned_to is None or case.assigned_to == uid:
            return
        raise HTTPException(status_code=403, detail="Case is not assigned to you")
    raise HTTPException(status_code=403, detail="Insufficient permissions")


def ensure_rules_read(principal: dict[str, Any]) -> None:
    ensure_read(principal, scope_read="rules:read")


def ensure_rules_write(principal: dict[str, Any]) -> None:
    ensure_write(principal, scope_write="rules:write", jwt_roles=WRITE_RULES_WATCHLIST)


def ensure_watchlists_read(principal: dict[str, Any]) -> None:
    ensure_read(principal, scope_read="watchlists:read")


def ensure_watchlists_write(principal: dict[str, Any]) -> None:
    ensure_write(principal, scope_write="watchlists:write", jwt_roles=WRITE_RULES_WATCHLIST)


def ensure_models_read(principal: dict[str, Any]) -> None:
    ensure_read(principal, scope_read="models:read")


def ensure_audit_read(principal: dict[str, Any]) -> None:
    if principal.get("auth") == "api_key":
        if not _scope_allows(principal, "audit:read"):
            raise HTTPException(status_code=403, detail="API key missing required scope")
        return
    r = _jwt_role(principal)
    if r not in frozenset({"investigator", "analyst", "admin"}):
        raise HTTPException(status_code=403, detail="Insufficient permissions")


def ensure_settings_read(principal: dict[str, Any]) -> None:
    require_jwt_only(principal)
    r = _jwt_role(principal)
    if r not in frozenset({"analyst", "admin"}):
        raise HTTPException(status_code=403, detail="Insufficient permissions")


def ensure_settings_write(principal: dict[str, Any]) -> None:
    require_jwt_only(principal)
    r = _jwt_role(principal)
    if r not in WRITE_SETTINGS_ADMIN:
        raise HTTPException(status_code=403, detail="Admin only")


def ensure_webhooks_read(principal: dict[str, Any]) -> None:
    if principal.get("auth") == "api_key":
        if not _scope_allows(principal, "webhooks:read"):
            raise HTTPException(status_code=403, detail="API key missing required scope")
        return
    r = _jwt_role(principal)
    if r not in frozenset({"analyst", "admin"}):
        raise HTTPException(status_code=403, detail="Insufficient permissions")


def ensure_webhooks_write(principal: dict[str, Any]) -> None:
    if principal.get("auth") == "api_key":
        if not _scope_allows(principal, "webhooks:write"):
            raise HTTPException(status_code=403, detail="API key missing required scope")
        return
    r = _jwt_role(principal)
    if r not in WRITE_WEBHOOKS:
        raise HTTPException(status_code=403, detail="Insufficient permissions")


def ensure_notifications_access(principal: dict[str, Any]) -> None:
    if principal.get("auth") == "api_key":
        if not _scope_allows(principal, "notifications:read"):
            raise HTTPException(status_code=403, detail="API key missing required scope")
        return
    r = _jwt_role(principal)
    if r not in WRITE_NOTIFICATIONS:
        raise HTTPException(status_code=403, detail="Insufficient permissions")


def ensure_model_admin_action(principal: dict[str, Any]) -> None:
    require_jwt_only(principal)
    if _jwt_role(principal) not in WRITE_MODELS_ADMIN:
        raise HTTPException(status_code=403, detail="Admin only")
