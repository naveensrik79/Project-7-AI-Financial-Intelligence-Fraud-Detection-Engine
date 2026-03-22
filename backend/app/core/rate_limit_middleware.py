from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.db.database import AsyncSessionLocal
from app.models.system_setting import SystemSetting
from sqlalchemy import select


@dataclass
class RateLimitConfig:
    auth_rpm: int = 100
    data_rpm: int = 1000
    window_seconds: int = 60


class _TokenBucket:
    def __init__(self, *, capacity: float) -> None:
        self.capacity = float(capacity)
        self.tokens = float(capacity)
        self.last_ts = 0.0


class InMemoryRateLimitStore:
    """
    In-memory fixed token bucket store keyed by a caller identifier.
    Used as default (and test-friendly) implementation.
    """

    def __init__(self) -> None:
        self._buckets: dict[str, _TokenBucket] = {}
        self._lock = asyncio.Lock()

    async def consume(
        self,
        *,
        key: str,
        capacity: float,
        refill_rate_tokens_per_sec: float,
        now: float,
        tokens_to_consume: float = 1.0,
    ) -> tuple[bool, float]:
        """
        Returns: (allowed, retry_after_seconds).
        retry_after_seconds is approximate and only meaningful when denied.
        """
        async with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = _TokenBucket(capacity=capacity)
                bucket.tokens = float(capacity)
                bucket.last_ts = now
                self._buckets[key] = bucket

            # Refill based on elapsed time since last request.
            elapsed = max(0.0, now - bucket.last_ts)
            bucket.tokens = min(bucket.capacity, bucket.tokens + elapsed * refill_rate_tokens_per_sec)
            bucket.last_ts = now

            if bucket.tokens >= tokens_to_consume:
                bucket.tokens -= tokens_to_consume
                return True, 0.0

            # Time until enough tokens for next request.
            deficit = tokens_to_consume - bucket.tokens
            retry_after = deficit / refill_rate_tokens_per_sec if refill_rate_tokens_per_sec > 0 else 60.0
            return False, float(retry_after)


ConfigLoader = Callable[[], Awaitable[RateLimitConfig]]


async def _default_rate_limit_config_loader() -> RateLimitConfig:
    """
    Load rate limiting settings from `system_settings.rate_limiting`.
    Falls back to PRD defaults when unset or malformed.
    """
    # Best-effort: avoid failing requests due to config load issues.
    try:
        async with AsyncSessionLocal() as session:
            row = await session.scalar(select(SystemSetting).where(SystemSetting.key == "rate_limiting"))
    except Exception:
        return RateLimitConfig()

    raw = getattr(row, "value", None) if row is not None else None
    if not isinstance(raw, dict):
        return RateLimitConfig()

    try:
        auth_rpm = int(raw.get("auth_rpm", RateLimitConfig.auth_rpm))
        data_rpm = int(raw.get("data_rpm", RateLimitConfig.data_rpm))
        window_seconds = int(raw.get("window_seconds", RateLimitConfig.window_seconds))
        window_seconds = max(10, min(window_seconds, 3600))
        auth_rpm = max(1, auth_rpm)
        data_rpm = max(1, data_rpm)
        return RateLimitConfig(auth_rpm=auth_rpm, data_rpm=data_rpm, window_seconds=window_seconds)
    except Exception:
        return RateLimitConfig()


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    F14.6 API rate limiting enforcement.

    - Applies only to `/api/v1/*` routes.
    - Category is based on path prefix:
      - `/api/v1/auth*` => auth_rpm
      - everything else under `/api/v1/*` => data_rpm
    - Hybrid fallback: current implementation uses in-memory store.
      Redis is left as optional future extension (repo currently has no redis dependency).
    """

    def __init__(
        self,
        app: Any,
        *,
        config_loader: Optional[ConfigLoader] = None,
        store: Optional[InMemoryRateLimitStore] = None,
        time_fn: Optional[Callable[[], float]] = None,
        cache_ttl_seconds: int = 5,
    ) -> None:
        super().__init__(app)
        self._config_loader = config_loader or _default_rate_limit_config_loader
        self._store = store or InMemoryRateLimitStore()
        self._time_fn = time_fn or time.time
        self._cache_ttl_seconds = int(cache_ttl_seconds)

        self._cached_config: RateLimitConfig | None = None
        self._cached_at: float = 0.0
        self._config_lock = asyncio.Lock()

    async def _get_config(self) -> RateLimitConfig:
        now = self._time_fn()
        if self._cached_config is not None and (now - self._cached_at) <= self._cache_ttl_seconds:
            return self._cached_config

        async with self._config_lock:
            now2 = self._time_fn()
            if self._cached_config is not None and (now2 - self._cached_at) <= self._cache_ttl_seconds:
                return self._cached_config
            cfg = await self._config_loader()
            self._cached_config = cfg
            self._cached_at = now2
            return cfg

    @staticmethod
    def _client_key(request: Request) -> str:
        # Prefer X-Forwarded-For for testability behind proxies.
        xff = request.headers.get("X-Forwarded-For", "")
        if xff.strip():
            return xff.split(",")[0].strip()
        if request.client and request.client.host:
            return request.client.host
        return "unknown"

    @staticmethod
    def _category_for_path(path: str) -> str:
        if path.startswith("/api/v1/auth"):
            return "auth"
        return "data"

    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Any]]) -> Any:
        path = request.url.path
        if not path.startswith("/api/v1/"):
            return await call_next(request)

        cfg = await self._get_config()
        category = self._category_for_path(path)
        rpm = cfg.auth_rpm if category == "auth" else cfg.data_rpm

        # Capacity is derived from rpm and window_seconds so config has intuitive burst semantics:
        # - window_seconds=60 => capacity=rpm (typical RPM)
        # - smaller windows allow less burst.
        capacity = rpm * (cfg.window_seconds / 60.0)
        refill_rate = rpm / 60.0  # tokens per second

        now = float(self._time_fn())
        key = f"{category}:{self._client_key(request)}"
        allowed, retry_after = await self._store.consume(
            key=key,
            capacity=capacity,
            refill_rate_tokens_per_sec=refill_rate,
            now=now,
        )
        if allowed:
            return await call_next(request)

        retry_after_int = max(1, int(retry_after + 0.999))
        return JSONResponse(
            status_code=429,
            content={"detail": "Rate limit exceeded"},
            headers={"Retry-After": str(retry_after_int)},
        )


