from __future__ import annotations

import asyncio
import datetime
import hashlib
import hmac
import json
from typing import Any, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import AsyncSessionLocal
from app.models.webhook import Webhook
from app.services.feature_flag_service import FeatureFlagService


class WebhookDispatchService:
    """
    Runtime outbound webhook delivery for system + alert events.

    - Signs payloads using HMAC-SHA256 with the webhook `secret`.
    - Retries with exponential backoff (max 5 retries).
    - Updates webhook `failure_count` and `last_triggered_at`.
    """

    SIGNATURE_HEADER = "X-FinShield-Signature"
    MAX_RETRIES = 5
    BASE_DELAY_S = 1
    MAX_DELAY_S = 30

    @classmethod
    def _sign_json(cls, *, secret: str, body_bytes: bytes) -> str:
        secret_bytes = (secret or "").encode("utf-8")
        return hmac.new(secret_bytes, body_bytes, hashlib.sha256).hexdigest()

    @classmethod
    async def dispatch(
        cls,
        *,
        event: str,
        data: dict[str, Any],
        session: AsyncSession | None = None,
        timeout_s: float = 10.0,
    ) -> None:
        # Default request body contract: { "event": <event>, "data": <payload> }
        request_body: dict[str, Any] = {"event": event, "data": data}
        body_bytes = json.dumps(request_body, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode("utf-8")

        if session is not None:
            await cls._dispatch_with_session(event=event, data=data, body_bytes=body_bytes, session=session, timeout_s=timeout_s)
        else:
            async with AsyncSessionLocal() as s:
                await cls._dispatch_with_session(
                    event=event,
                    data=data,
                    body_bytes=body_bytes,
                    session=s,
                    timeout_s=timeout_s,
                )

    @classmethod
    async def _dispatch_with_session(
        cls,
        *,
        event: str,
        data: dict[str, Any],
        body_bytes: bytes,
        session: AsyncSession,
        timeout_s: float,
    ) -> None:
        # F14.7: if integrations are disabled, suppress outbound webhook delivery.
        try:
            flags = await FeatureFlagService.get_feature_flags(session)
            if not flags.integrations_enabled:
                return
        except Exception:
            pass

        webhooks = (
            await session.execute(
                select(Webhook)
                .where(Webhook.is_active.is_(True))
                .where(Webhook.events.any(event))
            )
        ).scalars().all()

        if not webhooks:
            return

        for w in webhooks:
            last_err: str | None = None
            success = False
            delay_s = cls.BASE_DELAY_S

            for attempt in range(1, cls.MAX_RETRIES + 1):
                try:
                    signature = cls._sign_json(secret=w.secret, body_bytes=body_bytes)
                    headers = {
                        "Content-Type": "application/json",
                        cls.SIGNATURE_HEADER: signature,
                    }

                    async with httpx.AsyncClient(timeout=timeout_s) as client:
                        resp = await client.post(w.url, content=body_bytes, headers=headers)

                    if 200 <= resp.status_code < 300:
                        success = True
                        break
                    last_err = f"HTTP {resp.status_code}: {resp.text[:200]}"
                except Exception as e:
                    last_err = str(e)

                if attempt < cls.MAX_RETRIES:
                    await asyncio.sleep(delay_s)
                    delay_s = min(delay_s * 2, cls.MAX_DELAY_S)

            w.failure_count = 0 if success else int(w.failure_count or 0) + 1
            w.last_triggered_at = datetime.datetime.now(datetime.timezone.utc)
            session.add(w)
            await session.commit()

