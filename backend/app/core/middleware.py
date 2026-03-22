"""Custom middleware: request timing, structured logging, correlation IDs."""
from __future__ import annotations
import time, uuid
from typing import Callable
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
import structlog

logger = structlog.get_logger(__name__)

class TimingMiddleware(BaseHTTPMiddleware):
    """Add X-Response-Time header and log request duration."""
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        start = time.perf_counter()
        correlation_id = request.headers.get("X-Correlation-ID", str(uuid.uuid4()))
        request.state.correlation_id = correlation_id
        response = await call_next(request)
        duration_ms = (time.perf_counter() - start) * 1000
        response.headers["X-Response-Time"] = f"{duration_ms:.1f}ms"
        response.headers["X-Correlation-ID"] = correlation_id
        logger.info("http_request", method=request.method, path=request.url.path,
                    status=response.status_code, duration_ms=round(duration_ms, 1),
                    correlation_id=correlation_id)
        return response
