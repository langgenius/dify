"""Unit tests for production run recency gating in AppGenerateService."""

from __future__ import annotations

from unittest.mock import create_autospec
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

import services.app_generate_service as ags_module
from core.app.entities.app_invoke_entities import InvokeFrom
from models.account import Account
from models.model import App, AppMode
from services.app_generate_service import AppGenerateService
from services.knowledge.retrieval.retrieval import KnowledgeRetriever


class _SpyRecorder:
    def __init__(self) -> None:
        self.app_runs: list[tuple[str, str]] = []
        self.agent_runs: list[tuple[str, str]] = []

    def record_app(self, tenant_id: str, app_id: str) -> None:
        self.app_runs.append((tenant_id, app_id))

    def record_roster_agent(self, tenant_id: str, agent_id: str) -> None:
        self.agent_runs.append((tenant_id, agent_id))


def _app(*, mode: AppMode = AppMode.CHAT, is_universal: bool = False) -> App:
    app = App(
        tenant_id=str(uuid4()),
        name="Test App",
        mode=mode,
        enable_site=True,
        enable_api=True,
        is_universal=is_universal,
    )
    app.id = str(uuid4())
    return app


def _account() -> Account:
    account = Account(name="Alice", email="alice@example.com")
    account.id = str(uuid4())
    return account


def _service(recorder: _SpyRecorder) -> AppGenerateService:
    return AppGenerateService(
        knowledge_retrieval=create_autospec(KnowledgeRetriever, instance=True, spec_set=True),
        run_recency=recorder,
        app_available=lambda _tenant_id, _app_id: True,
    )


@pytest.mark.parametrize(
    ("invoke_from", "record_run_start", "is_universal", "mode", "expected"),
    [
        (InvokeFrom.SERVICE_API, True, False, AppMode.CHAT, True),
        (InvokeFrom.OPENAPI, True, False, AppMode.CHAT, True),
        (InvokeFrom.WEB_APP, True, False, AppMode.CHAT, True),
        (InvokeFrom.EXPLORE, True, False, AppMode.CHAT, True),
        (InvokeFrom.TRIGGER, True, False, AppMode.WORKFLOW, True),
        (InvokeFrom.DEBUGGER, True, False, AppMode.CHAT, False),
        (InvokeFrom.VALIDATION, True, False, AppMode.WORKFLOW, False),
        (InvokeFrom.PUBLISHED_PIPELINE, True, False, AppMode.WORKFLOW, False),
        (InvokeFrom.EXPLORE, False, False, AppMode.CHAT, False),  # Trial opt-out
        (InvokeFrom.SERVICE_API, True, True, AppMode.CHAT, False),  # Universal App
        (InvokeFrom.SERVICE_API, True, False, AppMode.AGENT, False),  # Runtime App row for Agent
    ],
)
def test_app_generate_service_records_only_production_ordinary_apps(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    invoke_from: InvokeFrom,
    record_run_start: bool,
    is_universal: bool,
    mode: AppMode,
    expected: bool,
) -> None:
    recorder = _SpyRecorder()
    service = _service(recorder)
    app = _app(mode=mode, is_universal=is_universal)
    monkeypatch.setattr(service, "_run_with_guardrails", lambda **_kwargs: {"ok": True})

    service.generate(
        app_model=app,
        user=_account(),
        args={"inputs": {}, "query": "hi"},
        invoke_from=invoke_from,
        record_run_start=record_run_start,
        session=sqlite_session,
        streaming=False,
    )

    assert recorder.app_runs == ([(app.tenant_id, app.id)] if expected else [])
    assert recorder.agent_runs == []


def test_app_generate_service_does_not_record_when_guardrails_reject(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _SpyRecorder()
    service = _service(recorder)

    def _reject(**_kwargs: object) -> object:
        raise RuntimeError("rate limited")

    monkeypatch.setattr(service, "_run_with_guardrails", _reject)

    with pytest.raises(RuntimeError, match="rate limited"):
        service.generate(
            app_model=_app(),
            user=_account(),
            args={"inputs": {}, "query": "hi"},
            invoke_from=InvokeFrom.SERVICE_API,
            session=sqlite_session,
            streaming=False,
        )

    assert recorder.app_runs == []


def test_app_generate_service_passes_roster_callback_for_agent_mode(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _SpyRecorder()
    service = _service(recorder)
    app = _app(mode=AppMode.AGENT)
    captured_callbacks: list[object] = []

    class _FakeRateLimit:
        def generate(self, data: object, _request_id: str) -> object:
            return data

    class _FakeAgentGen:
        @staticmethod
        def convert_to_event_stream(data: object) -> object:
            return data

        def generate(self, **kwargs: object) -> object:
            captured_callbacks.append(kwargs.get("on_roster_agent_run"))
            return {"ok": True}

    monkeypatch.setattr(ags_module, "AgentAppGenerator", _FakeAgentGen)
    monkeypatch.setattr(
        service,
        "_run_with_guardrails",
        lambda *, action, **_kwargs: action(_FakeRateLimit(), "req-1"),
    )

    for invoke_from, record_run_start in (
        (InvokeFrom.SERVICE_API, True),
        (InvokeFrom.EXPLORE, False),
        (InvokeFrom.DEBUGGER, True),
    ):
        service.generate(
            app_model=app,
            user=_account(),
            args={"inputs": {}, "query": "hi"},
            invoke_from=invoke_from,
            record_run_start=record_run_start,
            session=sqlite_session,
            streaming=True,
        )

    assert captured_callbacks == [recorder.record_roster_agent, None, None]
    assert recorder.app_runs == []
