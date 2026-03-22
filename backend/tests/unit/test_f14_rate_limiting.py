from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.rate_limit_middleware import RateLimitConfig, RateLimitMiddleware


@pytest.mark.parametrize("path", ["/api/v1/auth/login", "/api/v1/transactions"])
def test_rate_limiter_enforces_rpm_per_category(path: str) -> None:
    async def config_loader() -> RateLimitConfig:
        return RateLimitConfig(auth_rpm=2, data_rpm=2, window_seconds=60)

    def time_fn() -> float:
        return 1_700_000_000.0  # constant time => no refill

    app = FastAPI()
    app.add_middleware(RateLimitMiddleware, config_loader=config_loader, time_fn=time_fn, cache_ttl_seconds=5)

    @app.get(path)
    def _handler() -> dict[str, Any]:
        return {"ok": True}

    client = TestClient(app)
    headers = {"X-Forwarded-For": "203.0.113.10"}

    r1 = client.get(path, headers=headers)
    r2 = client.get(path, headers=headers)
    r3 = client.get(path, headers=headers)

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r3.status_code == 429


def test_rate_limiter_categories_do_not_share_buckets() -> None:
    async def config_loader() -> RateLimitConfig:
        return RateLimitConfig(auth_rpm=1, data_rpm=2, window_seconds=60)

    def time_fn() -> float:
        return 1_700_000_000.0

    app = FastAPI()
    app.add_middleware(RateLimitMiddleware, config_loader=config_loader, time_fn=time_fn, cache_ttl_seconds=5)

    @app.get("/api/v1/auth/login")
    def _auth() -> dict[str, Any]:
        return {"ok": True}

    @app.get("/api/v1/transactions")
    def _data() -> dict[str, Any]:
        return {"ok": True}

    client = TestClient(app)
    headers = {"X-Forwarded-For": "203.0.113.10"}

    # auth_rpm=1 => 2nd request should be blocked
    assert client.get("/api/v1/auth/login", headers=headers).status_code == 200
    assert client.get("/api/v1/auth/login", headers=headers).status_code == 429

    # data_rpm=2 => first two should pass (different category key)
    assert client.get("/api/v1/transactions", headers=headers).status_code == 200
    assert client.get("/api/v1/transactions", headers=headers).status_code == 200
    assert client.get("/api/v1/transactions", headers=headers).status_code == 429

