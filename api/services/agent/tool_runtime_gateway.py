"""Execute API-owned Agent tool invocations with a caller-independent session.

Production workflow and Agent App request builders still select the direct
`dify.plugin.tools` path for plugin tools by default. This compatibility gateway
uses the legacy session-based tool runtime for explicit `dify.core.tools` calls.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy.orm import Session, sessionmaker

from core.agent.entities import AgentToolEntity
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from core.callback_handler.workflow_tool_callback_handler import DifyWorkflowCallbackHandler
from core.tools.entities.tool_entities import ToolInvokeFrom, ToolInvokeMessage, ToolProviderType
from core.tools.errors import (
    ToolInvokeError,
    ToolNotFoundError,
    ToolNotSupportedError,
    ToolParameterValidationError,
    ToolProviderCredentialValidationError,
    ToolProviderNotFoundError,
)
from core.tools.tool_engine import ToolEngine
from core.tools.tool_manager import ToolManager
from core.tools.utils.message_transformer import ToolFileMessageTransformer
from services.credentials.refresh import CredentialRefreshUnavailableError
from services.entities.agent_tool_inner import AgentToolInvokeRequest
from services.errors.agent_tool_inner import AgentToolInnerServiceError
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.workflow_run_agg import WorkflowRunAgg


class AgentToolRuntimeGateway:
    """Own the execution transaction while the legacy tool runtime requires a Session."""

    def __init__(self, *, session_factory: sessionmaker[Session], knowledge_retrieval: KnowledgeRetriever) -> None:
        """Bind the legacy runtime's session factory and knowledge retriever."""
        self._sessions = session_factory
        self._knowledge_retrieval = knowledge_retrieval

    @contextmanager
    def execute(self, request: AgentToolInvokeRequest) -> Generator[list[ToolInvokeMessage]]:
        """Invoke and transform tool messages, then yield them for response preparation.

        Commit only when the caller completes response preparation successfully,
        otherwise roll back. Invocation errors are mapped inside `_invoke`;
        errors raised while preparing the response or committing remain distinct.
        Keep a regular Session because the legacy tool may commit intermediate
        work before returning its messages.
        """
        with self._sessions() as session:
            try:
                yield self._invoke(request, session=session)
                session.commit()
            except Exception:
                session.rollback()
                raise

    def _invoke(self, request: AgentToolInvokeRequest, *, session: Session) -> list[ToolInvokeMessage]:
        """Execute the admitted tool and map legacy invocation and transformer failures."""
        agent_tool = AgentToolEntity(
            provider_type=ToolProviderType.value_of(request.tool.provider_type),
            provider_id=request.tool.provider_id,
            tool_name=request.tool.tool_name,
            tool_parameters=dict(request.tool.runtime_parameters),
            credential_id=request.tool.credential_id,
        )
        try:
            dify_run_context = DifyRunContext(
                tenant_id=request.caller.tenant_id,
                app_id=request.caller.app_id,
                user_id=request.caller.user_id,
                user_from=UserFrom(request.caller.user_from),
                invoke_from=InvokeFrom.value_of(request.caller.invoke_from),
                trace_session_id=request.caller.trace_session_id,
            )
            tool_runtime = ToolManager.get_agent_tool_runtime(
                execution_driver=WorkflowRunAgg.run,
                tenant_id=request.caller.tenant_id,
                app_id=request.caller.app_id,
                agent_tool=agent_tool,
                user_id=request.caller.user_id,
                invoke_from=dify_run_context.invoke_from,
                variable_pool=None,
                allow_file_parameters=True,
                use_default_for_missing_form_parameters=True,
                knowledge_retrieval=self._knowledge_retrieval,
            )
            tool_runtime.runtime.dify_run_context = dify_run_context
            tool_runtime.runtime.tool_invoke_from = (
                ToolInvokeFrom.WORKFLOW if request.caller.workflow_id is not None else ToolInvokeFrom.AGENT
            )
            messages = ToolEngine.generic_invoke(
                session=session,
                tool=tool_runtime,
                tool_parameters=dict(request.tool.tool_parameters),
                user_id=request.caller.user_id,
                workflow_tool_callback=DifyWorkflowCallbackHandler(),
                workflow_call_depth=0,
                conversation_id=request.caller.conversation_id,
                app_id=request.caller.app_id,
            )
            transformed_messages = list(
                ToolFileMessageTransformer.transform_tool_invoke_messages(
                    messages=messages,
                    user_id=request.caller.user_id,
                    tenant_id=request.caller.tenant_id,
                    conversation_id=request.caller.conversation_id,
                )
            )
        except CredentialRefreshUnavailableError:
            raise
        except ToolProviderNotFoundError as exc:
            raise AgentToolInnerServiceError(
                error_code="agent_tool_declaration_not_found",
                description=str(exc),
                status_code=404,
            ) from exc
        except ToolProviderCredentialValidationError as exc:
            raise AgentToolInnerServiceError(
                error_code="agent_tool_credential_invalid",
                description=str(exc),
                status_code=422,
            ) from exc
        except ToolParameterValidationError as exc:
            raise AgentToolInnerServiceError(
                error_code="tool_parameters_invalid",
                description=str(exc),
                status_code=422,
            ) from exc
        except (ToolInvokeError, ToolNotFoundError, ToolNotSupportedError) as exc:
            raise AgentToolInnerServiceError(
                error_code="agent_tool_invoke_failed",
                description=str(exc),
                status_code=422,
            ) from exc
        except ValueError as exc:
            raise _map_value_error(exc) from exc
        except Exception as exc:
            raise AgentToolInnerServiceError(
                error_code="agent_tool_invoke_unexpected_error",
                description=str(exc),
                status_code=500,
            ) from exc
        return transformed_messages


def _map_value_error(error: ValueError) -> AgentToolInnerServiceError:
    description = str(error)
    if description == "app not found":
        return AgentToolInnerServiceError(
            error_code="app_not_found",
            description="App not found.",
            status_code=404,
        )
    return AgentToolInnerServiceError(
        error_code="agent_tool_invoke_failed",
        description=description,
        status_code=422,
    )
