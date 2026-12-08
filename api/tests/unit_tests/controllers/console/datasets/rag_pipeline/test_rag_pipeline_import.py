"""The pipeline DSL endpoints: admission declarations, payload mapping, status codes and error mapping."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from inspect import getclosurevars, unwrap

import pytest
from flask import Flask
from werkzeug.exceptions import UnprocessableEntity

from controllers.common.errors import InvalidArgumentError
from controllers.common.rbac import DatasetByPipeline, Workspace
from controllers.common.schema import JsonResponseWithStatus
from controllers.console.datasets.error import PipelineNotFoundError as PipelineNotFoundHttpError
from controllers.console.datasets.rag_pipeline import rag_pipeline_import as module
from controllers.console.datasets.rag_pipeline.rag_pipeline_import import (
    RagPipelineExportApi,
    RagPipelineImportApi,
    RagPipelineImportCheckDependenciesApi,
    RagPipelineImportConfirmApi,
)
from controllers.console.wraps import RBACPermission
from enums.account import TenantAccountRole
from machinery.context import RequestContext
from services.entities.dsl_import_status import ImportMode, ImportStatus
from services.rag_pipeline.dsl.contracts import (
    ImportCompleted,
    ImportFailed,
    ImportPending,
    ImportPipelineCommand,
    PipelineImportResult,
)
from services.rag_pipeline.dsl.errors import (
    PipelineDslDependencyError,
    PipelineExportError,
    PipelineNotFoundError,
)
from tests.helpers.unit.controllers.rbac_introspection import rbac_checks

CONTEXT = RequestContext(
    request_id="request-1", trace_id=None, account_id="account-1", active_workspace_id="workspace-1"
)
COMPLETED = ImportCompleted(
    import_id="import-1",
    status=ImportStatus.COMPLETED,
    pipeline_id="pipeline-1",
    dataset_id="dataset-1",
    dataset_created=True,
    imported_dsl_version="0.1.0",
    current_dsl_version="0.1.0",
)
MISSING_DEPENDENCY = {
    "type": "marketplace",
    "value": {"marketplace_plugin_unique_identifier": "langgenius/openai:0.0.1@abc", "version": "0.0.1"},
    "current_identifier": None,
}


@dataclass
class RecordingImports:
    result: PipelineImportResult = COMPLETED
    imports: list[tuple[RequestContext, ImportPipelineCommand]] = field(default_factory=list)
    confirmations: list[tuple[RequestContext, str]] = field(default_factory=list)

    def import_pipeline(self, context: RequestContext, command: ImportPipelineCommand) -> PipelineImportResult:
        self.imports.append((context, command))
        return self.result

    def confirm_import(self, context: RequestContext, import_id: str) -> PipelineImportResult:
        self.confirmations.append((context, import_id))
        return self.result


@dataclass
class RecordingExports:
    document: str = "version: 0.1.0\n"
    missing: Sequence[Mapping[str, object]] = ()
    error: Exception | None = None
    exports: list[tuple[RequestContext, str, bool]] = field(default_factory=list)
    checks: list[tuple[RequestContext, str]] = field(default_factory=list)

    def export(self, context: RequestContext, pipeline_id: str, *, include_secret: bool) -> str:
        self.exports.append((context, pipeline_id, include_secret))
        if self.error is not None:
            raise self.error
        return self.document

    def check_dependencies(self, context: RequestContext, pipeline_id: str) -> Sequence[Mapping[str, object]]:
        self.checks.append((context, pipeline_id))
        if self.error is not None:
            raise self.error
        return self.missing


@dataclass(frozen=True)
class _PipelineDslServices:
    importing: RecordingImports
    exporting: RecordingExports


@dataclass(frozen=True)
class _KnowledgeServices:
    pipeline_dsl: _PipelineDslServices


@dataclass(frozen=True)
class _ApplicationServices:
    knowledge: _KnowledgeServices


@pytest.fixture
def app() -> Flask:
    return Flask("test_rag_pipeline_import")


@pytest.fixture
def imports() -> RecordingImports:
    return RecordingImports()


@pytest.fixture
def exports() -> RecordingExports:
    return RecordingExports()


@pytest.fixture(autouse=True)
def application_services(monkeypatch: pytest.MonkeyPatch, imports: RecordingImports, exports: RecordingExports) -> None:
    services = _ApplicationServices(
        knowledge=_KnowledgeServices(pipeline_dsl=_PipelineDslServices(importing=imports, exporting=exports))
    )
    monkeypatch.setattr(module, "application_services", lambda: services)


def _admitted(view: Callable[..., object]) -> Callable[..., JsonResponseWithStatus]:
    """The view as admission calls it: request validation still runs, admission does not."""
    return unwrap(view, stop=lambda layer: "model" in getclosurevars(layer).nonlocals)


class TestAdmission:
    @pytest.mark.parametrize(
        ("view", "permission", "locator"),
        [
            (RagPipelineImportApi.post, RBACPermission.DATASET_CREATE_AND_MANAGEMENT, Workspace),
            (RagPipelineImportConfirmApi.post, RBACPermission.DATASET_CREATE_AND_MANAGEMENT, Workspace),
            (RagPipelineImportCheckDependenciesApi.get, RBACPermission.DATASET_READONLY, DatasetByPipeline),
            (RagPipelineExportApi.get, RBACPermission.DATASET_IMPORT_EXPORT_DSL, DatasetByPipeline),
        ],
    )
    def test_each_endpoint_keeps_its_permission_and_resource(
        self, view: Callable[..., object], permission: RBACPermission, locator: type
    ) -> None:
        [check] = rbac_checks(view)

        assert check.scene == permission
        assert isinstance(check.locator, locator)

    @pytest.mark.parametrize(
        "view",
        [
            RagPipelineImportApi.post,
            RagPipelineImportConfirmApi.post,
            RagPipelineImportCheckDependenciesApi.get,
            RagPipelineExportApi.get,
        ],
    )
    def test_each_endpoint_admits_only_editors(self, view: Callable[..., object]) -> None:
        admission = unwrap(view, stop=lambda layer: "allowed_roles" in getclosurevars(layer).nonlocals)

        assert getclosurevars(admission).nonlocals["allowed_roles"] == frozenset(
            {TenantAccountRole.OWNER, TenantAccountRole.ADMIN, TenantAccountRole.EDITOR}
        )


class TestImport:
    def _post(self, app: Flask, payload: dict[str, object]) -> JsonResponseWithStatus:
        api = RagPipelineImportApi()
        with app.test_request_context("/", method="POST", json=payload):
            return _admitted(api.post)(api, CONTEXT)

    def test_a_completed_import_is_200_with_the_established_body(self, app: Flask, imports: RecordingImports) -> None:
        response, status = self._post(
            app,
            {
                "mode": "yaml-content",
                "yaml_content": "version: 0.1.0",
                "pipeline_id": "pipeline-1",
                "name": "ignored",
                "description": "ignored",
                "icon_type": "ignored",
                "icon": "ignored",
                "icon_background": "ignored",
            },
        )

        assert status == 200
        assert response == {
            "id": "import-1",
            "status": "completed",
            "pipeline_id": "pipeline-1",
            "dataset_id": "dataset-1",
            "current_dsl_version": "0.1.0",
            "imported_dsl_version": "0.1.0",
            "error": "",
        }
        assert imports.imports == [
            (
                CONTEXT,
                ImportPipelineCommand(
                    mode=ImportMode.YAML_CONTENT,
                    yaml_content="version: 0.1.0",
                    yaml_url=None,
                    target_pipeline_id="pipeline-1",
                ),
            )
        ]

    def test_a_link_import_passes_the_link(self, app: Flask, imports: RecordingImports) -> None:
        self._post(app, {"mode": "yaml-url", "yaml_url": "https://example.com/flow.yml"})

        [(_, command)] = imports.imports
        assert command == ImportPipelineCommand(mode=ImportMode.YAML_URL, yaml_url="https://example.com/flow.yml")

    @pytest.mark.parametrize(
        ("result", "status", "body"),
        [
            pytest.param(
                ImportCompleted(
                    import_id="import-1",
                    status=ImportStatus.COMPLETED_WITH_WARNINGS,
                    pipeline_id="pipeline-1",
                    dataset_id="dataset-1",
                    dataset_created=False,
                    imported_dsl_version="0.0.9",
                    current_dsl_version="0.1.0",
                ),
                200,
                {"status": "completed-with-warnings", "imported_dsl_version": "0.0.9", "dataset_id": "dataset-1"},
                id="warnings",
            ),
            pytest.param(
                ImportPending(
                    import_id="import-1", pipeline_id=None, imported_dsl_version="0.2.0", current_dsl_version="0.1.0"
                ),
                202,
                {"status": "pending", "pipeline_id": None, "dataset_id": None, "imported_dsl_version": "0.2.0"},
                id="pending",
            ),
            pytest.param(
                ImportFailed(import_id="import-1", error="Pipeline not found", current_dsl_version="0.1.0"),
                400,
                {
                    "status": "failed",
                    "pipeline_id": None,
                    "dataset_id": None,
                    "imported_dsl_version": "",
                    "error": "Pipeline not found",
                },
                id="failed",
            ),
        ],
    )
    def test_each_result_has_its_status_code(
        self, app: Flask, imports: RecordingImports, result: PipelineImportResult, status: int, body: dict[str, object]
    ) -> None:
        imports.result = result

        response, served_status = self._post(app, {"mode": "yaml-content", "yaml_content": "x"})

        assert served_status == status
        assert response.items() >= body.items()
        assert response["current_dsl_version"] == "0.1.0"
        assert "dataset_created" not in response

    def test_an_unknown_mode_is_an_invalid_argument(self, app: Flask, imports: RecordingImports) -> None:
        with pytest.raises(InvalidArgumentError) as error:
            self._post(app, {"mode": "create"})

        assert error.value.description == "Invalid import_mode: create"
        assert error.value.code == 400
        assert imports.imports == []

    @pytest.mark.parametrize(
        "payload", [{"yaml_content": "x"}, {"mode": 5}, {"mode": None}], ids=["missing", "number", "null"]
    )
    def test_a_mode_that_is_not_text_is_unprocessable(
        self, app: Flask, imports: RecordingImports, payload: dict[str, object]
    ) -> None:
        with pytest.raises(UnprocessableEntity):
            self._post(app, payload)

        assert imports.imports == []


class TestConfirm:
    @pytest.mark.parametrize(
        ("result", "status"),
        [
            (COMPLETED, 200),
            (
                ImportFailed(
                    import_id="import-1",
                    error="Import information expired or does not exist",
                    current_dsl_version="0.1.0",
                ),
                400,
            ),
        ],
        ids=["completed", "failed"],
    )
    def test_a_confirmation_is_200_or_400(
        self, imports: RecordingImports, result: PipelineImportResult, status: int
    ) -> None:
        imports.result = result
        api = RagPipelineImportConfirmApi()

        response, served_status = unwrap(api.post)(api, CONTEXT, "import-1")

        assert served_status == status
        assert response["id"] == "import-1"
        assert imports.confirmations == [(CONTEXT, "import-1")]


class TestCheckDependencies:
    def test_missing_dependencies_are_listed(self, exports: RecordingExports) -> None:
        exports.missing = [MISSING_DEPENDENCY]
        api = RagPipelineImportCheckDependenciesApi()

        response, status = unwrap(api.get)(api, CONTEXT, "pipeline-1")

        assert status == 200
        assert response == {"leaked_dependencies": [MISSING_DEPENDENCY]}
        assert exports.checks == [(CONTEXT, "pipeline-1")]

    def test_nothing_missing_is_an_empty_list(self) -> None:
        api = RagPipelineImportCheckDependenciesApi()

        assert unwrap(api.get)(api, CONTEXT, "pipeline-1") == ({"leaked_dependencies": []}, 200)

    def test_an_unknown_pipeline_is_the_pipeline_not_found_error(self, exports: RecordingExports) -> None:
        exports.error = PipelineNotFoundError("Pipeline not found")
        api = RagPipelineImportCheckDependenciesApi()

        with pytest.raises(PipelineNotFoundHttpError) as error:
            unwrap(api.get)(api, CONTEXT, "pipeline-1")

        assert (error.value.code, error.value.error_code) == (404, "pipeline_not_found")

    def test_an_unreadable_record_is_an_invalid_argument(self, exports: RecordingExports) -> None:
        exports.error = PipelineDslDependencyError("Invalid dependency information")
        api = RagPipelineImportCheckDependenciesApi()

        with pytest.raises(InvalidArgumentError) as error:
            unwrap(api.get)(api, CONTEXT, "pipeline-1")

        assert error.value.description == "Invalid dependency information"


class TestExport:
    def _get(self, app: Flask, query: str = "") -> JsonResponseWithStatus:
        api = RagPipelineExportApi()
        with app.test_request_context(f"/{query}", method="GET"):
            return _admitted(api.get)(api, CONTEXT, "pipeline-1")

    def test_the_document_is_returned_as_data(self, app: Flask, exports: RecordingExports) -> None:
        assert self._get(app) == ({"data": "version: 0.1.0\n"}, 200)
        assert exports.exports == [(CONTEXT, "pipeline-1", False)]

    @pytest.mark.parametrize(
        ("query", "include_secret"), [("?include_secret=true", True), ("?include_secret=1", False)]
    )
    def test_only_the_literal_true_includes_secrets(
        self, app: Flask, exports: RecordingExports, query: str, include_secret: bool
    ) -> None:
        self._get(app, query)

        assert exports.exports == [(CONTEXT, "pipeline-1", include_secret)]

    def test_an_unknown_pipeline_is_the_pipeline_not_found_error(self, app: Flask, exports: RecordingExports) -> None:
        exports.error = PipelineNotFoundError("Pipeline not found")

        with pytest.raises(PipelineNotFoundHttpError):
            self._get(app)

    @pytest.mark.parametrize(
        "message", ["Missing dataset for rag pipeline", "Missing draft workflow configuration, please check."]
    )
    def test_a_pipeline_that_cannot_be_exported_is_an_invalid_argument(
        self, app: Flask, exports: RecordingExports, message: str
    ) -> None:
        exports.error = PipelineExportError(message)

        with pytest.raises(InvalidArgumentError) as error:
            self._get(app)

        assert (error.value.code, error.value.error_code, error.value.description) == (400, "invalid_param", message)
