import time
import uuid

import pytest

from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.workflow.nodes.knowledge_retrieval.entities import (
    KnowledgeRetrievalNodeData,
    MultipleRetrievalConfig,
    SingleRetrievalConfig,
)
from core.workflow.nodes.knowledge_retrieval.knowledge_retrieval_node import (
    MISSING_DATASET_IDS_PROCESS_DATA_KEY,
    KnowledgeRetrievalNode,
    _normalize_metadata_filter_scalar,
    _normalize_metadata_filter_sequence_item,
)
from core.workflow.system_variables import build_system_variables
from graphon.enums import WorkflowNodeExecutionStatus
from graphon.model_runtime.entities.llm_entities import LLMUsage
from graphon.runtime import RuntimeState, VariablePool
from graphon.variables import ArrayObjectSegment, SecretSegment, SecretVariable, StringSegment
from services.errors.knowledge_retrieval import KnowledgeDatasetsNotFoundError, RateLimitExceededError
from services.knowledge.entities.metadata import Condition, MetadataFilteringCondition
from services.knowledge.entities.retrieval import KnowledgeRetrievalResult, Source, SourceMetadata
from services.knowledge.entities.retrieval_settings import RerankingModelConfig
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import RecordingKnowledgeRetriever
from tests.workflow_test_utils import build_test_graph_init_params


@pytest.mark.parametrize(
    "secret",
    [
        SecretVariable(name="query", value="sk-secret-value-123"),
        SecretSegment(value="sk-secret-value-123"),
    ],
)
def test_query_rejects_secret_segment(mock_rag_retrieval: RecordingKnowledgeRetriever, secret: SecretSegment) -> None:
    pool = VariablePool()
    pool.add(["env", "query"], secret)
    node = KnowledgeRetrievalNode(
        node_id="retrieval",
        data=KnowledgeRetrievalNodeData(
            title="Knowledge Retrieval",
            type="knowledge-retrieval",
            dataset_ids=["dataset-1"],
            query_variable_selector=["env", "query"],
            retrieval_mode="multiple",
            multiple_retrieval_config=MultipleRetrievalConfig(top_k=5, reranking_enable=False),
        ),
        init_params=build_test_graph_init_params(),
        runtime_state=RuntimeState(workflow_id="workflow", variable_pool=pool, start_at=time.perf_counter()),
        retrieval=mock_rag_retrieval,
    )

    result = node._run()

    assert result.status == WorkflowNodeExecutionStatus.FAILED
    assert result.error == "Query variable is not string type."
    assert result.inputs == {}
    assert mock_rag_retrieval.requests == []
    assert "sk-secret-value-123" not in result.error


def _source() -> Source:
    return Source(
        metadata=SourceMetadata(
            dataset_id="dataset-id",
            dataset_name="Knowledge",
            document_id="document-id",
            document_name="Python",
            data_source_type="upload_file",
        ),
        title="Python",
        content="Python is a programming language",
    )


@pytest.fixture
def mock_graph_init_params():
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
    )


@pytest.fixture
def mock_graph_runtime_state():
    """Create mock RuntimeState."""
    variable_pool = VariablePool.from_bootstrap(
        system_variables=build_system_variables(user_id=str(uuid.uuid4()), files=[]),
        user_inputs={},
        environment_variables=[],
        conversation_variables=[],
    )
    return RuntimeState(workflow_id="test-workflow", variable_pool=variable_pool, start_at=time.perf_counter())


@pytest.fixture
def mock_rag_retrieval() -> RecordingKnowledgeRetriever:
    """Keep real request construction while isolating retrieval I/O."""
    return RecordingKnowledgeRetriever()


@pytest.fixture
def sample_node_data():
    """Create sample KnowledgeRetrievalNodeData."""
    return KnowledgeRetrievalNodeData(
        title="Knowledge Retrieval",
        type="knowledge-retrieval",
        dataset_ids=[str(uuid.uuid4())],
        retrieval_mode="multiple",
        multiple_retrieval_config=MultipleRetrievalConfig(
            top_k=5,
            score_threshold=0.7,
            reranking_mode="reranking_model",
            reranking_enable=True,
            reranking_model=RerankingModelConfig(
                provider="cohere",
                model="rerank-v2",
            ),
        ),
    )


def _node_with_query(
    *,
    node_data: KnowledgeRetrievalNodeData,
    init_params,
    runtime_state: RuntimeState,
    retrieval: RecordingKnowledgeRetriever,
) -> KnowledgeRetrievalNode:
    query_selector = ["start", "query"]
    runtime_state.variable_pool.add(query_selector, StringSegment(value="What is Python?"))
    node_data.query_variable_selector = query_selector
    return KnowledgeRetrievalNode(
        node_id=str(uuid.uuid4()),
        data=node_data,
        init_params=init_params,
        runtime_state=runtime_state,
        retrieval=retrieval,
    )


class TestDeletedDatasets:
    def test_run_fails_when_every_configured_dataset_was_deleted(
        self, mock_graph_init_params, mock_graph_runtime_state, mock_rag_retrieval, sample_node_data
    ) -> None:
        deleted_dataset_id = sample_node_data.dataset_ids[0]
        mock_rag_retrieval.result = KnowledgeRetrievalResult(
            sources=[], usage=LLMUsage.empty_usage(), missing_dataset_ids=(deleted_dataset_id,)
        )
        node = _node_with_query(
            node_data=sample_node_data,
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            retrieval=mock_rag_retrieval,
        )

        result = node._run()

        assert result.status == WorkflowNodeExecutionStatus.FAILED
        assert result.error_type == KnowledgeDatasetsNotFoundError.__name__
        assert deleted_dataset_id in result.error

    def test_run_records_deleted_dataset_when_another_is_live(
        self, mock_graph_init_params, mock_graph_runtime_state, mock_rag_retrieval, sample_node_data
    ) -> None:
        deleted_dataset_id = str(uuid.uuid4())
        sample_node_data.dataset_ids = [*sample_node_data.dataset_ids, deleted_dataset_id]
        mock_rag_retrieval.result = KnowledgeRetrievalResult(
            sources=[_source()], usage=LLMUsage.empty_usage(), missing_dataset_ids=(deleted_dataset_id,)
        )
        node = _node_with_query(
            node_data=sample_node_data,
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            retrieval=mock_rag_retrieval,
        )

        result = node._run()

        assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
        assert result.process_data[MISSING_DATASET_IDS_PROCESS_DATA_KEY] == [deleted_dataset_id]
        assert len(result.outputs["result"].value) == 1

    def test_run_records_nothing_when_no_dataset_was_deleted(
        self, mock_graph_init_params, mock_graph_runtime_state, mock_rag_retrieval, sample_node_data
    ) -> None:
        node = _node_with_query(
            node_data=sample_node_data,
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            retrieval=mock_rag_retrieval,
        )

        result = node._run()

        assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
        assert MISSING_DATASET_IDS_PROCESS_DATA_KEY not in result.process_data


def test_metadata_filter_normalizers_preserve_numeric_scalars_and_stringify_other_values() -> None:
    assert _normalize_metadata_filter_scalar(3) == 3
    assert _normalize_metadata_filter_scalar(True) == "True"
    assert _normalize_metadata_filter_sequence_item(4) == "4"


class TestKnowledgeRetrievalNode:
    """
    Test suite for KnowledgeRetrievalNode.
    """

    def test_run_with_no_query_or_attachment(
        self,
        mock_graph_init_params,
        mock_graph_runtime_state,
        mock_rag_retrieval,
        sample_node_data,
    ):
        """Test _run returns success when no query or attachment is provided."""
        # Arrange
        sample_node_data.query_variable_selector = None
        sample_node_data.query_attachment_selector = None

        node_id = str(uuid.uuid4())
        config = {
            "id": node_id,
            "data": sample_node_data.model_dump(),
        }

        node = KnowledgeRetrievalNode(
            node_id=node_id,
            data=KnowledgeRetrievalNodeData.model_validate(config["data"]),
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            retrieval=mock_rag_retrieval,
        )

        # Act
        result = node._run()

        # Assert
        assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
        assert result.outputs == {}
        assert len(mock_rag_retrieval.requests) == 0

    def test_run_with_query_variable_single_mode(
        self,
        mock_graph_init_params,
        mock_graph_runtime_state,
        mock_rag_retrieval,
    ):
        """Test _run with query variable in single mode."""
        # Arrange
        from graphon.nodes.llm.entities import ModelConfig

        query = "What is Python?"
        query_selector = ["start", "query"]

        # Add query to variable pool
        mock_graph_runtime_state.variable_pool.add(query_selector, StringSegment(value=query))

        node_data = KnowledgeRetrievalNodeData(
            title="Knowledge Retrieval",
            type="knowledge-retrieval",
            dataset_ids=[str(uuid.uuid4())],
            retrieval_mode="single",
            query_variable_selector=query_selector,
            single_retrieval_config=SingleRetrievalConfig(
                model=ModelConfig(
                    provider="openai",
                    name="gpt-4",
                    mode="chat",
                    completion_params={"temperature": 0.7},
                )
            ),
        )

        node_id = str(uuid.uuid4())
        config = {
            "id": node_id,
            "data": node_data.model_dump(),
        }

        # Mock retrieval response
        mock_source = _source()
        mock_rag_retrieval.result = KnowledgeRetrievalResult(sources=[mock_source], usage=LLMUsage.empty_usage())

        node = KnowledgeRetrievalNode(
            node_id=node_id,
            data=KnowledgeRetrievalNodeData.model_validate(config["data"]),
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            retrieval=mock_rag_retrieval,
        )

        # Act
        result = node._run()

        # Assert
        assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
        assert "result" in result.outputs
        assert bool(mock_rag_retrieval.requests)
        assert result.outputs["result"] == ArrayObjectSegment(value=[mock_source.model_dump(by_alias=True)])

    def test_run_with_query_variable_multiple_mode(
        self,
        mock_graph_init_params,
        mock_graph_runtime_state,
        mock_rag_retrieval,
        sample_node_data,
    ):
        """Test _run with query variable in multiple mode."""
        # Arrange
        query = "What is Python?"
        query_selector = ["start", "query"]

        # Add query to variable pool
        mock_graph_runtime_state.variable_pool.add(query_selector, StringSegment(value=query))
        sample_node_data.query_variable_selector = query_selector

        node_id = str(uuid.uuid4())
        config = {
            "id": node_id,
            "data": sample_node_data.model_dump(),
        }

        # Mock retrieval response
        mock_source = _source()
        mock_rag_retrieval.result = KnowledgeRetrievalResult(sources=[mock_source], usage=LLMUsage.empty_usage())

        node = KnowledgeRetrievalNode(
            node_id=node_id,
            data=KnowledgeRetrievalNodeData.model_validate(config["data"]),
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            retrieval=mock_rag_retrieval,
        )

        # Act
        result = node._run()

        # Assert
        assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
        assert "result" in result.outputs
        assert bool(mock_rag_retrieval.requests)

    def test_run_with_invalid_query_variable_type(
        self,
        mock_graph_init_params,
        mock_graph_runtime_state,
        mock_rag_retrieval,
        sample_node_data,
    ):
        """Test _run fails when query variable is not StringSegment."""
        # Arrange
        query_selector = ["start", "query"]

        # Add non-string variable to variable pool
        mock_graph_runtime_state.variable_pool.add(query_selector, [1, 2, 3])
        sample_node_data.query_variable_selector = query_selector

        node_id = str(uuid.uuid4())
        config = {
            "id": node_id,
            "data": sample_node_data.model_dump(),
        }

        node = KnowledgeRetrievalNode(
            node_id=node_id,
            data=KnowledgeRetrievalNodeData.model_validate(config["data"]),
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            retrieval=mock_rag_retrieval,
        )

        # Act
        result = node._run()

        # Assert
        assert result.status == WorkflowNodeExecutionStatus.FAILED
        assert "Query variable is not string type" in result.error

    def test_run_with_invalid_attachment_variable_type(
        self,
        mock_graph_init_params,
        mock_graph_runtime_state,
        mock_rag_retrieval,
        sample_node_data,
    ):
        """Test _run fails when attachment variable is not FileSegment or ArrayFileSegment."""
        # Arrange
        attachment_selector = ["start", "attachments"]

        # Add non-file variable to variable pool
        mock_graph_runtime_state.variable_pool.add(attachment_selector, "not a file")
        sample_node_data.query_attachment_selector = attachment_selector

        node_id = str(uuid.uuid4())
        config = {
            "id": node_id,
            "data": sample_node_data.model_dump(),
        }

        node = KnowledgeRetrievalNode(
            node_id=node_id,
            data=KnowledgeRetrievalNodeData.model_validate(config["data"]),
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            retrieval=mock_rag_retrieval,
        )

        # Act
        result = node._run()

        # Assert
        assert result.status == WorkflowNodeExecutionStatus.FAILED
        assert "Attachments variable is not array file or file type" in result.error

    def test_run_with_rate_limit_exceeded(
        self,
        mock_graph_init_params,
        mock_graph_runtime_state,
        mock_rag_retrieval,
        sample_node_data,
    ):
        """Test _run handles RateLimitExceededError properly."""
        # Arrange
        query = "What is Python?"
        query_selector = ["start", "query"]

        mock_graph_runtime_state.variable_pool.add(query_selector, StringSegment(value=query))
        sample_node_data.query_variable_selector = query_selector

        node_id = str(uuid.uuid4())
        config = {
            "id": node_id,
            "data": sample_node_data.model_dump(),
        }

        # Mock retrieval to raise RateLimitExceededError
        mock_rag_retrieval.error = RateLimitExceededError("knowledge base request rate limit exceeded")

        node = KnowledgeRetrievalNode(
            node_id=node_id,
            data=KnowledgeRetrievalNodeData.model_validate(config["data"]),
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            retrieval=mock_rag_retrieval,
        )

        # Act
        result = node._run()

        # Assert
        assert result.status == WorkflowNodeExecutionStatus.FAILED
        assert "rate limit" in result.error.lower()

    def test_run_with_generic_exception(
        self,
        mock_graph_init_params,
        mock_graph_runtime_state,
        mock_rag_retrieval,
        sample_node_data,
    ):
        """Test _run handles generic exceptions properly."""
        # Arrange
        query = "What is Python?"
        query_selector = ["start", "query"]

        mock_graph_runtime_state.variable_pool.add(query_selector, StringSegment(value=query))
        sample_node_data.query_variable_selector = query_selector

        node_id = str(uuid.uuid4())
        config = {
            "id": node_id,
            "data": sample_node_data.model_dump(),
        }

        # Mock retrieval to raise generic exception
        mock_rag_retrieval.error = Exception("Unexpected error")

        node = KnowledgeRetrievalNode(
            node_id=node_id,
            data=KnowledgeRetrievalNodeData.model_validate(config["data"]),
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            retrieval=mock_rag_retrieval,
        )

        # Act
        result = node._run()

        # Assert
        assert result.status == WorkflowNodeExecutionStatus.FAILED
        assert "Unexpected error" in result.error

    def test_extract_variable_selector_to_variable_mapping(self):
        """Test _extract_variable_selector_to_variable_mapping class method."""
        # Arrange
        node_id = "knowledge_node_1"
        node_data = KnowledgeRetrievalNodeData(
            type="knowledge-retrieval",
            title="Knowledge Retrieval",
            dataset_ids=[str(uuid.uuid4())],
            retrieval_mode="multiple",
            query_variable_selector=["start", "query"],
            query_attachment_selector=["start", "attachments"],
        )
        graph_config = {}

        # Act
        mapping = KnowledgeRetrievalNode._extract_variable_selector_to_variable_mapping(
            graph_config=graph_config,
            node_id=node_id,
            node_data=node_data,
        )

        # Assert
        assert mapping[f"{node_id}.query"] == ["start", "query"]
        assert mapping[f"{node_id}.queryAttachment"] == ["start", "attachments"]


class TestRetrieve:
    """
    Test suite for _fetch_dataset_retriever method.
    """

    def test_fetch_dataset_retriever_single_mode(
        self,
        mock_graph_init_params,
        mock_graph_runtime_state,
        mock_rag_retrieval,
    ):
        """Test _fetch_dataset_retriever in single mode."""
        # Arrange
        from graphon.nodes.llm.entities import ModelConfig

        query = "What is Python?"
        variables = {"query": query}

        node_data = KnowledgeRetrievalNodeData(
            title="Knowledge Retrieval",
            type="knowledge-retrieval",
            dataset_ids=[str(uuid.uuid4())],
            retrieval_mode="single",
            single_retrieval_config=SingleRetrievalConfig(
                model=ModelConfig(
                    provider="openai",
                    name="gpt-4",
                    mode="chat",
                    completion_params={"temperature": 0.7},
                )
            ),
        )

        # Mock retrieval response
        mock_source = _source()
        mock_rag_retrieval.result = KnowledgeRetrievalResult(sources=[mock_source], usage=LLMUsage.empty_usage())

        node_id = str(uuid.uuid4())
        config = {"id": node_id, "data": node_data.model_dump()}

        node = KnowledgeRetrievalNode(
            node_id=node_id,
            data=KnowledgeRetrievalNodeData.model_validate(config["data"]),
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            retrieval=mock_rag_retrieval,
        )

        # Act
        result = node._retrieve(node_data=node_data, variables=variables)

        # Assert
        assert len(result.sources) == 1
        assert isinstance(result.usage, LLMUsage)
        assert bool(mock_rag_retrieval.requests)

    def test_fetch_dataset_retriever_multiple_mode_with_reranking(
        self,
        mock_graph_init_params,
        mock_graph_runtime_state,
        mock_rag_retrieval,
        sample_node_data,
    ):
        """Test _fetch_dataset_retriever in multiple mode with reranking."""
        # Arrange
        query = "What is Python?"
        variables = {"query": query}

        # Mock retrieval response
        mock_rag_retrieval.result = KnowledgeRetrievalResult(sources=[], usage=LLMUsage.empty_usage())

        node_id = str(uuid.uuid4())
        config = {
            "id": node_id,
            "data": sample_node_data.model_dump(),
        }

        node = KnowledgeRetrievalNode(
            node_id=node_id,
            data=KnowledgeRetrievalNodeData.model_validate(config["data"]),
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            retrieval=mock_rag_retrieval,
        )

        # Act
        result = node._retrieve(node_data=sample_node_data, variables=variables)

        # Assert
        assert isinstance(result.sources, list)
        assert isinstance(result.usage, LLMUsage)
        assert bool(mock_rag_retrieval.requests)

        # Verify reranking parameters via request object
        request, _ = mock_rag_retrieval.requests[-1]
        assert request.reranking_enable is True
        assert request.reranking_mode == "reranking_model"

    def test_fetch_dataset_retriever_multiple_mode_without_reranking(
        self,
        mock_graph_init_params,
        mock_graph_runtime_state,
        mock_rag_retrieval,
    ):
        """Test _fetch_dataset_retriever in multiple mode without reranking."""
        # Arrange
        query = "What is Python?"
        variables = {"query": query}

        node_data = KnowledgeRetrievalNodeData(
            title="Knowledge Retrieval",
            type="knowledge-retrieval",
            dataset_ids=[str(uuid.uuid4())],
            retrieval_mode="multiple",
            multiple_retrieval_config=MultipleRetrievalConfig(
                top_k=5,
                score_threshold=0.7,
                reranking_enable=False,
                reranking_mode="reranking_model",
            ),
        )

        # Mock retrieval response
        mock_rag_retrieval.result = KnowledgeRetrievalResult(sources=[], usage=LLMUsage.empty_usage())

        node_id = str(uuid.uuid4())
        config = {
            "id": node_id,
            "data": node_data.model_dump(),
        }

        node = KnowledgeRetrievalNode(
            node_id=node_id,
            data=KnowledgeRetrievalNodeData.model_validate(config["data"]),
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            retrieval=mock_rag_retrieval,
        )

        # Act
        result = node._retrieve(node_data=node_data, variables=variables)

        # Assert
        assert isinstance(result.sources, list)
        assert bool(mock_rag_retrieval.requests)

        # Verify reranking is disabled
        request, _ = mock_rag_retrieval.requests[-1]
        assert request.reranking_enable is False

    def test_resolve_metadata_filtering_conditions_templates(
        self,
        mock_graph_init_params,
        mock_graph_runtime_state,
        mock_rag_retrieval,
    ):
        """_resolve_metadata_filtering_conditions should expand {{#...#}} and keep numbers/None unchanged."""
        # Arrange
        node_id = str(uuid.uuid4())
        config = {
            "id": node_id,
            "data": {
                "title": "Knowledge Retrieval",
                "type": "knowledge-retrieval",
                "dataset_ids": [str(uuid.uuid4())],
                "retrieval_mode": "multiple",
            },
        }
        # Variable in pool used by template
        mock_graph_runtime_state.variable_pool.add(["start", "query"], StringSegment(value="readme"))

        node = KnowledgeRetrievalNode(
            node_id=node_id,
            data=KnowledgeRetrievalNodeData.model_validate(config["data"]),
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            retrieval=mock_rag_retrieval,
        )

        conditions = MetadataFilteringCondition(
            logical_operator="and",
            conditions=[
                Condition(name="document_name", comparison_operator="is", value="{{#start.query#}}"),
                Condition(name="tags", comparison_operator="in", value=["x", "{{#start.query#}}"]),
                Condition(name="year", comparison_operator="=", value=2025),
            ],
        )

        # Act
        resolved = node._resolve_metadata_filtering_conditions(conditions)

        # Assert
        assert resolved.logical_operator == "and"
        assert resolved.conditions[0].value == "readme"
        assert isinstance(resolved.conditions[1].value, list)
        assert resolved.conditions[1].value[1] == "readme"
        assert resolved.conditions[2].value == 2025

    def test_fetch_passes_resolved_metadata_conditions(
        self,
        mock_graph_init_params,
        mock_graph_runtime_state,
        mock_rag_retrieval,
    ):
        """_fetch_dataset_retriever should pass resolved metadata conditions into request."""
        # Arrange
        query = "hi"
        variables = {"query": query}
        mock_graph_runtime_state.variable_pool.add(["start", "q"], StringSegment(value="readme"))

        node_data = KnowledgeRetrievalNodeData(
            title="Knowledge Retrieval",
            type="knowledge-retrieval",
            dataset_ids=[str(uuid.uuid4())],
            retrieval_mode="multiple",
            multiple_retrieval_config=MultipleRetrievalConfig(
                top_k=4,
                score_threshold=0.0,
                reranking_mode="reranking_model",
                reranking_enable=True,
                reranking_model=RerankingModelConfig(provider="cohere", model="rerank-v2"),
            ),
            metadata_filtering_mode="manual",
            metadata_filtering_conditions=MetadataFilteringCondition(
                logical_operator="and",
                conditions=[
                    Condition(name="document_name", comparison_operator="is", value="{{#start.q#}}"),
                ],
            ),
        )

        node_id = str(uuid.uuid4())
        config = {"id": node_id, "data": node_data.model_dump()}
        node = KnowledgeRetrievalNode(
            node_id=node_id,
            data=KnowledgeRetrievalNodeData.model_validate(config["data"]),
            init_params=mock_graph_init_params,
            runtime_state=mock_graph_runtime_state,
            retrieval=mock_rag_retrieval,
        )

        mock_rag_retrieval.result = KnowledgeRetrievalResult(sources=[], usage=LLMUsage.empty_usage())

        # Act
        node._retrieve(node_data=node_data, variables=variables)

        # Assert the passed request has resolved value
        request, _ = mock_rag_retrieval.requests[-1]
        assert request.metadata_filtering_conditions is not None
        assert request.metadata_filtering_conditions.conditions[0].value == "readme"
