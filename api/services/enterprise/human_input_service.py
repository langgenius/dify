"""AppDeploy HITL application boundary reusing the ordinary v2 lifecycle."""

import json
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter
from sqlalchemy import select

from configs import dify_config
from core.app.entities.task_entities import HumanInputRequiredResponse
from core.db.session_factory import session_factory
from core.human_input_v2.shared.values import AccountId, FormVersion, RunGateway, TenantId
from core.workflow.human_input_policy import HumanInputSurface, disposition_for_surface
from core.workflow.nodes.human_input.entities import HumanInputNodeDataFull
from core.workflow.nodes.human_input.enums import HumanInputFormStatus
from core.workflow.nodes.human_input_v2.entities import HumanInputNodeData
from core.workflow.nodes.human_input_v2.runtime import PreparedForm
from factories.human_input_v2_form_presentation import (
    build_form_presentation,
    build_service_api_form_presentation,
    render_filled_content,
)
from graphon.runtime import VariablePool
from libs.datetime_utils import ensure_naive_utc, to_utc_timestamp
from libs.helper import to_timestamp
from models.enums import DEFAULT_END_USER_SESSION_ID, EndUserType
from models.human_input import RecipientType
from models.model import App, EndUser
from models.utils.file_input_compat import restore_input_files
from repositories.human_input_v2.delivery_repository import Delivery, DeliveryTargetType, SubmissionAuthType
from repositories.human_input_v2.form_repository import Form
from repositories.human_input_v2.sqlalchemy_delivery_repository import SQLAlchemyDeliveryRepository
from repositories.human_input_v2.sqlalchemy_form_repository import SQLAlchemyFormRepository
from services.entities.file_grant_entities import FileGrantOwnerRequest, FileGrantOwnerResult
from services.errors.file_grant import AppNotFoundError, InvalidSubjectError
from services.file_grant_service import FileGrantService
from services.human_input_v2.composition import (
    build_human_input_delivery_service,
    build_human_input_node_data_migration_service,
)
from services.human_input_v2.form_service import (
    AccountInitiator,
    EndUserInitiator,
    FormExecutionContext,
    HumanInputFormService,
    recover_initiator_prepared_form,
)
from services.human_input_v2.node_data_migration import MigrationNode, NodeDataMigrationFailure
from services.human_input_v2.runtime import DifyHumanInputRuntime

_SUBMISSION_JSON_ADAPTER = TypeAdapter(dict[str, JsonValue])
_SUBMISSION_OBJECT_ADAPTER = TypeAdapter(dict[str, object])


class OwnerRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    environment_id: str
    deployment_id: str
    revision_id: str


class InitiatorType(StrEnum):
    END_USER = "end_user"
    ACCOUNT = "account"


class InitiatorPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: InitiatorType
    id: str
    source: Literal["service_api"] | None = None


class PreparePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner_ref: OwnerRef
    node_execution_id: str
    node_id: str
    form_version: FormVersion
    node_data: dict[str, JsonValue]
    variables: dict[str, JsonValue]
    initiator: InitiatorPayload | None = None
    file_owner_subject: str | None = Field(default=None, min_length=1)
    file_owner_is_anonymous: bool = False
    run_created_at: datetime


class AppDeployHumanInputService:
    """Require a real App owner; never create a shadow community WorkflowRun."""

    @staticmethod
    def tenant_id(app_id: str) -> TenantId:
        """Return the trusted App tenant or reject an unknown App without writes."""
        with session_factory.create_session() as session:
            tenant = session.scalar(select(App.tenant_id).where(App.id == app_id))
        if tenant is None:
            raise LookupError("App not found")
        return TenantId(tenant)

    def prepare(
        self,
        app_id: str,
        run_id: str,
        payload: PreparePayload,
        *,
        ensure_file_owner: Callable[[FileGrantOwnerRequest], FileGrantOwnerResult],
    ) -> "PreparedFormProjection":
        """Initialize once per execution and return the worker's versioned projection.

        Accept validated execution facts from the authenticated Enterprise caller.
        Enterprise owns run eligibility; this operation checks App and form ownership.
        Materialize a supplied file owner inline, after rejecting conflicting replays.
        Freeze v1 as v2 data before delivery; retries read the original snapshot.
        Recipient resolution and provider failures retain ordinary Dify semantics.
        """
        tenant_id = self.tenant_id(app_id)
        subject = payload.file_owner_subject
        if subject is not None:
            try:
                FileGrantService.validate_subject(subject)
            except InvalidSubjectError as exc:
                raise ValueError("Invalid execution file owner subject") from exc
        if payload.initiator is not None and payload.initiator.source == "service_api":
            if payload.initiator.type != "end_user":
                raise ValueError("Service API initiator must be an end user")
            payload = payload.model_copy(
                update={
                    "initiator": InitiatorPayload(
                        type=InitiatorType.END_USER,
                        id=resolve_service_api_end_user_id(
                            tenant_id=tenant_id, app_id=app_id, user=payload.initiator.id
                        ),
                    )
                }
            )
        owner_ref = {**payload.owner_ref.model_dump(), "node_id": payload.node_id}
        if subject is not None:
            owner_ref["file_owner_subject"] = subject
        if payload.initiator is not None:
            owner_ref.update(initiator_type=payload.initiator.type, initiator_id=payload.initiator.id)
        with session_factory.create_session() as session:
            repository = SQLAlchemyFormRepository(session, tenant_id, app_id)
            existing = repository.get_form(run_id, payload.node_execution_id)
        if existing is not None and (
            existing.run_gateway != "enterprise"
            or existing.owner_ref != owner_ref
            or existing.form_version != payload.form_version
        ):
            raise ValueError("Human Input execution ownership does not match")
        if subject is not None:
            try:
                ensure_file_owner(
                    FileGrantOwnerRequest(
                        tenant_id=str(tenant_id),
                        app_id=app_id,
                        subject=subject,
                        is_anonymous=payload.file_owner_is_anonymous,
                    )
                )
            except AppNotFoundError as exc:
                raise LookupError("App not found") from exc
        if existing is not None:
            deliveries = load_replay_deliveries(tenant_id, [existing]).get(existing.id, [])
            prepared = recover_initiator_prepared_form(form=existing, deliveries=deliveries)
            return project_prepared(prepared, deliveries=deliveries)
        if payload.form_version == "1":
            legacy = HumanInputNodeDataFull.model_validate(payload.node_data)
            converted = build_human_input_node_data_migration_service().migrate(
                tenant_id=tenant_id, nodes=[MigrationNode(payload.node_id, legacy)]
            )
            if isinstance(converted, NodeDataMigrationFailure):
                raise ValueError(
                    "Legacy Human Input cannot be converted: " + ", ".join(b.code for b in converted.blockers)
                )
            node_data = converted.data[0].node_data
        else:
            node_data = HumanInputNodeData.model_validate_json(json.dumps(payload.node_data))
        initiator = None
        if payload.initiator is not None:
            if payload.initiator.type == "account":
                initiator = AccountInitiator(AccountId(payload.initiator.id))
            else:
                with session_factory.create_session() as session:
                    end_user = session.scalar(
                        select(EndUser.id).where(
                            EndUser.id == payload.initiator.id,
                            EndUser.app_id == app_id,
                            EndUser.tenant_id == tenant_id,
                        )
                    )
                if end_user is None:
                    raise ValueError("Initiator does not belong to the App")
                initiator = EndUserInitiator(end_user)
        context = FormExecutionContext(
            tenant_id=tenant_id,
            app_id=app_id,
            workflow_run_id=run_id,
            global_timeout_deadline=ensure_naive_utc(payload.run_created_at)
            + timedelta(seconds=dify_config.HUMAN_INPUT_GLOBAL_TIMEOUT_SECONDS),
            initiator=initiator,
            debugging_account_id=None,
            run_gateway=RunGateway.ENTERPRISE,
            form_version=payload.form_version,
            owner_ref=owner_ref,
        )
        pool = VariablePool()
        variables = restore_input_files(inputs=payload.variables, tenant_resolver=lambda: str(tenant_id))
        for selector, value in variables.items():
            # flatten() separates the node once; variable names can contain dots.
            pool.add(selector.split(".", 1), value)
        sessions = session_factory.get_session_maker()
        prepared = DifyHumanInputRuntime(
            form_service=HumanInputFormService(session_factory=sessions, context=context),
            delivery_service=build_human_input_delivery_service(tenant_id=tenant_id, session_factory=sessions),
        ).prepare_form(node_execution_id=payload.node_execution_id, node_data=node_data, variable_pool=pool)
        if (
            prepared.form.run_gateway != "enterprise"
            or prepared.form.owner_ref != context.owner_ref
            or prepared.form.form_version != payload.form_version
        ):
            raise ValueError("Human Input execution ownership does not match")
        deliveries = load_replay_deliveries(tenant_id, [prepared.form]).get(prepared.form.id, [])
        return project_prepared(prepared, deliveries=deliveries)

    def expire(self, app_id: str, run_id: str) -> None:
        """Expire the stopped run's existing waiting Enterprise forms for a known App.

        Form row locks protect accepted submissions. Unknown Apps are rejected;
        runs with no forms are a no-op, and future prepares are not affected.
        """
        tenant_id = self.tenant_id(app_id)
        with session_factory.create_session() as session, session.begin():
            repository = SQLAlchemyFormRepository(session, tenant_id, app_id)
            for form in repository.get_run_forms(run_id):
                if form.run_gateway == "enterprise":
                    repository.expire_stopped_enterprise_form(form.id)


def resolve_service_api_end_user_id(*, tenant_id: TenantId, app_id: str, user: str) -> str:
    """Resolve a native Service API user, serializing AppDeploy's first provisioning.

    Require a persisted App in the trusted tenant. Perform lookup, upgrade, and
    creation on the same session that holds the App row lock so pool checkouts
    cannot nest or deadlock under concurrency.
    """
    normalized_user_id = user or DEFAULT_END_USER_SESSION_ID
    with session_factory.create_session() as session, session.begin():
        app = session.scalar(select(App.id).where(App.id == app_id, App.tenant_id == tenant_id).with_for_update())
        if app is None:
            raise LookupError("App not found")
        candidates = session.scalars(
            select(EndUser).where(
                EndUser.tenant_id == str(tenant_id),
                EndUser.app_id == app_id,
                EndUser.session_id == normalized_user_id,
                EndUser.account_id.is_(None),
            )
        ).all()
        # An AppDeploy row is never a legacy row this service may upgrade.
        candidates = [candidate for candidate in candidates if candidate.type != EndUserType.APP_DEPLOY]
        end_user = next((candidate for candidate in candidates if candidate.type == EndUserType.SERVICE_API), None)
        end_user = end_user or next(iter(candidates), None)
        if end_user is None:
            end_user = EndUser(
                tenant_id=str(tenant_id),
                app_id=app_id,
                type=EndUserType.SERVICE_API,
                _is_anonymous=normalized_user_id == DEFAULT_END_USER_SESSION_ID,
                session_id=normalized_user_id,
                external_user_id=normalized_user_id,
            )
            session.add(end_user)
            session.flush()
            return end_user.id
        if end_user.type != EndUserType.SERVICE_API:
            end_user.type = EndUserType.SERVICE_API
            session.flush()
        return end_user.id


def _legacy_recipient(delivery: Delivery) -> RecipientType:
    """Map a persisted endpoint, not its authentication method, to the legacy approval channel."""
    match delivery.target_snapshot.type:
        case DeliveryTargetType.BACKSTAGE:
            return RecipientType.BACKSTAGE
        case DeliveryTargetType.EMAIL:
            return RecipientType.EMAIL_EXTERNAL
        case DeliveryTargetType.IM_USER:
            return RecipientType.INSTANT_MESSAGE
        case DeliveryTargetType.INITIATOR:
            return (
                RecipientType.STANDALONE_WEB_APP
                if delivery.auth_type == SubmissionAuthType.WEB_APP
                else RecipientType.CONSOLE
            )


def load_replay_deliveries(tenant_id: TenantId, forms: Sequence[Form]) -> dict[str, list[Delivery]]:
    """Read authorized Enterprise forms' channels or initiator facts before recovering any tokens."""
    all_targets = []
    initiator_only = []
    for form in forms:
        if form.status == HumanInputFormStatus.WAITING:
            if form.form_version == "1":
                all_targets.append(form.id)
            else:
                initiator_only.append(form.id)
        elif form.form_version == "1" and form.status == HumanInputFormStatus.SUBMITTED:
            initiator_only.append(form.id)
    with session_factory.create_session() as session:
        return SQLAlchemyDeliveryRepository(session).list_replay_deliveries(
            tenant_id=tenant_id, all_targets=all_targets, initiator_only=initiator_only
        )


class PreparedFormProjection(TypedDict):
    status: str
    form_id: str
    global_timeout_deadline: int
    session_id: str
    form_token: str | None
    event: dict[str, JsonValue] | None
    outputs: dict[str, JsonValue]
    output_segments: dict[str, dict[str, JsonValue]]
    edge_source_handle: str | None
    node_title: str
    expire_reason: str | None


def project_prepared(prepared: PreparedForm, *, deliveries: Sequence[Delivery]) -> PreparedFormProjection:
    """Project authorized form and delivery snapshots without I/O or inventing missing channels."""
    form = prepared.form
    resolved = form.resolved_form
    assert form.owner_ref is not None
    node_id = form.owner_ref["node_id"]
    token = prepared.form_token.get_secret_value() if prepared.form_token is not None else None
    event: dict[str, JsonValue] | None = None
    outputs: dict[str, JsonValue] = {}
    edge = None
    if form.status == HumanInputFormStatus.WAITING:
        channels: list[str] = []
        if form.form_version == "1":
            presentation = build_service_api_form_presentation(resolved)
            disposition = disposition_for_surface(
                [
                    (
                        _legacy_recipient(d),
                        token or "" if d.target_snapshot.type == DeliveryTargetType.INITIATOR else "",
                    )
                    for d in deliveries
                ],
                surface=HumanInputSurface.SERVICE_API,
            )
            token = disposition.form_token
            channels = [channel.value for channel in disposition.approval_channels]
        else:
            presentation = build_form_presentation(resolved)
        event = HumanInputRequiredResponse.Data(
            form_version="2" if form.form_version == FormVersion.V2 else "1",
            form_id=form.id,
            node_id=node_id,
            node_title=resolved.title,
            form_content=presentation.form_content,
            inputs=presentation.inputs,
            actions=presentation.user_actions,
            display_in_ui=token is not None,
            form_token=token,
            approval_channels=channels,
            resolved_default_values=presentation.resolved_default_values,
            expiration_time=to_timestamp(min(form.expiration_time, form.global_timeout_deadline)),
        ).model_dump(mode="json")
    elif form.status == HumanInputFormStatus.SUBMITTED:
        submission = form.submission
        assert submission is not None
        action = next(action for action in resolved.actions if action.id == submission.selected_action_id)
        content = render_filled_content(resolved, submission.normalized_submission_data)
        submitted_data = _SUBMISSION_JSON_ADAPTER.validate_json(
            _SUBMISSION_OBJECT_ADAPTER.dump_json(
                {name: segment.to_object() for name, segment in submission.normalized_submission_data.items()}
            )
        )
        outputs = dict(submitted_data)
        outputs.update(__action_id=action.id, __action_value=action.title, __rendered_content=content)
        edge = action.id
        event = {
            "form_id": form.id,
            "node_id": node_id,
            "node_title": resolved.title,
            "rendered_content": content,
            "action_id": action.id,
            "action_text": action.title,
            "submitted_data": submitted_data,
        }
    elif form.status == HumanInputFormStatus.TIMEOUT:
        outputs = {"__action_id": "", "__action_value": "", "__rendered_content": resolved.legacy_form_content}
        edge = "__timeout"
        event = {
            "form_id": form.id,
            "node_id": node_id,
            "node_title": resolved.title,
            "expiration_time": to_timestamp(form.expiration_time),
        }
    return {
        "status": form.status.value,
        "form_id": form.id,
        "global_timeout_deadline": to_utc_timestamp(form.global_timeout_deadline),
        "session_id": form.id if form.form_version == "1" else f"hitlv2:{form.id}",
        "form_token": token if form.status == HumanInputFormStatus.WAITING else None,
        "event": event,
        "outputs": outputs,
        "output_segments": {
            name: segment.model_dump(mode="json")
            for name, segment in form.submission.normalized_submission_data.items()
        }
        if form.submission is not None
        else {},
        "edge_source_handle": edge,
        "node_title": resolved.title,
        "expire_reason": f"Human input form globally expired: {form.id}"
        if form.status == HumanInputFormStatus.EXPIRED
        else None,
    }
