"""Behavior that several index processors must share."""

import re
from collections.abc import Iterable
from contextvars import Context
from unittest.mock import patch

import pytest
from flask import has_app_context
from sqlalchemy.orm import Session, sessionmaker

from core.app.apps.exc import ModerationInvocationError
from core.entities.knowledge_entities import PreviewDetail
from core.model_manager import ModelManager
from graphon.model_runtime.entities.llm_entities import LLMUsage
from repositories.file.upload_file_repository import UploadFileRepository
from services.knowledge.entities.document import Document
from services.knowledge.entities.index_settings import SummaryIndexSettingDict
from services.knowledge.indexing.adapters.index_processor_base import PreviewFiles
from services.knowledge.indexing.adapters.paragraph_index_processor import ParagraphIndexProcessor
from services.knowledge.indexing.adapters.parent_child_index_processor import ParentChildIndexProcessor
from services.knowledge.indexing.adapters.qa_index_processor import QAIndexProcessor
from services.moderation_service import ModerationPhase
from tests.helpers.unit.core.model_fixtures import make_model_config
from tests.helpers.unit.core.model_moderation_fixtures import make_failing_moderated_model, make_moderated_manager


@pytest.fixture
def uploads(sqlite_session_factory: sessionmaker[Session]) -> UploadFileRepository:
    return UploadFileRepository(session_factory=sqlite_session_factory)


def _ignore_created_file(file_id: str) -> None:
    del file_id


class _PendingFuture:
    """A summary job that never finishes."""

    def __init__(self) -> None:
        self.cancel_count = 0

    def cancel(self) -> bool:
        self.cancel_count += 1
        return True


class _PendingExecutor:
    def __init__(self, future: _PendingFuture) -> None:
        self._future = future

    def __enter__(self) -> "_PendingExecutor":
        return self

    def __exit__(self, *_exc_info: object) -> None:
        pass

    def submit(self, *_args: object) -> _PendingFuture:
        return self._future


class _SummaryGenerator:
    """Build each summary from the received inputs and record the file reader passed to each job."""

    def __init__(self) -> None:
        self.readers: list[PreviewFiles] = []

    def generate(
        self,
        tenant_id: str,
        text: str,
        summary_index_setting: SummaryIndexSettingDict | None = None,
        document_language: str | None = None,
        *,
        files: PreviewFiles,
    ) -> tuple[str, LLMUsage]:
        assert summary_index_setting == {"enable": True}
        self.readers.append(files)
        summary = f"{tenant_id}, {text}, language={document_language}, app context={has_app_context()}"
        return summary, LLMUsage.empty_usage()


@pytest.mark.parametrize("processor_class", [ParagraphIndexProcessor, ParentChildIndexProcessor, QAIndexProcessor])
def test_transform_rejects_incomplete_process_rules(
    uploads: UploadFileRepository,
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
                uploads=uploads,
            )


@pytest.mark.parametrize("processor_class", [ParagraphIndexProcessor, ParentChildIndexProcessor])
def test_transform_requires_segmentation(
    uploads: UploadFileRepository, processor_class: type[ParagraphIndexProcessor] | type[ParentChildIndexProcessor]
) -> None:
    with pytest.raises(ValueError, match=r"^No segmentation found in rules\.$"):
        processor_class().transform(
            [Document(page_content="text", metadata={})],
            process_rule={"mode": "custom", "rules": {"parent_mode": "paragraph"}},
            tenant_id="tenant-1",
            on_upload_file_created=_ignore_created_file,
            uploads=uploads,
        )


@pytest.mark.parametrize("processor_class", [ParagraphIndexProcessor, ParentChildIndexProcessor])
def test_summary_preview_success_then_failure(
    uploads: UploadFileRepository,
    monkeypatch: pytest.MonkeyPatch,
    processor_class: type[ParagraphIndexProcessor] | type[ParentChildIndexProcessor],
) -> None:
    processor = processor_class()
    generator = _SummaryGenerator()
    monkeypatch.setattr(ParagraphIndexProcessor, "generate_summary", generator.generate)
    result = processor.generate_summary_preview(
        "tenant-1",
        [PreviewDetail(content="chunk-1"), PreviewDetail(content="chunk-2")],
        {"enable": True},
        doc_language="English",
        files=uploads,
    )

    assert result == [
        PreviewDetail(content="chunk-1", summary="tenant-1, chunk-1, language=English, app context=True"),
        PreviewDetail(content="chunk-2", summary="tenant-1, chunk-2, language=English, app context=True"),
    ]
    assert generator.readers == [uploads] * 2

    with (
        patch.object(ParagraphIndexProcessor, "generate_summary", side_effect=RuntimeError("summary failed")),
        pytest.raises(ValueError, match=r"^Failed to generate summaries for 1 chunk\(s\)\. Errors: summary failed$"),
    ):
        processor.generate_summary_preview(
            "tenant-1", [PreviewDetail(content="chunk-1")], {"enable": True}, files=uploads
        )


@pytest.mark.parametrize("processor_class", [ParagraphIndexProcessor, ParentChildIndexProcessor])
def test_summary_preview_works_without_flask_context(
    uploads: UploadFileRepository,
    monkeypatch: pytest.MonkeyPatch,
    processor_class: type[ParagraphIndexProcessor] | type[ParentChildIndexProcessor],
) -> None:
    generator = _SummaryGenerator()
    monkeypatch.setattr(ParagraphIndexProcessor, "generate_summary", generator.generate)

    # A new context has no Flask application pushed.
    result = Context().run(
        lambda: processor_class().generate_summary_preview(
            "tenant-1", [PreviewDetail(content="chunk-1")], {"enable": True}, files=uploads
        )
    )

    assert result == [
        PreviewDetail(content="chunk-1", summary="tenant-1, chunk-1, language=None, app context=False"),
    ]
    assert generator.readers == [uploads]


@pytest.mark.parametrize("processor_class", [ParagraphIndexProcessor, ParentChildIndexProcessor])
def test_summary_preview_cancels_jobs_after_timeout(
    uploads: UploadFileRepository, processor_class: type[ParagraphIndexProcessor] | type[ParentChildIndexProcessor]
) -> None:
    future = _PendingFuture()

    def wait(futures: Iterable[_PendingFuture], timeout: float) -> tuple[set[_PendingFuture], set[_PendingFuture]]:
        assert timeout == (5 if future.cancel_count else 60)
        return set(), set(futures)

    with (
        patch("concurrent.futures.ThreadPoolExecutor", return_value=_PendingExecutor(future)),
        patch("concurrent.futures.wait", wait),
        pytest.raises(
            ValueError,
            match=r"^Failed to generate summaries for 1 chunk\(s\)\. "
            r"Errors: Summary generation timeout: 1 chunks did not complete within 60s$",
        ),
    ):
        processor_class().generate_summary_preview(
            "tenant-1", [PreviewDetail(content="chunk-1")], {"enable": True}, files=uploads
        )

    assert future.cancel_count == 1


@pytest.mark.parametrize("processor_class", [ParagraphIndexProcessor, ParentChildIndexProcessor])
def test_summary_preview_preserves_model_moderation_errors(
    uploads: UploadFileRepository,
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
                    files=uploads,
                )
            assert rejected.value.error_code == ("moderation_unavailable" if unavailable else "moderation_rejected")
            assert provider.invocations == (0 if phase == "input" else 1)
