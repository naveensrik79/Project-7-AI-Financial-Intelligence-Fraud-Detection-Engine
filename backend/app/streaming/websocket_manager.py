from __future__ import annotations

from typing import Any

try:
    import socketio  # type: ignore
except Exception:  # pragma: no cover
    socketio = None


class _NoopSio:
    """No-op stub used when python-socketio isn't installed."""

    async def emit(self, *_args: Any, **_kwargs: Any) -> None:
        return None


# Socket.IO server used by the frontend dashboard for real-time updates.
# Namespaces:
# - /alerts: new_alert, alert_updated
# - /transactions: new_transaction
# - /dashboard: metrics_update (future)
if socketio is None:  # pragma: no cover
    sio = _NoopSio()
else:
    sio = socketio.AsyncServer(
        async_mode="asgi",
        cors_allowed_origins="*",
        ping_timeout=20,
        ping_interval=10,
    )

    @sio.event
    async def connect_default(sid: str, environ: dict[str, Any]):  # noqa: ANN001
        return None

    @sio.event(namespace="/alerts")
    async def connect_alerts(sid: str, environ: dict[str, Any]):  # noqa: ANN001
        return None

    @sio.event(namespace="/transactions")
    async def connect_transactions(sid: str, environ: dict[str, Any]):  # noqa: ANN001
        return None

    @sio.event(namespace="/dashboard")
    async def connect_dashboard(sid: str, environ: dict[str, Any]):  # noqa: ANN001
        return None

