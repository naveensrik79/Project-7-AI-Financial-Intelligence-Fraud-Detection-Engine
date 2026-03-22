from __future__ import annotations

import re
import uuid
from typing import Any, AsyncGenerator, Optional

from fastapi import Depends, HTTPException, Request, Response, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal
from app.db.database import get_db
from app.services.audit_service import AuditService

_API_PREFIX = "/api/v1"
_UUID_RE = re.compile(r"^[0-9a-fA-F-]{36}$")


async def _get_current_principal_optional(
    *,
    session: AsyncSession,
    authorization: Optional[str],
    x_api_key: Optional[str],
) -> dict[str, Any] | None:
    try:
        return await get_current_principal(session=session, authorization=authorization, x_api_key=x_api_key)
    except HTTPException:
        return None


def _resource_type_from_path(path: str) -> str:
    if not path.startswith(_API_PREFIX + "/"):
        return "unknown"
    rel = path[len(_API_PREFIX) + 1 :]
    return (rel.split("/", 1)[0] or "unknown").lower()


def _first_uuid_from_path_params(path_params: dict[str, Any]) -> uuid.UUID | None:
    for v in path_params.values():
        if v is None:
            continue
        s = str(v)
        if not s:
            continue
        if _UUID_RE.match(s):
            try:
                return uuid.UUID(s)
            except Exception:
                continue
        # Some tests/apps pass uuid strings without strict format.
        try:
            return uuid.UUID(s)
        except Exception:
            pass
    return None


def _action_from_method(method: str, resource_type: str) -> str:
    m = (method or "").upper()
    if m in {"GET", "HEAD"}:
        op = "read"
    elif m in {"POST", "PUT", "PATCH"}:
        op = "write"
    elif m == "DELETE":
        op = "delete"
    else:
        op = "access"
    return f"{op}:{resource_type}"


async def audit_request_logger(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db),
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> AsyncGenerator[None, None]:
    """
    Request-level audit logger for authenticated API calls.

    - Logs only for successful responses (2xx/3xx).
    - Avoids auth endpoints (auth already logs explicitly).
    - Avoids health endpoints to keep volume down.
    """
    principal = await _get_current_principal_optional(session=session, authorization=authorization, x_api_key=x_api_key)
    if principal is None:
        yield
        return

    path = request.url.path
    if path.startswith(f"{_API_PREFIX}/auth/") or path.startswith(f"{_API_PREFIX}/auth"):
        yield
        return
    if path.startswith(f"{_API_PREFIX}/health"):
        yield
        return

    resource_type = _resource_type_from_path(path)
    resource_id = _first_uuid_from_path_params(request.path_params)
    action = _action_from_method(request.method, resource_type)

    try:
        yield
    finally:
        # In FastAPI the `response.status_code` is set after the handler completes.
        status = int(getattr(response, "status_code", 0) or 0)
        if status < 200 or status >= 400:
            # Not a successful response; don't write an audit row.
            pass
        else:
            try:
                await AuditService.log_audit(
                    session,
                    request=request,
                    principal=principal,
                    action=action,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    details={
                        "method": request.method,
                        "path": path,
                        "status_code": status,
                    },
                    commit=True,
                )
            except Exception:
                # Best-effort audit: never fail the business request.
                pass

