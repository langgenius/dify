"""Standalone Application adapter routed through injected Scheduler and Router ports."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Generator, Mapping
from contextlib import AbstractContextManager, suppress
from typing import Any, cast

import grpc
from dify_app_proto.application.v1 import application_pb2 as pb
from dify_app_proto.routing.v1 import routing_pb2 as routing
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.app.apps.common.workflow_response_converter import WorkflowResponseConverter
from core.db.session_factory import get_session_maker
from core.workflow.human_input_policy import resolve_human_input_pause_reason_inputs
from core.workflow.nodes.human_input.pause_reason import HumanInputRequired, serialize_workflow_pause_reason
from graphon.enums import WorkflowExecutionStatus
from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter
from models.model import Message
from models.workflow import WorkflowRun
from repositories.sqlalchemy_api_workflow_run_repository import DifyAPISQLAlchemyWorkflowRunRepository
from services.app_runtime.events import (
    generate,
    populate_application_event,
    render_events,
    run_state,
)
from services.app_runtime.ports import (
    SHARED_RUNNER_ID,
    Application,
    Router,
    Scheduler,
    StaleRunnerEpochError,
)
from services.workflow_pause_service import load_workflow_pause_snapshot

from .grpc_client import GrpcApplication, runner_application
from .local_router import LocalRouter
from .local_scheduler import LocalScheduler

logger = logging.getLogger(__name__)

_TERMINAL_STATUSES = frozenset(
    {
        WorkflowExecutionStatus.SUCCEEDED,
        WorkflowExecutionStatus.FAILED,
        WorkflowExecutionStatus.STOPPED,
        WorkflowExecutionStatus.PARTIAL_SUCCEEDED,
    }
)


def _scope_from_invoke(request: pb.InvokeRequest) -> routing.RoutingScope:
    return routing.RoutingScope(
        tenant_id=request.actor.tenant_id,
        environment_id=request.actor.environment_id or "default",
        app_id=request.app_id,
        revision_id=request.revision_id,
        generation=request.generation,
    )


def _persisted_status(run: WorkflowRun) -> pb.RunStatusResponse:
    return pb.RunStatusResponse(
        run_id=run.id,
        workflow_id=run.workflow_id,
        task_id=run.task_id or "",
        status=run.status.name,
        state=run_state(run.status),
        outputs_json=(run.outputs or "").encode(),
        error=run.error or "",
    )


def _build_api_pause_enrichment(
    session_maker: sessionmaker[Session],
    *,
    tenant_id: str,
    app_id: str,
    run_id: str,
    task_id: str,
) -> tuple[list[pb.ApplicationEvent], list[dict[str, Any]], dict[str, Any]] | None:
    """Resolve v2 HumanInputRequired event and full reason payloads inside the trusted API host."""
    try:
        repo = DifyAPISQLAlchemyWorkflowRunRepository(session_maker)
        with session_maker() as session:
            record = repo.get_pause_record(session, workspace_id=tenant_id, app_id=app_id, workflow_run_id=run_id)
        if record is None or record.pause is None:
            return None
        snapshot = load_workflow_pause_snapshot(record.pause, session_factory=session_maker, context=None)
        outputs = dict(WorkflowRuntimeTypeConverter().to_json_encodable(snapshot.runtime_state.outputs or {}))
        resolved_reasons = resolve_human_input_pause_reason_inputs(
            snapshot.reasons,
            variable_pool=snapshot.runtime_state.variable_pool,
        )
        reasons = [serialize_workflow_pause_reason(r) for r in resolved_reasons]
        hi_events: list[pb.ApplicationEvent] = []
        now_ms = time.time_ns() // 1_000_000
        for reason in resolved_reasons:
            if not isinstance(reason, HumanInputRequired) or reason.form_version != "2":
                continue
            prepared = snapshot.v2_forms.get(reason.form_id)
            if prepared is None:
                continue
            presentation = WorkflowResponseConverter.human_input_v2_required_data(prepared, node_id=reason.node_id)
            pres_dict = presentation.model_dump(mode="json")
            for payload in reasons:
                if payload.get("form_id") == reason.form_id:
                    payload.update(pres_dict)
            hi_ev = pb.ApplicationEvent(
                run_id=run_id,
                task_id=task_id,
                event_type="human_input_required",
                timestamp_ms=now_ms,
            )
            populate_application_event(hi_ev, "human_input_required", pres_dict)
            hi_events.append(hi_ev)
        return hi_events, reasons, outputs
    except Exception:
        logger.debug("Skipping standalone pause enrichment for run_id=%s", run_id, exc_info=True)
        return None


class RemoteApplication(Application):
    """Managed gRPC Application backed by injected Scheduler and Router ports."""

    def __init__(
        self,
        *,
        scheduler: Scheduler | None = None,
        router: Router | None = None,
        tenant_id: str = "",
        job_wait: float | None = None,
        key: str | Callable[[], str] | None = None,
        session_factory: sessionmaker[Session] | Callable[[], sessionmaker[Session]] | None = None,
        application_factory: Callable[[str, str], AbstractContextManager[GrpcApplication]] | None = None,
    ) -> None:
        self._router: Router = router if router is not None else LocalRouter(session_factory=session_factory)
        self._key = key if key is not None else (lambda: dify_config.INNER_API_KEY or "")
        self._custom_factory = application_factory
        self._scheduler: Scheduler = (
            scheduler
            if scheduler is not None
            else LocalScheduler(
                router=self._router, key=self._key, probe_factory=application_factory or runner_application
            )
        )
        self._tenant_id = tenant_id
        self._job_wait = job_wait
        self._session_factory = session_factory

    def _shared_key(self) -> str:
        return self._key() if callable(self._key) else self._key

    def _sessions(self) -> sessionmaker[Session]:
        factory = self._session_factory
        if factory is None:
            return get_session_maker()
        if hasattr(factory, "begin"):
            return cast(sessionmaker[Session], factory)
        return cast(Callable[[], sessionmaker[Session]], factory)()

    def _load_run(self, app_id: str, run_id: str, *, tenant_id: str) -> WorkflowRun | None:
        effective_tenant = tenant_id or self._tenant_id
        if not effective_tenant or (self._tenant_id and self._tenant_id != effective_tenant):
            return None
        with self._sessions()() as session:
            stmt = select(WorkflowRun).where(
                WorkflowRun.id == run_id, WorkflowRun.app_id == app_id, WorkflowRun.tenant_id == effective_tenant
            )
            return session.scalar(stmt)

    def _load_chat_message(self, run: WorkflowRun) -> Message | None:
        with self._sessions()() as session:
            return session.scalar(
                select(Message)
                .join(WorkflowRun, WorkflowRun.id == Message.workflow_run_id)
                .where(
                    WorkflowRun.tenant_id == run.tenant_id,
                    WorkflowRun.app_id == run.app_id,
                    WorkflowRun.id == run.id,
                    Message.app_id == WorkflowRun.app_id,
                )
                .limit(1)
            )

    def _enrich_paused_invoke_response(self, result: pb.InvokeResponse, request: pb.InvokeRequest) -> pb.InvokeResponse:
        if result.status != "PAUSED" or not any(r.pause_type == "hitl_required" for r in result.pause_reasons):
            return result
        if result.run_id != request.run_id:
            raise ValueError("Unexpected paused run")
        enriched = _build_api_pause_enrichment(
            self._sessions(),
            tenant_id=request.actor.tenant_id,
            app_id=request.app_id,
            run_id=request.run_id,
            task_id=result.task_id,
        )
        if enriched is None:
            return result
        _, reasons, outputs = enriched
        updated = pb.InvokeResponse()
        updated.CopyFrom(result)
        if not updated.outputs_json and outputs:
            updated.outputs_json = json.dumps(outputs, ensure_ascii=False, allow_nan=False).encode()
        if reasons:
            del updated.pause_reasons[:]
            for r_dict in reasons:
                updated.pause_reasons.add(
                    pause_type=str(r_dict.get("type") or r_dict.get("TYPE") or "hitl_required"),
                    node_id=str(r_dict.get("node_id") or ""),
                    expire_at_unix=int(r_dict.get("expiration_time") or 0),
                    payload_json=json.dumps(r_dict, ensure_ascii=False, allow_nan=False).encode(),
                )
        return updated

    def _enrich_stream_events(
        self,
        events: Generator[pb.ApplicationEvent],
        *,
        tenant_id: str,
        app_id: str,
        run_id: str,
        emit_human_input_event: bool = True,
    ) -> Generator[pb.ApplicationEvent]:
        """Enrich a form pause using its first form ID; pass external-only pauses through and close the stream."""
        try:
            for event in events:
                if event.WhichOneof("event") == "workflow_paused" and event.workflow_paused.form_id:
                    if event.run_id != run_id:
                        raise ValueError("Unexpected paused run")
                    enriched = _build_api_pause_enrichment(
                        self._sessions(), tenant_id=tenant_id, app_id=app_id, run_id=run_id, task_id=event.task_id
                    )
                    if enriched is not None:
                        hi_events, reasons, outputs = enriched
                        if emit_human_input_event:
                            for required in hi_events:
                                required.conversation_id = event.conversation_id
                                required.message_id = event.message_id
                                yield required
                        patched = pb.ApplicationEvent()
                        patched.CopyFrom(event)
                        if reasons:
                            patched.workflow_paused.reasons_json = json.dumps(
                                reasons, ensure_ascii=False, allow_nan=False
                            ).encode()
                        if not patched.workflow_paused.outputs_json:
                            patched.workflow_paused.outputs_json = json.dumps(
                                outputs, ensure_ascii=False, allow_nan=False
                            ).encode()
                        yield patched
                        continue
                yield event
        finally:
            events.close()

    def _application_factory(
        self, endpoint: str, key: str, app_id: str = ""
    ) -> AbstractContextManager[GrpcApplication]:
        if self._custom_factory is not None:
            return self._custom_factory(endpoint, key)
        if not app_id or not dify_config.APP_RUNNER_DNS_DISCOVERY:
            return runner_application(endpoint, key)
        return runner_application(endpoint, key, app_id=app_id)

    def invoke(self, request: pb.InvokeRequest) -> pb.InvokeResponse:
        target = self._scheduler.ensure_ready(
            routing.EnsureReadyRequest(
                scope=_scope_from_invoke(request),
                run_id=request.run_id,
                execution_mode=request.execution_mode,
            )
        )
        with self._application_factory(target.endpoint, self._shared_key(), request.app_id) as application:
            response = application.invoke(request)
        return self._enrich_paused_invoke_response(response, request)

    def invoke_stream(self, request: pb.InvokeRequest) -> Generator[pb.ApplicationEvent]:
        target = self._scheduler.ensure_ready(
            routing.EnsureReadyRequest(
                scope=_scope_from_invoke(request),
                run_id=request.run_id,
                execution_mode=request.execution_mode,
            )
        )
        key = self._shared_key()
        wait = self._job_wait
        if wait is not None:
            with self._application_factory(target.endpoint, key, request.app_id) as application:
                admitted = application.start(request)
                if not admitted.accepted or admitted.run_id != request.run_id:
                    raise ValueError("Runner rejected workflow job")
        # Keep existing protobuf-level invoke_stream sequence invariants intact for direct Application callers;
        # emit_human_input_event is enabled on HTTP/SSE rendering via dispatch/replay.

        def stream() -> Generator[pb.ApplicationEvent]:
            with self._application_factory(target.endpoint, key, request.app_id) as application:
                if wait is None:
                    yield from application.invoke_stream(request)
                else:
                    yield from application.observe_job(request, wait)

        return stream()

    def invoke_enriched_stream(self, request: pb.InvokeRequest) -> Generator[pb.ApplicationEvent]:
        """Stream live ApplicationEvents with trusted-API human_input_required enrichment for SSE."""
        return self._enrich_stream_events(
            self.invoke_stream(request), tenant_id=request.actor.tenant_id, app_id=request.app_id, run_id=request.run_id
        )

    def _probe_live_status(self, route: routing.RunRoute, run: WorkflowRun) -> pb.RunStatusResponse | None:
        endpoint = route.target.endpoint
        if not endpoint:
            return None
        try:
            if route.target.runner_epoch and route.target.runner_id != SHARED_RUNNER_ID:
                self._scheduler.check_runner(
                    routing.CheckRunnerRequest(
                        endpoint=endpoint,
                        runner_id=route.target.runner_id,
                        expected_runner_epoch=route.target.runner_epoch,
                    )
                )
            with self._application_factory(endpoint, self._shared_key()) as application:
                live = application.get_run_status(
                    pb.GetRunStatusRequest(app_id=run.app_id, run_id=run.id, tenant_id=run.tenant_id)
                )
        except (StaleRunnerEpochError, RuntimeError, ValueError, grpc.RpcError):
            return None
        if live.workflow_id != run.workflow_id or live.task_id != (run.task_id or ""):
            return None
        if run.status in _TERMINAL_STATUSES and live.status != run.status.name:
            return None
        if live.status == "PAUSED" and run.status != WorkflowExecutionStatus.PAUSED:
            return None
        return live

    def get_run_status(self, request: pb.GetRunStatusRequest) -> pb.RunStatusResponse:
        run = self._load_run(request.app_id, request.run_id, tenant_id=request.tenant_id)
        if run is None:
            raise LookupError("Unknown workflow run")
        return self.get_status_for_run(run)

    def get_status_for_run(self, run: WorkflowRun) -> pb.RunStatusResponse:
        resolved = self._router.resolve_run(
            routing.ResolveRunRequest(tenant_id=run.tenant_id, app_id=run.app_id, run_id=run.id)
        )
        if not resolved.found or resolved.route.backend != routing.BACKEND_KIND_STANDALONE:
            return _persisted_status(run)
        route = resolved.route
        live = self._probe_live_status(route, run)
        if live is not None:
            return live
        refreshed = self._load_run(run.app_id, run.id, tenant_id=run.tenant_id)
        if refreshed is None:
            return _persisted_status(run)
        resolved_again = self._router.resolve_run(
            routing.ResolveRunRequest(tenant_id=refreshed.tenant_id, app_id=refreshed.app_id, run_id=refreshed.id)
        )
        if resolved_again.found and resolved_again.route.backend == routing.BACKEND_KIND_STANDALONE:
            new_route = resolved_again.route
            changed = (
                new_route.target.endpoint != route.target.endpoint
                or new_route.target.runner_epoch != route.target.runner_epoch
                or new_route.task_id != route.task_id
            )
            if changed:
                live = self._probe_live_status(new_route, refreshed)
                if live is not None:
                    return live
        return _persisted_status(refreshed)

    def stop_for_run(self, run: WorkflowRun, *, expected_runner_epoch: int = 0, reason: str = "") -> bool:
        resolved = self._router.resolve_run(
            routing.ResolveRunRequest(
                tenant_id=run.tenant_id, app_id=run.app_id, run_id=run.id, task_id=run.task_id or ""
            )
        )
        if not resolved.found or resolved.route.backend != routing.BACKEND_KIND_STANDALONE:
            return False
        route = resolved.route
        endpoint = route.target.endpoint
        if not endpoint:
            raise LookupError("Missing runner owner")
        persisted_epoch = route.target.runner_epoch
        if expected_runner_epoch and persisted_epoch and expected_runner_epoch != persisted_epoch:
            raise StaleRunnerEpochError("Runner epoch mismatch")
        fence_epoch = expected_runner_epoch or persisted_epoch
        if route.target.runner_id != SHARED_RUNNER_ID:
            checked = self._scheduler.check_runner(
                routing.CheckRunnerRequest(
                    endpoint=endpoint,
                    runner_id=route.target.runner_id,
                    expected_runner_epoch=fence_epoch,
                )
            )
            fence_epoch = checked.runner_epoch
        with self._application_factory(endpoint, self._shared_key()) as application:
            if route.target.runner_id != SHARED_RUNNER_ID:
                status = application.get_run_status(
                    pb.GetRunStatusRequest(app_id=run.app_id, run_id=run.id, tenant_id=run.tenant_id)
                )
                if status.task_id != (run.task_id or "") or status.workflow_id != run.workflow_id:
                    return False
            return application.stop(
                pb.StopRequest(
                    app_id=run.app_id,
                    run_id=run.id,
                    expected_runner_epoch=fence_epoch,
                    expected_task_id=run.task_id or "",
                    reason=reason,
                    tenant_id=run.tenant_id,
                )
            ).accepted

    def stop(self, request: pb.StopRequest) -> pb.StopResponse:
        run = self._load_run(request.app_id, request.run_id, tenant_id=request.tenant_id)
        if run is None:
            raise LookupError("Unknown workflow run")
        accepted = self.stop_for_run(run, expected_runner_epoch=request.expected_runner_epoch, reason=request.reason)
        return pb.StopResponse(accepted=accepted)

    def _synthesize_terminal_or_paused_events(
        self, run: WorkflowRun, status: pb.RunStatusResponse, *, chat: bool
    ) -> Generator[pb.ApplicationEvent]:
        """Synthesize terminal or paused events from persisted DB state when cursor 0 was evicted or resumed."""
        refreshed = self._load_run(run.app_id, run.id, tenant_id=run.tenant_id) or run
        task_id = status.task_id or refreshed.task_id or refreshed.id
        now_ms = time.time_ns() // 1_000_000
        created_unix = int(refreshed.created_at.timestamp()) if refreshed.created_at else now_ms // 1000
        msg = self._load_chat_message(refreshed) if chat else None
        conv_id = status.conversation_id or (msg.conversation_id if msg is not None else "")
        msg_id = status.message_id or (msg.id if msg is not None else "")

        if status.status == "PAUSED" or refreshed.status == WorkflowExecutionStatus.PAUSED:
            enriched = _build_api_pause_enrichment(
                self._sessions(),
                tenant_id=refreshed.tenant_id,
                app_id=refreshed.app_id,
                run_id=refreshed.id,
                task_id=task_id,
            )
            reasons: list[dict[str, Any]] = []
            outputs: dict[str, Any] = {}
            paused_nodes: list[str] = list(status.paused_nodes)
            if enriched is not None:
                hi_events, reasons, outputs = enriched
                yield from hi_events
                if not paused_nodes:
                    paused_nodes = [
                        str(r["node_id"]) for r in reasons if isinstance(r.get("node_id"), str) and r["node_id"]
                    ]
            elif status.pause_reasons:
                reasons = [json.loads(r.payload_json) for r in status.pause_reasons if r.payload_json]
            paused_ev = pb.ApplicationEvent(
                run_id=refreshed.id,
                task_id=task_id,
                event_type="workflow_paused",
                timestamp_ms=now_ms,
                conversation_id=conv_id,
                message_id=msg_id,
                workflow_paused=pb.WorkflowPaused(
                    workflow_run_id=refreshed.id,
                    paused_nodes=paused_nodes,
                    outputs_json=json.dumps(outputs, ensure_ascii=False, allow_nan=False).encode(),
                    reasons_json=json.dumps(reasons, ensure_ascii=False, allow_nan=False).encode(),
                    status="paused",
                    created_at=created_unix,
                    elapsed_time=float(refreshed.elapsed_time or 0.0),
                    total_tokens=int(refreshed.total_tokens or 0),
                    total_steps=int(refreshed.total_steps or 0),
                ),
            )
            yield paused_ev
            return

        answer = status.accumulated_answer or (msg.answer if msg is not None else "")
        if chat and msg_id and answer:
            yield pb.ApplicationEvent(
                run_id=refreshed.id,
                task_id=task_id,
                event_type="message_replace",
                timestamp_ms=now_ms,
                conversation_id=conv_id,
                message_id=msg_id,
                created_at=created_unix,
                message_replace=pb.MessageEvent(id=msg_id, answer=answer, reason=""),
            )

        status_str = (
            refreshed.status.value
            if refreshed.status in _TERMINAL_STATUSES
            else status.status.lower().replace("_", "-")
        )
        raw_outputs = refreshed.outputs.encode() if refreshed.outputs else (status.outputs_json or b"")
        finished_unix = (
            int(refreshed.finished_at.timestamp()) if refreshed.finished_at else max(created_unix, now_ms // 1000)
        )
        end = pb.WorkflowFinished(
            id=refreshed.id,
            workflow_id=refreshed.workflow_id,
            status=status_str,
            outputs_json=raw_outputs,
            elapsed_time=float(refreshed.elapsed_time or 0.0),
            total_tokens=int(refreshed.total_tokens or 0),
            total_steps=int(refreshed.total_steps or 0),
            exceptions_count=int(refreshed.exceptions_count or 0),
            created_at=created_unix,
            finished_at=finished_unix,
        )
        err_text = refreshed.error or status.error
        if err_text:
            end.error = err_text
        fin_ev = pb.ApplicationEvent(
            run_id=refreshed.id,
            task_id=task_id,
            event_type="workflow_finished",
            timestamp_ms=now_ms,
            conversation_id=conv_id,
            message_id=msg_id,
            workflow_finished=end,
        )
        if not raw_outputs:
            fin_ev.null_fields.append("outputs")
        yield fin_ev

        if chat and msg_id and status_str in {"succeeded", "partial-succeeded", "stopped"}:
            meta_bytes = msg.message_metadata.encode() if msg is not None and msg.message_metadata else b"{}"
            yield pb.ApplicationEvent(
                run_id=refreshed.id,
                task_id=task_id,
                event_type="message_end",
                timestamp_ms=now_ms,
                conversation_id=conv_id,
                message_id=msg_id,
                created_at=created_unix,
                message_end=pb.MessageEvent(id=msg_id, metadata_json=meta_bytes),
            )

    def attach_for_run(
        self, run: WorkflowRun, *, after_seq: int | None = 0, chat: bool = False, snapshot_seq: int = 0
    ) -> Generator[pb.ApplicationEvent]:
        """Automatic recovery starts after the admitted snapshot; explicit cursors retain strict gRPC semantics."""
        resolved = self._router.resolve_run(
            routing.ResolveRunRequest(
                tenant_id=run.tenant_id, app_id=run.app_id, run_id=run.id, task_id=run.task_id or ""
            )
        )
        if not resolved.found or resolved.route.backend != routing.BACKEND_KIND_STANDALONE:
            raise LookupError("Unknown standalone workflow run")
        route = resolved.route
        if after_seq is None and run.status in _TERMINAL_STATUSES:
            return self._synthesize_terminal_or_paused_events(run, _persisted_status(run), chat=chat)
        endpoint = route.target.endpoint
        if not endpoint:
            raise LookupError("Missing runner owner")
        if after_seq is not None:
            if route.target.runner_epoch and route.target.runner_id != SHARED_RUNNER_ID:
                self._scheduler.check_runner(
                    routing.CheckRunnerRequest(
                        endpoint=endpoint,
                        runner_id=route.target.runner_id,
                        expected_runner_epoch=route.target.runner_epoch,
                    )
                )
            key = self._shared_key()

            def explicit_stream() -> Generator[pb.ApplicationEvent]:
                with self._application_factory(endpoint, key) as application:
                    if route.target.runner_id != SHARED_RUNNER_ID:
                        status = application.get_run_status(
                            pb.GetRunStatusRequest(app_id=run.app_id, run_id=run.id, tenant_id=run.tenant_id)
                        )
                        if status.task_id != (run.task_id or "") or status.workflow_id != run.workflow_id:
                            raise ValueError("Runner attempt mismatch")
                    yield from application.attach_event_stream(
                        pb.AttachStreamRequest(
                            app_id=run.app_id,
                            run_id=run.id,
                            after_seq=after_seq,
                            tenant_id=run.tenant_id,
                            expected_task_id=run.task_id or "",
                        )
                    )

            return explicit_stream()

        key = self._shared_key()

        def auto_stream() -> Generator[pb.ApplicationEvent]:
            try:
                if route.target.runner_epoch and route.target.runner_id != SHARED_RUNNER_ID:
                    self._scheduler.check_runner(
                        routing.CheckRunnerRequest(
                            endpoint=endpoint,
                            runner_id=route.target.runner_id,
                            expected_runner_epoch=route.target.runner_epoch,
                        )
                    )
                with self._application_factory(endpoint, key) as application:
                    if route.target.runner_id != SHARED_RUNNER_ID:
                        status = application.get_run_status(
                            pb.GetRunStatusRequest(app_id=run.app_id, run_id=run.id, tenant_id=run.tenant_id)
                        )
                        if status.task_id != (run.task_id or "") or status.workflow_id != run.workflow_id:
                            raise ValueError("Runner attempt mismatch")
                    try:
                        yield from application.attach_event_stream(
                            pb.AttachStreamRequest(
                                app_id=run.app_id,
                                run_id=run.id,
                                after_seq=snapshot_seq,
                                tenant_id=run.tenant_id,
                                expected_task_id=run.task_id or "",
                            )
                        )
                        return
                    except grpc.RpcError as exc:
                        if exc.code() != grpc.StatusCode.OUT_OF_RANGE:
                            raise
                        refreshed = application.get_run_status(
                            pb.GetRunStatusRequest(app_id=run.app_id, run_id=run.id, tenant_id=run.tenant_id)
                        )
                        if refreshed.status != "RUNNING":
                            yield from self._synthesize_terminal_or_paused_events(run, refreshed, chat=chat)
                            return
                        if chat and refreshed.message_id and refreshed.accumulated_answer:
                            now_s = int(time.time())
                            yield pb.ApplicationEvent(
                                run_id=run.id,
                                task_id=refreshed.task_id,
                                event_type="message_replace",
                                timestamp_ms=now_s * 1000,
                                conversation_id=refreshed.conversation_id,
                                message_id=refreshed.message_id,
                                created_at=now_s,
                                message_replace=pb.MessageEvent(
                                    id=refreshed.message_id,
                                    answer=refreshed.accumulated_answer,
                                    reason="",
                                ),
                            )
                        yield from application.attach_event_stream(
                            pb.AttachStreamRequest(
                                app_id=run.app_id,
                                run_id=run.id,
                                after_seq=refreshed.last_seq,
                                expected_task_id=run.task_id or "",
                                tenant_id=run.tenant_id,
                            )
                        )
                        return
            except (StaleRunnerEpochError, ValueError, grpc.RpcError) as exc:
                # Reconcile if the run already settled or rotated to another attempt/runner.
                reconciled = self.get_status_for_run(run)
                if reconciled.status != "RUNNING":
                    yield from self._synthesize_terminal_or_paused_events(run, reconciled, chat=chat)
                    return
                # Check if attempt/endpoint rotated (e.g. concurrent resume) and attach from its cursor.
                refreshed_run = self._load_run(run.app_id, run.id, tenant_id=run.tenant_id)
                if refreshed_run is not None and refreshed_run.task_id != run.task_id:
                    with suppress(Exception):
                        yield from self.attach_for_run(refreshed_run, after_seq=None, chat=chat)
                        return
                raise exc

        return auto_stream()

    def attach_event_stream(self, request: pb.AttachStreamRequest) -> Generator[pb.ApplicationEvent]:
        run = self._load_run(request.app_id, request.run_id, tenant_id=request.tenant_id)
        if run is None:
            raise LookupError("Unknown workflow run")
        return self.attach_for_run(run, after_seq=request.after_seq)

    def resume_run(self, request: pb.ResumeRunRequest) -> Generator[pb.ApplicationEvent]:
        resolved = self._router.resolve_resume(
            routing.ResolveResumeRequest(
                scope=routing.RoutingScope(
                    tenant_id=request.actor.tenant_id,
                    environment_id=request.actor.environment_id or "default",
                    app_id=request.app_id,
                    revision_id=request.revision_id,
                    generation=request.generation,
                ),
                run_id=request.run_id,
                pause_id=request.pause_id,
            )
        )
        if not resolved.found or resolved.route.backend != routing.BACKEND_KIND_STANDALONE:
            raise LookupError("Unknown standalone workflow pause")
        endpoint = resolved.route.target.endpoint
        if not endpoint:
            raise ValueError("Missing APP_RUNNER_RESUME_ENDPOINT")
        if resolved.route.target.runner_id != SHARED_RUNNER_ID:
            self._scheduler.check_runner(routing.CheckRunnerRequest(endpoint=endpoint))
        key = self._shared_key()

        def stream() -> Generator[pb.ApplicationEvent]:
            with self._application_factory(endpoint, key, request.app_id) as application:
                yield from application.resume_run(request)

        return stream()


def _wrap_stream_with_tts(
    events: Generator[pb.ApplicationEvent],
    *,
    tenant_id: str,
    chat: bool,
    tts_config: Mapping[str, Any],
) -> Generator[pb.ApplicationEvent]:
    """Stream host-synthesized TTS audio frames alongside standalone ApplicationEvents when autoPlay is enabled."""
    from core.app.entities.app_invoke_entities import get_credit_usage_app_type
    from core.app.entities.queue_entities import QueueTextChunkEvent, WorkflowQueueMessage
    from core.base.tts import AppGeneratorTTSPublisher
    from models.model import AppMode

    app_mode = AppMode.ADVANCED_CHAT if chat else AppMode.WORKFLOW
    publisher = AppGeneratorTTSPublisher(
        tenant_id,
        str(tts_config.get("voice") or ""),
        tts_config.get("language"),
        get_credit_usage_app_type(app_mode),
    )
    run_id = ""
    task_id = ""
    conv_id = ""
    msg_id = ""
    created_at: int | None = None

    def _make_audio_event(event_type: str, audio_text: str, audio_type: str | None = None) -> pb.ApplicationEvent:
        ev = pb.ApplicationEvent(
            run_id=run_id,
            task_id=task_id,
            conversation_id=conv_id,
            message_id=msg_id,
            event_type=event_type,
            timestamp_ms=time.time_ns() // 1_000_000,
        )
        if created_at is not None:
            ev.created_at = created_at
        if event_type == "tts_message":
            ev.tts_message.audio = audio_text
            if audio_type:
                ev.tts_message.audio_type = audio_type
        else:
            ev.tts_message_end.audio = ""
        return ev

    def _drain_available_audio() -> Generator[pb.ApplicationEvent]:
        while True:
            trunk = publisher.check_and_get_audio()
            if trunk is None or trunk.status in {"finish", "error"}:
                return
            if trunk.status == "responding":
                raw = trunk.audio.decode("utf-8") if isinstance(trunk.audio, bytes) else str(trunk.audio)
                yield _make_audio_event("tts_message", raw, trunk.audio_type)

    try:
        for event in events:
            if event.run_id:
                run_id = event.run_id
            if event.task_id:
                task_id = event.task_id
            if event.conversation_id:
                conv_id = event.conversation_id
            if event.message_id:
                msg_id = event.message_id
            if event.HasField("created_at"):
                created_at = event.created_at
            yield from _drain_available_audio()
            variant = event.WhichOneof("event")
            if variant == "error":
                publisher.cancel()
                yield _make_audio_event("tts_message_end", "")
                yield event
                return
            if chat and variant == "message" and event.message.answer:
                publisher.publish(
                    WorkflowQueueMessage(
                        task_id=task_id,
                        app_mode=app_mode,
                        event=QueueTextChunkEvent(text=event.message.answer),
                    )
                )
            elif not chat and variant == "text_chunk" and event.text_chunk.text:
                publisher.publish(
                    WorkflowQueueMessage(
                        task_id=task_id,
                        app_mode=app_mode,
                        event=QueueTextChunkEvent(text=event.text_chunk.text),
                    )
                )
            elif not chat and variant == "node_finished" and event.node_finished.outputs_json:
                with suppress(Exception):
                    node_out = json.loads(event.node_finished.outputs_json)
                    if isinstance(node_out, dict) and isinstance(node_out.get("output"), str) and node_out["output"]:
                        publisher.publish(
                            WorkflowQueueMessage(
                                task_id=task_id,
                                app_mode=app_mode,
                                event=QueueTextChunkEvent(text=node_out["output"]),
                            )
                        )
            yield event

        publisher.publish(None)
        while True:
            trunk = publisher.check_and_get_audio(block=True)
            if trunk is None:
                break
            if trunk.status == "responding":
                raw = trunk.audio.decode("utf-8") if isinstance(trunk.audio, bytes) else str(trunk.audio)
                yield _make_audio_event("tts_message", raw, trunk.audio_type)
                continue
            yield _make_audio_event("tts_message_end", "")
            if trunk.status == "error" and trunk.error is not None:
                err_ev = pb.ApplicationEvent(
                    run_id=run_id,
                    task_id=task_id,
                    conversation_id=conv_id,
                    message_id=msg_id,
                    event_type="error",
                    timestamp_ms=time.time_ns() // 1_000_000,
                )
                err_ev.error.message = str(trunk.error)
                err_ev.error.status = 400
                err_ev.error.code = "tts_invoke_error"
                yield err_ev
            return
    finally:
        publisher.cancel()
        events.close()


def dispatch_application(
    application: Application,
    request: pb.InvokeRequest,
    *,
    streaming: bool,
    chat: bool = False,
    features_dict: Mapping[str, Any] | None = None,
) -> dict[str, Any] | Generator[dict[str, Any] | str]:
    """Render one Application invocation with visibility filtering."""
    if streaming and isinstance(application, RemoteApplication):
        event_stream = application.invoke_enriched_stream(request)
        tts_cfg = (features_dict or {}).get("text_to_speech")
        if isinstance(tts_cfg, Mapping) and tts_cfg.get("enabled") and tts_cfg.get("autoPlay") == "enabled":
            event_stream = _wrap_stream_with_tts(
                event_stream,
                tenant_id=request.actor.tenant_id,
                chat=chat,
                tts_config=tts_cfg,
            )
        return render_events(
            event_stream,
            chat=chat,
            detail=bool(request.detail_view),
        )
    return generate(application, request, streaming=streaming, chat=chat)


def dispatch_remote(
    request: pb.InvokeRequest,
    *,
    streaming: bool,
    chat: bool = False,
    features_dict: Mapping[str, Any] | None = None,
    scheduler: Scheduler | None = None,
    router: Router | None = None,
    job_wait: float | None = None,
) -> dict[str, Any] | Generator[dict[str, Any] | str]:
    """Dispatch a backend-selected standalone request through the unified Application boundary."""
    application = RemoteApplication(
        scheduler=scheduler, router=router, tenant_id=request.actor.tenant_id, job_wait=job_wait
    )
    return dispatch_application(
        application,
        request,
        streaming=streaming,
        chat=chat,
        features_dict=features_dict,
    )


def get_run_status(
    run: WorkflowRun,
    *,
    scheduler: Scheduler | None = None,
    router: Router | None = None,
    session_factory: sessionmaker[Session] | Callable[[], sessionmaker[Session]] | None = None,
) -> pb.RunStatusResponse:
    application = RemoteApplication(
        scheduler=scheduler, router=router, tenant_id=run.tenant_id, session_factory=session_factory
    )
    return application.get_status_for_run(run)


def stop_remote(
    run: WorkflowRun,
    *,
    expected_runner_epoch: int = 0,
    scheduler: Scheduler | None = None,
    router: Router | None = None,
    session_factory: sessionmaker[Session] | Callable[[], sessionmaker[Session]] | None = None,
) -> bool:
    application = RemoteApplication(
        scheduler=scheduler, router=router, tenant_id=run.tenant_id, session_factory=session_factory
    )
    return application.stop_for_run(run, expected_runner_epoch=expected_runner_epoch)


def replay_remote(
    run: WorkflowRun,
    *,
    after_seq: int | None = 0,
    snapshot_seq: int = 0,
    chat: bool = False,
    detail: bool = True,
    scheduler: Scheduler | None = None,
    router: Router | None = None,
    session_factory: sessionmaker[Session] | Callable[[], sessionmaker[Session]] | None = None,
) -> Generator[dict[str, Any] | str]:
    application = RemoteApplication(
        scheduler=scheduler, router=router, tenant_id=run.tenant_id, session_factory=session_factory
    )
    events = application._enrich_stream_events(
        application.attach_for_run(run, after_seq=after_seq, chat=chat, snapshot_seq=snapshot_seq),
        tenant_id=run.tenant_id,
        app_id=run.app_id,
        run_id=run.id,
        emit_human_input_event=True,
    )
    return render_events(events, chat=chat, detail=detail)
