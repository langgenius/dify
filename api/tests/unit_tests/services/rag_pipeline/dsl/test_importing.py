"""Import use cases over in-memory ports."""

from dataclasses import dataclass, field

import pytest

from machinery.context import RequestContext
from services.dsl_content import DSL_MAX_SIZE
from services.rag_pipeline.dsl.contracts import (
    CreateDatasetFromDslCommand,
    ImportCompleted,
    ImportFailed,
    ImportMode,
    ImportPending,
    ImportPhase,
    ImportPipelineCommand,
    ImportStatus,
    PendingPipelineImport,
    PipelineIcon,
    PipelineImportResult,
    PipelineImportWritten,
)
from services.rag_pipeline.dsl.errors import (
    ChunkStructureConflictError,
    PendingImportError,
    PipelineDslWorkflowError,
    PipelineNotFoundError,
)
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
        assert write.phase is ImportPhase.DIRECT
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
        slice_.pipelines.save_error = ChunkStructureConflictError(
            "Chunk structure is not compatible with the published pipeline"
        )

        result = slice_.import_content(_dsl(extra="dependencies:\n  - type: marketplace\n"))

        assert result == ImportFailed(
            import_id=result.import_id, error="Chunk structure is not compatible with the published pipeline"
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

        assert result == ImportFailed(import_id=result.import_id, error=error)
        slice_.assert_nothing_written()

    def test_invalid_yaml_reports_the_parser_message(self, slice_: Slice) -> None:
        result = slice_.import_content("a: [unclosed")

        assert isinstance(result, ImportFailed)
        assert result.error.startswith("Invalid YAML format: ")

    @pytest.mark.parametrize("target", [TARGET_ID, "not-a-uuid"])
    def test_an_unknown_target_is_not_found(self, slice_: Slice, target: str) -> None:
        result = slice_.import_content(_dsl(), target_pipeline_id=target)

        assert result == ImportFailed(import_id=result.import_id, error="Pipeline not found")
        slice_.assert_nothing_written()

    def test_a_target_in_another_workspace_is_not_found(self, slice_: Slice) -> None:
        slice_.pipelines.existing.add(("another-workspace", TARGET_ID))

        result = slice_.import_content(_dsl(), target_pipeline_id=TARGET_ID)

        assert result == ImportFailed(import_id=result.import_id, error="Pipeline not found")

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

        assert result == ImportFailed(import_id=result.import_id, error="Pipeline not found")


class TestImportFromLink:
    @pytest.mark.parametrize(
        ("url", "download_url"),
        [
            ("https://example.com/download", "https://example.com/download"),
            (" https://example.com/padded ", "https://example.com/padded"),
            (
                "https://github.com/org/repo/blob/main/templates/blob/flow.yaml?source=/blob/file",
                "https://raw.githubusercontent.com/org/repo/main/templates/blob/flow.yaml?source=/blob/file",
            ),
            (
                "https://github.com/blob/repo/blob/main/flow.yml",
                "https://raw.githubusercontent.com/blob/repo/main/flow.yml",
            ),
            (
                "https://github.com/org/repo/raw/main/templates/blob/flow.yaml",
                "https://github.com/org/repo/raw/main/templates/blob/flow.yaml",
            ),
            (
                "https://github.com/user-attachments/files/123/flow.yaml",
                "https://github.com/user-attachments/files/123/flow.yaml",
            ),
        ],
    )
    def test_a_github_file_page_is_read_from_its_raw_file(self, slice_: Slice, url: str, download_url: str) -> None:
        slice_.sources.bodies[download_url] = _dsl().encode()

        result = slice_.import_url(url)

        assert slice_.sources.requested == [download_url]
        assert isinstance(result, ImportCompleted)

    @pytest.mark.parametrize(
        ("url", "body", "error"),
        [
            pytest.param(None, None, "yaml_url is required when import_mode is yaml-url", id="no-url"),
            pytest.param("", None, "yaml_url is required when import_mode is yaml-url", id="empty-url"),
            pytest.param(
                "https://example.com/missing", None, "Error fetching YAML from URL: 404 Not Found", id="fetch-failed"
            ),
            pytest.param(
                "https://example.com/big",
                b"x" * (DSL_MAX_SIZE + 1),
                "File size exceeds the limit of 10MB",
                id="too-large",
            ),
            pytest.param("https://example.com/empty", b"", "Empty content from url", id="empty"),
        ],
    )
    def test_a_link_that_yields_no_document_fails(
        self, slice_: Slice, url: str | None, body: bytes | None, error: str
    ) -> None:
        if url and body is not None:
            slice_.sources.bodies[url] = body

        result = slice_.import_url(url)

        assert result == ImportFailed(import_id=result.import_id, error=error)
        slice_.assert_nothing_written()

    def test_a_body_that_is_not_utf8_fails_as_a_fetch_error(self, slice_: Slice) -> None:
        slice_.sources.bodies["https://example.com/binary"] = b"\xff\xfe"

        result = slice_.import_url("https://example.com/binary")

        assert isinstance(result, ImportFailed)
        assert result.error.startswith("Error fetching YAML from URL: 'utf-8' codec can't decode")


class TestPendingImport:
    def test_a_newer_version_is_held_without_reading_its_parts(self, slice_: Slice) -> None:
        content = "version: 0.2.0\nrag_pipeline: text\ndependencies: text\nworkflow: text\n"

        result = slice_.import_content(content)

        assert result == ImportPending(import_id=result.import_id, pipeline_id=None, imported_dsl_version="0.2.0")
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
        slice_.sources.bodies["https://example.com/new"] = _dsl(version="0.2.0").encode()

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

        result = slice_.service.confirm_import(request_context(), "import-1")

        assert result == ImportCompleted(
            import_id="import-1",
            status=ImportStatus.COMPLETED,
            pipeline_id="pipeline-1",
            dataset_id="dataset-1",
            dataset_created=True,
            imported_dsl_version="0.2.0",
        )
        [write] = slice_.pipelines.writes
        assert write.phase is ImportPhase.CONFIRMED
        assert write.target_pipeline_id == TARGET_ID
        assert slice_.pending_imports.consumed == ["import-1"]
        assert slice_.creator_access.granted == [(request_context(), "dataset-1")]

    def test_a_confirmed_import_does_not_check_or_remember_dependencies(self, slice_: Slice) -> None:
        self._hold(slice_, content=_dsl(version="0.2.0", extra="dependencies: text\n"))

        result = slice_.service.confirm_import(request_context(), "import-1")

        assert isinstance(result, ImportCompleted)
        assert slice_.dependencies.events == []

    def test_an_unknown_import_fails(self, slice_: Slice) -> None:
        result = slice_.service.confirm_import(request_context(), "import-1")

        assert result == ImportFailed(import_id="import-1", error="Import information expired or does not exist")

    @pytest.mark.parametrize(
        "context",
        [request_context(workspace_id="another-workspace"), request_context(account_id="another-account")],
        ids=["another-workspace", "another-account"],
    )
    def test_someone_elses_import_fails_as_unknown_and_stays_held(self, slice_: Slice, context: RequestContext) -> None:
        self._hold(slice_)

        result = slice_.service.confirm_import(context, "import-1")

        assert result == ImportFailed(import_id="import-1", error="Import information expired or does not exist")
        assert "import-1" in slice_.pending_imports.held
        assert slice_.pipelines.writes == []

    def test_an_unreadable_record_fails(self, slice_: Slice) -> None:
        slice_.pending_imports.load_error = PendingImportError("Invalid import information")

        result = slice_.service.confirm_import(request_context(), "import-1")

        assert result == ImportFailed(import_id="import-1", error="Invalid import information")

    def test_a_failed_write_keeps_the_import_for_a_retry(self, slice_: Slice) -> None:
        self._hold(slice_)
        slice_.pipelines.save_error = PipelineDslWorkflowError("missing value type")

        result = slice_.service.confirm_import(request_context(), "import-1")

        assert result == ImportFailed(import_id="import-1", error="missing value type")
        assert "import-1" in slice_.pending_imports.held
        assert slice_.pending_imports.consumed == []
        assert slice_.creator_access.granted == []

    def test_a_held_document_with_a_broken_workflow_fails_at_confirmation(self, slice_: Slice) -> None:
        self._hold(slice_, content="version: 0.2.0\nrag_pipeline: {name: x}\n")

        result = slice_.service.confirm_import(request_context(), "import-1")

        assert result == ImportFailed(import_id="import-1", error="Missing workflow data for rag pipeline")


class TestCreateDatasetFromDsl:
    ICON = PipelineIcon(icon="📊", icon_type="emoji", icon_background="#CAFFDA")

    def test_the_callers_icon_replaces_the_documents(self, slice_: Slice) -> None:
        result = slice_.service.create_dataset_from_dsl(
            request_context(), CreateDatasetFromDslCommand(yaml_content=_dsl(), icon=self.ICON)
        )

        assert isinstance(result, ImportCompleted)
        [write] = slice_.pipelines.writes
        assert write.icon == self.ICON
        assert write.phase is ImportPhase.DIRECT
        assert write.target_pipeline_id is None

    def test_access_to_the_new_knowledge_base_is_left_to_the_caller(self, slice_: Slice) -> None:
        slice_.service.create_dataset_from_dsl(
            request_context(), CreateDatasetFromDslCommand(yaml_content=_dsl(), icon=self.ICON)
        )

        assert slice_.creator_access.granted == []

    def test_empty_content_fails_like_an_inline_import(self, slice_: Slice) -> None:
        result = slice_.service.create_dataset_from_dsl(
            request_context(), CreateDatasetFromDslCommand(yaml_content="", icon=self.ICON)
        )

        assert result == ImportFailed(
            import_id=result.import_id, error="yaml_content is required when import_mode is yaml-content"
        )

    def test_a_newer_version_is_held(self, slice_: Slice) -> None:
        result = slice_.service.create_dataset_from_dsl(
            request_context(), CreateDatasetFromDslCommand(yaml_content=_dsl(version="0.2.0"), icon=self.ICON)
        )

        assert isinstance(result, ImportPending)
        assert slice_.pending_imports.held[result.import_id].mode is ImportMode.YAML_CONTENT
