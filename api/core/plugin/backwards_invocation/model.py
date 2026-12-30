import hmac
import re
import tempfile
from binascii import hexlify, unhexlify
from collections.abc import Callable, Generator, Mapping
from contextlib import closing, nullcontext
from dataclasses import replace
from enum import Enum
from operator import itemgetter
from typing import Any
from uuid import uuid4

from flask import has_request_context, request
from opentelemetry import trace
from opentelemetry.instrumentation.utils import suppress_instrumentation
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from pydantic import BaseModel

from configs import dify_config
from core.base.tts.audio_mime import get_model_audio_mime_type, inspect_audio_stream
from core.credit_usage import CreditUsageCreatedBy
from core.db.session_factory import session_factory
from core.llm_generator.output_parser.structured_output import invoke_llm_with_structured_output
from core.logging.context import IdentityContext, get_logging_context, task_logging_context, validate_request_id
from core.model_context import get_credit_usage_metadata, with_credit_usage_created_by
from core.model_manager import ModelManager
from core.plugin.backwards_invocation.base import BaseBackwardsInvocation
from core.plugin.entities.request import (
    BaseRequestInvokeModel,
    InvokableModelCatalogItem,
    InvokableModelCatalogPage,
    InvokableModelTokenLimits,
    RequestInvokeLLM,
    RequestInvokeLLMWithStructuredOutput,
    RequestInvokeModeration,
    RequestInvokeMultimodalEmbedding,
    RequestInvokeRerank,
    RequestInvokeSpeech2Text,
    RequestInvokeSummary,
    RequestInvokeTextEmbedding,
    RequestInvokeTTS,
    RequestListModels,
)
from core.plugin.impl.base import agent_parent_from_trace, observe_plugin_call
from core.plugin.impl.model_runtime_factory import create_plugin_provider_manager
from core.plugin.plugin_service import PluginService
from core.tools.entities.tool_entities import ToolProviderType
from core.tools.utils.model_invocation_utils import ModelInvocationUtils
from graphon.model_runtime.entities.llm_entities import (
    LLMResult,
    LLMResultChunk,
    LLMResultChunkDelta,
    LLMResultChunkWithStructuredOutput,
    LLMResultWithStructuredOutput,
)
from graphon.model_runtime.entities.message_entities import (
    PromptMessage,
    SystemPromptMessage,
    UserPromptMessage,
)
from graphon.model_runtime.entities.model_entities import ModelType
from models.account import Tenant
from models.provider_ids import ModelProviderID


def _json_compatible(value: Any) -> Any:
    """Convert model-runtime metadata into stable JSON-compatible values."""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Mapping):
        return {str(_json_compatible(key)): _json_compatible(child) for key, child in value.items()}
    if isinstance(value, list | tuple | set):
        return [_json_compatible(child) for child in value]
    return value


def _is_daemon_request() -> bool:
    """Read bridge identifiers only after authenticating the active request."""
    if not has_request_context() or not dify_config.PLUGIN_DAEMON_KEY:
        return False
    supplied = request.headers.get("X-Inner-Api-Key", "")
    return bool(supplied) and hmac.compare_digest(supplied.encode(), dify_config.INNER_API_KEY_FOR_PLUGIN.encode())


def _daemon_trace(traceparent: str, tracestate: str) -> tuple[trace.Span, bool]:
    """Keep track of a signed claim even when the W3C parser discards the entire state."""
    claims = [
        member.strip(" \t") for member in tracestate.split(",") if member.partition("=")[0].strip() == "difyagent"
    ]
    # OTel can echo malformed members in warnings. Extract just the sampling
    # decision and trace IDs when our own wire format is already invalid.
    carrier = {"traceparent": traceparent}
    if not claims or (len(claims) == 1 and re.fullmatch(r"difyagent=[A-Za-z0-9._-]{1,128}\.[a-f0-9]{64}", claims[0])):
        carrier["tracestate"] = tracestate
    remote = trace.get_current_span(TraceContextTextMapPropagator().extract(carrier))
    return remote, bool(claims) or "difyagent" in remote.get_span_context().trace_state


def _observe_model[T](
    user_id: str, tenant_id: str, payload: BaseRequestInvokeModel, invoke: Callable[[], T]
) -> T | Generator[Any]:
    """Scope one callback attempt to trusted lineage, keeping quota metadata and responses intact."""
    current = get_logging_context().for_tenant(tenant_id)
    bridge: dict[str, str] = {}
    parent = None
    verified_parent = ""
    suppress_sampling = False
    invocation_id = current.invocation_id or current.parent_invocation_id
    if _is_daemon_request():
        headers = request.headers
        bridge["session_id"] = validate_request_id(headers.get("X-Session-Id"))
        bridge["backwards_request_id"] = validate_request_id(headers.get("X-Backwards-Request-Id"))
        remote, declared = _daemon_trace(headers.get("traceparent", ""), headers.get("tracestate", ""))
        remote_context = remote.get_span_context()
        verified_parent = agent_parent_from_trace(tenant_id, remote_context)
        if declared and not verified_parent:
            # Detach even if HTTP instrumentation already created a local child.
            # An unsampled request must not become a new sampled root on rejection.
            invocation_id = ""
            parent = trace.INVALID_SPAN
            suppress_sampling = remote_context.is_valid and not remote_context.trace_flags.sampled
        elif not invocation_id:
            invocation_id = verified_parent or validate_request_id(headers.get("X-Dify-Invocation-Id"))
            if (
                remote_context.is_valid
                and remote_context.trace_id != trace.get_current_span().get_span_context().trace_id
            ):
                parent = remote
            if invocation_id:
                bridge["parent_request_id"] = validate_request_id(headers.get("X-Dify-Request-Id"))
                current = replace(
                    current,
                    app_id=validate_request_id(headers.get("X-Dify-App-Id")) or current.app_id,
                    workflow_id=validate_request_id(headers.get("X-Dify-Workflow-Id")),
                    workflow_run_id=validate_request_id(headers.get("X-Dify-Workflow-Run-Id")),
                    node_id=validate_request_id(headers.get("X-Dify-Node-Id")),
                    node_execution_id=validate_request_id(headers.get("X-Dify-Node-Execution-Id")),
                    node_attempt_id=validate_request_id(headers.get("X-Dify-Node-Attempt-Id")),
                    caller_workflow_id=validate_request_id(headers.get("X-Dify-Caller-Workflow-Id")),
                    caller_node_execution_id=validate_request_id(headers.get("X-Dify-Caller-Node-Execution-Id")),
                )
    snapshot = replace(
        current,
        identity=IdentityContext(
            tenant_id, user_id, current.identity.user_type if current.identity.user_id == user_id else ""
        ),
        invocation_id=invocation_id or "unknown",
        parent_invocation_id=invocation_id or "unknown",
        callback_attempt_id=str(uuid4()),
    )
    attributes = {
        key: value
        for key, value in {
            "provider": payload.provider,
            "model": payload.model,
            "model_type": payload.model_type.value,
            "app_type": payload.app_type.value if payload.app_type else "",
            "created_by": payload.created_by.value if payload.created_by else "",
            **bridge,
        }.items()
        if re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./-]{0,127}", value)
    }
    # The request hook suppresses arbitrary incoming W3C IDs. Only this verified
    # daemon hop may re-enable trace IDs in the isolated callback context.
    with (
        task_logging_context(snapshot.request_id) if verified_parent else nullcontext(),
        suppress_instrumentation() if suppress_sampling else nullcontext(),
    ):
        return observe_plugin_call("plugin.model.callback", snapshot, attributes, invoke, parent=parent)


class PluginModelBackwardsInvocation(BaseBackwardsInvocation):
    @classmethod
    def _model_token_limits(
        cls, *, tenant_id: str, user_id: str, provider: str, model: str
    ) -> InvokableModelTokenLimits | None:
        """Resolve the selected model only; listing a catalog must not cause N schema RPCs.

        Custom-model settings (including the configured max-token rule) are resolved by the same
        tenant-bound runtime as invocation. Never infer an output maximum from a rule's default.
        """
        instance = cls._get_bound_model_instance(
            tenant_id=tenant_id, user_id=user_id, provider=provider, model_type=ModelType.LLM, model=model
        )
        schema = instance.get_model_schema()
        if schema is None:
            return None

        def positive_limit(value: Any) -> int | None:
            if isinstance(value, bool) or not isinstance(value, int | float):
                return None
            if not 0 < value <= 1_000_000_000 or value != int(value):
                return None
            return int(value)

        output_rules = [
            rule
            for rule in schema.parameter_rules
            if rule.name in {"max_tokens", "max_output_tokens", "max_completion_tokens", "maxtoken"}
            or rule.use_template == "max_tokens"
        ]
        bounded_rules = [(rule, positive_limit(rule.max)) for rule in output_rules]
        bounded_rules = [(rule, limit) for rule, limit in bounded_rules if limit is not None]
        # Multiple declared aliases must not let the caller bypass the tighter bound.
        selected = min(bounded_rules, key=itemgetter(1)) if bounded_rules else None
        return InvokableModelTokenLimits(
            context_tokens=positive_limit(schema.model_properties.get("context_size")),
            max_output_tokens=selected[1] if selected else None,
            output_parameter=selected[0].name if selected else None,
        )

    @staticmethod
    @with_credit_usage_created_by(CreditUsageCreatedBy.PLUGIN_API)
    def _get_bound_model_instance(
        *,
        tenant_id: str,
        user_id: str | None,
        provider: str,
        model_type: ModelType,
        model: str,
        request_metadata: Mapping[str, object] | None = None,
    ):
        # Bind explicit caller attribution before the decorator exits. Streaming
        # invocations settle quota later, outside this context manager's lifetime.
        metadata = {**(get_credit_usage_metadata() or {}), **(request_metadata or {})}
        return ModelManager.for_tenant(
            tenant_id=tenant_id, user_id=user_id, request_metadata=metadata
        ).get_model_instance(
            tenant_id=tenant_id,
            provider=provider,
            model_type=model_type,
            model=model,
        )

    @classmethod
    def invoke_llm(
        cls, user_id: str, tenant: Tenant, payload: RequestInvokeLLM
    ) -> Generator[LLMResultChunk] | LLMResult:
        """Track the admitted LLM callback through its final chunk or cancellation."""
        return _observe_model(user_id, tenant.id, payload, lambda: cls._invoke_llm(user_id, tenant, payload))

    @classmethod
    def _invoke_llm(cls, user_id: str, tenant: Tenant, payload: RequestInvokeLLM):
        """Use the tenant-bound model with the original billing metadata and propagate provider errors."""
        model_instance = cls._get_bound_model_instance(
            tenant_id=tenant.id,
            user_id=user_id,
            provider=payload.provider,
            model_type=payload.model_type,
            model=payload.model,
            request_metadata=payload.credit_usage_metadata,
        )

        # invoke model
        response = model_instance.invoke_llm(
            prompt_messages=payload.prompt_messages,
            model_parameters=payload.completion_params,
            tools=payload.tools,
            stop=payload.stop,
            stream=True if payload.stream is None else payload.stream,
        )

        if isinstance(response, Generator):

            def handle() -> Generator[LLMResultChunk]:
                with closing(response):
                    for chunk in response:
                        chunk.prompt_messages = []
                        yield chunk

            return handle()
        else:

            def handle_non_streaming(response: LLMResult) -> Generator[LLMResultChunk]:
                yield LLMResultChunk(
                    model=response.model,
                    prompt_messages=[],
                    system_fingerprint=response.system_fingerprint,
                    delta=LLMResultChunkDelta(
                        index=0,
                        message=response.message,
                        usage=response.usage,
                        finish_reason="",
                    ),
                )

            return handle_non_streaming(response)

    @classmethod
    def invoke_llm_with_structured_output(
        cls, user_id: str, tenant: Tenant, payload: RequestInvokeLLMWithStructuredOutput
    ):
        """Track a structured LLM callback through its final chunk or cancellation."""
        return _observe_model(
            user_id, tenant.id, payload, lambda: cls._invoke_llm_with_structured_output(user_id, tenant, payload)
        )

    @classmethod
    def _invoke_llm_with_structured_output(
        cls, user_id: str, tenant: Tenant, payload: RequestInvokeLLMWithStructuredOutput
    ):
        """Use the tenant-bound model with the original billing metadata and propagate provider errors."""
        model_instance = cls._get_bound_model_instance(
            tenant_id=tenant.id,
            user_id=user_id,
            provider=payload.provider,
            model_type=payload.model_type,
            model=payload.model,
            request_metadata=payload.credit_usage_metadata,
        )

        model_schema = model_instance.model_type_instance.get_model_schema(payload.model, model_instance.credentials)

        if not model_schema:
            raise ValueError(f"Model schema not found for {payload.model}")

        response = invoke_llm_with_structured_output(
            provider=payload.provider,
            model_schema=model_schema,
            model_instance=model_instance,
            prompt_messages=payload.prompt_messages,
            json_schema=payload.structured_output_schema,
            tools=payload.tools,
            stop=payload.stop,
            stream=True if payload.stream is None else payload.stream,
            model_parameters=payload.completion_params,
        )

        if isinstance(response, Generator):

            def handle() -> Generator[LLMResultChunkWithStructuredOutput]:
                with closing(response):
                    for chunk in response:
                        chunk.prompt_messages = []
                        yield chunk

            return handle()
        else:

            def handle_non_streaming(
                response: LLMResultWithStructuredOutput,
            ) -> Generator[LLMResultChunkWithStructuredOutput]:
                yield LLMResultChunkWithStructuredOutput(
                    model=response.model,
                    prompt_messages=[],
                    system_fingerprint=response.system_fingerprint,
                    structured_output=response.structured_output,
                    delta=LLMResultChunkDelta(
                        index=0,
                        message=response.message,
                        usage=response.usage,
                        finish_reason="",
                    ),
                )

            return handle_non_streaming(response)

    @classmethod
    def invoke_text_embedding(cls, user_id: str, tenant: Tenant, payload: RequestInvokeTextEmbedding):
        """Track text embedding without inspecting the source text or returned vectors."""
        return _observe_model(user_id, tenant.id, payload, lambda: cls._invoke_text_embedding(user_id, tenant, payload))

    @classmethod
    def _invoke_text_embedding(cls, user_id: str, tenant: Tenant, payload: RequestInvokeTextEmbedding):
        """Use the tenant-bound model with the original billing metadata and propagate provider errors."""
        model_instance = cls._get_bound_model_instance(
            tenant_id=tenant.id,
            user_id=user_id,
            provider=payload.provider,
            model_type=payload.model_type,
            model=payload.model,
            request_metadata=payload.credit_usage_metadata,
        )

        # invoke model
        response = model_instance.invoke_text_embedding(texts=payload.texts, input_type=payload.input_type)

        return response

    @classmethod
    def invoke_multimodal_embedding(
        cls,
        user_id: str,
        tenant: Tenant,
        payload: RequestInvokeMultimodalEmbedding,
    ):
        """Track multimodal embedding without inspecting the documents or returned vectors."""
        return _observe_model(
            user_id, tenant.id, payload, lambda: cls._invoke_multimodal_embedding(user_id, tenant, payload)
        )

    @classmethod
    def _invoke_multimodal_embedding(cls, user_id: str, tenant: Tenant, payload: RequestInvokeMultimodalEmbedding):
        """Use the tenant-bound model with the original billing metadata and propagate provider errors."""
        model_instance = cls._get_bound_model_instance(
            tenant_id=tenant.id,
            user_id=user_id,
            provider=payload.provider,
            model_type=payload.model_type,
            model=payload.model,
            request_metadata=payload.credit_usage_metadata,
        )

        response = model_instance.invoke_multimodal_embedding(
            multimodel_documents=[document.model_dump(exclude_none=True) for document in payload.documents],
            input_type=payload.input_type,
        )

        return response

    @classmethod
    def invoke_rerank(cls, user_id: str, tenant: Tenant, payload: RequestInvokeRerank):
        """
        invoke rerank
        """
        model_instance = cls._get_bound_model_instance(
            tenant_id=tenant.id,
            user_id=user_id,
            provider=payload.provider,
            model_type=payload.model_type,
            model=payload.model,
            request_metadata=payload.credit_usage_metadata,
        )

        # invoke model
        response = model_instance.invoke_rerank(
            query=payload.query,
            docs=payload.docs,
            score_threshold=payload.score_threshold,
            top_n=payload.top_n,
        )

        return response

    @classmethod
    def list_models(
        cls,
        tenant_id: str,
        user_id: str,
        payload: RequestListModels,
    ) -> InvokableModelCatalogPage:
        """List only models that are active for the tenant's Dify configuration."""
        provider_manager = create_plugin_provider_manager(tenant_id=tenant_id, user_id=user_id)
        active_models = provider_manager.get_configurations(tenant_id).get_models(
            model_type=payload.model_type,
            only_active=True,
        )

        installed_identities: dict[str, str] = {}
        for plugin in PluginService.list(tenant_id):
            existing = installed_identities.get(plugin.plugin_id)
            if existing is not None and existing != plugin.plugin_unique_identifier:
                raise ValueError(f"Ambiguous installed identity for model plugin {plugin.plugin_id}")
            installed_identities[plugin.plugin_id] = plugin.plugin_unique_identifier

        requested_provider = str(ModelProviderID(payload.provider)) if payload.provider else None
        matched_models = [
            model
            for model in active_models
            if (requested_provider is None or model.provider.provider == requested_provider)
            and (payload.model is None or model.model == payload.model)
        ]
        matched_models.sort(key=lambda model: (model.provider.provider, model.model))

        page_models = matched_models[payload.offset : payload.offset + payload.limit]
        items: list[InvokableModelCatalogItem] = []
        for model in page_models:
            provider_id = ModelProviderID(model.provider.provider)
            unique_identifier = installed_identities.get(provider_id.plugin_id)
            if unique_identifier is None:
                raise ValueError(f"Installed identity not found for active model plugin {provider_id.plugin_id}")
            items.append(
                InvokableModelCatalogItem(
                    plugin_id=provider_id.plugin_id,
                    plugin_unique_identifier=unique_identifier,
                    provider=provider_id.provider_name,
                    model=model.model,
                    model_type=model.model_type,
                    capabilities={
                        "deprecated": model.deprecated,
                        "features": _json_compatible(model.features or []),
                        "fetchFrom": _json_compatible(model.fetch_from),
                        "modelProperties": _json_compatible(model.model_properties),
                        "modelType": model.model_type.value,
                        "status": _json_compatible(model.status),
                    },
                    token_limits=cls._model_token_limits(
                        tenant_id=tenant_id,
                        user_id=user_id,
                        provider=model.provider.provider,
                        model=model.model,
                    )
                    if payload.model and model.model_type == ModelType.LLM
                    else None,
                )
            )

        next_offset = payload.offset + len(page_models)
        return InvokableModelCatalogPage(
            items=items,
            next_offset=next_offset if next_offset < len(matched_models) else None,
        )

    @classmethod
    def invoke_tts(cls, user_id: str, tenant: Tenant, payload: RequestInvokeTTS):
        """
        invoke tts
        """
        model_instance = cls._get_bound_model_instance(
            tenant_id=tenant.id,
            user_id=user_id,
            provider=payload.provider,
            model_type=payload.model_type,
            model=payload.model,
            request_metadata=payload.credit_usage_metadata,
        )

        def handle() -> Generator[dict[str, Any]]:
            response = model_instance.invoke_tts(content_text=payload.content_text, voice=payload.voice)
            audio_stream, mime_type = inspect_audio_stream(response, get_model_audio_mime_type(model_instance))
            for chunk in audio_stream:
                yield {"result": hexlify(chunk).decode("utf-8"), "mime_type": mime_type}

        return handle()

    @classmethod
    def invoke_speech2text(cls, user_id: str, tenant: Tenant, payload: RequestInvokeSpeech2Text):
        """
        invoke speech2text
        """
        model_instance = cls._get_bound_model_instance(
            tenant_id=tenant.id,
            user_id=user_id,
            provider=payload.provider,
            model_type=payload.model_type,
            model=payload.model,
            request_metadata=payload.credit_usage_metadata,
        )

        # invoke model
        with tempfile.NamedTemporaryFile(suffix=".mp3", mode="wb", delete=True) as temp:
            temp.write(unhexlify(payload.file))
            temp.flush()
            temp.seek(0)

            response = model_instance.invoke_speech2text(file=temp)

            return {
                "result": response,
            }

    @classmethod
    def invoke_moderation(cls, user_id: str, tenant: Tenant, payload: RequestInvokeModeration):
        """
        invoke moderation
        """
        model_instance = cls._get_bound_model_instance(
            tenant_id=tenant.id,
            user_id=user_id,
            provider=payload.provider,
            model_type=payload.model_type,
            model=payload.model,
            request_metadata=payload.credit_usage_metadata,
        )

        # invoke model
        response = model_instance.invoke_moderation(text=payload.text)

        return {
            "result": response,
        }

    @classmethod
    def get_system_model_max_tokens(cls, tenant_id: str, user_id: str | None = None) -> int:
        """
        get system model max tokens
        """
        return ModelInvocationUtils.get_max_llm_context_tokens(tenant_id=tenant_id, user_id=user_id)

    @classmethod
    def get_prompt_tokens(cls, tenant_id: str, prompt_messages: list[PromptMessage], user_id: str | None = None) -> int:
        """
        get prompt tokens
        """
        return ModelInvocationUtils.calculate_tokens(
            tenant_id=tenant_id,
            prompt_messages=prompt_messages,
            user_id=user_id,
        )

    @classmethod
    def invoke_system_model(
        cls,
        user_id: str,
        tenant: Tenant,
        prompt_messages: list[PromptMessage],
    ) -> LLMResult:
        """
        invoke system model
        """
        return ModelInvocationUtils.invoke(
            user_id=user_id,
            tenant_id=tenant.id,
            tool_type=ToolProviderType.PLUGIN,
            tool_name="plugin",
            prompt_messages=prompt_messages,
            caller_user_id=user_id,
            session_maker=session_factory.get_session_maker(),
        )

    @classmethod
    def invoke_summary(cls, user_id: str, tenant: Tenant, payload: RequestInvokeSummary):
        """
        invoke summary
        """
        max_tokens = cls.get_system_model_max_tokens(tenant_id=tenant.id, user_id=user_id)
        content = payload.text

        summary_prompt = """You are a professional language researcher, you are interested in the language
and you can quickly aimed at the main point of an webpage and reproduce it in your own words but
retain the original meaning and keep the key points.
however, the text you got is too long, what you got is possible a part of the text.
Please summarize the text you got.

Here is the extra instruction you need to follow:
<extra_instruction>
{payload.instruction}
</extra_instruction>
"""

        if (
            cls.get_prompt_tokens(
                tenant_id=tenant.id,
                prompt_messages=[UserPromptMessage(content=content)],
                user_id=user_id,
            )
            < max_tokens * 0.6
        ):
            return content

        def get_prompt_tokens(content: str) -> int:
            return cls.get_prompt_tokens(
                tenant_id=tenant.id,
                prompt_messages=[
                    SystemPromptMessage(content=summary_prompt.replace("{payload.instruction}", payload.instruction)),
                    UserPromptMessage(content=content),
                ],
                user_id=user_id,
            )

        def summarize(content: str) -> str:
            summary = cls.invoke_system_model(
                user_id=user_id,
                tenant=tenant,
                prompt_messages=[
                    SystemPromptMessage(content=summary_prompt.replace("{payload.instruction}", payload.instruction)),
                    UserPromptMessage(content=content),
                ],
            )

            assert isinstance(summary.message.content, str)
            return summary.message.content

        lines = content.split("\n")
        new_lines: list[str] = []
        # split long line into multiple lines
        for i in range(len(lines)):
            line = lines[i]
            if not line.strip():
                continue
            if len(line) < max_tokens * 0.5:
                new_lines.append(line)
            elif get_prompt_tokens(line) > max_tokens * 0.7:
                while get_prompt_tokens(line) > max_tokens * 0.7:
                    new_lines.append(line[: int(max_tokens * 0.5)])
                    line = line[int(max_tokens * 0.5) :]
                new_lines.append(line)
            else:
                new_lines.append(line)

        # merge lines into messages with max tokens
        messages: list[str] = []
        for line in new_lines:
            if len(messages) == 0:
                messages.append(line)
            else:
                if len(messages[-1]) + len(line) < max_tokens * 0.5:
                    messages[-1] += line
                elif get_prompt_tokens(messages[-1] + line) > max_tokens * 0.7:
                    messages.append(line)
                else:
                    messages[-1] += line

        summaries = []
        for i in range(len(messages)):
            message = messages[i]
            summary = summarize(message)
            summaries.append(summary)

        result = "\n".join(summaries)

        if (
            cls.get_prompt_tokens(
                tenant_id=tenant.id,
                prompt_messages=[UserPromptMessage(content=result)],
                user_id=user_id,
            )
            > max_tokens * 0.7
        ):
            return cls.invoke_summary(
                user_id=user_id,
                tenant=tenant,
                payload=RequestInvokeSummary(text=result, instruction=payload.instruction),
            )

        return result
