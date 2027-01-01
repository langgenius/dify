"""The pipeline DSL repository over SQLite: what an import writes and what an export reads."""

import base64
import json
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date

import pytest
from sqlalchemy import Engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from core.helper import encrypter
from domain.rag_pipeline.dsl import PipelineDsl, PipelineIcon, build_export_document
from domain.rag_pipeline.errors import (
    ChunkStructureConflictError,
    InvalidPipelineDslError,
    PipelineDslWorkflowError,
)
from extensions.ext_storage import storage
from models.dataset import Dataset, DatasetCollectionBinding, Pipeline
from models.enums import DatasetRuntimeMode, DataSourceType
from models.workflow import Workflow, WorkflowType
from repositories.knowledge.rag_pipeline_repository import (
    SQLAlchemyPipelineDraftOwnerRepository,
    SQLAlchemyPipelineDslRepository,
)
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from services.knowledge.datasets.contracts import RagPipelineDatasetSettings
from services.rag_pipeline.dsl.contracts import PipelineImportWrite
from services.rag_pipeline.dsl.errors import PipelineExportError, PipelineNotFoundError
from tests.helpers.unit.model_factories import make_dataset, make_tenant, make_upload_file, make_workflow

WORKSPACE_ID = "00000000-0000-0000-0000-000000000001"
OTHER_WORKSPACE_ID = "00000000-0000-0000-0000-000000000002"
ACCOUNT_ID = "00000000-0000-0000-0000-000000000011"
PIPELINE_ID = "00000000-0000-0000-0000-000000000021"
UNKNOWN_PIPELINE_ID = "00000000-0000-0000-0000-000000000099"

HIGH_QUALITY = RagPipelineDatasetSettings(
    chunk_structure="text_model",
    indexing_technique="high_quality",
    embedding_model_provider="langgenius/openai/openai",
    embedding_model="text-embedding-3",
    keyword_number=7,
    retrieval_model={"search_method": "semantic_search", "top_k": 3},
    summary_index_setting={"enable": True},
)
ECONOMY = RagPipelineDatasetSettings(
    chunk_structure="hierarchical_model",
    indexing_technique="economy",
    embedding_model_provider="",
    embedding_model="",
    keyword_number=7,
    retrieval_model={"search_method": "keyword_search", "top_k": 2},
)


WORKFLOW_WITH_SECRET: dict[str, object] = {
    "graph": {"nodes": [], "edges": []},
    "environment_variables": [
        {"id": "env-1", "name": "token", "value_type": "secret", "value": "s3cret"},
        {
            "id": "env-2",
            "name": "shared_model",
            "value_type": "llm",
            "value": {"provider": "langgenius/openai/openai", "name": "gpt", "mode": "chat"},
        },
    ],
}


@pytest.fixture(autouse=True)
def reversible_secret_encryption(monkeypatch: pytest.MonkeyPatch) -> None:
    """Secret variables are encrypted with the workspace key, which a unit test has none of."""

    def encrypt(tenant_id: str, token: str) -> str:
        return f"encrypted[{tenant_id}]:{token}"

    def decrypt(tenant_id: str, token: str) -> str:
        return token.removeprefix(f"encrypted[{tenant_id}]:")

    monkeypatch.setattr(encrypter, "encrypt_token", encrypt)
    monkeypatch.setattr(encrypter, "decrypt_token", decrypt)


@pytest.fixture
def repository(sqlite_session_factory: sessionmaker[Session]) -> SQLAlchemyPipelineDslRepository:
    with sqlite_session_factory.begin() as session:
        session.add(make_tenant(tenant_id=WORKSPACE_ID, name="DSL workspace"))
    return SQLAlchemyPipelineDslRepository(session_factory=sqlite_session_factory)


def _write(
    *,
    dataset_name: str | None = None,
    expected_dataset_id: str | None = None,
    target_pipeline_id: str | None = None,
    pipeline: dict[str, object] | None = None,
    workflow: dict[str, object] | None = None,
    settings: tuple[RagPipelineDatasetSettings, ...] = (HIGH_QUALITY,),
    icon: PipelineIcon | None = None,
) -> PipelineImportWrite:
    dsl = PipelineDsl.parse(
        {
            "rag_pipeline": {"name": "FAQ", "description": "about"} if pipeline is None else pipeline,
            "workflow": workflow or {"graph": {"nodes": [{"id": "index", "data": {"type": "knowledge-index"}}]}},
        }
    )
    return PipelineImportWrite(
        workspace_id=WORKSPACE_ID,
        account_id=ACCOUNT_ID,
        dataset_name=dataset_name,
        expected_dataset_id=expected_dataset_id,
        target_pipeline_id=target_pipeline_id,
        metadata=dsl.metadata(),
        icon=icon or PipelineIcon(icon="🤖", icon_type="emoji"),
        workflow=dsl.require_workflow(),
        knowledge_index_settings=settings,
    )


def _seed_pipeline(
    session: Session,
    *,
    workspace_id: str = WORKSPACE_ID,
    published: bool = False,
    dataset_name: str | None = "Existing knowledge",
    with_draft: bool = True,
) -> None:
    pipeline = Pipeline(
        tenant_id=workspace_id,
        name="Existing",
        description="old",
        is_published=published,
        created_by=ACCOUNT_ID,
        updated_by=ACCOUNT_ID,
    )
    pipeline.id = PIPELINE_ID
    session.add(pipeline)
    if dataset_name is not None:
        session.add(
            make_dataset(
                dataset_id=None,
                tenant_id=workspace_id,
                name=dataset_name,
                description="old dataset",
                data_source_type=DataSourceType.UPLOAD_FILE,
                indexing_technique="economy",
                created_by=ACCOUNT_ID,
                chunk_structure="text_model",
                pipeline_id=PIPELINE_ID,
                icon_info={"icon": "📙"},
            )
        )
    if with_draft:
        session.add(
            make_workflow(
                tenant_id=workspace_id,
                app_id=PIPELINE_ID,
                workflow_type=WorkflowType.RAG_PIPELINE,
                graph={"nodes": [{"id": "old"}], "edges": []},
                created_by=ACCOUNT_ID,
            )
        )
    session.commit()


def _only[T](session: Session, model: type[T]) -> T:
    [row] = session.scalars(select(model)).all()
    return row


@contextmanager
def _failing_dataset_insert(engine: Engine) -> Generator[None]:
    def fail(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
        if statement.lstrip().upper().startswith("INSERT INTO DATASETS"):
            raise RuntimeError("forced dataset INSERT failure")

    event.listen(engine, "before_cursor_execute", fail)
    try:
        yield
    finally:
        event.remove(engine, "before_cursor_execute", fail)


class TestPipelineExists:
    def test_finds_a_pipeline_of_the_workspace_only(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        _seed_pipeline(sqlite_session)

        assert repository.pipeline_exists(WORKSPACE_ID, PIPELINE_ID) is True
        assert repository.pipeline_exists(OTHER_WORKSPACE_ID, PIPELINE_ID) is False
        assert repository.pipeline_exists(WORKSPACE_ID, UNKNOWN_PIPELINE_ID) is False

    def test_text_that_is_not_an_id_names_no_pipeline(self, repository: SQLAlchemyPipelineDslRepository) -> None:
        assert repository.pipeline_exists(WORKSPACE_ID, "not-a-uuid") is False


class TestNewPipeline:
    def test_creates_the_pipeline_its_draft_and_its_knowledge_base(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        written = repository.save_import(_write())

        pipeline = _only(sqlite_session, Pipeline)
        workflow = _only(sqlite_session, Workflow)
        dataset = _only(sqlite_session, Dataset)
        binding = _only(sqlite_session, DatasetCollectionBinding)
        assert (written.pipeline_id, written.dataset_id, written.dataset_created) == (pipeline.id, dataset.id, True)
        assert (pipeline.tenant_id, pipeline.name, pipeline.description) == (WORKSPACE_ID, "FAQ", "about")
        assert (pipeline.created_by, pipeline.updated_by, pipeline.workflow_id) == (ACCOUNT_ID, ACCOUNT_ID, workflow.id)
        assert (workflow.tenant_id, workflow.app_id, workflow.version) == (WORKSPACE_ID, pipeline.id, "draft")
        assert (workflow.type, workflow.created_by) == (WorkflowType.RAG_PIPELINE, ACCOUNT_ID)
        assert (dataset.tenant_id, dataset.pipeline_id, dataset.description) == (WORKSPACE_ID, pipeline.id, "about")
        assert (dataset.created_by, dataset.maintainer) == (ACCOUNT_ID, ACCOUNT_ID)
        assert dataset.runtime_mode == DatasetRuntimeMode.RAG_PIPELINE
        assert dataset.icon_info == {"icon_type": "emoji", "icon": "🤖", "icon_background": None, "icon_url": None}
        assert (dataset.indexing_technique, dataset.chunk_structure) == ("high_quality", "text_model")
        assert dataset.retrieval_model == {"search_method": "semantic_search", "top_k": 3}
        assert dataset.summary_index_setting == {"enable": True}
        assert (dataset.embedding_model_provider, dataset.embedding_model) == (
            "langgenius/openai/openai",
            "text-embedding-3",
        )
        assert dataset.collection_binding_id == binding.id
        assert (binding.provider_name, binding.model_name) == ("langgenius/openai/openai", "text-embedding-3")

    def test_stores_the_graph_and_the_variables(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        repository.save_import(
            _write(
                workflow={
                    "graph": {"nodes": [{"id": "index", "data": {"type": "knowledge-index"}}], "edges": []},
                    "environment_variables": [
                        {"id": "env-1", "name": "token", "value_type": "secret", "value": "s3cret"},
                        {"id": "env-2", "name": "plain", "value_type": "string", "value": "hello"},
                    ],
                    "conversation_variables": [{"id": "conv-1", "name": "topic", "value_type": "string", "value": "x"}],
                    "rag_pipeline_variables": [
                        {
                            "variable": "v1",
                            "label": "V1",
                            "type": "text-input",
                            "belong_to_node_id": "shared",
                            "required": True,
                            "max_length": 48,
                        }
                    ],
                }
            )
        )

        workflow = _only(sqlite_session, Workflow)
        assert workflow.graph_dict == {"nodes": [{"id": "index", "data": {"type": "knowledge-index"}}], "edges": []}
        assert "s3cret" not in workflow._environment_variables.replace(f"encrypted[{WORKSPACE_ID}]:s3cret", "")
        assert {variable.name: variable.value for variable in workflow.environment_variables} == {
            "token": "s3cret",
            "plain": "hello",
        }
        assert [variable.name for variable in workflow.conversation_variables] == ["topic"]
        assert [variable["variable"] for variable in workflow.rag_pipeline_variables] == ["v1"]

    def test_a_direct_import_gives_the_knowledge_base_a_numbered_name(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        for name, workspace_id in (("FAQ 1", WORKSPACE_ID), ("FAQ 2", WORKSPACE_ID), ("FAQ 7", OTHER_WORKSPACE_ID)):
            sqlite_session.add(make_dataset(dataset_id=None, tenant_id=workspace_id, name=name, created_by=ACCOUNT_ID))
        sqlite_session.commit()

        written = repository.save_import(_write())

        assert sqlite_session.get_one(Dataset, written.dataset_id).name == "FAQ 3"

    def test_a_direct_import_without_a_name_is_untitled(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        written = repository.save_import(_write(pipeline={"icon": "🤖"}))

        assert _only(sqlite_session, Pipeline).name == ""
        assert sqlite_session.get_one(Dataset, written.dataset_id).name == "Untitled 1"

    def test_a_requested_dataset_name_is_numbered_independently_of_the_pipeline(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        sqlite_session.add(make_dataset(dataset_id=None, tenant_id=WORKSPACE_ID, name="FAQ", created_by=ACCOUNT_ID))
        sqlite_session.commit()

        written = repository.save_import(_write(dataset_name="Caller"))

        assert sqlite_session.get_one(Dataset, written.dataset_id).name == "Caller 1"

    def test_an_economy_index_takes_the_keyword_number_and_no_binding(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        written = repository.save_import(_write(settings=(ECONOMY,)))

        dataset = sqlite_session.get_one(Dataset, written.dataset_id)
        assert (dataset.indexing_technique, dataset.keyword_number) == ("economy", 7)
        assert dataset.collection_binding_id is None
        assert dataset.summary_index_setting is None
        assert sqlite_session.scalars(select(DatasetCollectionBinding)).all() == []

    def test_an_existing_collection_binding_is_reused(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        first = repository.save_import(_write())
        second = repository.save_import(_write())

        bindings = sqlite_session.scalars(select(DatasetCollectionBinding)).all()
        assert len(bindings) == 1
        assert sqlite_session.get_one(Dataset, first.dataset_id).collection_binding_id == bindings[0].id
        assert sqlite_session.get_one(Dataset, second.dataset_id).collection_binding_id == bindings[0].id

    def test_several_knowledge_index_nodes_configure_one_knowledge_base_in_order(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        written = repository.save_import(_write(settings=(HIGH_QUALITY, ECONOMY)))

        dataset = _only(sqlite_session, Dataset)
        assert written.dataset_created is True
        assert (dataset.indexing_technique, dataset.chunk_structure) == ("high_quality", "text_model")
        assert dataset.keyword_number == 7
        assert dataset.embedding_model == "text-embedding-3"

    def test_a_rebound_target_cannot_be_overwritten(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        _seed_pipeline(sqlite_session)
        with pytest.raises(PipelineNotFoundError):
            repository.save_import(_write(target_pipeline_id=PIPELINE_ID, expected_dataset_id=UNKNOWN_PIPELINE_ID))
        assert _only(sqlite_session, Pipeline).name == "Existing"


class TestOverwrite:
    def test_a_direct_import_replaces_the_draft_and_keeps_the_knowledge_base_settings(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        _seed_pipeline(sqlite_session)

        written = repository.save_import(_write(target_pipeline_id=PIPELINE_ID, settings=(HIGH_QUALITY,)))

        pipeline = _only(sqlite_session, Pipeline)
        workflow = _only(sqlite_session, Workflow)
        dataset = _only(sqlite_session, Dataset)
        assert (written.pipeline_id, written.dataset_id, written.dataset_created) == (PIPELINE_ID, dataset.id, False)
        assert (pipeline.name, pipeline.description, pipeline.updated_by) == ("FAQ", "about", ACCOUNT_ID)
        assert workflow.graph_dict["nodes"] == [{"id": "index", "data": {"type": "knowledge-index"}}]
        assert workflow.updated_by == ACCOUNT_ID
        assert (dataset.name, dataset.description, dataset.icon_info) == (
            "Existing knowledge",
            "old dataset",
            {"icon": "📙"},
        )
        assert dataset.indexing_technique == "economy"
        assert dataset.retrieval_model is None
        assert (dataset.embedding_model, dataset.embedding_model_provider) == (
            "text-embedding-3",
            "langgenius/openai/openai",
        )
        assert dataset.collection_binding_id is not None
        assert dataset.summary_index_setting == {"enable": True}

    def test_import_into_a_published_pipeline_preserves_live_index_settings(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        _seed_pipeline(sqlite_session, published=True)
        dataset = _only(sqlite_session, Dataset)
        before = dataset.keyword_number
        repository.save_import(
            _write(target_pipeline_id=PIPELINE_ID, settings=(replace(ECONOMY, chunk_structure="text_model"),))
        )
        sqlite_session.refresh(dataset)
        assert dataset.keyword_number == before
        assert dataset.retrieval_model is None

    def test_a_document_without_name_and_description_keeps_the_pipelines(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        _seed_pipeline(sqlite_session)

        repository.save_import(_write(target_pipeline_id=PIPELINE_ID, pipeline={"icon": "🤖"}))

        pipeline = _only(sqlite_session, Pipeline)
        assert (pipeline.name, pipeline.description) == ("Existing", "old")

    def test_a_pipeline_without_a_knowledge_base_gets_one(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        _seed_pipeline(sqlite_session, dataset_name=None, with_draft=False)

        written = repository.save_import(_write(target_pipeline_id=PIPELINE_ID))

        assert written.dataset_created is True
        assert _only(sqlite_session, Dataset).pipeline_id == PIPELINE_ID
        assert _only(sqlite_session, Pipeline).workflow_id == _only(sqlite_session, Workflow).id

    def test_a_published_pipeline_refuses_another_chunk_structure_in_a_direct_import(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        _seed_pipeline(sqlite_session, published=True)

        with pytest.raises(ChunkStructureConflictError) as error:
            repository.save_import(_write(target_pipeline_id=PIPELINE_ID, settings=(ECONOMY,)))

        assert str(error.value) == "Chunk structure is not compatible with the published pipeline"
        sqlite_session.expire_all()
        assert _only(sqlite_session, Pipeline).name == "Existing"
        assert _only(sqlite_session, Workflow).graph_dict["nodes"] == [{"id": "old"}]

    def test_an_unpublished_pipeline_accepts_another_chunk_structure(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        _seed_pipeline(sqlite_session)

        repository.save_import(_write(target_pipeline_id=PIPELINE_ID, settings=(ECONOMY,)))

        assert _only(sqlite_session, Dataset).chunk_structure == "text_model"

    @pytest.mark.parametrize("target", [UNKNOWN_PIPELINE_ID, "not-a-uuid"])
    def test_a_direct_import_refuses_a_missing_target(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session, target: str
    ) -> None:
        with pytest.raises(PipelineNotFoundError, match="Pipeline not found"):
            repository.save_import(_write(target_pipeline_id=target))

        assert sqlite_session.scalars(select(Pipeline)).all() == []

    def test_a_target_of_another_workspace_is_missing(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        _seed_pipeline(sqlite_session, workspace_id=OTHER_WORKSPACE_ID)

        with pytest.raises(PipelineNotFoundError):
            repository.save_import(_write(target_pipeline_id=PIPELINE_ID))

        assert _only(sqlite_session, Pipeline).name == "Existing"


class TestFailedWrites:
    @pytest.mark.parametrize("description", [None, 5], ids=["null", "number"])
    def test_a_conversation_variable_description_that_is_not_text_is_a_workflow_error(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session, description: object
    ) -> None:
        variable = {"id": "v1", "name": "topic", "value_type": "string", "value": "x", "description": description}

        with pytest.raises(PipelineDslWorkflowError, match="has no len"):
            repository.save_import(_write(workflow={"graph": {}, "conversation_variables": [variable]}))

        assert sqlite_session.scalars(select(Pipeline)).all() == []

    @pytest.mark.parametrize(
        ("settings", "message"),
        [
            pytest.param(
                (replace(HIGH_QUALITY, chunk_structure="x" * 256),),
                "Invalid knowledge index node: chunk_structure must be at most 255 characters",
                id="chunk-structure",
            ),
            pytest.param(
                (replace(HIGH_QUALITY, embedding_model="m" * 256),),
                "Invalid knowledge index node: embedding_model must be at most 255 characters",
                id="embedding-model",
            ),
            pytest.param(
                (replace(HIGH_QUALITY, embedding_model_provider="p" * 256),),
                "Invalid knowledge index node: embedding_model_provider must be at most 255 characters",
                id="embedding-model-provider",
            ),
            pytest.param(
                (replace(ECONOMY, keyword_number=2**31),),
                "Invalid knowledge index node: keyword_number is out of range",
                id="keyword-number",
            ),
            pytest.param(
                (replace(HIGH_QUALITY, summary_index_setting={"since": date(2024, 1, 1)}),),
                "Invalid knowledge index node summary_index_setting: ",
                id="summary-index-setting",
            ),
        ],
    )
    def test_a_knowledge_index_value_the_knowledge_base_cannot_store_is_a_workflow_error(
        self,
        repository: SQLAlchemyPipelineDslRepository,
        sqlite_session: Session,
        settings: tuple[RagPipelineDatasetSettings, ...],
        message: str,
    ) -> None:
        with pytest.raises(PipelineDslWorkflowError) as error:
            repository.save_import(_write(settings=settings))

        assert str(error.value).startswith(message)
        assert sqlite_session.scalars(select(Pipeline)).all() == []

    def test_an_icon_the_knowledge_base_cannot_store_is_a_document_error(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        with pytest.raises(InvalidPipelineDslError, match="^Invalid rag_pipeline icon: "):
            repository.save_import(_write(icon=PipelineIcon(icon=date(2024, 1, 1), icon_type="emoji")))

        assert sqlite_session.scalars(select(Dataset)).all() == []

    def test_a_commit_failure_writes_nothing(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail(_session: Session) -> None:
            raise RuntimeError("commit failed")

        monkeypatch.setattr(Session, "commit", fail)
        with pytest.raises(RuntimeError, match="commit failed"):
            repository.save_import(_write())
        assert sqlite_session.scalars(select(Pipeline)).all() == []
        assert sqlite_session.scalars(select(Workflow)).all() == []
        assert sqlite_session.scalars(select(Dataset)).all() == []

    @pytest.mark.parametrize(
        ("workflow", "message"),
        [
            pytest.param(
                {"graph": {}, "environment_variables": [{"name": "token"}]}, "missing value type", id="variable-error"
            ),
            pytest.param(
                {"graph": {}, "conversation_variables": [{"value_type": "string", "value": "x"}]},
                "missing name",
                id="conversation-variable",
            ),
        ],
    )
    def test_an_invalid_variable_is_a_workflow_error_and_writes_nothing(
        self,
        repository: SQLAlchemyPipelineDslRepository,
        sqlite_session: Session,
        workflow: dict[str, object],
        message: str,
    ) -> None:
        with pytest.raises(PipelineDslWorkflowError) as error:
            repository.save_import(_write(workflow=workflow))

        assert str(error.value) == message
        assert sqlite_session.scalars(select(Pipeline)).all() == []

    def test_a_graph_json_cannot_store_is_a_workflow_error_and_writes_nothing(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        graph: dict[str, object] = {"nodes": [{"id": "index", "data": {"type": "knowledge-index"}}]}
        dated: dict[str, object] = {**graph, "created": date(2024, 1, 1)}
        looping: dict[str, object] = {**graph}
        looping["self"] = looping

        with pytest.raises(PipelineDslWorkflowError) as not_json:
            repository.save_import(_write(workflow={"graph": dated}))
        with pytest.raises(PipelineDslWorkflowError) as circular:
            repository.save_import(_write(workflow={"graph": looping}))

        assert str(not_json.value) == "Object of type date is not JSON serializable"
        assert str(circular.value) == "Circular reference detected"
        assert sqlite_session.scalars(select(Pipeline)).all() == []

    def test_an_environment_variable_without_an_id_is_a_workflow_error(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        variable = {"id": "", "name": "limit", "value_type": "string", "value": "3"}

        with pytest.raises(PipelineDslWorkflowError) as error:
            repository.save_import(_write(workflow={"graph": {}, "environment_variables": [variable]}))

        assert str(error.value) == "environment variable require a unique id"
        assert sqlite_session.scalars(select(Pipeline)).all() == []

    def test_a_conversation_variable_json_cannot_store_is_a_workflow_error(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        variable = {"id": "c1", "name": "memo", "value_type": "object", "value": {"on": date(2024, 1, 1)}}

        with pytest.raises(PipelineDslWorkflowError) as error:
            repository.save_import(_write(workflow={"graph": {}, "conversation_variables": [variable]}))

        assert str(error.value) == "Object of type date is not JSON serializable"
        assert sqlite_session.scalars(select(Pipeline)).all() == []

    @pytest.mark.parametrize(
        ("name", "too_long"),
        [
            pytest.param("n" * 256, "pipeline", id="pipeline-name"),
            pytest.param("n" * 254, "knowledge base", id="numbered-knowledge-base-name"),
        ],
    )
    def test_a_name_longer_than_its_column_is_refused(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session, name: str, too_long: str
    ) -> None:
        with pytest.raises(InvalidPipelineDslError) as error:
            repository.save_import(_write(pipeline={"name": name}))

        assert str(error.value) == (
            f"Invalid rag_pipeline.name in YAML content: the {too_long} name must be at most 255 characters"
        )
        assert sqlite_session.scalars(select(Pipeline)).all() == []

    def test_the_longest_name_that_fits_once_numbered_is_kept(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        repository.save_import(_write(pipeline={"name": "n" * 253}))

        assert _only(sqlite_session, Dataset).name == "n" * 253 + " 1"

    def test_an_invalid_pipeline_variable_is_a_workflow_error(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        with pytest.raises(PipelineDslWorkflowError) as error:
            repository.save_import(_write(workflow={"graph": {}, "rag_pipeline_variables": [{"label": "no name"}]}))

        assert "RAGPipelineVariable" in str(error.value)
        assert sqlite_session.scalars(select(Pipeline)).all() == []

    def test_a_reference_to_a_file_the_workspace_does_not_own_is_a_workflow_error(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        graph = {
            "nodes": [
                {
                    "id": "start",
                    "data": {
                        "type": "start",
                        "file": {
                            "dify_model_identity": "__dify__file__",
                            "transfer_method": "local_file",
                            "related_id": "00000000-0000-0000-0000-0000000000ff",
                        },
                    },
                }
            ]
        }

        with pytest.raises(PipelineDslWorkflowError, match="Upload files no longer exist"):
            repository.save_import(_write(workflow={"graph": graph}))

        assert sqlite_session.scalars(select(Pipeline)).all() == []

    def test_a_fault_after_the_pipeline_was_staged_leaves_nothing_behind(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session, sqlite_engine: Engine
    ) -> None:
        with _failing_dataset_insert(sqlite_engine), pytest.raises(RuntimeError, match="forced dataset INSERT"):
            repository.save_import(_write())

        assert sqlite_session.scalars(select(Pipeline)).all() == []
        assert sqlite_session.scalars(select(Workflow)).all() == []
        assert sqlite_session.scalars(select(DatasetCollectionBinding)).all() == []


class TestExportSource:
    def test_reads_the_knowledge_base_and_the_draft(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        _seed_pipeline(sqlite_session)

        source = repository.read_export_source(WORKSPACE_ID, PIPELINE_ID, include_secret=False)

        assert (source.name, source.description, source.icon) == ("Existing knowledge", "old", {"icon": "📙"})
        assert source.workflow["graph"] == {"nodes": [{"id": "old"}], "edges": []}
        assert set(source.workflow) == {
            "graph",
            "features",
            "environment_variables",
            "conversation_variables",
            "rag_pipeline_variables",
        }
        assert source.dependency_source.graph == {"nodes": [{"id": "old"}], "edges": []}
        assert source.dependency_source.llm_environment_models == {}

    def test_inlines_file_backed_icon_bytes_for_portable_export(
        self,
        repository: SQLAlchemyPipelineDslRepository,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _seed_pipeline(sqlite_session)
        upload = make_upload_file(
            tenant_id=WORKSPACE_ID,
            created_by=ACCOUNT_ID,
            key="icons/cover.png",
            name="cover.png",
            extension="png",
            mime_type="image/png",
        )
        sqlite_session.add(upload)
        dataset = sqlite_session.scalars(select(Dataset).where(Dataset.pipeline_id == PIPELINE_ID)).one()
        dataset.icon_info = {"icon_type": "image", "icon": upload.id, "icon_url": None}
        sqlite_session.commit()
        loaded: list[str] = []

        def load_once(key: str) -> bytes:
            loaded.append(key)
            return b"\x89PNG\r\n"

        monkeypatch.setattr(storage, "load_once", load_once)

        source = repository.read_export_source(WORKSPACE_ID, PIPELINE_ID, include_secret=False)

        expected_url = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n").decode("ascii")
        assert source.icon == {"icon_type": "image", "icon": upload.id, "icon_url": expected_url}
        assert loaded == ["icons/cover.png"]

    def test_missing_icon_storage_keeps_the_stored_inline_icon(
        self,
        repository: SQLAlchemyPipelineDslRepository,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _seed_pipeline(sqlite_session)
        upload = make_upload_file(
            tenant_id=WORKSPACE_ID,
            created_by=ACCOUNT_ID,
            key="icons/missing.png",
            name="missing.png",
            extension="png",
            mime_type="image/png",
        )
        sqlite_session.add(upload)
        dataset = sqlite_session.scalars(select(Dataset).where(Dataset.pipeline_id == PIPELINE_ID)).one()
        dataset.icon_info = {
            "icon_type": "image",
            "icon": upload.id,
            "icon_url": "data:image/png;base64,legacy-only-copy",
        }
        sqlite_session.commit()

        def load_once(key: str) -> bytes:
            raise FileNotFoundError(key)

        monkeypatch.setattr(storage, "load_once", load_once)

        source = repository.read_export_source(WORKSPACE_ID, PIPELINE_ID, include_secret=False)

        assert source.icon == dataset.icon_info

    def test_malformed_icon_file_id_keeps_the_stored_icon_payload(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        _seed_pipeline(sqlite_session)
        dataset = sqlite_session.scalars(select(Dataset).where(Dataset.pipeline_id == PIPELINE_ID)).one()
        dataset.icon_info = {
            "icon_type": "image",
            "icon": "missing-file",
            "icon_url": "data:image/png;base64,legacy-only-copy",
        }
        sqlite_session.commit()

        source = repository.read_export_source(WORKSPACE_ID, PIPELINE_ID, include_secret=False)

        assert source.icon == dataset.icon_info

    @pytest.mark.parametrize(("include_secret", "secret_value"), [(True, "s3cret"), (False, "")])
    def test_secrets_are_read_only_on_request_and_llm_models_are_listed(
        self, repository: SQLAlchemyPipelineDslRepository, include_secret: bool, secret_value: str
    ) -> None:
        written = repository.save_import(_write(workflow=WORKFLOW_WITH_SECRET))

        source = repository.read_export_source(WORKSPACE_ID, written.pipeline_id, include_secret=include_secret)

        assert source.workflow["environment_variables"][0]["value"] == secret_value
        assert source.workflow["environment_variables"][1]["value_type"] == "llm"
        assert source.dependency_source.llm_environment_models == {
            "shared_model": {"provider": "langgenius/openai/openai", "name": "gpt", "mode": "chat"}
        }

    def test_an_export_without_secrets_carries_what_the_stored_draft_serializes_without_them(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        written = repository.save_import(_write(workflow=WORKFLOW_WITH_SECRET))
        source = repository.read_export_source(WORKSPACE_ID, written.pipeline_id, include_secret=False)

        exported = build_export_document(
            name=source.name,
            description=source.description,
            icon=source.icon,
            workflow=source.workflow,
            dependencies=[],
            include_secret=False,
            export_reference=str,
        )

        draft = sqlite_session.scalars(select(Workflow).where(Workflow.app_id == written.pipeline_id)).one()
        assert exported["workflow"] == draft.to_dict(include_secret=False)

    @pytest.mark.parametrize(
        ("workspace_id", "pipeline_id"),
        [(OTHER_WORKSPACE_ID, PIPELINE_ID), (WORKSPACE_ID, UNKNOWN_PIPELINE_ID), (WORKSPACE_ID, "not-a-uuid")],
    )
    def test_a_pipeline_the_workspace_does_not_have_is_not_found(
        self,
        repository: SQLAlchemyPipelineDslRepository,
        sqlite_session: Session,
        workspace_id: str,
        pipeline_id: str,
    ) -> None:
        _seed_pipeline(sqlite_session)

        with pytest.raises(PipelineNotFoundError):
            repository.read_export_source(workspace_id, pipeline_id, include_secret=False)

    def test_a_pipeline_without_a_knowledge_base_cannot_be_exported(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        _seed_pipeline(sqlite_session, dataset_name=None)

        with pytest.raises(PipelineExportError) as error:
            repository.read_export_source(WORKSPACE_ID, PIPELINE_ID, include_secret=False)

        assert str(error.value) == "Missing dataset for rag pipeline"

    def test_a_pipeline_without_a_draft_cannot_be_exported(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        _seed_pipeline(sqlite_session, with_draft=False)

        with pytest.raises(PipelineExportError) as error:
            repository.read_export_source(WORKSPACE_ID, PIPELINE_ID, include_secret=False)

        assert str(error.value) == "Missing draft workflow configuration, please check."

    def test_the_stored_graph_is_json(
        self, repository: SQLAlchemyPipelineDslRepository, sqlite_session: Session
    ) -> None:
        repository.save_import(_write(workflow={"graph": {"nodes": [], "edges": [], "note": "é"}}))

        assert json.loads(_only(sqlite_session, Workflow).graph) == {"nodes": [], "edges": [], "note": "é"}


def _add_pipeline(session_factory: sessionmaker[Session], *, tenant_id: str = "tenant-1") -> str:
    with session_factory.begin() as session:
        pipeline = Pipeline(tenant_id=tenant_id, name="Draft pipeline")
        session.add(pipeline)
        session.flush()
        return pipeline.id


@pytest.fixture
def draft_owner_repository(sqlite_session_factory: sessionmaker[Session]) -> SQLAlchemyPipelineDraftOwnerRepository:
    return SQLAlchemyPipelineDraftOwnerRepository(session_factory=sqlite_session_factory)


def test_a_pipeline_is_resolved_with_its_draft_workflow(
    draft_owner_repository: SQLAlchemyPipelineDraftOwnerRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    pipeline_id = _add_pipeline(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        published = make_workflow(tenant_id="tenant-1", app_id=pipeline_id, version="2026-01-01")
        draft = make_workflow(tenant_id="tenant-1", app_id=pipeline_id)
        session.add_all([published, draft])
        session.flush()
        draft_id = draft.id

    draft_owner_repository.require_draft_owner(workspace_id="tenant-1", owner_id=pipeline_id)

    assert draft_owner_repository.find_draft_workflow_id(workspace_id="tenant-1", owner_id=pipeline_id) == draft_id


def test_a_pipeline_without_a_draft_has_no_workflow(
    draft_owner_repository: SQLAlchemyPipelineDraftOwnerRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    pipeline_id = _add_pipeline(sqlite_session_factory)

    assert draft_owner_repository.find_draft_workflow_id(workspace_id="tenant-1", owner_id=pipeline_id) is None


def test_a_pipeline_outside_the_workspace_is_not_found(
    draft_owner_repository: SQLAlchemyPipelineDraftOwnerRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    pipeline_id = _add_pipeline(sqlite_session_factory, tenant_id="tenant-2")

    with pytest.raises(RagPipelineResourceNotFoundError, match="Pipeline not found"):
        draft_owner_repository.require_draft_owner(workspace_id="tenant-1", owner_id=pipeline_id)
    with pytest.raises(RagPipelineResourceNotFoundError):
        draft_owner_repository.find_draft_workflow_id(workspace_id="tenant-1", owner_id=pipeline_id)
    with pytest.raises(RagPipelineResourceNotFoundError):
        draft_owner_repository.require_draft_owner(
            workspace_id="tenant-1", owner_id="00000000-0000-0000-0000-000000000000"
        )
