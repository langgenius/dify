"""Run a standalone Agent for an openapi caller: streamed in the request, or as a job a worker reads to its end."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any, Protocol

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from core.app.apps.agent_app.errors import AgentAppNotPublishedError
from core.app.apps.agent_app.generate_response_converter import AgentAppGenerateResponseConverter
from core.app.entities.app_invoke_entities import InvokeFrom
from enums.creator import CreatorUserRole
from libs.flask_utils import set_login_user
from models.account import Account, Tenant
from models.agent import AgentConfigDraftType
from models.model import App, EndUser
from repositories.agent.agent_app_queries import is_agent_app_access_ready
from services.agent.agent_app_contracts import AgentAppNotFoundError
from services.conversation_service import ConversationService
from services.errors.base import NoPermissionError
from services.run_job import JobKey, RunJobService


class _GenerateAgentRun(Protocol):
    def __call__(
        self,
        *,
        app_model: App,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        session: Session,
        streaming: bool,
        agent_task_id: str | None,
    ) -> Iterable[str]:
        """Prepare the run in the caller's session and return its SSE frames."""
        ...


class _OpenDebugConversation(Protocol):
    def __call__(
        self,
        session: Session,
        *,
        app_model: App,
        account_id: str,
        draft_type: AgentConfigDraftType,
        conversation_id: str | None,
    ) -> str:
        """Commit and return the editor's conversation for a run of the draft."""
        ...


class AgentRunJob(BaseModel):
    """An accepted run on its way to the worker. args name the conversation when there is one to go on in."""

    tenant_id: str
    app_id: str
    job_id: str
    caller_role: CreatorUserRole
    caller_id: str
    invoke_from: InvokeFrom
    args: dict[str, Any]


class AgentRunService:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        generate: _GenerateAgentRun,
        open_debug_conversation: _OpenDebugConversation,
        jobs: RunJobService,
        enqueue: Callable[[str], None],
    ) -> None:
        """Use the given generation engine. enqueue hands a worker the text that run_in_worker takes."""
        self._sessions = session_factory
        self._generate = generate
        self._open_debug_conversation = open_debug_conversation
        self._jobs = jobs
        self._enqueue = enqueue

    def start(
        self,
        session: Session,
        *,
        app: App,
        caller: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        job: JobKey | None,
    ) -> Iterable[str]:
        """Start the published Agent, or its draft when invoke_from is DEBUGGER.

        Precondition: the caller may run app, which belongs to an active standalone Agent; a draft run's caller is an
        account.
        Postcondition: without a job, the run's frames. With one, a worker was handed the run and there are no
        frames; a run that cannot start for a reason known now raises here, as it does without a job.
        """
        accepted = self._accept(session, app=app, caller=caller, args=args, invoke_from=invoke_from)
        if job is None:
            return self._frames(session, app=app, caller=caller, args=accepted, invoke_from=invoke_from, task_id=None)
        request = AgentRunJob(
            tenant_id=app.tenant_id,
            app_id=app.id,
            job_id=job.job_id,
            caller_role=CreatorUserRole.ACCOUNT if isinstance(caller, Account) else CreatorUserRole.END_USER,
            caller_id=caller.id,
            invoke_from=invoke_from,
            args=accepted,
        )
        self._enqueue(request.model_dump_json())
        return ()

    def run_in_worker(self, payload: str) -> None:
        """Run an accepted job to its end.

        Precondition: payload is what start enqueued; the caller holds a Flask application context.
        Postcondition: as RunJobService.run_to_end.
        """
        request = AgentRunJob.model_validate_json(payload)
        self._jobs.run_to_end(
            JobKey(tenant_id=request.tenant_id, job_id=request.job_id),
            lambda task_id: self._start_in_worker(request, task_id),
            describe_error=AgentAppGenerateResponseConverter.error_message,
        )

    def _accept(
        self,
        session: Session,
        *,
        app: App,
        caller: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
    ) -> dict[str, Any]:
        """Postcondition: args for the run, naming the conversation it goes on in or, for a draft, the new one it
        opened. Raises when the Agent has no published version or the conversation is not the caller's."""
        conversation_id = args.get("conversation_id")
        if invoke_from is InvokeFrom.DEBUGGER:
            opened = self._open_debug_conversation(
                session,
                app_model=app,
                account_id=caller.id,
                draft_type=AgentConfigDraftType.DRAFT,
                conversation_id=conversation_id,
            )
            return {**args, "conversation_id": opened}
        if not is_agent_app_access_ready(session, app):
            raise AgentAppNotPublishedError("Agent has not been published")
        if conversation_id is not None:
            ConversationService.get_conversation(
                app_model=app, conversation_id=conversation_id, user=caller, session=session
            )
        return dict(args)

    def _frames(
        self,
        session: Session,
        *,
        app: App,
        caller: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        task_id: str | None,
    ) -> Iterable[str]:
        return self._generate(
            app_model=app,
            user=caller,
            args=args,
            invoke_from=invoke_from,
            session=session,
            streaming=True,
            agent_task_id=task_id,
        )

    def _start_in_worker(self, request: AgentRunJob, task_id: str) -> Iterable[str]:
        """Postcondition: the run is prepared and committed; its frames, which need no session."""
        with self._sessions(expire_on_commit=False) as session:
            app = session.scalar(select(App).where(App.id == request.app_id, App.tenant_id == request.tenant_id))
            if app is None:
                raise AgentAppNotFoundError
            caller = _load_caller(session, request)
            set_login_user(caller)
            frames = self._frames(
                session, app=app, caller=caller, args=request.args, invoke_from=request.invoke_from, task_id=task_id
            )
            session.commit()
        return frames


def _load_caller(session: Session, request: AgentRunJob) -> Account | EndUser:
    """Postcondition: the caller as the request saw them; NoPermissionError when they left the workspace since."""
    if request.caller_role is CreatorUserRole.END_USER:
        end_user = session.scalar(
            select(EndUser).where(EndUser.id == request.caller_id, EndUser.tenant_id == request.tenant_id)
        )
        if end_user is None:
            raise NoPermissionError("End user not found")
        return end_user
    account = session.get(Account, request.caller_id)
    tenant = session.get(Tenant, request.tenant_id)
    if account is None or tenant is None:
        raise NoPermissionError("Workspace membership not found")
    account.set_current_tenant_with_session(tenant, session=session)
    if account.current_tenant_id != request.tenant_id:
        raise NoPermissionError("Workspace membership not found")
    return account
