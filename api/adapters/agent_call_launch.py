"""Prepare private Agent Call capabilities from actual API runtime contexts."""

from __future__ import annotations

import hmac
import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Protocol
from uuid import UUID

from dify_agent.layers.execution_context import ApplicationTracingContext
from dify_agent.protocol import RunLayerSpec
from dify_agent.protocol.snapshot import SessionSnapshot
from pydantic import BaseModel, Field, JsonValue

from adapters.agent_call_parent import parent_call_config_from_soul
from adapters.agent_call_parent_runtime import AgentCallParentRuntime
from adapters.agent_call_temporary_plan import seal_temporary_configuration
from adapters.agent_call_tracing import AgentCallTracing
from libs.datetime_utils import naive_utc_now
from models.agent_config_entities import AgentSoulConfig
from repositories.agent_calls.runtime_registration import (
    AgentCallRuntimeRegistration,
    agent_app_call_root_id,
    agent_call_launch_id,
)
from services.agent.prompt_mentions import MentionKind, MentionResolver, PromptMention, agent_mention_ids
from services.agent_call_targets.contracts import CallAgentCard, TargetState
from services.agent_call_targets.service import RuntimeTargetResolver
from services.agent_calls.contracts import (
    CallNotFoundError,
    DispatchPermit,
    IdempotencyConflictError,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PrincipalKind,
    Target,
    TargetKind,
    TemporaryCallConfiguration,
)
from services.agent_calls.logs import AgentCallLogs, AgentCallThinking
from services.agent_calls.ports import ParentCallConfigReader
from services.agent_calls.service import AgentCallService

if TYPE_CHECKING:
    from core.app.apps.agent_app.runtime_request_builder import AgentAppRuntimeBuildContext
    from core.workflow.nodes.agent_v2.runtime_request_builder import WorkflowAgentRuntimeBuildContext

logger = logging.getLogger(__name__)
AGENT_CALL_LAYER = "agent_call"


class _DeliveryReceipt(BaseModel):
    call_id: str
    delivery_token: str = Field(repr=False)


class _DeliveryCheckpoint(BaseModel):
    run_id: str | None = None
    receipts: list[_DeliveryReceipt] = Field(default_factory=list)


@dataclass(frozen=True, slots=True)
class AgentCallLaunch:
    """Private config plus the exact API-owned Parent and model-visible aliases."""

    scope: ParentScope
    calls: AgentCallService = field(repr=False)
    layer: RunLayerSpec = field(repr=False)
    names: dict[str, str] = field(repr=False)
    logs: AgentCallLogs | None = field(default=None, repr=False)
    tracing: AgentCallTracing | None = field(default=None, repr=False)

    def bind_tracing(self, context: ApplicationTracingContext | None) -> None:
        """Retain the admitted Parent's final tracing decision before Native execution."""
        if self.tracing is not None:
            self.tracing.bind_parent(self.scope, context)

    def thinking(self) -> AgentCallThinking | None:
        """Create an isolated live observer for the actual Parent scope."""
        return AgentCallThinking(self.logs, self.scope) if self.logs is not None else None

    def mention_resolver(self, fallback: MentionResolver) -> MentionResolver:
        """Resolve an Agent mention by stored identity and current authorized Card."""

        def resolve(mention: PromptMention) -> str | None:
            if mention.kind != MentionKind.AGENT:
                return fallback(mention)
            ids = agent_mention_ids(mention.raw)
            target_id = ids[0] if ids else ""
            if target_id not in self.names:
                return "[Unavailable Call Agent]"
            return f"{self.names[target_id]} (call_agent selector={target_id})"

        return resolve

    def acknowledge(self, native_run_id: str, snapshot: SessionSnapshot | None) -> None:
        """Confirm model delivery after the caller durably saves this run's session state."""
        _acknowledge(self.calls, self.scope, native_run_id, snapshot)

    def close(self) -> None:
        """End delivery to the Parent while retaining known Call history."""
        _close(self.calls, self.scope)


class _RegisterParent(Protocol):
    def __call__(self, *, deadline_at: datetime) -> ParentScope: ...


def _candidate_names(cards: dict[Target, CallAgentCard]) -> dict[str, str]:
    """Label only usable Cards, in stable target order, without changing the selector IDs.

    Unique workspace names are reserved before generating aliases. Hidden
    targets never participate, even when their names would otherwise collide.
    """
    counts = Counter(card.name.strip().casefold() for card in cards.values())
    reserved = set(counts)
    names: dict[str, str] = {}
    for target, card in cards.items():
        name = card.name
        if counts[name.strip().casefold()] > 1:
            # Use the tail because time-ordered UUIDs often share a prefix.
            suffix = f"{target.kind.value} {target.id[-8:]}"
            name = f"{card.name} ({suffix})"
            ordinal = 2
            while name.strip().casefold() in reserved:
                name = f"{card.name} ({suffix} #{ordinal})"
                ordinal += 1
            reserved.add(name.strip().casefold())
        names[target.id] = name
    return names


class AgentCallLaunchGateway:
    """Make private launch capabilities, resolve current model Cards and settle consumption."""

    def __init__(
        self,
        *,
        calls: AgentCallService,
        parents: AgentCallParentRuntime,
        configurations: ParentCallConfigReader,
        registrations: AgentCallRuntimeRegistration,
        targets: RuntimeTargetResolver,
        secret: str,
        app_timeout: float,
        workflow_timeout: float,
        logs: AgentCallLogs | None = None,
        tracing: AgentCallTracing | None = None,
    ) -> None:
        self._calls = calls
        self._parents = parents
        self._configurations = configurations
        self._registrations = registrations
        self._targets = targets
        self._secret = secret.encode()
        self._app_timeout = app_timeout
        self._workflow_timeout = workflow_timeout
        self._logs = logs
        self._tracing = tracing

    def agent_app(
        self,
        context: AgentAppRuntimeBuildContext,
        *,
        granted_upload_ids: frozenset[str],
        temporary_configuration: TemporaryCallConfiguration | None = None,
    ) -> AgentCallLaunch | None:
        """Use the actual server-owned conversation turn as the stable launch namespace."""
        if not self._secret or not (context.agent_soul.call_agents or context.agent_soul.allow_temporary_agents):
            return None
        launch_id = agent_app_call_root_id(context.dify_context.app_id, context.idempotency_key)
        register = partial(
            self._parents.register_agent_app,
            context,
            backend_run_id=launch_id,
            granted_upload_ids=granted_upload_ids,
            temporary_configuration=seal_temporary_configuration(
                temporary_configuration,
                secret=self._secret,
                tenant_id=context.dify_context.tenant_id,
                source_run_id=launch_id,
            ),
        )
        return self._prepare(launch_id, register, self._app_timeout)

    def workflow(
        self,
        context: WorkflowAgentRuntimeBuildContext,
        *,
        soul: AgentSoulConfig,
        granted_upload_ids: frozenset[str],
        temporary_configuration: TemporaryCallConfiguration | None = None,
    ) -> AgentCallLaunch | None:
        """Give every actual Workflow Agent attempt (including single-step debug) a separate call owner."""
        if not self._secret:
            return None
        if not (soul.call_agents or soul.allow_temporary_agents):
            return None
        launch_id = (
            agent_call_launch_id("workflow", context.workflow_run_id, context.node_execution_id, str(context.attempt))
            if context.workflow_run_id is not None
            else agent_call_launch_id("workflow-node", context.node_execution_id, str(context.attempt))
        )
        started_at = (
            self._registrations.workflow_started_at(
                tenant_id=context.dify_context.tenant_id,
                app_id=context.dify_context.app_id,
                workflow_run_id=context.workflow_run_id,
            )
            if context.workflow_run_id is not None
            else None
        )
        # HITL-resumed workflows can legitimately resume past WORKFLOW_MAX_EXECUTION_TIME;
        # fall back to a fresh bounded window instead of hard-crashing on an expired created_at.
        if started_at is not None and started_at + timedelta(seconds=self._workflow_timeout) <= naive_utc_now():
            started_at = None
        return self._prepare(
            launch_id,
            partial(
                self._parents.register_workflow,
                context,
                backend_run_id=launch_id,
                granted_upload_ids=granted_upload_ids,
                temporary_configuration=seal_temporary_configuration(
                    temporary_configuration,
                    secret=self._secret,
                    tenant_id=context.dify_context.tenant_id,
                    source_run_id=launch_id,
                ),
            ),
            self._workflow_timeout,
            started_at=started_at,
        )

    def child(
        self,
        scope: ParentScope,
        permit: DispatchPermit,
        *,
        app_id: str,
        soul: AgentSoulConfig,
        granted_upload_ids: frozenset[str],
        deadline_at: datetime,
        temporary_configuration: TemporaryCallConfiguration | None = None,
    ) -> AgentCallLaunch | None:
        """Use only the child's own published configuration and inherit the owning Call's root."""
        if (
            not self._secret
            or permit.target.kind != TargetKind.DIFY
            or permit.context_id is None
            or not (soul.call_agents or soul.allow_temporary_agents)
        ):
            return None
        child_scope = ParentScope(
            tenant_id=scope.tenant_id,
            app_id=app_id,
            root_run_id=scope.root_run_id,
            parent_run_id=permit.call_id,
            parent_agent_id=permit.target.id,
            principal_kind=scope.principal_kind,
            principal_id=scope.principal_id,
            surface=ParentSurface.AGENT_APP,
            conversation_id=permit.context_id,
            parent_call_id=permit.call_id,
        )
        config = parent_call_config_from_soul(
            configuration_id=permit.snapshot_id,
            soul=soul,
            granted_upload_ids=granted_upload_ids,
            temporary_configuration=seal_temporary_configuration(
                temporary_configuration,
                secret=self._secret,
                tenant_id=scope.tenant_id,
                source_run_id=permit.call_id,
            ),
        )
        self._calls.register_parent(
            ParentRegistration(child_scope, deadline_at, config=config, dispatch_token=permit.dispatch_token)
        )
        return self._build_launch(child_scope)

    def close_app_task(
        self,
        *,
        tenant_id: str,
        app_id: str,
        task_id: str,
        principal_kind: PrincipalKind,
        principal_id: str,
    ) -> None:
        """End the exact task only after authorization by the normal App stop entrypoint."""
        try:
            self._calls.close_app_task(
                tenant_id=tenant_id,
                app_id=app_id,
                task_id=task_id,
                principal_kind=principal_kind,
                principal_id=principal_id,
            )
        except Exception:
            logger.exception("Could not close Agent Calls for App task %s", task_id)

    def close_workflow_run(self, *, tenant_id: str, app_id: str, workflow_run_id: str) -> None:
        """End one internally verified Workflow's descendants before releasing run resources."""
        try:
            self._calls.close_workflow_run(tenant_id=tenant_id, app_id=app_id, workflow_run_id=workflow_run_id)
        except Exception:
            logger.exception("Could not close Agent Calls for Workflow %s", workflow_run_id)

    def settle_child(self, call_id: str, native_run_id: str, snapshot: SessionSnapshot | None) -> None:
        """Settle the actual nested Parent only after its child session is durable."""
        scope = self._registrations.get_child_parent(call_id, native_run_id)
        if scope is not None:
            _acknowledge(self._calls, scope, native_run_id, snapshot)
            _close(self._calls, scope)

    def _prepare(
        self, launch_id: str, register: _RegisterParent, timeout: float, *, started_at: datetime | None = None
    ) -> AgentCallLaunch:
        """Use the original deadline for exact request replays and expose only usable Cards."""
        deadline = self._registrations.find_deadline(launch_id) or (started_at or naive_utc_now()) + timedelta(
            seconds=timeout
        )
        try:
            scope = register(deadline_at=deadline)
        except IdempotencyConflictError:
            existing_deadline = self._registrations.find_deadline(launch_id)
            if existing_deadline is None or existing_deadline == deadline:
                raise
            scope = register(deadline_at=existing_deadline)
        return self._build_launch(scope)

    def _build_launch(self, scope: ParentScope) -> AgentCallLaunch:
        """Expose Cards authorized for this exact configuration and actor."""
        config = self._configurations.get_parent_config(scope)
        if config is None:
            raise CallNotFoundError("parent_unavailable")
        cards: dict[Target, CallAgentCard] = {}
        for target in sorted(config.configured_targets, key=lambda item: (item.kind.value, item.id)):
            found = self._targets.resolve(scope, target, configured_targets=config.configured_targets)
            card = found.card
            if found.state == TargetState.AVAILABLE and card is not None:
                cards[target] = card
        names = _candidate_names(cards)
        candidates: list[JsonValue] = []
        for target, card in cards.items():
            candidates.append(
                {
                    "target_id": target.id,
                    "target_kind": target.kind.value,
                    "name": names[target.id],
                    "description": card.description,
                    "version_id": card.version_id,
                    "input_modes": list(card.input_modes),
                    "output_modes": list(card.output_modes),
                    "inputs": [
                        {"name": item.name, "type": item.type, "required": item.required, "label": item.label}
                        for item in card.inputs
                    ],
                    "skills": [
                        {
                            "id": skill.id,
                            "name": skill.name,
                            "description": skill.description,
                            "examples": list(skill.examples),
                            "input_modes": list(skill.input_modes),
                            "output_modes": list(skill.output_modes),
                        }
                        for skill in card.skills
                    ],
                }
            )
        return AgentCallLaunch(
            scope,
            self._calls,
            RunLayerSpec(
                name=AGENT_CALL_LAYER,
                config={
                    "capability": self._sign(scope.parent_run_id),
                    "candidates": candidates,
                    "allow_temporary": config.allow_temporary,
                },
            ),
            names,
            self._logs,
            self._tracing,
        )

    def open(self, capability: str, run_id: str) -> ParentScope:
        """Verify the private capability and bind it to the authenticated native runner."""
        try:
            launch_id, _, _ = capability.partition(".")
            if not self._secret or str(UUID(launch_id)) != launch_id:
                raise ValueError
            if not hmac.compare_digest(self._sign(launch_id), capability):
                raise ValueError
            native_run_id = str(UUID(run_id))
        except (ValueError, TypeError) as exc:
            raise CallNotFoundError("parent_unavailable") from exc
        return self._registrations.bind_native_run(launch_id, native_run_id)

    def _sign(self, launch_id: str) -> str:
        """Scope signatures exclusively to the internal Agent Call runtime."""
        signature = hmac.digest(self._secret, f"agent-call-launch-v1:{launch_id}".encode(), "sha256").hex()
        return f"{launch_id}.{signature}"


def _acknowledge(
    calls: AgentCallService, scope: ParentScope, native_run_id: str, snapshot: SessionSnapshot | None
) -> None:
    try:
        checkpoint = _DeliveryCheckpoint.model_validate(
            snapshot.layers.get(AGENT_CALL_LAYER, {}) if snapshot is not None else {}
        )
        if checkpoint.run_id == native_run_id:
            for receipt in checkpoint.receipts:
                calls.ack_result(scope, receipt.call_id, receipt.delivery_token, f"native-session:{native_run_id}")
    except Exception:
        logger.warning("Could not acknowledge Agent Call delivery for parent %s", scope.parent_run_id)


def _close(calls: AgentCallService, scope: ParentScope) -> None:
    try:
        calls.close_parent(scope)
    except Exception:
        logger.exception("Could not close Agent Call parent %s", scope.parent_run_id)
