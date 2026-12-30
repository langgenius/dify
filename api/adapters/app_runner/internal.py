"""Authenticated plugin and workflow-tool launches."""

from collections.abc import Generator, Mapping
from typing import Any
from uuid import uuid4

from dify_app_proto.application.v1 import application_pb2 as pb
from dify_runner_core.constants import DEFAULT_ENVIRONMENT_ID, RunnerInvokeFrom, RuntimeExecutionMode

from core.app.apps.advanced_chat.app_config_manager import AdvancedChatAppConfigManager
from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from models.account import Account
from models.model import App, AppMode, EndUser
from models.workflow import Workflow

from .remote_application import dispatch_remote
from .requests import _encode_files_json, _encode_inputs_json
from .selector import RunnerInputs, _encode_extras_json, _file_scope, _prepare_top_level_files


def invoke_internal(
    *,
    app: App,
    workflow: Workflow,
    user: Account | EndUser,
    args: Mapping[str, Any],
    streaming: bool,
    call_depth: int,
    source: RunnerInvokeFrom,
) -> dict[str, Any] | Generator[dict[str, Any] | str]:
    chat = app.mode == AppMode.ADVANCED_CHAT
    tool = source == RunnerInvokeFrom.WORKFLOW_TOOL
    if (
        source not in (RunnerInvokeFrom.PLUGIN, RunnerInvokeFrom.WORKFLOW_TOOL)
        or app.mode not in (AppMode.WORKFLOW, AppMode.ADVANCED_CHAT)
        or workflow.app_id != app.id
        or workflow.tenant_id != app.tenant_id
        or workflow.version == Workflow.VERSION_DRAFT
        or (tool and (chat or streaming or call_depth < 1))
        or (not tool and app.workflow_id != workflow.id)
        or (isinstance(user, EndUser) and (user.tenant_id != app.tenant_id or (not tool and user.app_id != app.id)))
    ):
        raise ValueError("Invalid internal workflow scope")
    generator = RunnerInputs()
    with _file_scope(generator, tenant_id=app.tenant_id, user=user, invoke_from=InvokeFrom.SERVICE_API):
        files = _prepare_top_level_files(
            generator=generator,
            app=app,
            workflow=workflow,
            raw_files=args.get("files"),
            invoke_from=InvokeFrom.SERVICE_API,
            is_chat=chat,
        )
        if chat:
            config = AdvancedChatAppConfigManager.get_app_config(app_model=app, workflow=workflow)
            inputs = generator._prepare_user_inputs(
                user_inputs=args["inputs"], variables=config.variables, tenant_id=app.tenant_id
            )
        else:
            inputs = generator.prepare_runner_inputs(app, workflow, args["inputs"])
    request = pb.InvokeRequest(
        app_id=app.id,
        revision_id=workflow.id,
        run_id=str(uuid4()),
        execution_mode=RuntimeExecutionMode.NORMAL,
        actor=pb.ActorContext(
            tenant_id=app.tenant_id,
            environment_id=DEFAULT_ENVIRONMENT_ID,
            user_id=user.id,
            user_from=UserFrom.ACCOUNT if isinstance(user, Account) else UserFrom.END_USER,
            invoke_from=source,
        ),
        call_depth=call_depth,
        allow_pause=not tool,
        query=args.get("query", "").replace("\x00", "") if chat else "",
        conversation_id=args.get("conversation_id") or "" if chat else "",
        inputs_json=_encode_inputs_json(inputs),
        files_json=_encode_files_json(files),
        extras_json=_encode_extras_json(args, is_chat=chat),
    )
    return dispatch_remote(request, streaming=streaming, chat=chat, features_dict=workflow.features_dict)
