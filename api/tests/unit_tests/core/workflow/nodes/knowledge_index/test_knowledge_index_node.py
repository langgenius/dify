import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.rag.index_processor.constant.index_type import IndexStructureType, IndexTechniqueType
from core.rag.index_processor.index_processor_base import SummaryIndexSettingDict
from core.rag.models.document import GeneralChunk, MultimodalGeneralStructureChunk
from core.workflow.nodes.knowledge_index.entities import KnowledgeIndexNodeData
from core.workflow.nodes.knowledge_index.exc import KnowledgeIndexNodeError
from core.workflow.nodes.knowledge_index.knowledge_index_node import KnowledgeIndexNode
from core.workflow.nodes.knowledge_index.protocols import (
    SUMMARY_INDEX_SERVICE_CONTEXT_KEY,
    IndexingResultDict,
    Preview,
    PreviewItem,
)
from core.workflow.system_variables import SystemVariableKey, build_system_variables
from graphon.enums import WorkflowNodeExecutionStatus
from graphon.runtime import InitParams, RuntimeState, VariablePool
from graphon.variables.segments import StringSegment
from tests.workflow_test_utils import build_test_graph_init_params

type _ChunkPayload = Mapping[str, list[dict[str, str | None]]]


@dataclass(frozen=True)
class _PreviewCall:
    chunks: MultimodalGeneralStructureChunk
    dataset_id: str
    document_id: str
    chunk_structure: str
    summary_index_setting: SummaryIndexSettingDict | None
    session: Session


@dataclass(frozen=True)
class _IndexCall:
    dataset_id: str
    document_id: str
    original_document_id: str
    chunks: MultimodalGeneralStructureChunk
    batch: str
    summary_index_setting: SummaryIndexSettingDict | None
    session: Session


@dataclass(frozen=True)
class _SummaryCall:
    dataset_id: str
    document_id: str
    is_preview: bool
    summary_index_setting: SummaryIndexSettingDict | None


def _make_indexing_result(
    *,
    dataset_id: str,
    document_id: str,
    batch: str,
) -> IndexingResultDict:
    return {
        "dataset_id": dataset_id,
        "dataset_name": "Test Dataset",
        "batch": batch,
        "document_id": document_id,
        "document_name": "test.txt",
        "created_at": 1700000000.0,
        "display_status": "completed",
    }


@dataclass
class _RecordingIndexProcessor:
    preview_result: Preview = field(
        default_factory=lambda: Preview(
            chunk_structure=IndexStructureType.PARAGRAPH_INDEX,
            preview=[],
            total_segments=0,
        )
    )
    index_result: IndexingResultDict | None = None
    index_error: Exception | None = None
    preview_calls: list[_PreviewCall] = field(default_factory=list)
    index_calls: list[_IndexCall] = field(default_factory=list)

    def format_preview(self, chunk_structure: str, chunks: _ChunkPayload) -> Preview:
        parsed_chunks = MultimodalGeneralStructureChunk.model_validate(chunks)
        return Preview(
            chunk_structure=chunk_structure,
            preview=[PreviewItem(content=chunk.content) for chunk in parsed_chunks.general_chunks],
            total_segments=len(parsed_chunks.general_chunks),
        )

    def index_and_clean(
        self,
        dataset_id: str,
        document_id: str,
        original_document_id: str,
        chunks: _ChunkPayload,
        batch: str,
        summary_index_setting: SummaryIndexSettingDict | None = None,
        *,
        session: Session,
    ) -> IndexingResultDict:
        parsed_chunks = MultimodalGeneralStructureChunk.model_validate(chunks)
        self.index_calls.append(
            _IndexCall(
                dataset_id=dataset_id,
                document_id=document_id,
                original_document_id=original_document_id,
                chunks=parsed_chunks,
                batch=batch,
                summary_index_setting=summary_index_setting,
                session=session,
            )
        )
        if self.index_error is not None:
            raise self.index_error
        if self.index_result is not None:
            return self.index_result
        return _make_indexing_result(dataset_id=dataset_id, document_id=document_id, batch=batch)

    def get_preview_output(
        self,
        chunks: _ChunkPayload,
        dataset_id: str,
        document_id: str,
        chunk_structure: str,
        summary_index_setting: SummaryIndexSettingDict | None,
        *,
        session: Session,
    ) -> Preview:
        parsed_chunks = MultimodalGeneralStructureChunk.model_validate(chunks)
        self.preview_calls.append(
            _PreviewCall(
                chunks=parsed_chunks,
                dataset_id=dataset_id,
                document_id=document_id,
                chunk_structure=chunk_structure,
                summary_index_setting=summary_index_setting,
                session=session,
            )
        )
        return self.preview_result


@dataclass
class _RecordingSummaryIndexService:
    calls: list[_SummaryCall] = field(default_factory=list)

    def generate_and_vectorize_summary(
        self,
        dataset_id: str,
        document_id: str,
        is_preview: bool,
        summary_index_setting: SummaryIndexSettingDict | None = None,
    ) -> None:
        self.calls.append(
            _SummaryCall(
                dataset_id=dataset_id,
                document_id=document_id,
                is_preview=is_preview,
                summary_index_setting=summary_index_setting,
            )
        )


@pytest.fixture
def mock_graph_init_params(summary_index_service: _RecordingSummaryIndexService) -> InitParams:
    """Create mock InitParams."""
    return build_test_graph_init_params(
        workflow_id=str(uuid.uuid4()),
        graph_config={},
        tenant_id=str(uuid.uuid4()),
        app_id=str(uuid.uuid4()),
        user_id=str(uuid.uuid4()),
        user_from=UserFrom.ACCOUNT,
        invoke_from=InvokeFrom.DEBUGGER,
        call_depth=0,
        extra_context={SUMMARY_INDEX_SERVICE_CONTEXT_KEY: summary_index_service},
    )


@pytest.fixture
def mock_graph_runtime_state() -> RuntimeState:
    """Create mock RuntimeState."""
    variable_pool = VariablePool.from_bootstrap(
        system_variables=build_system_variables(user_id=str(uuid.uuid4()), files=[]),
        user_inputs={},
        environment_variables=[],
        conversation_variables=[],
    )
    return RuntimeState(workflow_id="test-workflow", variable_pool=variable_pool, start_at=time.perf_counter())


@pytest.fixture
def index_processor() -> _RecordingIndexProcessor:
    """Create a recording implementation of IndexProcessorProtocol."""
    return _RecordingIndexProcessor()


@pytest.fixture
def summary_index_service() -> _RecordingSummaryIndexService:
    """Create a recording implementation of SummaryIndexServiceProtocol."""
    return _RecordingSummaryIndexService()


@pytest.fixture
def sample_node_data() -> KnowledgeIndexNodeData:
    """Create sample KnowledgeIndexNodeData."""
    return KnowledgeIndexNodeData(
        title="Knowledge Index",
        type="knowledge-index",
        chunk_structure=IndexStructureType.PARAGRAPH_INDEX,
        index_chunk_variable_selector=["start", "chunks"],
        indexing_technique=IndexTechniqueType.HIGH_QUALITY,
        summary_index_setting=None,
    )


@pytest.fixture
def sample_chunks() -> MultimodalGeneralStructureChunk:
    """Create sample chunks model matching ParagraphIndexProcessor input."""
    return MultimodalGeneralStructureChunk(
        general_chunks=[
            GeneralChunk(content="Chunk 1 content"),
            GeneralChunk(content="Chunk 2 content"),
        ],
    )


def _build_node(
    *,
    node_id: str,
    node_data: KnowledgeIndexNodeData,
    init_params: InitParams,
    runtime_state: RuntimeState,
    index_processor: _RecordingIndexProcessor,
    summary_index_service: _RecordingSummaryIndexService,
) -> KnowledgeIndexNode:
    return KnowledgeIndexNode(
        node_id=node_id,
        data=node_data,
        init_params=init_params,
        runtime_state=runtime_state,
        index_processor=index_processor,
        summary_index_service=summary_index_service,
    )


class TestKnowledgeIndexNode:
    """
    Test suite for KnowledgeIndexNode.
    """

    def test_run_without_dataset_id(
        self,
        mock_graph_init_params: InitParams,
        mock_graph_runtime_state: RuntimeState,
        index_processor: _RecordingIndexProcessor,
        summary_index_service: _RecordingSummaryIndexService,
        sample_node_data: KnowledgeIndexNodeData,
    ) -> None:
        """Test _run raises KnowledgeIndexNodeError when dataset_id is not provided."""
        # Arrange
        node_id = str(uuid.uuid4())
        node = _build_node(
            node_id=node_id,
            node_data=sample_node_data,
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            index_processor=index_processor,
            summary_index_service=summary_index_service,
        )

        # Act & Assert
        with pytest.raises(KnowledgeIndexNodeError, match="Dataset ID is required"):
            node._run()

    def test_run_without_index_chunk_variable(
        self,
        mock_graph_init_params: InitParams,
        mock_graph_runtime_state: RuntimeState,
        index_processor: _RecordingIndexProcessor,
        summary_index_service: _RecordingSummaryIndexService,
        sample_node_data: KnowledgeIndexNodeData,
    ) -> None:
        """Test _run raises KnowledgeIndexNodeError when index chunk variable is not provided."""
        # Arrange
        dataset_id = str(uuid.uuid4())
        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.DATASET_ID],
            StringSegment(value=dataset_id),
        )

        node_id = str(uuid.uuid4())
        node = _build_node(
            node_id=node_id,
            node_data=sample_node_data,
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            index_processor=index_processor,
            summary_index_service=summary_index_service,
        )

        # Act & Assert
        with pytest.raises(KnowledgeIndexNodeError, match="Index chunk variable is required"):
            node._run()

    def test_run_with_empty_chunks(
        self,
        mock_graph_init_params: InitParams,
        mock_graph_runtime_state: RuntimeState,
        index_processor: _RecordingIndexProcessor,
        summary_index_service: _RecordingSummaryIndexService,
        sample_node_data: KnowledgeIndexNodeData,
    ) -> None:
        """Test _run fails when chunks is empty."""
        # Arrange
        dataset_id = str(uuid.uuid4())
        chunks_selector = ["start", "chunks"]

        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.DATASET_ID],
            StringSegment(value=dataset_id),
        )
        mock_graph_runtime_state.variable_pool.add(chunks_selector, StringSegment(value=""))

        node_id = str(uuid.uuid4())
        node = _build_node(
            node_id=node_id,
            node_data=sample_node_data,
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            index_processor=index_processor,
            summary_index_service=summary_index_service,
        )

        # Act
        result = node._run()

        # Assert
        assert result.status == WorkflowNodeExecutionStatus.FAILED
        assert "Chunks is required" in result.error

    def test_run_preview_mode_success(
        self,
        mock_graph_init_params: InitParams,
        mock_graph_runtime_state: RuntimeState,
        index_processor: _RecordingIndexProcessor,
        summary_index_service: _RecordingSummaryIndexService,
        sample_node_data: KnowledgeIndexNodeData,
        sample_chunks: MultimodalGeneralStructureChunk,
    ) -> None:
        """Test _run succeeds in preview mode."""
        # Arrange
        dataset_id = str(uuid.uuid4())
        document_id = str(uuid.uuid4())
        chunks_selector = ["start", "chunks"]

        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.DATASET_ID],
            StringSegment(value=dataset_id),
        )
        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.DOCUMENT_ID],
            StringSegment(value=document_id),
        )
        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.INVOKE_FROM],
            StringSegment(value=InvokeFrom.DEBUGGER),
        )
        mock_graph_runtime_state.variable_pool.add(chunks_selector, sample_chunks.model_dump())

        expected_preview = Preview(
            chunk_structure=IndexStructureType.PARAGRAPH_INDEX,
            preview=[PreviewItem(content="Chunk 1"), PreviewItem(content="Chunk 2")],
            total_segments=2,
        )
        index_processor.preview_result = expected_preview
        node_id = str(uuid.uuid4())
        node = _build_node(
            node_id=node_id,
            node_data=sample_node_data,
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            index_processor=index_processor,
            summary_index_service=summary_index_service,
        )

        # Act
        result = node._run()

        # Assert
        assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
        assert result.outputs == expected_preview.model_dump(exclude_none=True)
        assert len(index_processor.preview_calls) == 1
        assert index_processor.preview_calls[0].chunks == sample_chunks
        assert isinstance(index_processor.preview_calls[0].session, Session)
        assert index_processor.index_calls == []

    def test_run_production_mode_success(
        self,
        mock_graph_init_params: InitParams,
        mock_graph_runtime_state: RuntimeState,
        index_processor: _RecordingIndexProcessor,
        summary_index_service: _RecordingSummaryIndexService,
        sample_node_data: KnowledgeIndexNodeData,
        sample_chunks: MultimodalGeneralStructureChunk,
    ) -> None:
        """Test _run succeeds in production mode."""
        # Arrange
        dataset_id = str(uuid.uuid4())
        document_id = str(uuid.uuid4())
        original_document_id = str(uuid.uuid4())
        batch = "batch_123"
        chunks_selector = ["start", "chunks"]

        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.DATASET_ID],
            StringSegment(value=dataset_id),
        )
        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.DOCUMENT_ID],
            StringSegment(value=document_id),
        )
        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.ORIGINAL_DOCUMENT_ID],
            StringSegment(value=original_document_id),
        )
        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.BATCH],
            StringSegment(value=batch),
        )
        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.INVOKE_FROM],
            StringSegment(value=InvokeFrom.SERVICE_API),
        )
        mock_graph_runtime_state.variable_pool.add(chunks_selector, sample_chunks.model_dump())

        expected_result = _make_indexing_result(dataset_id=dataset_id, document_id=document_id, batch=batch)
        index_processor.index_result = expected_result

        node_id = str(uuid.uuid4())
        node = KnowledgeIndexNode(
            node_id=node_id,
            data=sample_node_data,
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            index_processor=index_processor,
        )

        # Act
        result = node._run()

        # Assert
        assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
        assert result.outputs == expected_result
        assert summary_index_service.calls == [_SummaryCall(dataset_id, document_id, False, None)]
        assert len(index_processor.index_calls) == 1

    def test_run_production_mode_without_batch(
        self,
        mock_graph_init_params: InitParams,
        mock_graph_runtime_state: RuntimeState,
        index_processor: _RecordingIndexProcessor,
        summary_index_service: _RecordingSummaryIndexService,
        sample_node_data: KnowledgeIndexNodeData,
        sample_chunks: MultimodalGeneralStructureChunk,
    ) -> None:
        """Test _run fails when batch is not provided in production mode."""
        # Arrange
        dataset_id = str(uuid.uuid4())
        document_id = str(uuid.uuid4())
        chunks_selector = ["start", "chunks"]

        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.DATASET_ID],
            StringSegment(value=dataset_id),
        )
        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.DOCUMENT_ID],
            StringSegment(value=document_id),
        )
        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.INVOKE_FROM],
            StringSegment(value=InvokeFrom.SERVICE_API),
        )
        mock_graph_runtime_state.variable_pool.add(chunks_selector, sample_chunks.model_dump())

        node_id = str(uuid.uuid4())
        node = _build_node(
            node_id=node_id,
            node_data=sample_node_data,
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            index_processor=index_processor,
            summary_index_service=summary_index_service,
        )

        # Act
        result = node._run()

        # Assert
        assert result.status == WorkflowNodeExecutionStatus.FAILED
        assert "Batch is required" in result.error

    def test_run_with_knowledge_index_node_error(
        self,
        mock_graph_init_params: InitParams,
        mock_graph_runtime_state: RuntimeState,
        index_processor: _RecordingIndexProcessor,
        summary_index_service: _RecordingSummaryIndexService,
        sample_node_data: KnowledgeIndexNodeData,
        sample_chunks: MultimodalGeneralStructureChunk,
    ) -> None:
        """Test _run handles KnowledgeIndexNodeError properly."""
        # Arrange
        dataset_id = str(uuid.uuid4())
        document_id = str(uuid.uuid4())
        batch = "batch_123"
        chunks_selector = ["start", "chunks"]

        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.DATASET_ID],
            StringSegment(value=dataset_id),
        )
        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.DOCUMENT_ID],
            StringSegment(value=document_id),
        )
        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.BATCH],
            StringSegment(value=batch),
        )
        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.INVOKE_FROM],
            StringSegment(value=InvokeFrom.SERVICE_API),
        )
        mock_graph_runtime_state.variable_pool.add(chunks_selector, sample_chunks.model_dump())

        index_processor.index_error = KnowledgeIndexNodeError("Indexing failed")

        node_id = str(uuid.uuid4())
        node = _build_node(
            node_id=node_id,
            node_data=sample_node_data,
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            index_processor=index_processor,
            summary_index_service=summary_index_service,
        )

        # Act
        result = node._run()

        # Assert
        assert result.status == WorkflowNodeExecutionStatus.FAILED
        assert "Indexing failed" in result.error
        assert result.error_type == "KnowledgeIndexNodeError"

    def test_run_with_generic_exception(
        self,
        mock_graph_init_params: InitParams,
        mock_graph_runtime_state: RuntimeState,
        index_processor: _RecordingIndexProcessor,
        summary_index_service: _RecordingSummaryIndexService,
        sample_node_data: KnowledgeIndexNodeData,
        sample_chunks: MultimodalGeneralStructureChunk,
    ) -> None:
        """Test _run handles generic exceptions properly."""
        # Arrange
        dataset_id = str(uuid.uuid4())
        document_id = str(uuid.uuid4())
        batch = "batch_123"
        chunks_selector = ["start", "chunks"]

        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.DATASET_ID],
            StringSegment(value=dataset_id),
        )
        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.DOCUMENT_ID],
            StringSegment(value=document_id),
        )
        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.BATCH],
            StringSegment(value=batch),
        )
        mock_graph_runtime_state.variable_pool.add(
            ["sys", SystemVariableKey.INVOKE_FROM],
            StringSegment(value=InvokeFrom.SERVICE_API),
        )
        mock_graph_runtime_state.variable_pool.add(chunks_selector, sample_chunks.model_dump())

        index_processor.index_error = Exception("Unexpected error")

        node_id = str(uuid.uuid4())
        node = _build_node(
            node_id=node_id,
            node_data=sample_node_data,
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            index_processor=index_processor,
            summary_index_service=summary_index_service,
        )

        # Act
        result = node._run()

        # Assert
        assert result.status == WorkflowNodeExecutionStatus.FAILED
        assert "Unexpected error" in result.error
        assert result.error_type == "Exception"

    def test_invoke_knowledge_index(
        self,
        mock_graph_init_params: InitParams,
        mock_graph_runtime_state: RuntimeState,
        index_processor: _RecordingIndexProcessor,
        summary_index_service: _RecordingSummaryIndexService,
        sample_node_data: KnowledgeIndexNodeData,
        sqlite_session: Session,
    ) -> None:
        # Arrange
        dataset_id = str(uuid.uuid4())
        document_id = str(uuid.uuid4())
        original_document_id = str(uuid.uuid4())
        batch = "batch_123"
        chunks = MultimodalGeneralStructureChunk(general_chunks=[GeneralChunk(content="content")])
        expected_result = _make_indexing_result(dataset_id=dataset_id, document_id=document_id, batch=batch)
        index_processor.index_result = expected_result

        node_id = str(uuid.uuid4())
        node = _build_node(
            node_id=node_id,
            node_data=sample_node_data,
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            index_processor=index_processor,
            summary_index_service=summary_index_service,
        )

        # Act
        session = sqlite_session
        commits: list[str] = []
        event.listen(session, "after_commit", lambda _session: commits.append("commit"))
        result = node._invoke_knowledge_index(
            session=session,
            dataset_id=dataset_id,
            document_id=document_id,
            original_document_id=original_document_id,
            is_preview=False,
            batch=batch,
            chunks=chunks.model_dump(),
            summary_index_setting=None,
        )

        # Assert
        assert len(summary_index_service.calls) == 1
        assert len(index_processor.index_calls) == 1
        assert commits == ["commit"]
        assert result == expected_result

    def test_get_streaming_template(
        self,
        mock_graph_init_params: InitParams,
        mock_graph_runtime_state: RuntimeState,
        index_processor: _RecordingIndexProcessor,
        summary_index_service: _RecordingSummaryIndexService,
        sample_node_data: KnowledgeIndexNodeData,
    ) -> None:
        """Test get_streaming_template method."""
        # Arrange
        node_id = str(uuid.uuid4())
        node = _build_node(
            node_id=node_id,
            node_data=sample_node_data,
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            index_processor=index_processor,
            summary_index_service=summary_index_service,
        )

        # Act
        template = node.get_streaming_template()

        # Assert
        assert template is not None
        assert template.segments == []


class TestInvokeKnowledgeIndex:
    def test_invoke_with_summary_index_setting(
        self,
        mock_graph_init_params: InitParams,
        mock_graph_runtime_state: RuntimeState,
        index_processor: _RecordingIndexProcessor,
        summary_index_service: _RecordingSummaryIndexService,
        sample_node_data: KnowledgeIndexNodeData,
        sqlite_session: Session,
    ) -> None:
        # Arrange
        dataset_id = str(uuid.uuid4())
        document_id = str(uuid.uuid4())
        original_document_id = str(uuid.uuid4())
        batch = "batch_123"
        chunks = MultimodalGeneralStructureChunk(general_chunks=[GeneralChunk(content="content")])
        summary_setting: SummaryIndexSettingDict = {"enable": True}
        expected_result = _make_indexing_result(dataset_id=dataset_id, document_id=document_id, batch=batch)
        index_processor.index_result = expected_result

        node_id = str(uuid.uuid4())
        node = _build_node(
            node_id=node_id,
            node_data=sample_node_data,
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            index_processor=index_processor,
            summary_index_service=summary_index_service,
        )

        # Act
        session = sqlite_session
        commits: list[str] = []
        event.listen(session, "after_commit", lambda _session: commits.append("commit"))
        result = node._invoke_knowledge_index(
            session=session,
            dataset_id=dataset_id,
            document_id=document_id,
            original_document_id=original_document_id,
            is_preview=False,
            batch=batch,
            chunks=chunks.model_dump(),
            summary_index_setting=summary_setting,
        )

        # Assert
        assert summary_index_service.calls == [
            _SummaryCall(
                dataset_id=dataset_id,
                document_id=document_id,
                is_preview=False,
                summary_index_setting=summary_setting,
            )
        ]
        assert index_processor.index_calls == [
            _IndexCall(
                dataset_id=dataset_id,
                document_id=document_id,
                original_document_id=original_document_id,
                chunks=chunks,
                batch=batch,
                summary_index_setting=summary_setting,
                session=session,
            )
        ]
        assert commits == ["commit"]
        assert result == expected_result
