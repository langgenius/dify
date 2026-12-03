"""Unit tests for the read-only inner_api workspace quota ranking endpoint."""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import pytest
from flask import Flask
from werkzeug.exceptions import ServiceUnavailable

from controllers.inner_api.app.quota_ranking import AppQuotaRanking, AppQuotaRankingResponse
from domain.app.run_recency import QuotaCandidate, ResourceKey, ResourceKind
from services.app.run_recency import RunRecencyUnavailableError

T0 = datetime(2026, 12, 1, 12, 0, 0)


@dataclass(frozen=True)
class _FakeRecencyService:
    result: list[QuotaCandidate] | None = None
    error: Exception | None = None
    calls: list[str] | None = None

    def rank(self, tenant_id: str) -> list[QuotaCandidate]:
        if self.calls is not None:
            self.calls.append(tenant_id)
        if self.error is not None:
            raise self.error
        assert self.result is not None
        return self.result


@dataclass(frozen=True)
class _Apps:
    run_recency: _FakeRecencyService


@dataclass(frozen=True)
class _Services:
    apps: _Apps


def test_quota_ranking_returns_canonical_utc_payload_with_status(monkeypatch: pytest.MonkeyPatch) -> None:
    tenant_uuid = uuid4()
    agent_id = str(uuid4())
    app_id = str(uuid4())
    calls: list[str] = []
    fake_service = _FakeRecencyService(
        result=[
            QuotaCandidate(
                resource=ResourceKey(ResourceKind.ROSTER_AGENT, agent_id),
                status="active",
                last_run_at=T0 + timedelta(minutes=5, microseconds=123456),
                updated_at=T0 - timedelta(days=1),
                created_at=T0 - timedelta(days=2),
            ),
            QuotaCandidate(
                resource=ResourceKey(ResourceKind.APP, app_id),
                status="normal",
                last_run_at=None,
                updated_at=T0,
                created_at=T0 - timedelta(hours=3),
            ),
        ],
        calls=calls,
    )
    monkeypatch.setattr(
        "controllers.inner_api.app.quota_ranking.application_services",
        lambda: _Services(apps=_Apps(run_recency=fake_service)),
    )

    app = Flask("test-quota-ranking")
    handler = inspect.unwrap(AppQuotaRanking.get)
    with app.test_request_context():
        payload = handler(AppQuotaRanking(), tenant_id=tenant_uuid)

    assert calls == [str(tenant_uuid)]
    parsed = AppQuotaRankingResponse.model_validate(payload)
    assert parsed.tenant_id == str(tenant_uuid)
    assert len(parsed.items) == 2
    assert parsed.items[0].kind == ResourceKind.ROSTER_AGENT
    assert parsed.items[0].id == agent_id
    assert parsed.items[0].status == "active"
    assert payload["items"][0]["effective_last_run_at"] == "2026-12-01T12:05:00.123456Z"
    assert parsed.items[1].kind == ResourceKind.APP
    assert parsed.items[1].id == app_id
    assert parsed.items[1].status == "normal"
    assert payload["items"][1]["effective_last_run_at"] is None


def test_quota_ranking_returns_503_when_pending_buffer_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_service = _FakeRecencyService(error=RunRecencyUnavailableError("redis unavailable"))
    monkeypatch.setattr(
        "controllers.inner_api.app.quota_ranking.application_services",
        lambda: _Services(apps=_Apps(run_recency=fake_service)),
    )

    app = Flask("test-quota-ranking-503")
    handler = inspect.unwrap(AppQuotaRanking.get)
    with app.test_request_context(), pytest.raises(ServiceUnavailable, match="Pending run recency is unavailable"):
        handler(AppQuotaRanking(), tenant_id=UUID(str(uuid4())))
