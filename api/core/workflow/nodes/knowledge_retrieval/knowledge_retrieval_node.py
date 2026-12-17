"""Adapt workflow variables and node output to the knowledge query boundary."""

import logging
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Literal, override

from core.app.app_config.entities import DatasetRetrieveConfigEntity
from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, DifyRunContext
from core.credit_usage import CreditUsageAppType
from core.workflow.file_reference import parse_file_reference
from graphon.enums import (
    BuiltinNodeTypes,
    WorkflowNodeExecutionMetadataKey,
    WorkflowNodeExecutionStatus,
)
from graphon.model_runtime.entities.llm_entities import LLMUsage
from graphon.model_runtime.utils.encoders import jsonable_encoder
from graphon.node_events import NodeRunResult
from graphon.nodes.base.node import Node
from graphon.runtime import InitParams
from graphon.variables import (
    ArrayFileSegment,
    FileSegment,
    StringSegment,
)
from graphon.variables.segments import ArrayObjectSegment
from graphon.variables.template_resolution import convert_template
from services.errors.knowledge_retrieval import KnowledgeRetrievalError, RateLimitExceededError
from services.knowledge.entities.metadata import Condition, MetadataFilteringCondition
from services.knowledge.entities.retrieval import KnowledgeRetrievalRequest, KnowledgeRetrievalResult, RetrievalMode
from services.knowledge.entities.retrieval_settings import RerankingModelDict, WeightsDict
from services.knowledge.retrieval.retrieval import KnowledgeRetriever

from .entities import KnowledgeRetrievalNodeData

if TYPE_CHECKING:
    from graphon.runtime import RuntimeState

logger = logging.getLogger(__name__)


def _normalize_metadata_filter_scalar(value: object) -> str | int | float | None:
    if value is None or isinstance(value, (str, float)):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return str(value)


def _normalize_metadata_filter_sequence_item(value: object) -> str:
    return value if isinstance(value, str) else str(value)


class KnowledgeRetrievalNode(Node[KnowledgeRetrievalNodeData]):
    node_type = BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL

    def __init__(
        self,
        node_id: str,
        data: KnowledgeRetrievalNodeData,
        *,
        init_params: "InitParams",
        runtime_state: "RuntimeState",
        retrieval: KnowledgeRetriever,
    ) -> None:
        super().__init__(
            node_id=node_id,
            data=data,
            init_params=init_params,
            runtime_state=runtime_state,
        )
        self._retrieval = retrieval

    @classmethod
    @override
    def version(cls):
        return "1"

    @override
    def _run(self) -> NodeRunResult:
        """Retrieve configured datasets using a string query and optional files.

        Invalid query types (including secret variables) return a failed result;
        the variable pool is unchanged.
        """
        usage = LLMUsage.empty_usage()
        if not self._node_data.query_variable_selector and not self._node_data.query_attachment_selector:
            return NodeRunResult(
                status=WorkflowNodeExecutionStatus.SUCCEEDED,
                inputs={},
                process_data={},
                outputs={},
                metadata={},
                llm_usage=usage,
            )
        variables: dict[str, Any] = {}
        # extract variables
        if self._node_data.query_variable_selector:
            variable = self.runtime_state.variable_pool.get(self._node_data.query_variable_selector)
            if not isinstance(variable, StringSegment):
                return NodeRunResult(
                    status=WorkflowNodeExecutionStatus.FAILED,
                    inputs={},
                    error="Query variable is not string type.",
                )
            query = variable.value
            variables["query"] = query

        if self._node_data.query_attachment_selector:
            variable = self.runtime_state.variable_pool.get(self._node_data.query_attachment_selector)
            if not isinstance(variable, ArrayFileSegment) and not isinstance(variable, FileSegment):
                return NodeRunResult(
                    status=WorkflowNodeExecutionStatus.FAILED,
                    inputs={},
                    error="Attachments variable is not array file or file type.",
                )
            if isinstance(variable, ArrayFileSegment):
                variables["attachments"] = variable.value
            else:
                variables["attachments"] = [variable.value]

        try:
            result = self._retrieve(node_data=self._node_data, variables=variables)
            usage = result.usage
            outputs = {"result": ArrayObjectSegment(value=[item.model_dump(by_alias=True) for item in result.sources])}
            return NodeRunResult(
                status=WorkflowNodeExecutionStatus.SUCCEEDED,
                inputs=variables,
                process_data={"usage": jsonable_encoder(usage)},
                outputs=outputs,
                metadata={
                    WorkflowNodeExecutionMetadataKey.TOTAL_TOKENS: usage.total_tokens,
                    WorkflowNodeExecutionMetadataKey.TOTAL_PRICE: usage.total_price,
                    WorkflowNodeExecutionMetadataKey.CURRENCY: usage.currency,
                },
                llm_usage=usage,
            )
        except RateLimitExceededError as e:
            logger.warning(e, exc_info=True)
            return NodeRunResult(
                status=WorkflowNodeExecutionStatus.FAILED,
                inputs=variables,
                error=str(e),
                error_type=type(e).__name__,
                llm_usage=usage,
            )
        except KnowledgeRetrievalError as e:
            logger.warning("Error when running knowledge retrieval node", exc_info=True)
            return NodeRunResult(
                status=WorkflowNodeExecutionStatus.FAILED,
                inputs=variables,
                error=str(e),
                error_type=type(e).__name__,
                llm_usage=usage,
            )
        # Temporary handle all exceptions from the retrieval adapter here.
        except Exception as e:
            logger.warning(e, exc_info=True)
            return NodeRunResult(
                status=WorkflowNodeExecutionStatus.FAILED,
                inputs=variables,
                error=str(e),
                error_type=type(e).__name__,
                llm_usage=usage,
            )

    def _retrieve(self, node_data: KnowledgeRetrievalNodeData, variables: dict[str, Any]) -> KnowledgeRetrievalResult:
        """Build a retrieval request from the saved node settings and run it.

        Preconditions: the Dify run context is set; ``variables`` may hold the resolved ``query`` and ``attachments``.
        Postconditions: single mode with a query, or multiple mode, sends one request and returns its result; otherwise
        the result is empty and nothing is retrieved. Multiple mode sends the saved settings, with reranking enabled
        for Weighted Score. Building a request without its mode's settings, or for Weighted Score without weights,
        raises ``ValueError``; retrieval errors propagate.
        """
        dify_ctx = DifyRunContext.model_validate(self.require_run_context_value(DIFY_RUN_CONTEXT_KEY))
        dataset_ids = node_data.dataset_ids
        query = variables.get("query")
        attachments = variables.get("attachments")
        retrieval_request: KnowledgeRetrievalRequest | None = None

        metadata_filtering_mode: Literal["disabled", "automatic", "manual"] = "disabled"
        if node_data.metadata_filtering_mode is not None:
            metadata_filtering_mode = node_data.metadata_filtering_mode

        resolved_metadata_conditions = (
            self._resolve_metadata_filtering_conditions(node_data.metadata_filtering_conditions)
            if node_data.metadata_filtering_conditions
            else None
        )

        if str(node_data.retrieval_mode) == DatasetRetrieveConfigEntity.RetrieveStrategy.SINGLE and query:
            # fetch model config
            if node_data.single_retrieval_config is None:
                raise ValueError("single_retrieval_config is required for single retrieval mode")
            model = node_data.single_retrieval_config.model
            retrieval_request = KnowledgeRetrievalRequest(
                tenant_id=dify_ctx.tenant_id,
                user_id=dify_ctx.user_id,
                app_id=dify_ctx.app_id,
                user_from=dify_ctx.user_from.value,
                dataset_ids=dataset_ids,
                retrieval_mode=RetrievalMode.SINGLE,
                completion_params=model.completion_params,
                model_provider=model.provider,
                model_mode=model.mode,
                model_name=model.name,
                metadata_model_config=node_data.metadata_model_config,
                metadata_filtering_conditions=resolved_metadata_conditions,
                metadata_filtering_mode=metadata_filtering_mode,
                query=query,
            )
        elif str(node_data.retrieval_mode) == DatasetRetrieveConfigEntity.RetrieveStrategy.MULTIPLE:
            if node_data.multiple_retrieval_config is None:
                raise ValueError("multiple_retrieval_config is required")
            reranking_model: RerankingModelDict | None = None
            weights: WeightsDict | None = None
            reranking_enable = node_data.multiple_retrieval_config.reranking_enable
            match node_data.multiple_retrieval_config.reranking_mode:
                case "reranking_model":
                    if node_data.multiple_retrieval_config.reranking_model:
                        reranking_model = {
                            "reranking_provider_name": node_data.multiple_retrieval_config.reranking_model.provider,
                            "reranking_model_name": node_data.multiple_retrieval_config.reranking_model.model,
                        }
                    else:
                        reranking_model = None
                    weights = None
                case "weighted_score":
                    if node_data.multiple_retrieval_config.weights is None:
                        raise ValueError("weights is required")
                    reranking_model = None
                    # The editor saves Weighted Score with reranking_enable false, which there only turns the rerank
                    # model off. Retrieval applies the weights across knowledge bases only when reranking is enabled.
                    reranking_enable = True
                    vector_setting = node_data.multiple_retrieval_config.weights.vector_setting
                    weights = {
                        "vector_setting": {
                            "vector_weight": vector_setting.vector_weight,
                            "embedding_provider_name": vector_setting.embedding_provider_name,
                            "embedding_model_name": vector_setting.embedding_model_name,
                        },
                        "keyword_setting": {
                            "keyword_weight": node_data.multiple_retrieval_config.weights.keyword_setting.keyword_weight
                        },
                    }
                case _:
                    # Handle any other reranking_mode values
                    reranking_model = None
                    weights = None

            retrieval_request = KnowledgeRetrievalRequest(
                app_id=dify_ctx.app_id,
                tenant_id=dify_ctx.tenant_id,
                user_id=dify_ctx.user_id,
                user_from=dify_ctx.user_from.value,
                dataset_ids=dataset_ids,
                query=query,
                retrieval_mode=RetrievalMode.MULTIPLE,
                top_k=node_data.multiple_retrieval_config.top_k,
                score_threshold=node_data.multiple_retrieval_config.score_threshold
                if node_data.multiple_retrieval_config.score_threshold is not None
                else 0.0,
                reranking_mode=node_data.multiple_retrieval_config.reranking_mode,
                reranking_model=reranking_model,
                weights=weights,
                reranking_enable=reranking_enable,
                metadata_model_config=node_data.metadata_model_config,
                metadata_filtering_conditions=resolved_metadata_conditions,
                metadata_filtering_mode=metadata_filtering_mode,
                attachment_ids=[
                    parsed_reference.record_id
                    for attachment in attachments
                    if (parsed_reference := parse_file_reference(attachment.reference)) is not None
                ]
                if attachments
                else None,
            )

        if retrieval_request is None:
            return KnowledgeRetrievalResult(sources=[], usage=LLMUsage.empty_usage())
        return self._retrieval.retrieve(
            retrieval_request,
            request_metadata={
                "app_id": dify_ctx.app_id,
                "app_type": dify_ctx.app_type or CreditUsageAppType.UNKNOWN,
            },
        )

    def _resolve_metadata_filtering_conditions(
        self, conditions: MetadataFilteringCondition
    ) -> MetadataFilteringCondition:
        if conditions.conditions is None:
            return MetadataFilteringCondition(
                logical_operator=conditions.logical_operator,
                conditions=None,
            )

        variable_pool = self.runtime_state.variable_pool
        resolved_conditions: list[Condition] = []
        for cond in conditions.conditions or []:
            value = cond.value
            resolved_value: str | Sequence[str] | int | float | None
            match value:
                case str():
                    segment_group = convert_template(variable_pool, value)
                    if len(segment_group.value) == 1:
                        resolved_value = _normalize_metadata_filter_scalar(segment_group.value[0].to_object())
                    else:
                        resolved_value = segment_group.text
                case _ if isinstance(value, Sequence) and all(isinstance(v, str) for v in value):
                    resolved_values: list[str] = []
                    for v in value:
                        segment_group = convert_template(variable_pool, v)
                        if len(segment_group.value) == 1:
                            resolved_values.append(
                                _normalize_metadata_filter_sequence_item(segment_group.value[0].to_object())
                            )
                        else:
                            resolved_values.append(segment_group.text)
                    resolved_value = resolved_values
                case _:
                    resolved_value = value
            resolved_conditions.append(
                Condition(
                    name=cond.name,
                    comparison_operator=cond.comparison_operator,
                    value=resolved_value,
                )
            )
        return MetadataFilteringCondition(
            logical_operator=conditions.logical_operator or "and",
            conditions=resolved_conditions,
        )

    @classmethod
    @override
    def _extract_variable_selector_to_variable_mapping(
        cls,
        *,
        graph_config: Mapping[str, Any],
        node_id: str,
        node_data: KnowledgeRetrievalNodeData,
    ) -> Mapping[str, Sequence[str]]:
        # graph_config is not used in this node type
        variable_mapping = {}
        if node_data.query_variable_selector:
            variable_mapping[node_id + ".query"] = node_data.query_variable_selector
        if node_data.query_attachment_selector:
            variable_mapping[node_id + ".queryAttachment"] = node_data.query_attachment_selector
        return variable_mapping
