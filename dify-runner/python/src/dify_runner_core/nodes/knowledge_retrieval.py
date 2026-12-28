"""Graphon input validation and result projection for host-owned knowledge searches."""

import logging
from collections.abc import Callable, Sequence
from typing import Any, Protocol

from graphon.enums import WorkflowNodeExecutionMetadataKey, WorkflowNodeExecutionStatus
from graphon.model_runtime.entities.llm_entities import LLMUsage
from graphon.model_runtime.utils.encoders import jsonable_encoder
from graphon.node_events import NodeRunResult
from graphon.runtime.runtime_state_protocol import ReadOnlyVariablePool
from graphon.variables import ArrayFileSegment, FileSegment, StringSegment
from graphon.variables.segments import ArrayObjectSegment
from graphon.variables.template_resolution import convert_template
from pydantic import BaseModel

logger = logging.getLogger(__name__)


class RetrievalResult(Protocol):
    """Only public sources and usage enter graph outputs. Internal attachments stay with the host."""

    @property
    def sources(self) -> Sequence[BaseModel]: ...

    @property
    def usage(self) -> LLMUsage: ...


def run_retrieval(
    pool: ReadOnlyVariablePool,
    query_selector: Sequence[str] | None,
    attachment_selector: Sequence[str] | None,
    retrieve: Callable[[dict[str, Any]], RetrievalResult],
) -> NodeRunResult:
    """Validate selected segments before dispatch. Never stringify secrets or mutate the pool."""
    usage = LLMUsage.empty_usage()
    if not query_selector and not attachment_selector:
        return NodeRunResult(
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            inputs={},
            process_data={},
            outputs={},
            metadata={},
            llm_usage=usage,
        )
    variables: dict[str, Any] = {}
    if query_selector:
        query = pool.get(query_selector)
        if not isinstance(query, StringSegment):
            return NodeRunResult(
                status=WorkflowNodeExecutionStatus.FAILED,
                inputs={},
                error="Query variable is not string type.",
            )
        variables["query"] = query.value
    if attachment_selector:
        attachments = pool.get(attachment_selector)
        if not isinstance(attachments, (ArrayFileSegment, FileSegment)):
            return NodeRunResult(
                status=WorkflowNodeExecutionStatus.FAILED,
                inputs={},
                error="Attachments variable is not array file or file type.",
            )
        variables["attachments"] = (
            attachments.value
            if isinstance(attachments, ArrayFileSegment)
            else [attachments.value]
        )
    try:
        result = retrieve(variables)
        usage = result.usage
        sources = ArrayObjectSegment(
            value=[item.model_dump(by_alias=True) for item in result.sources]
        )
        return NodeRunResult(
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            inputs=variables,
            process_data={"usage": jsonable_encoder(usage)},
            outputs={"result": sources},
            metadata={
                WorkflowNodeExecutionMetadataKey.TOTAL_TOKENS: usage.total_tokens,
                WorkflowNodeExecutionMetadataKey.TOTAL_PRICE: usage.total_price,
                WorkflowNodeExecutionMetadataKey.CURRENCY: usage.currency,
            },
            llm_usage=usage,
        )
    except Exception as exc:
        logger.warning("Error when running knowledge retrieval node", exc_info=True)
        return NodeRunResult(
            status=WorkflowNodeExecutionStatus.FAILED,
            inputs=variables,
            error=str(exc),
            error_type=type(exc).__name__,
            llm_usage=usage,
        )


def _normalize_metadata_filter_scalar(value: object) -> str | int | float | None:
    if value is None or isinstance(value, (str, float)):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return str(value)


def _normalize_metadata_filter_sequence_item(value: object) -> str:
    return value if isinstance(value, str) else str(value)


def resolve_filter_value(
    pool: ReadOnlyVariablePool, value: str | Sequence[str] | float | None
) -> str | Sequence[str] | int | float | None:
    """Preserve numeric scalar selectors; array comparisons always receive strings."""
    if isinstance(value, str):
        group = convert_template(pool, value)
        return (
            _normalize_metadata_filter_scalar(group.value[0].to_object())
            if len(group.value) == 1
            else group.text
        )
    if isinstance(value, Sequence) and all(isinstance(v, str) for v in value):
        resolved = []
        for template in value:
            group = convert_template(pool, template)
            resolved.append(
                _normalize_metadata_filter_sequence_item(group.value[0].to_object())
                if len(group.value) == 1
                else group.text
            )
        return resolved
    return value
