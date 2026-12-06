"""Unit tests for rag_pipeline_datasets controller endpoints."""

from __future__ import annotations

from dataclasses import dataclass, field
from inspect import unwrap

import pytest
from flask import Flask
from werkzeug.exceptions import Forbidden

from controllers.console.datasets.rag_pipeline import rag_pipeline_datasets as module
from controllers.console.datasets.rag_pipeline.rag_pipeline_datasets import (
    CreateEmptyRagPipelineDatasetApi,
    CreateRagPipelineDatasetApi,
    RagPipelineDatasetImportPayload,
)
from machinery.context import RequestContext
from models.account import Account, TenantAccountRole
from services.entities.dsl_import_status import ImportStatus
from services.rag_pipeline.dataset_from_dsl import CreateDatasetFromDslCommand
from services.rag_pipeline.dsl.contracts import DatasetIconChoice, ImportCompleted, PipelineImportResult
from tests.helpers.unit.model_factories import make_account

COMPLETED = ImportCompleted(
    import_id="import-1",
    status=ImportStatus.COMPLETED,
    pipeline_id="pipeline-1",
    dataset_id="ds-1",
    dataset_created=True,
    imported_dsl_version="0.1.0",
    current_dsl_version="0.1.0",
)
DEFAULT_ICON = DatasetIconChoice(icon="📙", icon_type="emoji", icon_background="#FFF4ED", icon_url=None)


@dataclass
class RecordingImports:
    result: PipelineImportResult = COMPLETED
    calls: list[tuple[RequestContext, CreateDatasetFromDslCommand]] = field(default_factory=list)

    def create(self, context: RequestContext, command: CreateDatasetFromDslCommand) -> PipelineImportResult:
        self.calls.append((context, command))
        return self.result


@dataclass(frozen=True)
class _PipelineDslServices:
    dataset_creation: RecordingImports


@dataclass(frozen=True)
class _ApplicationServices:
    pipeline_dsl: _PipelineDslServices


@pytest.fixture
def imports(monkeypatch: pytest.MonkeyPatch) -> RecordingImports:
    imports = RecordingImports()
    services = _ApplicationServices(pipeline_dsl=_PipelineDslServices(dataset_creation=imports))
    monkeypatch.setattr(module, "application_services", lambda: services)
    return imports


def _account(*, editor: bool) -> Account:
    return make_account(
        account_id=None,
        name="RAG Pipeline Tester",
        email="rag-pipeline@example.com",
        role=TenantAccountRole.EDITOR if editor else TenantAccountRole.NORMAL,
    )


def _payload(**extra: object) -> RagPipelineDatasetImportPayload:
    return RagPipelineDatasetImportPayload.model_validate({"yaml_content": "name: test", **extra})


class TestCreateRagPipelineDatasetApi:
    @pytest.mark.parametrize(
        ("icon_info", "expected_icon"),
        [
            ({}, DEFAULT_ICON),
            (
                {"icon_info": {"icon": "📊", "icon_background": "#CAFFDA", "icon_type": "emoji"}},
                DatasetIconChoice(icon="📊", icon_type="emoji", icon_background="#CAFFDA", icon_url=None),
            ),
        ],
        ids=["default-icon", "template-icon"],
    )
    def test_post_creates_the_dataset_from_the_dsl(
        self, app: Flask, imports: RecordingImports, icon_info: dict[str, object], expected_icon: DatasetIconChoice
    ) -> None:
        api = CreateRagPipelineDatasetApi()
        user = _account(editor=True)

        with app.test_request_context("/"):
            response, status = unwrap(api.post)(api, _payload(**icon_info), "tenant-1", user)

        [(context, command)] = imports.calls
        assert (context.account_id, context.active_workspace_id) == (user.id, "tenant-1")
        assert command == CreateDatasetFromDslCommand(yaml_content="name: test", icon=expected_icon)
        assert status == 201
        assert response == {
            "id": "import-1",
            "status": "completed",
            "dataset_id": "ds-1",
            "pipeline_id": "pipeline-1",
            "current_dsl_version": "0.1.0",
            "imported_dsl_version": "0.1.0",
            "error": "",
        }

    def test_post_forbidden_non_editor(self, app: Flask, imports: RecordingImports) -> None:
        api = CreateRagPipelineDatasetApi()

        with app.test_request_context("/"), pytest.raises(Forbidden):
            unwrap(api.post)(api, _payload(), "tenant-1", _account(editor=False))

        assert imports.calls == []

    def test_payload_requires_yaml_content(self) -> None:
        with pytest.raises(ValueError, match="1 validation error for RagPipelineDatasetImportPayload\\\nyaml_content"):
            RagPipelineDatasetImportPayload.model_validate({})


class TestCreateEmptyRagPipelineDatasetApi:
    def test_post_forbidden_non_editor(self, app: Flask) -> None:
        api = CreateEmptyRagPipelineDatasetApi()
        method = unwrap(api.post)

        user = _account(editor=False)

        with app.test_request_context("/"):
            with pytest.raises(Forbidden):
                method(api, "tenant-1", user)
