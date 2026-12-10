"""Runtime adapters for raw AppRunner events and idempotent Built-in scheduling."""

import base64
import logging
from collections.abc import Callable, Sequence
from typing import Protocol

from pydantic import TypeAdapter
from werkzeug.wrappers import Request

from enums import QuotaType
from models.enums import AppTriggerStatus
from services.async_workflow_service import WorkflowQueuePublisher
from services.enterprise.app_deploy_suspension import ensure_built_in_not_suspended
from services.enterprise.base import EnterpriseRequest
from services.errors.app import AppDeploymentSuspendedError, AppDeploymentSuspensionCheckError, QuotaExceededError
from services.errors.enterprise import EnterpriseServiceError
from services.quota_service import QuotaCharge, unlimited
from services.trigger.webhook_broadcast_service import (
    TerminalWebhookDeliveryError,
    WebhookDeliveryRecord,
    WebhookEnvelope,
    WebhookTarget,
    WebhookTargets,
)
from services.trigger.webhook_service import (
    WebhookContext,
    WebhookFiles,
    WebhookNotFoundError,
    WebhookService,
    build_webhook_workflow_inputs,
)
from services.workflow.entities import TriggerActor, TriggerData, WebhookTriggerData

logger = logging.getLogger(__name__)


class WebhookExecutionLogs(Protocol):
    def get_webhook_log_queue(self, delivery: WebhookDeliveryRecord) -> str | None: ...

    def mark_queued(self, *, tenant_id: str, app_id: str, log_id: str, task_id: str) -> None: ...

    def create_webhook_pending(
        self, *, delivery: WebhookDeliveryRecord, actor: TriggerActor, trigger_data: TriggerData, queue: str
    ) -> bool: ...


def discover_webhook_targets(context: WebhookContext) -> Sequence[WebhookTarget]:
    """Discover enabled admitted deployments once; errors prevent receipt acknowledgement."""
    response = EnterpriseRequest.send_request(
        "POST",
        "/app-deploy/triggers/webhook/targets",
        json={"tenant_id": context.tenant_id, "app_id": context.app_id, "node_id": context.node_id},
        timeout=30.0,
        raise_for_status=True,
    )
    return WebhookTargets.model_validate(response).data


def admit_builtin_webhook(context: WebhookContext) -> bool:
    """Fail closed for Built-in only; suspension failures never gate sibling targets."""
    try:
        ensure_built_in_not_suspended(tenant_id=context.tenant_id, app_id=context.app_id)
    except (AppDeploymentSuspendedError, AppDeploymentSuspensionCheckError):
        logger.info("Built-in webhook not admitted: tenant=%s app=%s", context.tenant_id, context.app_id)
        return False
    return True


def wake_webhook_delivery(delivery_id: str) -> None:
    """Publish a delivery identity only; persisted state remains the source of truth."""
    from tasks.app_deploy_trigger_tasks import deliver_webhook_target

    deliver_webhook_target.delay(delivery_id)


class WebhookBroadcastGateway:
    def __init__(
        self,
        *,
        files: WebhookFiles,
        webhooks: WebhookService,
        logs: WebhookExecutionLogs,
        queues: WorkflowQueuePublisher,
        query: Callable[[str], WebhookContext],
        reserve_quota: Callable[[QuotaType, str], QuotaCharge],
        mark_rate_limited: Callable[[str], None],
    ) -> None:
        self._files = files
        self._webhooks = webhooks
        self._logs = logs
        self._queues = queues
        self._query = query
        self._reserve_quota = reserve_quota
        self._mark_rate_limited = mark_rate_limited

    def deliver(self, delivery: WebhookDeliveryRecord) -> None:
        """Deliver one persisted target with original HTTP bytes and no caller dedup keys.

        Enterprise rechecks admission and owns deployed parsing/file ownership.
        Built-in reuses one SQL execution log even after ambiguous broker errors.
        """
        context = TypeAdapter(WebhookContext).validate_python(delivery.payload["context"])
        if context.tenant_id != delivery.tenant_id or context.app_id != delivery.app_id:
            raise TerminalWebhookDeliveryError("Webhook receipt owner mismatch")
        envelope = WebhookEnvelope.model_validate(delivery.payload["request"])
        if delivery.target:
            self._deliver_remote(delivery, context, envelope)
        else:
            self._deliver_builtin(delivery, context, envelope)

    @staticmethod
    def _deliver_remote(delivery: WebhookDeliveryRecord, context: WebhookContext, envelope: WebhookEnvelope) -> None:
        target = WebhookTarget.model_validate(delivery.target)
        try:
            EnterpriseRequest.send_request(
                "POST",
                "/app-deploy/triggers/webhook/events",
                json={
                    "tenant_id": context.tenant_id,
                    "app_id": context.app_id,
                    "node_id": context.node_id,
                    "event_id": delivery.event_id,
                    **target.model_dump(mode="json"),
                    **envelope.model_dump(mode="json"),
                },
                timeout=30.0,
                raise_for_status=True,
            )
        except EnterpriseServiceError as exc:
            if exc.status_code is not None and 400 <= exc.status_code < 500 and exc.status_code != 429:
                raise TerminalWebhookDeliveryError(f"AppRunner webhook rejected: {exc.status_code}") from exc
            raise

    def _deliver_builtin(
        self, delivery: WebhookDeliveryRecord, context: WebhookContext, envelope: WebhookEnvelope
    ) -> None:
        from controllers.trigger.webhook_request import WebhookRequestParser, WebhookRequestValidationError

        try:
            current = self._query(context.webhook_id)
        except WebhookNotFoundError as exc:
            raise TerminalWebhookDeliveryError("Built-in webhook binding or app removed") from exc
        if current.status != AppTriggerStatus.ENABLED:
            raise TerminalWebhookDeliveryError("Built-in webhook disabled or removed")
        try:
            ensure_built_in_not_suspended(tenant_id=context.tenant_id, app_id=context.app_id)
        except AppDeploymentSuspendedError as exc:
            raise TerminalWebhookDeliveryError("Built-in environment suspended") from exc
        queue = self._logs.get_webhook_log_queue(delivery)
        if queue is None:
            actor = self._webhooks.resolve_actor(context=context)
            with Request.from_values(
                method=envelope.method,
                headers=envelope.headers,
                # WSGI stores raw bytes in latin-1 strings, not decoded URL text.
                environ_overrides={"QUERY_STRING": envelope.query_string.encode("utf-8").decode("latin-1")},
                data=base64.b64decode(envelope.body, validate=True),
            ) as raw_request:
                parser = WebhookRequestParser(request=raw_request, files=self._files, resolve_actor=lambda _: actor)
                try:
                    data = parser.extract_and_validate_webhook_data(context, context.node_config)
                except WebhookRequestValidationError as exc:
                    raise TerminalWebhookDeliveryError(exc.public_message) from exc
            queue = self._queues.get_queue(context.tenant_id)
            trigger_charge, workflow_charge = unlimited(), unlimited()
            try:
                trigger_charge = self._reserve_quota(QuotaType.TRIGGER, context.tenant_id)
                workflow_charge = self._reserve_quota(QuotaType.WORKFLOW, context.tenant_id)
                created = self._logs.create_webhook_pending(
                    delivery=delivery,
                    actor=actor,
                    queue=queue,
                    trigger_data=WebhookTriggerData(
                        tenant_id=context.tenant_id,
                        app_id=context.app_id,
                        workflow_id=context.workflow_id,
                        root_node_id=context.node_id,
                        inputs=build_webhook_workflow_inputs(data),
                    ),
                )
            except Exception as exc:
                trigger_charge.refund()
                workflow_charge.refund()
                if isinstance(exc, QuotaExceededError):
                    self._mark_rate_limited(context.tenant_id)
                    raise TerminalWebhookDeliveryError("Built-in quota exceeded") from exc
                raise
            if created:
                trigger_charge.commit()
                workflow_charge.commit()
            else:
                trigger_charge.refund()
                workflow_charge.refund()
        task_id = self._queues.publish(queue=queue, trigger_log_id=delivery.id)
        self._logs.mark_queued(tenant_id=context.tenant_id, app_id=context.app_id, log_id=delivery.id, task_id=task_id)
