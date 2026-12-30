"""Atomic creation and settlement of workflow runs with injected domain stores."""

import json
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Any, cast

from dify_runner_core.constants import (
    CUSTOM_NOTE_NODE_TYPE,
    SINGLE_CONTAINER_EXECUTION_MODES,
)
from dify_runner_core.node_factory import is_start_node_type, prune_single_container_graph
from pydantic import JsonValue
from sqlalchemy import CursorResult, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from core.workflow.environment_variables import load_environment_variables
from core.workflow.llm_environment_variable import LLMEnvironmentVariable
from enums import WorkflowKind
from graphon.enums import WorkflowExecutionStatus
from graphon.variables import SecretVariable, SegmentType
from libs.datetime_utils import naive_utc_now
from models.enums import (
    MessageStatus,
    WorkflowTriggerStatus,
)
from models.model import App, Message
from models.trigger import WorkflowTriggerLog
from models.workflow import (
    Workflow,
    WorkflowAppLog,
    WorkflowPause,
    WorkflowRun,
    WorkflowRunRoute,
    WorkflowType,
)
from repositories.workflow.draft_variable_repository import draft_variables_in_session
from services.app_runtime import (
    MissingPublicationError,
    Publication,
    Result,
    Revision,
    Run,
    RunConflictError,
    RunEnvData,
    RunnerOwner,
    RuntimePolicy,
    SecretHandleFn,
    StartRunData,
    Terminal,
    UnsupportedWorkflowError,
    parse_llm_env_vars,
    published_dsl,
)

from .admission import Admission, StartRequest, admit, parse_start
from .conversations import ChatStart, _ChatTurnBuilder
from .drafts import resolve_debug_variables
from .files import run_file_grants
from .publications import SQLWorkflowPublicationStore, execution_environment
from .scope import _TRIGGER_RUN_SOURCES, _draft_secret_key, attempt_route, run_message_scope, run_owner, upsert_route


@dataclass(frozen=True)
class RunSettlement:
    stopped: bool
    trace: dict[str, JsonValue] | None = None
    conversation_id: str = ""
    message_id: str = ""


@dataclass
class SQLWorkflowRunStore:
    _sessions: sessionmaker[Session]
    _policy: RuntimePolicy
    _publications: SQLWorkflowPublicationStore
    _conversations: _ChatTurnBuilder

    def start(
        self,
        run: Run,
        inputs: str,
        owner: RunnerOwner | None = None,
        *,
        conversation_id: str = "",
        parent_message_id: str = "",
        query: str = "",
        execution_mode: str = "",
        root_node_id: str = "",
        invoke_from: str = "",
        trigger_delivery_id: str = "",
        secret_handle_fn: SecretHandleFn | None = None,
        files_json: str = "[]",
        connection_context_json: str = "",
        extras_json: str = "{}",
    ) -> StartRunData:
        """Insert RUNNING once after scoped publication/draft/trigger and actor checks; failures roll back."""

        req = parse_start(
            run,
            inputs,
            conversation_id,
            parent_message_id,
            query,
            execution_mode,
            root_node_id,
            invoke_from,
            trigger_delivery_id,
            files_json,
            connection_context_json,
            extras_json,
        )
        if run.internal_source == "free-node":
            return self._free_node(req)
        with self._sessions.begin() as session:
            actor = admit(session, req)
            data = self._prepare(session, req, actor, secret_handle_fn)
            started_at = naive_utc_now()
            chat = ChatStart()
            if actor.workflow.type == WorkflowType.CHAT and not req.isolated:
                chat = self._conversations.start_turn(session, req, actor, started_at)
            data, run_inputs = self._bind_inputs(session, req, actor, data, chat)
            if run.internal_source != "preview":
                self._insert(session, req, actor, run_inputs, started_at)
                trace = {
                    k: req.parsed_extras[k]
                    for k in ("external_trace_id", "trace_session_id", "parent_trace_context")
                    if k in req.parsed_extras
                }
                upsert_route(
                    session, run, owner, trace_context=json.dumps(trace, ensure_ascii=False) if trace else None
                )
        if chat.lookup_annotation and data.message_id:
            try:
                with self._sessions.begin() as session:
                    response = self._conversations.annotation(session, req, chat)
                data = replace(data, short_circuit_response=response)
            except Exception:
                # StartRun has committed but no worker has received the attempt yet.
                self.finish(run, Result(Terminal.FAILED, "{}", "Annotation lookup failed"))
                raise
        return data

    def _free_node(self, req: StartRequest) -> StartRunData:
        from repositories.preview_runtime import free_graph

        graph = free_graph(req.run.revision, req.run)
        if not req.single_step or json.loads(graph)["nodes"][0]["id"] != req.root_node_id:
            raise UnsupportedWorkflowError("Unexpected free node target")
        query_value = json.loads(req.inputs).get(f"{req.root_node_id}.query")
        if not isinstance(query_value, str):
            raise UnsupportedWorkflowError("Missing node query")
        return StartRunData(
            environment=b"{}",
            publication=Publication(published_dsl(graph, policy=self._policy), {}),
            uploads=[],
            prepopulated_variables=json.dumps({"entries": [[[req.root_node_id, "query"], query_value]]}).encode(),
        )

    def _prepare(
        self, session: Session, req: StartRequest, actor: Admission, secret_handle_fn: SecretHandleFn | None
    ) -> StartRunData:
        if req.root_node_id:
            node_ids = {
                n.get("id")
                for n in json.loads(actor.workflow.graph).get("nodes", [])
                if isinstance(n, dict) and n.get("type") != CUSTOM_NOTE_NODE_TYPE
            }
            if req.root_node_id not in node_ids:
                raise MissingPublicationError("Root node unavailable")

        publication, variables, extra_ids = self._publication_inputs(session, req, actor, secret_handle_fn)
        uploads = run_file_grants(
            self._policy,
            session,
            req.run,
            actor.workflow,
            req.inputs,
            actor.created_by_role,
            publication,
            req.top_files,
            extra_ids,
        )
        return StartRunData(
            environment=execution_environment(actor.workflow, secret_handle_fn),
            publication=publication,
            uploads=uploads,
            prepopulated_variables=variables,
        )

    def _publication_inputs(
        self, session: Session, req: StartRequest, actor: Admission, secret_handle_fn: SecretHandleFn | None
    ) -> tuple[Publication, bytes, set[str]]:
        prepopulated_variables = b""
        extra_file_ids: set[str] = set()
        if (req.execution_mode in SINGLE_CONTAINER_EXECUTION_MODES) or req.single_step:
            if not req.root_node_id:
                raise UnsupportedWorkflowError("Missing debug node")
            if req.execution_mode in SINGLE_CONTAINER_EXECUTION_MODES:
                pruned_graph_dict, _ = prune_single_container_graph(actor.workflow.graph_dict, req.root_node_id)
                llm_env_vars = parse_llm_env_vars(actor.workflow._environment_variables)
                published_dsl(
                    json.dumps(pruned_graph_dict),
                    policy=self._policy,
                    llm_env_vars=llm_env_vars,
                    pipeline=actor.pipeline_context is not None,
                )
            publication = self._publications.project(session, actor.workflow, None)
            prepopulated_variables, extra_file_ids = resolve_debug_variables(
                session,
                actor.workflow,
                req.run.end_user_id,
                req.root_node_id,
                req.parsed_inputs,
                single_step=req.single_step,
                reject_unread_inputs=req.single_step and req.parsed_extras.get("reject_unread_inputs") is True,
                issue_handle=secret_handle_fn,
            )
        else:
            publication = self._publications.project(session, actor.workflow, req.inputs)
            if actor.workflow.resolved_kind == WorkflowKind.SNIPPET:
                from core.workflow.snippet_start import get_compatible_start_aliases

                start_id = next(
                    (n["id"] for n in actor.workflow.graph_dict["nodes"] if n.get("data", {}).get("type") == "start"),
                    None,
                )
                aliases = get_compatible_start_aliases(
                    workflow_kind=actor.workflow.resolved_kind, root_node_id=start_id
                )
                if aliases:
                    prepopulated_variables = json.dumps(
                        {"entries": [[[alias, k], v] for alias in aliases for k, v in req.parsed_inputs.items()]}
                    ).encode()

        return publication, prepopulated_variables, extra_file_ids

    def _bind_inputs(
        self, session: Session, req: StartRequest, actor: Admission, data: StartRunData, chat: ChatStart
    ) -> tuple[StartRunData, str]:
        sys_vars: dict[str, JsonValue] = {"user_id": actor.actor_user_id}
        if req.top_files:
            sys_vars["files"] = cast(JsonValue, req.top_files)

        if chat.msg_id:
            run_inputs_json = self._chat_inputs(req, actor, chat, sys_vars)
        else:
            run_inputs_json = self._workflow_inputs(session, req, actor, sys_vars)
        prepopulated_variables = data.prepopulated_variables
        if actor.pipeline_context is not None:
            run_inputs_json, prepopulated_variables = self._pipeline_inputs(
                req, actor, sys_vars, run_inputs_json, prepopulated_variables, actor.pipeline_context
            )
        data = replace(
            data,
            system_variables=json.dumps(sys_vars, allow_nan=False).encode(),
            prepopulated_variables=prepopulated_variables,
        )
        if req.run.internal_source == "preview":
            return data, run_inputs_json
        return replace(
            data,
            conversation_id=chat.conv_id,
            message_id=chat.msg_id,
            conversation_variables=chat.conv_vars_json,
            history=chat.history,
            moderation_policy=chat.moderation_policy,
            is_new_conversation=chat.is_new_conversation,
            auto_generate_name=bool(req.parsed_extras.get("auto_generate_name", True)) and not req.is_draft,
            extras=req.parsed_extras,
        ), run_inputs_json

    @staticmethod
    def _chat_inputs(req: StartRequest, actor: Admission, chat: ChatStart, sys_vars: dict[str, JsonValue]) -> str:
        clean_query, conv_id, dialogue_count = chat.clean_query, chat.conv_id, chat.dialogue_count
        sys_vars.update(
            {
                "query": clean_query,
                "dialogue_count": dialogue_count,
                "conversation_id": conv_id,
            }
        )
        chat_run_inputs: dict[str, Any] = {
            **req.parsed_inputs,
            "sys.query": clean_query,
            "sys.conversation_id": conv_id,
            "sys.user_id": actor.actor_user_id,
            "sys.dialogue_count": dialogue_count,
            "sys.app_id": req.run.revision.app_id,
            "sys.workflow_id": req.run.revision.revision_id,
            "sys.workflow_run_id": req.run.run_id,
        }
        if req.top_files:
            chat_run_inputs["sys.files"] = req.top_files
        run_inputs_json = json.dumps(
            chat_run_inputs,
            sort_keys=True,
            allow_nan=False,
        )

        return run_inputs_json

    @staticmethod
    def _workflow_inputs(session: Session, req: StartRequest, actor: Admission, sys_vars: dict[str, JsonValue]) -> str:
        if req.single_step:
            sys_vars["query"] = req.query
            if actor.workflow.type == WorkflowType.CHAT and any(
                n.get("id") == req.root_node_id and is_start_node_type(n.get("data", {}).get("type", ""))
                for n in actor.workflow.graph_dict["nodes"]
            ):
                from services.workflow_draft_variable_service import WorkflowDraftVariableService

                chat_app = session.scalar(
                    select(App).where(App.id == req.run.revision.app_id, App.tenant_id == req.run.revision.tenant_id)
                )
                if chat_app is None:
                    raise MissingPublicationError("Chat app unavailable")
                sys_vars["conversation_id"] = WorkflowDraftVariableService(session).get_or_create_conversation(
                    account_id=req.run.end_user_id, app=chat_app, workflow=actor.workflow
                )
                sys_vars["dialogue_count"] = 1
        if req.conversation_id or req.parent_message_id or (req.query and not req.single_step):
            raise UnsupportedWorkflowError("Only chatflow runs accept conversation fields")
        if (req.execution_mode in SINGLE_CONTAINER_EXECUTION_MODES) or req.single_step:
            run_inputs_json = json.dumps(
                {**req.parsed_inputs, "__single_container_run__": True},
                sort_keys=True,
                allow_nan=False,
            )
        elif req.top_files:
            run_inputs_json = json.dumps(
                {**req.parsed_inputs, "sys.files": req.top_files},
                sort_keys=True,
                allow_nan=False,
            )
        else:
            run_inputs_json = req.inputs

        return run_inputs_json

    @staticmethod
    def _pipeline_inputs(
        req: StartRequest,
        actor: Admission,
        sys_vars: dict[str, JsonValue],
        run_inputs_json: str,
        prepopulated_variables: bytes,
        pipeline_context: dict[str, Any],
    ) -> tuple[str, bytes]:
        sys_vars.update({k: v for k, v in pipeline_context.items() if k not in {"credential_actor", "root"}})
        run_inputs_json = json.dumps({**json.loads(run_inputs_json), "__pipeline__": pipeline_context})
        if not ((req.execution_mode in SINGLE_CONTAINER_EXECUTION_MODES) or req.single_step):
            scoped = {}
            for variable in actor.workflow.rag_pipeline_variables or []:
                owner = variable["belong_to_node_id"]
                name = variable["variable"]
                if owner in (req.root_node_id, "shared") and name in req.parsed_inputs:
                    scoped.setdefault(owner, {})[name] = req.parsed_inputs[name]
            prepopulated_variables = json.dumps(
                {"entries": [[["rag", key], value] for key, value in scoped.items()]}
            ).encode()

        return run_inputs_json, prepopulated_variables

    @staticmethod
    def _insert(
        session: Session, req: StartRequest, actor: Admission, run_inputs_json: str, started_at: datetime
    ) -> None:
        """Flush the running record once and stage its application log; conflicts abort the start transaction."""
        serialized_conn_ctx: str | None = None
        if req.conn_ctx is not None:
            from repositories.entities.workflow_execution import serialize_connection_context

            serialized_conn_ctx = serialize_connection_context(
                req.conn_ctx,
                tenant_id=req.run.revision.tenant_id,
                app_id=req.run.revision.app_id,
                workflow_id=req.run.revision.revision_id,
                end_user_id=actor.from_end_user_id,
                account_id=actor.from_account_id,
            )
        record = WorkflowRun(
            id=req.run.run_id,
            task_id=req.run.task_id,
            tenant_id=req.run.revision.tenant_id,
            app_id=req.run.revision.app_id,
            workflow_id=req.run.revision.revision_id,
            type=actor.workflow.type,
            version=actor.workflow.version,
            graph=actor.workflow.graph,
            inputs=run_inputs_json,
            connection_context=serialized_conn_ctx,
            triggered_from=actor.triggered_from,
            created_by_role=actor.created_by_role,
            created_by=req.run.end_user_id,
            status=WorkflowExecutionStatus.RUNNING,
        )
        record.created_at = started_at
        session.add(record)
        try:
            session.flush()
        except IntegrityError:
            raise RunConflictError("Run already exists") from None
        if actor.app_log_created_from is not None:
            app_log = WorkflowAppLog(
                tenant_id=req.run.revision.tenant_id,
                app_id=req.run.revision.app_id,
                workflow_id=req.run.revision.revision_id,
                workflow_run_id=req.run.run_id,
                created_from=actor.app_log_created_from,
                created_by_role=actor.created_by_role,
                created_by=req.run.end_user_id,
            )
            app_log.created_at = started_at
            session.add(app_log)

    def active_run_env(self, run: Run) -> RunEnvData:
        """Load host-only LLM, plain, and decrypted secret env vars for an active run."""
        with self._sessions() as session:
            if run.internal_source == "free-node":
                return RunEnvData()
            exists_run = session.scalar(
                select(WorkflowRun.id).where(
                    *run_owner(run),
                    WorkflowRun.status == WorkflowExecutionStatus.RUNNING,
                    WorkflowRun.type.in_((WorkflowType.WORKFLOW, WorkflowType.CHAT, WorkflowType.RAG_PIPELINE)),
                    WorkflowRun.stop_requested_at.is_(None),
                )
            )
            if run.internal_source == "preview":
                from repositories.preview_runtime import preview_owner

                preview_owner(session, run)
            elif not exists_run:
                raise MissingPublicationError("Active run unavailable")
            workflow = session.scalar(
                select(Workflow).where(
                    Workflow.id == run.revision.revision_id,
                    Workflow.tenant_id == run.revision.tenant_id,
                    Workflow.app_id == run.revision.app_id,
                )
            )
            if workflow is None:
                return RunEnvData()
            llm_vars = parse_llm_env_vars(workflow._environment_variables or "{}")
            variables = load_environment_variables(
                tenant_id=run.revision.tenant_id,
                serialized_variables=workflow._environment_variables or "{}",
            )
            plain_env: dict[str, str] = {}
            secret_env: dict[str, str] = {}
            if workflow.version == Workflow.VERSION_DRAFT:
                draft_secrets = draft_variables_in_session(
                    session,
                    tenant_id=run.revision.tenant_id,
                    app_id=run.revision.app_id,
                    workflow_id=run.revision.revision_id,
                    user_id=run.end_user_id,
                    value_type=SegmentType.SECRET,
                )
                for draft_secret in draft_secrets:
                    secret_env[_draft_secret_key(draft_secret)] = str(draft_secret.get_value(session=session).value)
            for variable in variables:
                if isinstance(variable, LLMEnvironmentVariable):
                    continue
                if isinstance(variable, SecretVariable):
                    secret_env[variable.name] = str(variable.value)
                else:
                    plain_env[variable.name] = str(variable.value)
            return RunEnvData(llm_vars=llm_vars, plain_env=plain_env, secret_env=secret_env)

    def replay_owner(self, tenant_id: str, app_id: str, run_id: str) -> tuple[str, str]:
        """Select the latest admitted attempt, never a previous replica's cached pause."""
        with self._sessions() as session:
            row = session.execute(
                select(WorkflowRun.task_id, WorkflowRun.status)
                .join(WorkflowRunRoute, WorkflowRunRoute.workflow_run_id == WorkflowRun.id)
                .where(
                    WorkflowRun.id == run_id,
                    WorkflowRun.tenant_id == tenant_id,
                    WorkflowRun.app_id == app_id,
                    WorkflowRunRoute.tenant_id == tenant_id,
                    WorkflowRunRoute.app_id == app_id,
                    WorkflowRunRoute.task_id == WorkflowRun.task_id,
                    WorkflowRunRoute.backend == "standalone",
                )
            ).one_or_none()
            if not row:
                raise MissingPublicationError("Unknown runner attempt")
            return row.task_id, row.status.name

    def durable_status(self, tenant_id: str, app_id: str, run_id: str, task_id: str) -> WorkflowRun:
        """Fetch durable outputs only on a replay miss or a stale cached status."""
        with self._sessions() as session:
            row = session.scalar(
                select(WorkflowRun).where(
                    WorkflowRun.tenant_id == tenant_id,
                    WorkflowRun.app_id == app_id,
                    WorkflowRun.id == run_id,
                    WorkflowRun.task_id == task_id,
                )
            )
            if not row:
                raise MissingPublicationError("Unknown runner attempt")
            return row

    def request_stop(self, tenant_id: str, app_id: str, run_id: str, task_id: str, epoch: int) -> bool:
        """Fence Stop against the executing attempt's epoch, independent of the serving replica."""
        with self._sessions.begin() as session:
            row = session.scalar(
                select(WorkflowRun)
                .where(
                    WorkflowRun.id == run_id,
                    WorkflowRun.tenant_id == tenant_id,
                    WorkflowRun.app_id == app_id,
                    WorkflowRun.status.in_((WorkflowExecutionStatus.RUNNING, WorkflowExecutionStatus.PAUSED)),
                )
                .with_for_update()
            )
            if not row or (task_id and row.task_id != task_id):
                return False
            route = session.scalar(
                select(WorkflowRunRoute)
                .where(
                    WorkflowRunRoute.workflow_run_id == run_id,
                    WorkflowRunRoute.tenant_id == tenant_id,
                    WorkflowRunRoute.app_id == app_id,
                    WorkflowRunRoute.task_id == row.task_id,
                    WorkflowRunRoute.backend == "standalone",
                )
                .with_for_update()
            )
            if not route or not epoch or route.runner_epoch != epoch:
                raise UnsupportedWorkflowError("Stale runner epoch")
            if row.status == WorkflowExecutionStatus.PAUSED:
                pause = session.scalar(
                    select(WorkflowPause).where(
                        WorkflowPause.workflow_run_id == run_id, WorkflowPause.resumed_at.is_(None)
                    )
                )
                if not pause:
                    return False
                from services.app_runtime import is_standalone_pause_key

                if not is_standalone_pause_key(pause.state_object_key):
                    return False
                now = naive_utc_now()
                row.status = WorkflowExecutionStatus.STOPPED
                row.finished_at = pause.resumed_at = now
                row.error = "User requested stop"
                route.trace_context = None
                session.execute(
                    update(WorkflowTriggerLog)
                    .where(
                        WorkflowTriggerLog.tenant_id == tenant_id,
                        WorkflowTriggerLog.app_id == app_id,
                        WorkflowTriggerLog.workflow_run_id == run_id,
                        WorkflowTriggerLog.status == WorkflowTriggerStatus.PAUSED,
                    )
                    .values(status=WorkflowTriggerStatus.FAILED, finished_at=now, error=row.error)
                )
            row.stop_requested_at = row.stop_requested_at or naive_utc_now()
            return True

    def stop_requested(self, run: Run) -> bool:
        """Only the matching live attempt can consume a stop intent."""
        with self._sessions() as session:
            return (
                session.scalar(
                    select(WorkflowRun.stop_requested_at).where(
                        *run_owner(run), WorkflowRun.status == WorkflowExecutionStatus.RUNNING
                    )
                )
                is not None
            )

    def finish(self, run: Run, result: Result, *, trigger_delivery_id: str = "") -> RunSettlement | None:
        """Return trace correlation only to the caller that committed the transition."""
        return self._settle(self._sessions, run, result, trigger_delivery_id=trigger_delivery_id)

    @classmethod
    def _settle(
        cls,
        sessions: sessionmaker[Session],
        run: Run,
        result: Result,
        *,
        trigger_delivery_id: str = "",
        expired_epoch: int | None = None,
    ) -> RunSettlement | None:
        """Lock run before route, consistently with pause/resume. Revalidate any sweep candidate under both locks."""
        if run.internal_source in ("preview", "free-node"):
            # The synchronous preview caller owns its terminal node row. There is no WorkflowRun.
            return None
        owner = run_owner(run)
        terminal = WorkflowExecutionStatus[result.status.value]
        with sessions.begin() as session:
            row = session.scalar(select(WorkflowRun).where(*owner).with_for_update())
            if expired_epoch is not None and (row is None or row.status != WorkflowExecutionStatus.RUNNING):
                return None
            if row is None:
                raise MissingPublicationError("Run unavailable")
            if row.stop_requested_at is not None:
                # A committed Stop may have won before the worker's next Redis poll.
                result = replace(result, status=Terminal.STOPPED, outputs="{}", error="User requested stop")
                terminal = WorkflowExecutionStatus.STOPPED
            if row.status == terminal and row.outputs == result.outputs and (row.error or "") == result.error:
                return RunSettlement(terminal == WorkflowExecutionStatus.STOPPED)
            now = naive_utc_now()
            route = session.scalar(select(WorkflowRunRoute).where(*attempt_route(run)).with_for_update())
            if expired_epoch is not None:
                if (
                    route is None
                    or route.backend != "standalone"
                    or route.runner_epoch != expired_epoch
                    or route.execution_deadline is None
                    or route.execution_deadline > now
                ):
                    return None
            finished_at = max(now, row.created_at)
            elapsed_time = max(0.0, (finished_at - row.created_at).total_seconds())
            if row.elapsed_time:
                resumed_at = session.scalar(
                    select(WorkflowPause.resumed_at)
                    .join(WorkflowRun, WorkflowRun.id == WorkflowPause.workflow_run_id)
                    .where(*owner, WorkflowPause.workflow_id == run.revision.revision_id)
                )
                if resumed_at is not None:
                    # A human's wait is not execution or provider latency.
                    elapsed_time = row.elapsed_time + max(0.0, (finished_at - resumed_at).total_seconds())
            total_tokens = result.usage.total_tokens if result.usage is not None else (row.total_tokens or 0)
            exceptions_count = (
                result.exceptions_count if result.exceptions_count > 0 else int(row.exceptions_count or 0)
            )
            changed = session.execute(
                update(WorkflowRun)
                .where(*owner, WorkflowRun.status == WorkflowExecutionStatus.RUNNING)
                .values(
                    status=terminal,
                    outputs=result.outputs,
                    error=result.error or None,
                    finished_at=finished_at,
                    elapsed_time=elapsed_time,
                    total_tokens=total_tokens,
                    exceptions_count=exceptions_count,
                )
            )
            if not isinstance(changed, CursorResult) or changed.rowcount != 1:
                raise RunConflictError("Run already settled")
            if row.triggered_from in _TRIGGER_RUN_SOURCES:
                cls._finish_trigger(
                    session, run, result, trigger_delivery_id, terminal, total_tokens, finished_at, elapsed_time
                )
            conversation_id, message_id = "", ""
            if row.type == WorkflowType.CHAT:
                cls._finish_message(session, run, result, terminal, elapsed_time)
                message = session.execute(
                    select(Message.conversation_id, Message.id).where(*run_message_scope(run))
                ).first()
                if message:
                    conversation_id, message_id = message
            trace = route.trace_context if route else None
            if route:
                route.execution_deadline = None
                route.trace_context = None
        from services.workflow.inspector_events import publish_workflow_completed

        publish_workflow_completed(workflow_run_id=run.run_id, status=terminal.value)
        return RunSettlement(
            terminal == WorkflowExecutionStatus.STOPPED, json.loads(trace) if trace else {}, conversation_id, message_id
        )

    @staticmethod
    def expired_attempts(sessions: sessionmaker[Session], limit: int = 100) -> list[tuple[Run, int]]:
        """Enumerate overdue standalone owners across tenants without holding locks during cleanup."""
        with sessions() as session:
            rows = session.execute(
                select(WorkflowRunRoute, WorkflowRun.created_by, WorkflowRun.type)
                .join(
                    WorkflowRun,
                    (WorkflowRun.id == WorkflowRunRoute.workflow_run_id)
                    & (WorkflowRun.tenant_id == WorkflowRunRoute.tenant_id)
                    & (WorkflowRun.app_id == WorkflowRunRoute.app_id)
                    & (WorkflowRun.workflow_id == WorkflowRunRoute.workflow_id)
                    & (WorkflowRun.task_id == WorkflowRunRoute.task_id),
                )
                .where(
                    WorkflowRunRoute.backend == "standalone",
                    WorkflowRunRoute.execution_deadline <= naive_utc_now(),
                    WorkflowRun.status == WorkflowExecutionStatus.RUNNING,
                )
                .order_by(WorkflowRunRoute.execution_deadline)
                .limit(limit)
            )
            return [
                (
                    Run(
                        Revision(route.tenant_id, route.app_id, route.workflow_id, route.generation),
                        route.workflow_run_id,
                        actor,
                        attempt_id=route.attempt_id,
                        evaluation_task_id=route.task_id if not route.attempt_id else "",
                        internal_source="pipeline" if kind == WorkflowType.RAG_PIPELINE else "",
                    ),
                    route.runner_epoch,
                )
                for route, actor, kind in rows
            ]

    @classmethod
    def expire(cls, sessions: sessionmaker[Session], run: Run, epoch: int) -> bool:
        """Never replay external actions after an ambiguous host or runner failure."""
        return (
            cls._settle(
                sessions, run, Result(Terminal.FAILED, "{}", "Runner execution deadline expired"), expired_epoch=epoch
            )
            is not None
        )

    @staticmethod
    def _finish_trigger(
        session: Session,
        run: Run,
        result: Result,
        trigger_delivery_id: str,
        terminal: WorkflowExecutionStatus,
        total_tokens: int,
        finished_at: datetime,
        elapsed_time: float,
    ) -> None:
        trigger_status = (
            WorkflowTriggerStatus.SUCCEEDED
            if terminal in {WorkflowExecutionStatus.SUCCEEDED, WorkflowExecutionStatus.PARTIAL_SUCCEEDED}
            else WorkflowTriggerStatus.FAILED
        )
        log_filter = (
            (WorkflowTriggerLog.id == trigger_delivery_id) & (WorkflowTriggerLog.workflow_run_id == run.run_id)
            if trigger_delivery_id
            else WorkflowTriggerLog.workflow_run_id == run.run_id
        )
        session.execute(
            update(WorkflowTriggerLog)
            .where(
                log_filter,
                WorkflowTriggerLog.tenant_id == run.revision.tenant_id,
                WorkflowTriggerLog.app_id == run.revision.app_id,
                WorkflowTriggerLog.status.in_((WorkflowTriggerStatus.RUNNING, WorkflowTriggerStatus.PAUSED)),
            )
            .values(
                status=trigger_status,
                workflow_run_id=run.run_id,
                outputs=result.outputs,
                error=result.error or None,
                total_tokens=total_tokens,
                finished_at=finished_at,
                elapsed_time=func.coalesce(WorkflowTriggerLog.elapsed_time, 0) + elapsed_time,
            )
        )

    @staticmethod
    def _finish_message(
        session: Session, run: Run, result: Result, terminal: WorkflowExecutionStatus, elapsed_time: float
    ) -> None:
        latency = (
            result.usage.latency
            if (result.usage is not None and result.usage.latency > 0)
            else max(elapsed_time, 0.001)
        )
        msg_values: dict[str, object] = {"provider_response_latency": latency}
        if result.usage is not None:
            msg_values.update(
                message_tokens=result.usage.prompt_tokens,
                answer_tokens=result.usage.completion_tokens,
                total_price=Decimal(result.usage.total_price),
                currency=result.usage.currency,
            )
        if terminal == WorkflowExecutionStatus.FAILED:
            msg_values["status"] = MessageStatus.ERROR
            msg_values["error"] = result.error or "Chatflow execution failed"
        session.execute(update(Message).where(*run_message_scope(run)).values(**msg_values))
