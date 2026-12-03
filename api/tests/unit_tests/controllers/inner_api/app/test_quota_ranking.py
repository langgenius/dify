"""Unit tests for the read-only inner_api workspace quota ranking endpoint."""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from flask import Flask

from controllers.inner_api.app.quota_ranking import AppQuotaRanking, AppQuotaRankingResponse
from domain.app.run_recency import QuotaCandidate, ResourceKey, ResourceKind

T0 = datetime(2026, 12, 1, 12, 0, 0)


@dataclass(frozen=True)
class _FakeRecencyService:
    result: list[QuotaCandidate]
    calls: list[str]

    def rank(self, tenant_id: str) -> list[QuotaCandidate]:
        self.calls.append(tenant_id)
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
                last_run_at=T0 + timedelta(minutes=5),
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
    assert payload["items"][0]["last_run_at"] == "2026-12-01T12:05:00Z"
    assert parsed.items[1].kind == ResourceKind.APP
    assert parsed.items[1].id == app_id
    assert parsed.items[1].status == "normal"
    assert payload["items"][1]["last_run_at"] is None


def test_quota_ranking_returns_empty_list_for_empty_workspace(monkeypatch: pytest.MonkeyPatch) -> None:
    tenant_uuid = uuid4()
    calls: list[str] = []
    fake_service = _FakeRecencyService(result=[], calls=calls)
    monkeypatch.setattr(
        "controllers.inner_api.app.quota_ranking.application_services",
        lambda: _Services(apps=_Apps(run_recency=fake_service)),
    )

    app = Flask("test-quota-ranking-empty")
    handler = inspect.unwrap(AppQuotaRanking.get)
    with app.test_request_context():
        payload = handler(AppQuotaRanking(), tenant_id=tenant_uuid)

    assert calls == [str(tenant_uuid)]
    assert payload == {"tenant_id": str(tenant_uuid), "items": []}
