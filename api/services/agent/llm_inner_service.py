"""API-owned model invocation for dify-agent."""

from __future__ import annotations

from collections.abc import Callable, Generator
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from pydantic import JsonValue

from core.app.entities.app_invoke_entities import get_credit_usage_app_type
from core.credit_usage import CreditUsageAppType, CreditUsageCreatedBy
from graphon.model_runtime.entities.llm_entities import LLMResultChunk
from graphon.model_runtime.entities.message_entities import PromptMessage
from services.entities.agent_llm_inner import AgentLLMInnerServiceError, AgentLLMInvokeRequest

if TYPE_CHECKING:
    from core.model_manager import ModelInstance
    from services.app_definition_query_service import AppRuntimeIdentity


@dataclass(frozen=True)
class PreparedAgentLLMInvocation:
    request: AgentLLMInvokeRequest
    model_instance: ModelInstance
    app_type: CreditUsageAppType = CreditUsageAppType.UNKNOWN
    # None supports callers invoking an already-resolved, ordinary request.
    # prepare() always supplies a list, preserving the original wire payload.
    prompt_messages: list[dict[str, JsonValue]] | None = None

    @property
    def created_by(self) -> CreditUsageCreatedBy:
        if self.request.caller.agent_config_version_kind == "build_draft":
            return CreditUsageCreatedBy.BUILD_DRAFT
        if self.app_type is CreditUsageAppType.AGENT_V2:
            return CreditUsageCreatedBy.APP
        return CreditUsageCreatedBy.AGENT_NODE


class AgentLLMInnerService:
    """Resolve the model and invoke it through the API model runtime."""

    def __init__(
        self,
        *,
        get_app_identity: Callable[[str], AppRuntimeIdentity | None],
        resolve_model: Callable[[AgentLLMInvokeRequest], ModelInstance],
        resolve_prompt_messages: Callable[[AgentLLMInvokeRequest], list[dict[str, JsonValue]]],
    ) -> None:
        """Bind detached App identity lookup, model resolution and media preparation."""
        self._get_app_identity = get_app_identity
        self._resolve_model = resolve_model
        self._resolve_prompt_messages = resolve_prompt_messages

    def prepare(self, request: AgentLLMInvokeRequest) -> PreparedAgentLLMInvocation:
        """Resolve a validated caller/model and any managed media references.

        Managed content is rebuilt under caller file-access scope before SSE
        starts. Invalid/deleted/inaccessible references raise ValueError for the
        controller's existing HTTP 400 mapping. Ordinary URLs stay unchanged.
        """
        caller = request.caller
        app = self._get_app_identity(caller.app_id)
        if app is None:
            raise AgentLLMInnerServiceError(
                "app_not_found",
                "App not found.",
                status_code=404,
            )
        if app.tenant_id != caller.tenant_id:
            raise AgentLLMInnerServiceError(
                "app_tenant_mismatch",
                "App does not belong to the caller tenant.",
                status_code=403,
            )
        model_instance = self._resolve_model(request)

        return PreparedAgentLLMInvocation(
            request=request,
            model_instance=model_instance,
            app_type=get_credit_usage_app_type(app.mode),
            prompt_messages=self._resolve_prompt_messages(request),
        )

    def invoke(self, prepared: PreparedAgentLLMInvocation) -> Generator[LLMResultChunk]:
        """Invoke a prepared model with API-resolved messages and original caller metadata.

        Does not mutate the wire request; provider errors and streamed chunks
        retain the gateway's existing behavior.
        """
        request = prepared.request
        caller = request.caller
        target = request.target
        if prepared.prompt_messages is not None:
            target = target.model_copy(update={"prompt_messages": prepared.prompt_messages})
        result = prepared.model_instance.invoke_llm(
            prompt_messages=cast(list[PromptMessage], target.prompt_messages),
            model_parameters=target.model_parameters,
            tools=target.tools,
            stop=target.stop,
            # The gateway transport is always streamed, including Pydantic AI's
            # non-streaming request path, so one response protocol is sufficient.
            stream=True,
            request_metadata={
                "source": "agent_llm_gateway",
                "invocation_id": caller.invocation_id,
                "agent_run_id": caller.agent_run_id,
                "agent_mode": caller.agent_mode,
                "agent_config_version_kind": caller.agent_config_version_kind,
                "call_index": caller.call_index,
                "app_id": caller.app_id,
                "workflow_run_id": caller.workflow_run_id,
                "node_execution_id": caller.node_execution_id,
                "trace_id": caller.trace_id,
                "app_type": prepared.app_type,
                "created_by": prepared.created_by,
            },
        )
        yield from cast(Generator[LLMResultChunk], result)


__all__ = [
    "AgentLLMInnerService",
    "PreparedAgentLLMInvocation",
]
