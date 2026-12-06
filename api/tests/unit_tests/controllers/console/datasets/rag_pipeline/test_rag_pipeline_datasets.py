"""The knowledge base creation endpoints of a knowledge pipeline: admission, payload mapping and response."""

from collections.abc import Callable
from dataclasses import dataclass, field
from inspect import getclosurevars, unwrap

import pytest
from flask import Flask
from werkzeug.exceptions import UnprocessableEntity

from controllers.common.schema import JsonResponseWithStatus
from controllers.console.datasets.rag_pipeline import rag_pipeline_datasets as module
from controllers.console.datasets.rag_pipeline.rag_pipeline_datasets import (
    CreateEmptyRagPipelineDatasetApi,
    CreateRagPipelineDatasetApi,
)
from enums.account import TenantAccountRole
from machinery.context import RequestContext
from services.entities.dsl_import_status import ImportStatus
from services.rag_pipeline.dataset_from_dsl import CreateDatasetFromDslCommand
from services.rag_pipeline.dsl.contracts import DatasetIconChoice, ImportCompleted, PipelineImportResult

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
class _KnowledgeServices:
    pipeline_dsl: _PipelineDslServices


@dataclass(frozen=True)
class _ApplicationServices:
    knowledge: _KnowledgeServices


@pytest.fixture
def imports(monkeypatch: pytest.MonkeyPatch) -> RecordingImports:
    imports = RecordingImports()
    services = _ApplicationServices(
        knowledge=_KnowledgeServices(pipeline_dsl=_PipelineDslServices(dataset_creation=imports))
    )
    monkeypatch.setattr(module, "application_services", lambda: services)
    return imports


CONTEXT = RequestContext(request_id="request-1", trace_id=None, account_id="account-1", active_workspace_id="tenant-1")


def _admitted(view: Callable[..., object]) -> Callable[..., JsonResponseWithStatus]:
    """The view as admission calls it: request validation still runs, admission does not."""
    return unwrap(view, stop=lambda layer: "model" in getclosurevars(layer).nonlocals)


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

        with app.test_request_context("/", method="POST", json={"yaml_content": "name: test", **icon_info}):
            response, status = _admitted(api.post)(api, CONTEXT)

        assert imports.calls == [(CONTEXT, CreateDatasetFromDslCommand(yaml_content="name: test", icon=expected_icon))]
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

    def test_post_without_yaml_content_is_unprocessable(self, app: Flask, imports: RecordingImports) -> None:
        api = CreateRagPipelineDatasetApi()

        with app.test_request_context("/", method="POST", json={}), pytest.raises(UnprocessableEntity):
            _admitted(api.post)(api, CONTEXT)

        assert imports.calls == []


class TestAdmission:
    @pytest.mark.parametrize("view", [CreateRagPipelineDatasetApi.post, CreateEmptyRagPipelineDatasetApi.post])
    def test_only_dataset_editors_are_admitted(self, view: Callable[..., object]) -> None:
        admission = unwrap(view, stop=lambda layer: "allowed_roles" in getclosurevars(layer).nonlocals)

        assert getclosurevars(admission).nonlocals["allowed_roles"] == frozenset(
            {
                TenantAccountRole.OWNER,
                TenantAccountRole.ADMIN,
                TenantAccountRole.EDITOR,
                TenantAccountRole.DATASET_OPERATOR,
            }
        )
