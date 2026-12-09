"""Model and managed-media preparation for trusted Agent LLM requests."""

from __future__ import annotations

from urllib.parse import urlsplit

from dify_agent.layers.read_media import normalize_media_mime
from pydantic import JsonValue, TypeAdapter

from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.app.file_access import DatabaseFileAccessController, FileAccessScope, bind_file_access_scope
from core.entities.model_entities import ModelStatus
from core.model_manager import ModelInstance, ModelManager
from core.plugin.impl.model_runtime_factory import create_plugin_provider_manager
from core.workflow.file_reference import is_canonical_file_reference
from factories.file_factory.builders import build_from_mapping
from graphon.file import FileTransferMethod, FileType, file_manager
from graphon.model_runtime.entities.message_entities import (
    ImagePromptMessageContent,
    MultiModalPromptMessageContent,
    PromptMessageContentUnionTypes,
)
from graphon.model_runtime.entities.model_entities import ModelType
from services.entities.agent_llm_inner import AgentLLMInnerServiceError, AgentLLMInvokeRequest

_PROMPT_CONTENT_ADAPTER = TypeAdapter(PromptMessageContentUnionTypes)


def resolve_agent_llm_model(request: AgentLLMInvokeRequest) -> ModelInstance:
    """Resolve the requested provider and model for an admitted caller.

    Preserve provider status errors except cached quota exhaustion: the
    authoritative quota reservation happens during invocation.
    Missing models raise the inner gateway's existing model-not-found error.
    """
    caller = request.caller
    target = request.target
    provider_manager = create_plugin_provider_manager(tenant_id=caller.tenant_id, user_id=caller.user_id)
    model_manager = ModelManager(provider_manager=provider_manager)
    model_instance = model_manager.get_model_instance(
        tenant_id=caller.tenant_id,
        provider=target.provider,
        model_type=ModelType.LLM,
        model=target.model,
    )

    provider_configuration = model_instance.provider_model_bundle.configuration
    provider_model = provider_configuration.get_provider_model(model_type=ModelType.LLM, model=target.model)
    if provider_model is None:
        raise AgentLLMInnerServiceError(
            "model_not_found",
            f"Model {target.model} does not exist for provider {target.provider}.",
            status_code=404,
        )
    # The cached model status can lag behind the authoritative reservation.
    # Preserve other provider errors, but let quota reservation produce 429.
    if provider_model.status != ModelStatus.QUOTA_EXCEEDED:
        provider_model.raise_for_status()
    return model_instance


def resolve_agent_media_prompt_messages(request: AgentLLMInvokeRequest) -> list[dict[str, JsonValue]]:
    """Resolve only dify-file URL blocks; leave other content and URLs intact.

    Requires a validated trusted gateway request. Managed file metadata is
    reconstructed under current tenant/user authorization, never from storage
    keys in a wire reference. Authoritative MIME must agree with the input
    modality, and filename suffixes cannot override it. Conversion uses the
    normal model file runtime; resulting bytes stay at the API/provider boundary.
    """
    messages = request.target.prompt_messages
    caller = request.caller
    scope = FileAccessScope(
        tenant_id=caller.tenant_id,
        user_id=caller.user_id,
        user_from=UserFrom(caller.user_from),
        invoke_from=InvokeFrom.value_of(caller.invoke_from),
    )
    controller = DatabaseFileAccessController()
    resolved: list[dict[str, JsonValue]] = []
    has_managed_media = False
    with bind_file_access_scope(scope):
        for message in messages:
            content = message.get("content")
            if isinstance(content, list):
                converted: list[JsonValue] = []
                for item in content:
                    if (
                        isinstance(item, dict)
                        and isinstance(item.get("url"), str)
                        and item["url"].startswith("dify-file://")
                    ):
                        has_managed_media = True
                        parsed = urlsplit(item["url"])
                        reference = parsed.path.removeprefix("/")
                        if parsed.netloc not in {"tool_file", "local_file", "datasource_file"} or (
                            parsed.query or parsed.fragment or not is_canonical_file_reference(reference)
                        ):
                            raise ValueError("Invalid managed media reference")
                        media = _PROMPT_CONTENT_ADAPTER.validate_python(item)
                        if not isinstance(media, MultiModalPromptMessageContent):
                            raise ValueError("Managed media reference requires a multimodal content block")
                        file = build_from_mapping(
                            mapping={"transfer_method": parsed.netloc, "reference": reference},
                            tenant_id=caller.tenant_id,
                            access_controller=controller,
                        )
                        authoritative_mime = normalize_media_mime(file.mime_type)
                        requested_mime = normalize_media_mime(media.mime_type)
                        expected_type = requested_mime.split("/", 1)[0]
                        if expected_type not in {"image", "audio", "video"}:
                            expected_type = "document"
                        if media.type.value != expected_type or (
                            authoritative_mime not in {"", "application/octet-stream"}
                            and authoritative_mime != requested_mime
                        ):
                            raise ValueError("Managed media MIME does not match the requested content type")
                        # File factories may classify by filename suffix first.
                        # The validated media MIME/type must survive that lookup.
                        # Datasource files live in UploadFile, so rendering must
                        # use its preview URL and storage path rather than ToolFile.
                        file = file.model_copy(
                            update={
                                "transfer_method": FileTransferMethod.LOCAL_FILE
                                if file.transfer_method == FileTransferMethod.DATASOURCE_FILE
                                else file.transfer_method,
                                "mime_type": media.mime_type,
                                "extension": "." + media.format,
                                "type": FileType(media.type.value),
                            }
                        )
                        converted.append(
                            file_manager.to_prompt_message_content(
                                file,
                                image_detail_config=media.detail
                                if isinstance(media, ImagePromptMessageContent)
                                else None,
                            ).model_dump(mode="json")
                        )
                    else:
                        converted.append(item)
                resolved.append({**message, "content": converted})
            else:
                resolved.append(message)
    return resolved if has_managed_media else messages
