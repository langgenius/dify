"""Behavior that several index processors must share."""

import re
from collections.abc import Iterable
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import nullcontext
from contextvars import Context
from threading import BoundedSemaphore, Event, current_thread
from unittest.mock import patch

import pytest
from flask import has_app_context
from sqlalchemy.orm import Session, sessionmaker

from core.app.apps.exc import ModerationInvocationError
from core.db.session_factory import session_factory
from core.entities.knowledge_entities import PreviewDetail
from core.model_manager import ModelManager
from core.rag.index_processor.index_processor_base import SummaryIndexSettingDict
from core.rag.index_processor.processor.paragraph_index_processor import ParagraphIndexProcessor
from core.rag.index_processor.processor.parent_child_index_processor import ParentChildIndexProcessor
from core.rag.index_processor.processor.qa_index_processor import QAIndexProcessor
from core.rag.models.document import Document
from graphon.model_runtime.entities.llm_entities import LLMUsage
from services.moderation_service import ModerationPhase
from tests.helpers.unit.core.model_fixtures import make_model_config
from tests.helpers.unit.core.model_moderation_fixtures import make_failing_moderated_model, make_moderated_manager


def _ignore_created_file(file_id: str) -> None:
    del file_id


class _SummaryGenerator:
    """Build each summary from the received inputs and keep the session it ran with."""

    def __init__(self) -> None:
        self.sessions: list[Session] = []

    def generate(
        self,
        tenant_id: str,
        text: str,
        summary_index_setting: SummaryIndexSettingDict | None = None,
        segment_id: str | None = None,
        document_language: str | None = None,
        *,
        session: Session,
    ) -> tuple[str, LLMUsage]:
        assert summary_index_setting == {"enable": True}
        assert segment_id is None
        self.sessions.append(session)
        summary = f"{tenant_id}, {text}, language={document_language}, app context={has_app_context()}"
        return summary, LLMUsage.empty_usage()


@pytest.mark.parametrize("processor_class", [ParagraphIndexProcessor, ParentChildIndexProcessor, QAIndexProcessor])
def test_transform_rejects_incomplete_process_rules(
    sqlite_session: Session,
    processor_class: type[ParagraphIndexProcessor] | type[ParentChildIndexProcessor] | type[QAIndexProcessor],
) -> None:
    processor = processor_class()
    cases: list[tuple[dict[str, object], str]] = [
        ({}, "No process rule found."),
        ({"rules": {"segmentation": {"max_tokens": 256}}}, "Invalid process rule mode."),
        ({"mode": "custom"}, "No rules found in process rule."),
    ]

    for process_rule, message in cases:
        with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
            processor.transform(
                [Document(page_content="text", metadata={})],
                process_rule=process_rule,
                tenant_id="tenant-1",
                on_upload_file_created=_ignore_created_file,
                session=sqlite_session,
            )


@pytest.mark.parametrize("processor_class", [ParagraphIndexProcessor, ParentChildIndexProcessor])
def test_transform_requires_segmentation(
    sqlite_session: Session, processor_class: type[ParagraphIndexProcessor] | type[ParentChildIndexProcessor]
) -> None:
    with pytest.raises(ValueError, match=r"^No segmentation found in rules\.$"):
        processor_class().transform(
            [Document(page_content="text", metadata={})],
            process_rule={"mode": "custom", "rules": {"parent_mode": "paragraph"}},
            tenant_id="tenant-1",
            on_upload_file_created=_ignore_created_file,
            session=sqlite_session,
        )


@pytest.mark.parametrize("processor_class", [ParagraphIndexProcessor, ParentChildIndexProcessor])
def test_summary_preview_success_then_failure(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    processor_class: type[ParagraphIndexProcessor] | type[ParentChildIndexProcessor],
) -> None:
    processor = processor_class()
    generator = _SummaryGenerator()
    monkeypatch.setattr(ParagraphIndexProcessor, "generate_summary", generator.generate)
    worker_sessions = [sqlite_session_factory(), sqlite_session_factory()]

    with patch.object(
        session_factory,
        "create_session",
        side_effect=[nullcontext(worker_session) for worker_session in worker_sessions],
    ):
        result = processor.generate_summary_preview(
            "tenant-1",
            [PreviewDetail(content="chunk-1"), PreviewDetail(content="chunk-2")],
            {"enable": True},
            doc_language="English",
            session=sqlite_session,
        )

    assert result == [
        PreviewDetail(content="chunk-1", summary="tenant-1, chunk-1, language=English, app context=True"),
        PreviewDetail(content="chunk-2", summary="tenant-1, chunk-2, language=English, app context=True"),
    ]
    assert len(generator.sessions) == 2
    assert {id(session) for session in generator.sessions} == {id(session) for session in worker_sessions}

    with (
        patch.object(ParagraphIndexProcessor, "generate_summary", side_effect=RuntimeError("summary failed")),
        pytest.raises(ValueError, match=r"^Failed to generate summaries for 1 chunk\(s\)\. Errors: summary failed$"),
    ):
        processor.generate_summary_preview(
            "tenant-1", [PreviewDetail(content="chunk-1")], {"enable": True}, session=sqlite_session
        )


@pytest.mark.parametrize("processor_class", [ParagraphIndexProcessor, ParentChildIndexProcessor])
def test_summary_preview_works_without_flask_context(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    processor_class: type[ParagraphIndexProcessor] | type[ParentChildIndexProcessor],
) -> None:
    generator = _SummaryGenerator()
    monkeypatch.setattr(ParagraphIndexProcessor, "generate_summary", generator.generate)

    # A new context has no Flask application pushed.
    result = Context().run(
        lambda: processor_class().generate_summary_preview(
            "tenant-1", [PreviewDetail(content="chunk-1")], {"enable": True}, session=sqlite_session
        )
    )

    assert result == [
        PreviewDetail(content="chunk-1", summary="tenant-1, chunk-1, language=None, app context=False"),
    ]
    assert len(generator.sessions) == 1
    assert generator.sessions[0] is not sqlite_session


@pytest.mark.parametrize("processor_class", [ParagraphIndexProcessor, ParentChildIndexProcessor])
def test_summary_preview_cancels_jobs_after_timeout(
    sqlite_session: Session, processor_class: type[ParagraphIndexProcessor] | type[ParentChildIndexProcessor]
) -> None:
    preview_items = [PreviewDetail(content="chunk-1")]
    started = Event()
    release = Event()
    finished = Event()
    slots = BoundedSemaphore(1)

    def generate_summary(*_args: object, **_kwargs: object) -> tuple[str, LLMUsage]:
        started.set()
        try:
            assert release.wait(timeout=10)
            return "late summary", LLMUsage.empty_usage()
        finally:
            finished.set()

    def expire_budget(
        futures: Iterable[Future[str]], timeout: float | None = None
    ) -> tuple[set[Future[str]], set[Future[str]]]:
        assert timeout is not None
        assert timeout <= 60
        assert started.wait(timeout=5)
        return wait(futures, timeout=0)

    with (
        patch.object(ParagraphIndexProcessor, "generate_summary", new=staticmethod(generate_summary)),
        patch("core.rag.index_processor.processor.paragraph_index_processor._summary_preview_slots", new=slots),
        patch("concurrent.futures.wait", new=expire_budget),
        ThreadPoolExecutor(max_workers=1) as requests,
    ):
        request = requests.submit(
            processor_class().generate_summary_preview,
            "tenant-1",
            preview_items,
            {"enable": True},
            session=sqlite_session,
        )
        try:
            assert started.wait(timeout=5)
            with pytest.raises(
                ValueError,
                match=r"^Failed to generate summaries for 1 chunk\(s\)\. "
                r"Errors: Summary generation timeout: 1 chunks did not complete within 60s$",
            ):
                request.result(timeout=2)
            assert preview_items[0].summary is None
            with pytest.raises(ValueError, match="Summary preview capacity is busy"):
                processor_class().generate_summary_preview(
                    "tenant-1", preview_items, {"enable": True}, session=sqlite_session
                )
        finally:
            release.set()
            assert finished.wait(timeout=5)

    assert slots.acquire(timeout=5)
    slots.release()
    assert preview_items[0].summary is None


def test_summary_preview_returns_empty_list(sqlite_session: Session) -> None:
    with patch("concurrent.futures.ThreadPoolExecutor") as executor_cls:
        result = ParagraphIndexProcessor().generate_summary_preview(
            "tenant-1", [], {"enable": True}, session=sqlite_session
        )

    assert result == []
    executor_cls.assert_not_called()


def test_summary_preview_skips_worker_when_budget_expired(sqlite_session: Session) -> None:
    preview_items = [PreviewDetail(content="chunk-1")]
    main_thread = current_thread()

    def fake_monotonic() -> float:
        return 0.0 if current_thread() is main_thread else 100.0

    with (
        patch("core.rag.index_processor.processor.paragraph_index_processor.monotonic", new=fake_monotonic),
        patch.object(ParagraphIndexProcessor, "generate_summary") as mock_generate_summary,
        pytest.raises(ValueError, match="Summary generation budget expired before the model call started"),
    ):
        ParagraphIndexProcessor().generate_summary_preview(
            "tenant-1", preview_items, {"enable": True}, session=sqlite_session
        )

    mock_generate_summary.assert_not_called()
    assert preview_items[0].summary is None


def test_summary_preview_releases_slot_when_submit_fails(sqlite_session: Session) -> None:
    slots = BoundedSemaphore(1)
    preview_items = [PreviewDetail(content="chunk-1")]

    with (
        patch("core.rag.index_processor.processor.paragraph_index_processor._summary_preview_slots", new=slots),
        patch.object(ThreadPoolExecutor, "submit", side_effect=RuntimeError("submit failed")),
        pytest.raises(RuntimeError, match="submit failed"),
    ):
        ParagraphIndexProcessor().generate_summary_preview(
            "tenant-1", preview_items, {"enable": True}, session=sqlite_session
        )

    assert slots.acquire(blocking=False)
    slots.release()


@pytest.mark.parametrize("processor_class", [ParagraphIndexProcessor, ParentChildIndexProcessor])
def test_summary_preview_preserves_model_moderation_errors(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    processor_class: type[ParagraphIndexProcessor] | type[ParentChildIndexProcessor],
) -> None:
    schema = make_model_config(provider="test-provider", model="test-model", mode="chat").model_schema
    phases: tuple[ModerationPhase, ...] = ("input", "output")
    for phase in phases:
        for unavailable in (False, True):
            instance, _ = make_failing_moderated_model(phase=phase, unavailable=unavailable)
            assert instance.moderation is not None
            manager, _, provider = make_moderated_manager(moderation=instance.moderation, cache=False, system=False)
            monkeypatch.setattr(ModelManager, "for_tenant", lambda _m=manager, **_kwargs: _m)
            monkeypatch.setattr(provider, "get_model_schema", lambda _model, _credentials, _s=schema: _s)

            with pytest.raises(ModerationInvocationError) as rejected:
                processor_class().generate_summary_preview(
                    "test-tenant-id",
                    [PreviewDetail(content="content")],
                    {"enable": True, "model_name": "test-model", "model_provider_name": "test-provider"},
                    session=sqlite_session,
                )
            assert rejected.value.error_code == ("moderation_unavailable" if unavailable else "moderation_rejected")
            assert provider.invocations == (0 if phase == "input" else 1)
