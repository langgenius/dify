"""Import use cases over in-memory ports."""

import logging
from dataclasses import dataclass, field

import pytest

from domain.rag_pipeline.dsl import PipelineIcon
from domain.rag_pipeline.errors import ChunkStructureConflictError, PipelineDslWorkflowError
from machinery.context import RequestContext
from services.dsl_content import DSL_MAX_SIZE
from services.entities.dsl_import_status import ImportMode, ImportStatus
from services.rag_pipeline.dsl.contracts import (
    DatasetIconChoice,
    ImportCompleted,
    ImportFailed,
    ImportPending,
    ImportPipelineCommand,
    PendingPipelineImport,
    PipelineImportResult,
    PipelineImportWritten,
)
from services.rag_pipeline.dsl.errors import PendingImportError, PipelineNotFoundError
from services.rag_pipeline.dsl.importing import PipelineDslImportService
from tests.helpers.unit.services.pipeline_dsl_fakes import (
    ACCOUNT_ID,
    WORKSPACE_ID,
    InMemoryPendingImports,
    InMemoryPipelines,
    PlainSettingsReader,
    RecordingCreatorAccess,
    RecordingDependencies,
    StaticSources,
    request_context,
)

TARGET_ID = "55555555-5555-5555-5555-555555555555"
# Exported by workspace WORKSPACE_ID for dataset 22222222-2222-2222-2222-222222222222.
EXPORTED_REFERENCE = "SBcsvtvAKthTeDGMGHNA4hW8NdUuvwkWLTKZsyUc1oS2tIDHEcBWqpWLQvzip0xo"


def _dsl(
    *, version: str = "0.1.0", pipeline: str = "name: FAQ\n  description: about\n  icon: 🤖", extra: str = ""
) -> str:
    return f"""
version: {version}
kind: rag_pipeline
rag_pipeline:
  {pipeline}
workflow:
  graph:
    viewport: {{x: 1, y: 2, zoom: 3}}
    edges: []
    nodes:
      - id: retrieval
        data:
          type: knowledge-retrieval
          dataset_ids: ["{EXPORTED_REFERENCE}", "junk"]
      - id: index
        data:
          type: knowledge-index
          chunk_structure: text_model
{extra}
"""


@dataclass
class Slice:
    pipelines: InMemoryPipelines = field(default_factory=InMemoryPipelines)
    pending_imports: InMemoryPendingImports = field(default_factory=InMemoryPendingImports)
    dependencies: RecordingDependencies = field(default_factory=RecordingDependencies)
    sources: StaticSources = field(default_factory=StaticSources)
    creator_access: RecordingCreatorAccess = field(default_factory=RecordingCreatorAccess)

    @property
    def service(self) -> PipelineDslImportService:
        return PipelineDslImportService(
            pipelines=self.pipelines,
            pending_imports=self.pending_imports,
            dependencies=self.dependencies,
            knowledge_index_settings=PlainSettingsReader(),
            sources=self.sources,
            grant_creator_access=self.creator_access,
            initialize_private_dataset=self.creator_access,
        )

    def confirm(self, context: RequestContext, import_id: str) -> PipelineImportResult:
        return self.service.confirm_import(
            context, import_id, lambda pipeline_id, _private: "dataset-1" if pipeline_id else None
        )

    def import_content(self, content: str | None, *, target_pipeline_id: str | None = None) -> PipelineImportResult:
        return self.service.import_pipeline(
            request_context(),
            ImportPipelineCommand(
                mode=ImportMode.YAML_CONTENT, yaml_content=content, target_pipeline_id=target_pipeline_id
            ),
        )

    def import_url(self, url: str | None) -> PipelineImportResult:
        return self.service.import_pipeline(
            request_context(), ImportPipelineCommand(mode=ImportMode.YAML_URL, yaml_url=url)
        )

    def assert_nothing_written(self) -> None:
        assert self.pipelines.writes == []
        assert self.pending_imports.held == {}
        assert self.dependencies.remembered == {}
        assert self.creator_access.granted == []


@pytest.fixture
def slice_() -> Slice:
    return Slice()


class TestDirectImport:
    def test_a_valid_document_is_written_and_reported(self, slice_: Slice) -> None:
        result = slice_.import_content(_dsl())

        assert isinstance(result, ImportCompleted)
        assert result.status == ImportStatus.COMPLETED
        assert (result.pipeline_id, result.dataset_id, result.dataset_created) == ("pipeline-1", "dataset-1", True)
        assert result.imported_dsl_version == "0.1.0"
        [write] = slice_.pipelines.writes
        assert (write.workspace_id, write.account_id) == (WORKSPACE_ID, ACCOUNT_ID)
        assert write.target_pipeline_id is None
        assert (write.metadata.name, write.metadata.description) == ("FAQ", "about")
        assert write.icon == PipelineIcon(icon="🤖")
        assert [settings.chunk_structure for settings in write.knowledge_index_settings] == ["text_model"]

    def test_the_viewport_is_dropped_and_dataset_references_restored(self, slice_: Slice) -> None:
        slice_.import_content(_dsl())

        graph = slice_.pipelines.writes[0].workflow.graph
        assert "viewport" not in graph
        assert graph["nodes"][0]["data"]["dataset_ids"] == ["22222222-2222-2222-2222-222222222222"]

    def test_an_older_minor_version_completes_with_warnings(self, slice_: Slice) -> None:
        result = slice_.import_content(_dsl(version="0.0.9"))

        assert isinstance(result, ImportCompleted)
        assert result.status == ImportStatus.COMPLETED_WITH_WARNINGS
        assert result.imported_dsl_version == "0.0.9"

    def test_the_creator_gets_access_to_a_created_knowledge_base(self, slice_: Slice) -> None:
        slice_.import_content(_dsl())

        assert slice_.creator_access.granted == [(request_context(), "dataset-1")]

    def test_an_updated_knowledge_base_grants_nothing(self, slice_: Slice) -> None:
        slice_.pipelines.existing.add((WORKSPACE_ID, TARGET_ID))
        slice_.pipelines.written = PipelineImportWritten(
            pipeline_id=TARGET_ID, dataset_id="dataset-1", dataset_created=False
        )

        result = slice_.import_content(_dsl(), target_pipeline_id=TARGET_ID)

        assert isinstance(result, ImportCompleted)
        assert slice_.pipelines.writes[0].target_pipeline_id == TARGET_ID
        assert slice_.creator_access.granted == []

    def test_declared_dependencies_are_remembered_after_the_write(self, slice_: Slice) -> None:
        slice_.import_content(_dsl(extra="dependencies:\n  - type: marketplace\n"))

        assert slice_.dependencies.remembered == {"pipeline-1": ({"type": "marketplace"},)}
        assert slice_.dependencies.events == ["validate", "remember"]

    def test_a_document_without_dependencies_remembers_nothing(self, slice_: Slice) -> None:
        slice_.import_content(_dsl())

        assert slice_.dependencies.remembered == {}

    def test_a_failed_write_remembers_nothing(self, slice_: Slice) -> None:
        slice_.pipelines.save_error = ChunkStructureConflictError()

        result = slice_.import_content(_dsl(extra="dependencies:\n  - type: marketplace\n"))

        assert result == ImportFailed(
            import_id=result.import_id,
            error="Chunk structure is not compatible with the published pipeline",
            current_dsl_version="0.1.0",
        )
        slice_.assert_nothing_written()

    def test_an_unexpected_fault_is_not_reported_as_a_failed_import(self, slice_: Slice) -> None:
        slice_.pipelines.save_error = RuntimeError("database is down")

        with pytest.raises(RuntimeError, match="database is down"):
            slice_.import_content(_dsl())


class TestRefusedDocuments:
    @pytest.mark.parametrize(
        ("content", "error"),
        [
            pytest.param(None, "yaml_content is required when import_mode is yaml-content", id="no-content"),
            pytest.param("", "yaml_content is required when import_mode is yaml-content", id="empty-content"),
            pytest.param("x" * (DSL_MAX_SIZE + 1), "File size exceeds the limit of 10MB", id="too-large"),
            pytest.param("- a\n- b\n", "Invalid YAML format: content must be a mapping", id="not-a-mapping"),
            pytest.param(
                "version: 0.1\nrag_pipeline: {name: x}\n",
                "Invalid version type, expected str, got <class 'float'>",
                id="float-version",
            ),
            pytest.param("version: 0.1.0\n", "Missing rag_pipeline data in YAML content", id="no-pipeline"),
            pytest.param(_dsl(version="abc"), "Invalid DSL version: abc", id="unparseable-version"),
            pytest.param(_dsl(extra="dependencies: text\n"), "invalid dependencies", id="dependencies"),
            pytest.param(
                _dsl(pipeline="name: [a]"), "Invalid rag_pipeline.name in YAML content: must be text", id="name"
            ),
            pytest.param(
                "version: 0.1.0\nrag_pipeline: {name: x}\n", "Missing workflow data for rag pipeline", id="no-workflow"
            ),
            pytest.param(
                "version: 0.1.0\nrag_pipeline: {name: x}\nworkflow: {graph: []}\n",
                "Workflow graph must be a mapping",
                id="graph",
            ),
            pytest.param(
                "version: 0.1.0\nrag_pipeline: {name: x}\nworkflow: {graph: {nodes: [{data: {type: start}}]}}\n",
                "DSL is not valid, please check the Knowledge Index node.",
                id="no-knowledge-index",
            ),
            pytest.param(
                "version: 0.1.0\nrag_pipeline: {name: x}\n"
                "workflow: {graph: {nodes: [{data: {type: knowledge-index, invalid: true}}]}}\n",
                "invalid knowledge index",
                id="knowledge-index-settings",
            ),
        ],
    )
    def test_a_refused_document_fails_with_its_message_and_writes_nothing(
        self, slice_: Slice, content: str | None, error: str
    ) -> None:
        result = slice_.import_content(content)

        assert result == ImportFailed(import_id=result.import_id, error=error, current_dsl_version="0.1.0")
        slice_.assert_nothing_written()

    def test_invalid_yaml_reports_the_parser_message(self, slice_: Slice) -> None:
        result = slice_.import_content("a: [unclosed")

        assert isinstance(result, ImportFailed)
        assert result.error.startswith("Invalid YAML format: ")

    def test_invalid_yaml_is_not_logged_because_the_message_can_quote_secrets(
        self, slice_: Slice, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.DEBUG, logger="services.rag_pipeline.dsl.importing"):
            result = slice_.import_content("api_key: sk-secret\nbroken: [unclosed")

        assert isinstance(result, ImportFailed)
        assert caplog.records == []

    def test_refusals_after_the_document_and_target_checks_are_logged_with_their_traceback(
        self, slice_: Slice, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.ERROR, logger="services.rag_pipeline.dsl.importing"):
            result = slice_.import_content(_dsl(version="1.0"))

        assert isinstance(result, ImportFailed)
        [record] = caplog.records
        assert record.exc_info is not None

    @pytest.mark.parametrize(
        ("content", "target"),
        [(None, None), ("- a\n- b\n", None), ("version: 0.1.0\n", None), (_dsl(), TARGET_ID)],
        ids=["missing-content", "not-a-mapping", "missing-rag-pipeline", "unknown-target"],
    )
    def test_refusals_main_did_not_log_are_not_logged(
        self, slice_: Slice, caplog: pytest.LogCaptureFixture, content: str | None, target: str | None
    ) -> None:
        with caplog.at_level(logging.DEBUG, logger="services.rag_pipeline.dsl.importing"):
            result = slice_.import_content(content, target_pipeline_id=target)

        assert isinstance(result, ImportFailed)
        assert caplog.records == []

    def test_a_failed_fetch_is_not_logged_because_the_link_can_carry_tokens(
        self, slice_: Slice, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.DEBUG, logger="services.rag_pipeline.dsl.importing"):
            result = slice_.import_url("https://example.com/p.yml?token=secret")

        assert isinstance(result, ImportFailed)
        assert caplog.records == []

    def test_an_unknown_pending_import_is_not_logged(self, slice_: Slice, caplog: pytest.LogCaptureFixture) -> None:
        with caplog.at_level(logging.DEBUG, logger="services.rag_pipeline.dsl.importing"):
            result = slice_.confirm(request_context(), "import-1")

        assert isinstance(result, ImportFailed)
        assert caplog.records == []

    @pytest.mark.parametrize("target", [TARGET_ID, "not-a-uuid"])
    def test_an_unknown_target_is_not_found(self, slice_: Slice, target: str) -> None:
        result = slice_.import_content(_dsl(), target_pipeline_id=target)

        assert result == ImportFailed(
            import_id=result.import_id, error="Pipeline not found", current_dsl_version="0.1.0"
        )
        slice_.assert_nothing_written()

    def test_a_target_in_another_workspace_is_not_found(self, slice_: Slice) -> None:
        slice_.pipelines.existing.add(("another-workspace", TARGET_ID))

        result = slice_.import_content(_dsl(), target_pipeline_id=TARGET_ID)

        assert result == ImportFailed(
            import_id=result.import_id, error="Pipeline not found", current_dsl_version="0.1.0"
        )

    def test_a_missing_pipeline_is_reported_before_an_unparseable_version(self, slice_: Slice) -> None:
        result = slice_.import_content("version: abc\n")

        assert isinstance(result, ImportFailed)
        assert result.error == "Missing rag_pipeline data in YAML content"

    def test_an_unknown_target_is_reported_before_a_missing_workflow(self, slice_: Slice) -> None:
        result = slice_.import_content("version: 0.1.0\nrag_pipeline: {name: x}\n", target_pipeline_id=TARGET_ID)

        assert isinstance(result, ImportFailed)
        assert result.error == "Pipeline not found"

    def test_the_write_reports_a_target_that_disappeared(self, slice_: Slice) -> None:
        slice_.pipelines.existing.add((WORKSPACE_ID, TARGET_ID))
        slice_.pipelines.save_error = PipelineNotFoundError("Pipeline not found")

        result = slice_.import_content(_dsl(), target_pipeline_id=TARGET_ID)

        assert result == ImportFailed(
            import_id=result.import_id, error="Pipeline not found", current_dsl_version="0.1.0"
        )


class TestImportFromLink:
    def test_the_document_at_the_link_is_imported(self, slice_: Slice) -> None:
        slice_.sources.documents["https://example.com/flow.yml"] = _dsl()

        result = slice_.import_url("https://example.com/flow.yml")

        assert slice_.sources.requested == ["https://example.com/flow.yml"]
        assert isinstance(result, ImportCompleted)

    @pytest.mark.parametrize(
        ("url", "error"),
        [
            pytest.param(None, "yaml_url is required when import_mode is yaml-url", id="no-url"),
            pytest.param("", "yaml_url is required when import_mode is yaml-url", id="empty-url"),
            pytest.param(
                "https://example.com/missing", "Error fetching YAML from URL: 404 Not Found", id="fetch-failed"
            ),
        ],
    )
    def test_a_link_that_yields_no_document_fails(self, slice_: Slice, url: str | None, error: str) -> None:
        result = slice_.import_url(url)

        assert result == ImportFailed(import_id=result.import_id, error=error, current_dsl_version="0.1.0")
        slice_.assert_nothing_written()


class TestPendingImport:
    def test_a_newer_version_is_held_without_reading_its_parts(self, slice_: Slice) -> None:
        content = "version: 0.2.0\nrag_pipeline: text\ndependencies: text\nworkflow: text\n"

        result = slice_.import_content(content)

        assert result == ImportPending(
            import_id=result.import_id, pipeline_id=None, imported_dsl_version="0.2.0", current_dsl_version="0.1.0"
        )
        assert slice_.pending_imports.held == {
            result.import_id: PendingPipelineImport(
                workspace_id=WORKSPACE_ID,
                account_id=ACCOUNT_ID,
                mode=ImportMode.YAML_CONTENT,
                yaml_content=content,
                target_pipeline_id=None,
            )
        }
        assert slice_.pipelines.writes == []
        assert slice_.dependencies.events == []

    def test_a_pending_overwrite_keeps_its_target(self, slice_: Slice) -> None:
        slice_.pipelines.existing.add((WORKSPACE_ID, TARGET_ID))

        result = slice_.import_content(_dsl(version="1.0.0"), target_pipeline_id=TARGET_ID)

        assert isinstance(result, ImportPending)
        assert result.pipeline_id == TARGET_ID
        assert slice_.pending_imports.held[result.import_id].target_pipeline_id == TARGET_ID

    def test_a_link_is_held_as_the_text_it_returned(self, slice_: Slice) -> None:
        slice_.sources.documents["https://example.com/new"] = _dsl(version="0.2.0")

        result = slice_.import_url("https://example.com/new")

        assert isinstance(result, ImportPending)
        held = slice_.pending_imports.held[result.import_id]
        assert (held.mode, held.yaml_content) == (ImportMode.YAML_URL, _dsl(version="0.2.0"))


class TestConfirmImport:
    @staticmethod
    def _hold(slice_: Slice, *, content: str | None = None, target_pipeline_id: str | None = None) -> None:
        slice_.pending_imports.held["import-1"] = PendingPipelineImport(
            workspace_id=WORKSPACE_ID,
            account_id=ACCOUNT_ID,
            mode=ImportMode.YAML_CONTENT,
            yaml_content=_dsl(version="0.2.0") if content is None else content,
            target_pipeline_id=target_pipeline_id,
        )

    def test_the_held_document_is_written_as_a_confirmed_import(self, slice_: Slice) -> None:
        self._hold(slice_, target_pipeline_id=TARGET_ID)

        result = slice_.confirm(request_context(), "import-1")

        assert result == ImportCompleted(
            import_id="import-1",
            status=ImportStatus.COMPLETED,
            pipeline_id="pipeline-1",
            dataset_id="dataset-1",
            dataset_created=True,
            imported_dsl_version="0.2.0",
            current_dsl_version="0.1.0",
        )
        [write] = slice_.pipelines.writes
        assert write.expected_dataset_id == "dataset-1"
        assert write.target_pipeline_id == TARGET_ID
        assert slice_.pending_imports.consumed == ["import-1"]
        assert slice_.creator_access.granted == [(request_context(), "dataset-1")]

    # spec: credential-management/import-tools-into-a-knowledge-pipeline-or-snippet
    def test_confirmed_url_import_resets_only_app_user_tools(self, slice_: Slice) -> None:
        """Confirm a pending pipeline and check its write drops personal settings and stale IDs."""
        url = "https://example.com/tools"
        slice_.sources.documents[url] = _dsl(
            version="0.2.0",
            extra="""
      - id: source
        data:
          type: tool
          credential_source: end_user
          end_user_auth: {allowed_credential_types: [api-key], purpose: Search}
          test_credential_id: test-key
          credential_id: stale-key
          reuse_node_id: stale-source
      - id: shared
        data: {type: tool, credential_source: workspace, credential_id: shared-key}
""",
        )

        pending = slice_.import_url(url)
        assert isinstance(pending, ImportPending)
        result = slice_.confirm(request_context(), pending.import_id)

        assert isinstance(result, ImportCompleted)
        [write] = slice_.pipelines.writes
        assert write.workflow.nodes[-2:] == (
            {"id": "source", "data": {"type": "tool", "credential_source": "workspace"}},
            {"id": "shared", "data": {"type": "tool", "credential_source": "workspace", "credential_id": "shared-key"}},
        )

    def test_a_confirmed_import_refuses_invalid_dependencies(self, slice_: Slice) -> None:
        self._hold(slice_, content=_dsl(version="0.2.0", extra="dependencies: text\n"))

        result = slice_.confirm(request_context(), "import-1")

        assert isinstance(result, ImportFailed)
        assert slice_.dependencies.events == ["validate"]
        assert not slice_.pipelines.writes

    def test_an_unknown_import_fails(self, slice_: Slice) -> None:
        result = slice_.confirm(request_context(), "import-1")

        assert result == ImportFailed(
            import_id="import-1", error="Import information expired or does not exist", current_dsl_version="0.1.0"
        )

    @pytest.mark.parametrize(
        "context",
        [request_context(workspace_id="another-workspace"), request_context(account_id="another-account")],
        ids=["another-workspace", "another-account"],
    )
    def test_someone_elses_import_fails_as_unknown_and_stays_held(self, slice_: Slice, context: RequestContext) -> None:
        self._hold(slice_)

        result = slice_.confirm(context, "import-1")

        assert result == ImportFailed(
            import_id="import-1", error="Import information expired or does not exist", current_dsl_version="0.1.0"
        )
        assert "import-1" in slice_.pending_imports.held
        assert slice_.pipelines.writes == []

    def test_an_unreadable_record_fails(self, slice_: Slice) -> None:
        slice_.pending_imports.load_error = PendingImportError("Invalid import information")

        result = slice_.confirm(request_context(), "import-1")

        assert result == ImportFailed(
            import_id="import-1", error="Invalid import information", current_dsl_version="0.1.0"
        )

    def test_a_failed_write_keeps_the_import_for_a_retry(self, slice_: Slice) -> None:
        self._hold(slice_)
        slice_.pipelines.save_error = PipelineDslWorkflowError("missing value type")

        result = slice_.confirm(request_context(), "import-1")

        assert result == ImportFailed(import_id="import-1", error="missing value type", current_dsl_version="0.1.0")
        assert "import-1" in slice_.pending_imports.held
        assert slice_.pending_imports.consumed == []
        assert slice_.creator_access.granted == []

    def test_a_failed_removal_keeps_the_committed_import_locked(self, slice_: Slice) -> None:
        self._hold(slice_)
        slice_.pending_imports.consume_error = PendingImportError("Failed to remove the confirmed import information")

        result = slice_.confirm(request_context(), "import-1")

        assert isinstance(result, ImportCompleted)
        retry = slice_.confirm(request_context(), "import-1")
        assert isinstance(retry, ImportFailed)
        assert retry.error == "Import confirmation in progress"
        assert len(slice_.pipelines.writes) == 1
        assert "import-1" in slice_.pending_imports.held
        assert slice_.creator_access.granted == [(request_context(), "dataset-1")]

    def test_a_held_document_with_a_broken_workflow_fails_at_confirmation(self, slice_: Slice) -> None:
        self._hold(slice_, content="version: 0.2.0\nrag_pipeline: {name: x}\n")

        result = slice_.confirm(request_context(), "import-1")

        assert result == ImportFailed(
            import_id="import-1", error="Missing workflow data for rag pipeline", current_dsl_version="0.1.0"
        )


class TestImportAsNewDataset:
    ICON = DatasetIconChoice(icon="📊", icon_type="emoji", icon_background="#CAFFDA")

    def test_the_callers_icon_replaces_the_documents(self, slice_: Slice) -> None:
        result = slice_.service.import_as_new_dataset(request_context(), yaml_content=_dsl(), icon=self.ICON)

        assert isinstance(result, ImportCompleted)
        [write] = slice_.pipelines.writes
        assert write.icon == PipelineIcon(icon="📊", icon_type="emoji", icon_background="#CAFFDA")
        assert write.target_pipeline_id is None

    def test_access_to_the_new_knowledge_base_is_left_to_the_caller(self, slice_: Slice) -> None:
        slice_.service.import_as_new_dataset(request_context(), yaml_content=_dsl(), icon=self.ICON)

        assert slice_.creator_access.granted == []

    def test_empty_content_fails_like_an_inline_import(self, slice_: Slice) -> None:
        result = slice_.service.import_as_new_dataset(request_context(), yaml_content="", icon=self.ICON)

        assert result == ImportFailed(
            import_id=result.import_id,
            error="yaml_content is required when import_mode is yaml-content",
            current_dsl_version="0.1.0",
        )

    def test_a_newer_version_is_held(self, slice_: Slice) -> None:
        result = slice_.service.import_as_new_dataset(
            request_context(), yaml_content=_dsl(version="0.2.0"), icon=self.ICON
        )

        assert isinstance(result, ImportPending)
        assert slice_.pending_imports.held[result.import_id].mode is ImportMode.YAML_CONTENT
