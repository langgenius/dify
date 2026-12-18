"""Build temporary native requests from scoped, secret-free Parent capability references."""

import json

from dify_agent.layers.config import DifyConfigLayerConfig
from dify_agent.layers.execution_context import ApplicationTracingContext, DifyExecutionContextLayerConfig
from dify_agent.protocol import CreateRunRequest, RunLayerSpec
from dify_agent.protocol.snapshot import SessionSnapshot

from adapters.agent_call_material_access import material_grants
from adapters.agent_call_temporary_plan import open_temporary_configuration
from clients.agent_backend import AgentBackendAgentAppRunInput, AgentBackendRunRequestBuilder
from core.app.apps.agent_app.runtime_request_builder import AgentAppRuntimeRequestBuilder
from core.app.entities.app_invoke_entities import DifyRunContext, UserFrom
from core.app.file_access import FileAccessScope, bind_file_access_scope
from core.app.llm import model_access
from core.workflow.nodes.agent_v2.dify_tools_builder import (
    WorkflowAgentDifyToolsBuilder,
    WorkflowAgentDifyToolsBuildError,
)
from graphon.file import File, FileTransferMethod
from models.agent_config_entities import AgentSoulToolsConfig
from services.agent_calls.contracts import (
    DispatchInput,
    PrincipalKind,
    TargetKind,
    native_call_idempotency_key,
    output_format_instruction,
)
from services.agent_calls.native_execution import NativeChildUnavailableError


def prepare_temporary_run(
    attempt: DispatchInput,
    *,
    binding_id: str,
    backend_binding_ref: str,
    session_snapshot: SessionSnapshot | None,
    output_directory: str,
    files: tuple[File, ...],
    secret: bytes,
    tracing: ApplicationTracingContext | None = None,
) -> CreateRunRequest:
    """Reauthorize captured capabilities and build one isolated run from an exact TEMP permit.

    The adapter supplies only the matching workspace and child checkpoint.
    Cleartext tool credentials are resolved for this actual request and never
    included in the captured plan. No Parent prompt or config API is installed.
    """
    capture = attempt.temporary_configuration
    context_id = attempt.permit.context_id
    if attempt.permit.target.kind != TargetKind.TEMPORARY or capture is None or context_id is None:
        raise NativeChildUnavailableError("temporary_configuration_unavailable")
    try:
        plan = open_temporary_configuration(
            capture, secret=secret, tenant_id=attempt.scope.tenant_id, source_run_id=attempt.permit.snapshot_id
        )
    except ValueError as exc:
        raise NativeChildUnavailableError("temporary_configuration_unavailable") from exc

    principal_kind = attempt.scope.principal_kind
    user_from = UserFrom.ACCOUNT if principal_kind == PrincipalKind.ACCOUNT else UserFrom.END_USER
    runtime = DifyRunContext(
        tenant_id=attempt.scope.tenant_id,
        app_id=attempt.scope.app_id,
        user_id=attempt.scope.principal_id,
        user_from=user_from,
        invoke_from=plan.invoke_from,
        connection_context=plan.connection_context,
    )
    try:
        # Expand only the concrete operations captured by the Parent. Pinned
        # credentials and connections cannot silently fall back to new defaults.
        tool_configs = {
            (grant.config.provider_type, grant.config.provider_id, grant.config.tool_name): grant.pin_credential()
            for grant in plan.tools
        }
        tool_layers = WorkflowAgentDifyToolsBuilder().build_layers(
            tenant_id=runtime.tenant_id,
            app_id=runtime.app_id,
            user_id=runtime.user_id,
            invoke_from=runtime.invoke_from,
            tools=AgentSoulToolsConfig(dify_tools=list(tool_configs.values())),
            knowledge_fs_spaces=plan.knowledge_spaces,
        )
        original = {
            grant.name: (grant.credential_id, grant.connection_id, grant.plugin_installation) for grant in plan.tools
        }
        available = {
            grant.name: (grant.credential_id, grant.connection_id, grant.plugin_installation)
            for grant in tool_layers.inherited_tool_grants
        }
        if original != available:
            raise NativeChildUnavailableError("temporary_tool_authority_changed")
        profile = model_access.resolve_model_runtime_profile(
            run_context=runtime,
            provider_name=plan.source_model_provider,
            model_name=plan.model.model,
        )
        modalities = tuple(
            modality for modality in plan.model.supported_modalities if modality in profile.supported_modalities
        )
        file_scope = FileAccessScope(
            tenant_id=runtime.tenant_id,
            user_id=runtime.user_id,
            user_from=user_from,
            invoke_from=runtime.invoke_from,
            granted_upload_file_ids=material_grants(files, FileTransferMethod.LOCAL_FILE),
            granted_tool_file_ids=material_grants(files, FileTransferMethod.TOOL_FILE),
        )
        with bind_file_access_scope(file_scope):
            user_files = AgentAppRuntimeRequestBuilder.build_user_files(
                files=files,
                supports_vision="vision" in modalities,
                image_detail_config=None,
                include_image_references=plan.knowledge_fs is not None,
            )
        value = attempt.input_data
        query = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, allow_nan=False)
        base_soul_prompt = (
            "Complete only the assigned task. Write files requested for delivery under "
            f"{output_directory}/ in this workspace."
        )
        format_note = output_format_instruction(attempt.output_format)
        temp_soul_prompt = f"{base_soul_prompt}\n\n{format_note}" if format_note is not None else base_soul_prompt
        prepared = AgentBackendRunRequestBuilder().build_for_agent_app(
            AgentBackendAgentAppRunInput(
                model=plan.model.model_copy(update={"supported_modalities": modalities}),
                execution_context=DifyExecutionContextLayerConfig.model_validate(
                    {
                        "tenant_id": runtime.tenant_id,
                        "app_id": runtime.app_id,
                        "user_id": runtime.user_id,
                        "user_from": user_from.value,
                        "invoke_from": plan.invoke_from.value,
                        "agent_id": attempt.scope.parent_agent_id,
                        "conversation_id": context_id,
                        "agent_mode": plan.agent_mode,
                        "workflow_id": plan.workflow_id,
                        "workflow_run_id": attempt.scope.workflow_run_id,
                        "node_id": plan.node_id,
                        "node_execution_id": attempt.scope.parent_node_execution_id,
                        "trace_id": tracing.session_id if tracing is not None else None,
                        "tracing": tracing,
                        "temporary_call": {
                            "call_id": attempt.permit.call_id,
                            "dispatch_token": attempt.permit.dispatch_token,
                        },
                    }
                ),
                backend_binding_ref=backend_binding_ref,
                agent_soul_prompt=temp_soul_prompt,
                user_prompt=query,
                user_files=user_files,
                tools=tool_layers.plugin_tools,
                core_tools=tool_layers.core_tools,
                knowledge=plan.knowledge,
                knowledge_fs=plan.knowledge_fs,
                config_layer_config=DifyConfigLayerConfig(skills=list(plan.skill_descriptions)),
                include_shell=True,
                shell_config=plan.shell.model_copy(update={"output_directory": output_directory}),
                session_snapshot=session_snapshot,
                idempotency_key=native_call_idempotency_key(attempt.permit.target.kind, attempt.permit.call_id),
            )
        )
    except (WorkflowAgentDifyToolsBuildError, ValueError) as exc:
        raise NativeChildUnavailableError("temporary_request_unavailable") from exc
    prepared.composition.layers.append(
        RunLayerSpec(
            name="agent_call_child",
            config={"call_id": attempt.permit.call_id, "dispatch_token": attempt.permit.dispatch_token},
        )
    )
    return prepared
