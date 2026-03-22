from __future__ import annotations

import uuid
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest

from app.services.alert_auto_assignment_service import AlertAutoAssignmentService


class _FakeScalars:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def all(self) -> list[Any]:
        return self._items


class _FakeExecuteResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalars(self) -> _FakeScalars:
        return _FakeScalars(self._items)


class FakeSession:
    def __init__(self, *, users: list[Any]) -> None:
        self._users = users
        self.upsert_args: dict[str, Any] | None = None

    async def execute(self, *_args: Any, **_kwargs: Any) -> _FakeExecuteResult:
        return _FakeExecuteResult(self._users)


@dataclass
class DummyUser:
    id: uuid.UUID


@pytest.mark.asyncio
async def test_round_robin_assigns_next_user(monkeypatch: pytest.MonkeyPatch) -> None:
    user1 = DummyUser(id=uuid.uuid4())
    user2 = DummyUser(id=uuid.uuid4())
    users = sorted([user1, user2], key=lambda u: u.id)

    session = FakeSession(users=users)
    alert = SimpleNamespace(assigned_to=None)

    async def fake_get_json_setting(_session: Any, *, key: str) -> Any:
        if key == AlertAutoAssignmentService._CONFIG_KEY:
            return {"enabled": True, "assignee_roles": ["analyst"]}
        if key == AlertAutoAssignmentService._CURSOR_KEY:
            return {"last_user_idx": 0}
        return None

    async def fake_upsert_json_setting(_session: Any, *, key: str, value: Any) -> None:
        assert key == AlertAutoAssignmentService._CURSOR_KEY
        session.upsert_args = {"key": key, "value": value}

    monkeypatch.setattr(AlertAutoAssignmentService, "_get_json_setting", staticmethod(fake_get_json_setting))
    monkeypatch.setattr(
        AlertAutoAssignmentService,
        "_upsert_json_setting",
        staticmethod(fake_upsert_json_setting),
    )

    await AlertAutoAssignmentService.assign_if_enabled(session=session, alert=alert)

    # last idx=0 => next idx=1
    assert alert.assigned_to == users[1].id
    assert session.upsert_args is not None
    assert session.upsert_args["value"] == {"last_user_idx": 1}


@pytest.mark.asyncio
async def test_round_robin_wraps_cursor(monkeypatch: pytest.MonkeyPatch) -> None:
    user1 = DummyUser(id=uuid.uuid4())
    user2 = DummyUser(id=uuid.uuid4())
    users = sorted([user1, user2], key=lambda u: u.id)

    session = FakeSession(users=users)
    alert = SimpleNamespace(assigned_to=None)

    async def fake_get_json_setting(_session: Any, *, key: str) -> Any:
        if key == AlertAutoAssignmentService._CONFIG_KEY:
            return {"enabled": True, "assignee_roles": ["analyst"]}
        if key == AlertAutoAssignmentService._CURSOR_KEY:
            return {"last_user_idx": len(users) - 1}
        return None

    async def fake_upsert_json_setting(_session: Any, *, key: str, value: Any) -> None:
        session.upsert_args = {"key": key, "value": value}

    monkeypatch.setattr(AlertAutoAssignmentService, "_get_json_setting", staticmethod(fake_get_json_setting))
    monkeypatch.setattr(
        AlertAutoAssignmentService,
        "_upsert_json_setting",
        staticmethod(fake_upsert_json_setting),
    )

    await AlertAutoAssignmentService.assign_if_enabled(session=session, alert=alert)

    assert alert.assigned_to == users[0].id
    assert session.upsert_args is not None
    assert session.upsert_args["value"] == {"last_user_idx": 0}


@pytest.mark.asyncio
async def test_disabled_config_does_not_assign(monkeypatch: pytest.MonkeyPatch) -> None:
    user1 = DummyUser(id=uuid.uuid4())
    session = FakeSession(users=[user1])
    alert = SimpleNamespace(assigned_to=None)

    async def fake_get_json_setting(_session: Any, *, key: str) -> Any:
        if key == AlertAutoAssignmentService._CONFIG_KEY:
            return {"enabled": False, "assignee_roles": ["analyst"]}
        return {"last_user_idx": 0}

    async def fake_upsert_json_setting(_session: Any, *, key: str, value: Any) -> None:
        raise AssertionError("should not upsert cursor when disabled")

    monkeypatch.setattr(AlertAutoAssignmentService, "_get_json_setting", staticmethod(fake_get_json_setting))
    monkeypatch.setattr(
        AlertAutoAssignmentService,
        "_upsert_json_setting",
        staticmethod(fake_upsert_json_setting),
    )

    await AlertAutoAssignmentService.assign_if_enabled(session=session, alert=alert)

    assert alert.assigned_to is None

