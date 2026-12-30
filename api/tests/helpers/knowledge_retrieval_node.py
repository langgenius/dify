"""Adapt workflow variables and node output to the knowledge query boundary."""

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Literal, override

from dify_runner_core.nodes.knowledge_retrieval import (
    _normalize_metadata_filter_scalar,
    _normalize_metadata_filter_sequence_item,
    resolve_filter_value,
    run_retrieval,
)

from core.app.app_config.entities import DatasetRetrieveConfigEntity
from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, DifyRunContext
from core.credit_usage import CreditUsageAppType
from core.workflow.file_reference import parse_file_reference
from core.workflow.nodes.knowledge_retrieval.entities import KnowledgeRetrievalNodeData
from graphon.enums import BuiltinNodeTypes
from graphon.model_runtime.entities.llm_entities import LLMUsage
from graphon.node_events import NodeRunResult
from graphon.nodes.base.node import Node
from graphon.runtime import InitParams
from services.knowledge.entities.metadata import Condition, MetadataFilteringCondition
from services.knowledge.entities.retrieval import KnowledgeRetrievalRequest, KnowledgeRetrievalResult, RetrievalMode
from services.knowledge.entities.retrieval_settings import RerankingModelDict, WeightsDict
from services.knowledge.retrieval.retrieval import KnowledgeRetriever

__all__ = ["KnowledgeRetrievalNode", "_normalize_metadata_filter_scalar", "_normalize_metadata_filter_sequence_item"]

if TYPE_CHECKING:
    from graphon.runtime import RuntimeState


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
        return run_retrieval(
            self.runtime_state.variable_pool,
            self._node_data.query_variable_selector,
            self._node_data.query_attachment_selector,
            lambda variables: self._retrieve(self._node_data, variables),
        )

    def _retrieve(self, node_data: KnowledgeRetrievalNodeData, variables: dict[str, Any]) -> KnowledgeRetrievalResult:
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
                reranking_enable=node_data.multiple_retrieval_config.reranking_enable,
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
            resolved_conditions.append(
                Condition(
                    name=cond.name,
                    comparison_operator=cond.comparison_operator,
                    value=resolve_filter_value(variable_pool, cond.value),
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
