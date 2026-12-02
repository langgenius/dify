import logging
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, cast, override

from sqlalchemy.orm import Session

from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, DifyRunContext
from core.db.session_factory import session_factory
from core.model_context import use_credit_usage_metadata
from core.rag.index_processor.index_processor import IndexProcessor
from core.rag.index_processor.index_processor_base import SummaryIndexSettingDict
from core.workflow.nodes.knowledge_index import KNOWLEDGE_INDEX_NODE_TYPE
from core.workflow.system_variables import SystemVariableKey, get_system_segment, get_system_text
from graphon.enums import NodeExecutionType, WorkflowNodeExecutionStatus
from graphon.node_events import NodeRunResult
from graphon.nodes.base.node import Node
from graphon.nodes.base.template import Template
from services.file_service import UploadFileCreator
from services.knowledge.indexing.locks import PIPELINE_INDEX_LEASE, KnowledgeIndexingLease

from .entities import KnowledgeIndexNodeData
from .exc import (
    KnowledgeIndexNodeError,
)
from .protocols import (
    SUMMARY_INDEX_SERVICE_CONTEXT_KEY,
    IndexingResultDict,
    IndexProcessorProtocol,
    SummaryIndexServiceProtocol,
)

if TYPE_CHECKING:
    from graphon.runtime import InitParams, RuntimeState

logger = logging.getLogger(__name__)
_INVOKE_FROM_DEBUGGER = "debugger"


class KnowledgeIndexNode(Node[KnowledgeIndexNodeData]):
    node_type = KNOWLEDGE_INDEX_NODE_TYPE
    execution_type = NodeExecutionType.RESPONSE

    def __init__(
        self,
        node_id: str,
        data: KnowledgeIndexNodeData,
        *,
        init_params: "InitParams",
        runtime_state: "RuntimeState",
        files: UploadFileCreator | None = None,
        index_processor: IndexProcessorProtocol | None = None,
        summary_index_service: SummaryIndexServiceProtocol | None = None,
    ) -> None:
        """Use the supplied processor or build one with the run's file creator.

        An explicit summary service takes precedence over the run context. An invalid
        context service raises TypeError during construction. Preview needs no summary service.
        """
        super().__init__(
            node_id=node_id,
            data=data,
            init_params=init_params,
            runtime_state=runtime_state,
        )
        self._lease = cast(KnowledgeIndexingLease | None, init_params.run_context.get(PIPELINE_INDEX_LEASE))
        self.index_processor: IndexProcessorProtocol = (
            index_processor if index_processor is not None else IndexProcessor(files=files, lease=self._lease)
        )
        summary_service = (
            summary_index_service
            if summary_index_service is not None
            else init_params.run_context.get(SUMMARY_INDEX_SERVICE_CONTEXT_KEY)
        )
        if summary_service is not None and not isinstance(summary_service, SummaryIndexServiceProtocol):
            raise TypeError("Summary index service does not implement the required interface.")
        self.summary_index_service = summary_service

    @override
    def _run(self) -> NodeRunResult:
        node_data = self.node_data
        variable_pool = self.runtime_state.variable_pool

        # get dataset id as string
        dataset_id_segment = get_system_segment(variable_pool, SystemVariableKey.DATASET_ID)
        if not dataset_id_segment:
            raise KnowledgeIndexNodeError("Dataset ID is required.")
        dataset_id: str = dataset_id_segment.value

        # get document id as string (may be empty when not provided)
        document_id_segment = get_system_segment(variable_pool, SystemVariableKey.DOCUMENT_ID)
        document_id: str = document_id_segment.value if document_id_segment else ""

        # extract variables
        variable = variable_pool.get(node_data.index_chunk_variable_selector)
        if not variable:
            raise KnowledgeIndexNodeError("Index chunk variable is required.")
        invoke_from_value = get_system_text(variable_pool, SystemVariableKey.INVOKE_FROM)
        is_preview = invoke_from_value == _INVOKE_FROM_DEBUGGER

        chunks = variable.value
        variables = {"chunks": chunks}
        if not chunks:
            return NodeRunResult(
                status=WorkflowNodeExecutionStatus.FAILED, inputs=variables, error="Chunks is required."
            )

        try:
            summary_index_setting = node_data.summary_index_setting
            if is_preview:
                # Preview mode: generate summaries for chunks directly without saving to database
                # Format preview and generate summaries on-the-fly
                # Get indexing_technique and summary_index_setting from node_data (workflow graph config)
                # or fallback to dataset if not available in node_data

                with session_factory.create_session() as session:
                    outputs = self.index_processor.get_preview_output(
                        chunks,
                        dataset_id,
                        document_id,
                        node_data.chunk_structure,
                        summary_index_setting,
                        session=session,
                    )
                return NodeRunResult(
                    status=WorkflowNodeExecutionStatus.SUCCEEDED,
                    inputs=variables,
                    outputs=outputs.model_dump(exclude_none=True),
                )

            original_document_id_segment = get_system_segment(variable_pool, SystemVariableKey.ORIGINAL_DOCUMENT_ID)
            batch = get_system_segment(variable_pool, SystemVariableKey.BATCH)
            if not batch:
                raise KnowledgeIndexNodeError("Batch is required.")

            with session_factory.create_session() as session:
                results = self._invoke_knowledge_index(
                    session=session,
                    dataset_id=dataset_id,
                    document_id=document_id,
                    original_document_id=original_document_id_segment.value if original_document_id_segment else "",
                    is_preview=is_preview,
                    batch=batch.value,
                    chunks=chunks,
                    summary_index_setting=summary_index_setting,
                )
            return NodeRunResult(status=WorkflowNodeExecutionStatus.SUCCEEDED, inputs=variables, outputs=results)

        except KnowledgeIndexNodeError as e:
            logger.warning("Error when running knowledge index node", exc_info=True)
            return NodeRunResult(
                status=WorkflowNodeExecutionStatus.FAILED,
                inputs=variables,
                error=str(e),
                error_type=type(e).__name__,
            )
        except Exception as e:
            logger.error(e, exc_info=True)
            return NodeRunResult(
                status=WorkflowNodeExecutionStatus.FAILED,
                inputs=variables,
                error=str(e),
                error_type=type(e).__name__,
            )

    def _invoke_knowledge_index(
        self,
        dataset_id: str,
        document_id: str,
        original_document_id: str,
        is_preview: bool,
        batch: Any,
        chunks: Mapping[str, Any],
        summary_index_setting: SummaryIndexSettingDict | None = None,
        *,
        session: Session,
    ) -> IndexingResultDict:
        if not document_id:
            raise KnowledgeIndexNodeError("document_id is required.")
        dify_ctx = DifyRunContext.model_validate(self.require_run_context_value(DIFY_RUN_CONTEXT_KEY))
        request_metadata = {"app_type": dify_ctx.app_type} if dify_ctx.app_type is not None else None
        with use_credit_usage_metadata(request_metadata):
            rst = self.index_processor.index_and_clean(
                dataset_id, document_id, original_document_id, chunks, batch, summary_index_setting, session=session
            )
            # Summary generation uses independent sessions and must see the indexed rows.
            session.commit()
            summary_index_service = self.summary_index_service
            if summary_index_service is None:
                raise KnowledgeIndexNodeError("Summary index service is required.")
            if self._lease:
                self._lease.assert_owned()
            summary_index_service.generate_and_vectorize_summary(
                dataset_id,
                document_id,
                is_preview,
                summary_index_setting,
            )
        return rst

    @classmethod
    @override
    def version(cls) -> str:
        return "1"

    def get_streaming_template(self) -> Template:
        """
        Get the template for streaming.

        Returns:
            Template instance for this knowledge index node
        """
        return Template(segments=[])
