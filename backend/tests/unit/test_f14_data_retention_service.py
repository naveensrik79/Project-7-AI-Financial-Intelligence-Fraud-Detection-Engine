from __future__ import annotations

import datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from app.services.data_retention_service import DataRetentionService


class FakeSession:
    def __init__(self, *, retention_value: dict[str, Any] | None) -> None:
        self._retention_value = retention_value
        self.execute_calls: list[tuple[Any, Any]] = []
        self.commit_calls = 0

    async def scalar(self, *_args: Any, **_kwargs: Any) -> Any:
        if self._retention_value is None:
            return None
        return SimpleNamespace(value=self._retention_value)

    async def execute(self, stmt: Any, params: Any = None) -> Any:
        self.execute_calls.append((stmt, params))
        return None

    async def commit(self) -> None:
        self.commit_calls += 1


@pytest.mark.asyncio
async def test_data_retention_archives_audit_logs_and_deletes_other_tables() -> None:
    now = datetime.datetime(2026, 3, 20, tzinfo=datetime.timezone.utc)
    retention_value = {
        "transactions_days": 1,
        "fraud_alerts_days": 2,
        "risk_scores_days": 3,
        "rule_execution_logs_days": 4,
        "audit_logs_days": 5,
        "notifications_days": 6,
        # Not provided in settings payload in this repo; service should default if missing,
        # but we'll provide explicitly to make expectations clear.
        "cases_days": 7,
    }
    session = FakeSession(retention_value=retention_value)

    await DataRetentionService.run_cleanup(session, now=now)

    # 1 archive insert + 6 deletes.
    assert len(session.execute_calls) == 7
    assert session.commit_calls == 1

    first_stmt, first_params = session.execute_calls[0]
    assert first_params is not None
    assert first_params["cutoff"] == now - datetime.timedelta(days=retention_value["audit_logs_days"])

