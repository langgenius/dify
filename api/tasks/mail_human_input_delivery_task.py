"""Celery entrypoints for delivering persisted human input forms.

The generic form-delivery task must stay independent from email availability so
non-email providers can run even when mail is not configured. The legacy email
task keeps its historical mail and feature gates for callers that still need
email-only semantics. The generic task only checks email availability after
loading persisted delivery contexts and only when an email context is present.
"""

import logging
import time
from collections.abc import Callable, Sequence
from typing import Protocol

import click
from celery import shared_task
from sqlalchemy.orm import Session, sessionmaker

from core.app.layers.pause_state_persist_layer import WorkflowResumptionContext
from core.db.session_factory import session_factory as db_session_factory
from core.db.session_factory import sessionmaker_for
from core.workflow.human_input_adapter import DeliveryMethodType
from extensions.ext_mail import Mail, mail
from graphon.runtime import RuntimeState, VariablePool
from models.human_input import HumanInputForm
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.entities.feature_entities import FeatureModel
from services.feature_service import FeatureService
from services.human_input_form_delivery_provider import (
    HumanInputFormDeliveryContext,
    HumanInputFormDeliveryDispatcher,
    HumanInputFormDeliveryProviderRegistry,
)

logger = logging.getLogger(__name__)

FORM_DELIVERY_METHOD_TYPES = (DeliveryMethodType.EMAIL, DeliveryMethodType.IM)

FeatureLoader = Callable[[str], FeatureModel]


class VariablePoolLoader(Protocol):
    def __call__(
        self,
        workflow_run_id: str | None,
        /,
        *,
        session_maker: sessionmaker[Session],
    ) -> VariablePool | None: ...


def _get_tenant_features(tenant_id: str) -> FeatureModel:
    return FeatureService.get_features(tenant_id, exclude_vector_space=True)


def _has_email_context(contexts: Sequence[HumanInputFormDeliveryContext]) -> bool:
    return any(context.delivery_method_type == DeliveryMethodType.EMAIL for context in contexts)


def _resolve_session_maker(session_factory: sessionmaker[Session] | Session) -> sessionmaker[Session]:
    if isinstance(session_factory, Session):
        return sessionmaker_for(session_factory)
    return session_factory


def _load_variable_pool(
    workflow_run_id: str | None,
    *,
    session_maker: sessionmaker[Session],
) -> VariablePool | None:
    if not workflow_run_id:
        return None

    workflow_run_repo = WorkflowRepositoryFactory.create_api_workflow_run_repository(session_maker)
    pause_entity = workflow_run_repo.get_workflow_pause(workflow_run_id)
    if pause_entity is None:
        logger.info("No pause state found for workflow run %s", workflow_run_id)
        return None

    try:
        resumption_context = WorkflowResumptionContext.loads(pause_entity.get_state().decode())
    except Exception:
        logger.exception("Failed to load resumption context for workflow run %s", workflow_run_id)
        return None

    graph_runtime_state = RuntimeState.from_snapshot(resumption_context.serialized_graph_runtime_state)
    return graph_runtime_state.variable_pool


def _open_session(session_factory: sessionmaker[Session] | Session) -> Session:
    if isinstance(session_factory, Session):
        return session_factory
    return session_factory()


def _filter_unavailable_email_contexts(
    *,
    contexts: Sequence[HumanInputFormDeliveryContext],
    tenant_id: str,
    form_id: str,
    mail_client: Mail,
    get_features: FeatureLoader,
) -> tuple[HumanInputFormDeliveryContext, ...]:
    contexts_tuple = tuple(contexts)
    if not _has_email_context(contexts_tuple):
        return contexts_tuple

    email_delivery_enabled = False
    if mail_client.is_inited():
        try:
            features = get_features(tenant_id)
            email_delivery_enabled = features.human_input_email_delivery_enabled
        except Exception:
            logger.exception(
                "Failed to check human input email delivery availability; skipping email contexts, "
                "tenant=%s, form_id=%s",
                tenant_id,
                form_id,
            )

    if email_delivery_enabled:
        return contexts_tuple

    return tuple(context for context in contexts_tuple if context.delivery_method_type != DeliveryMethodType.EMAIL)


def _is_email_delivery_enabled(
    *,
    tenant_id: str,
    form_id: str,
    get_features: FeatureLoader,
) -> bool:
    features = get_features(tenant_id)
    email_delivery_enabled = features.human_input_email_delivery_enabled
    if not email_delivery_enabled:
        logger.info(
            "Human input email delivery is not available for tenant=%s, form_id=%s",
            tenant_id,
            form_id,
        )
    return email_delivery_enabled


def _load_and_dispatch_form_delivery(
    *,
    form_id: str,
    node_title: str | None,
    session_factory: sessionmaker[Session] | Session,
    delivery_method_types: Sequence[DeliveryMethodType] | None,
    require_mail_inited: bool,
    require_email_feature: bool,
    filter_unavailable_email: bool,
    log_label: str,
    mail_client: Mail | None = None,
    get_features: FeatureLoader | None = None,
    dispatcher: HumanInputFormDeliveryDispatcher | None = None,
    variable_pool_loader: VariablePoolLoader = _load_variable_pool,
) -> None:
    resolved_mail = mail_client if mail_client is not None else mail
    if require_mail_inited and not resolved_mail.is_inited():
        return

    resolved_get_features = get_features if get_features is not None else _get_tenant_features
    resolved_dispatcher = (
        dispatcher
        if dispatcher is not None
        else HumanInputFormDeliveryDispatcher(
            registry=HumanInputFormDeliveryProviderRegistry.default(mail_client=resolved_mail)
        )
    )

    logger.info(click.style(f"Start human input {log_label} delivery for form {form_id}", fg="green"))
    start_at = time.perf_counter()

    try:
        with _open_session(session_factory) as session:
            form = session.get(HumanInputForm, form_id)
            if form is None:
                logger.warning("Human input form not found, form_id=%s", form_id)
                return

            if require_email_feature and not _is_email_delivery_enabled(
                tenant_id=form.tenant_id,
                form_id=form_id,
                get_features=resolved_get_features,
            ):
                return

            variable_pool = variable_pool_loader(
                form.workflow_run_id,
                session_maker=_resolve_session_maker(session_factory),
            )
            contexts = resolved_dispatcher.load_form_contexts(
                session=session,
                form=form,
                variable_pool=variable_pool,
                delivery_method_types=delivery_method_types,
            )

        if filter_unavailable_email:
            contexts = _filter_unavailable_email_contexts(
                contexts=contexts,
                tenant_id=form.tenant_id,
                form_id=form_id,
                mail_client=resolved_mail,
                get_features=resolved_get_features,
            )
        resolved_dispatcher.dispatch_contexts(contexts)

        end_at = time.perf_counter()
        logger.info(
            click.style(
                f"Human input {log_label} delivery succeeded for form {form_id}: latency: {end_at - start_at}",
                fg="green",
            )
        )
    except Exception:
        logger.exception(
            "Dispatch human input %s delivery failed, form_id=%s, node_title=%s",
            log_label,
            form_id,
            node_title,
        )


@shared_task(queue="mail")
def dispatch_human_input_form_delivery_task(
    form_id: str,
    node_title: str | None = None,
    session_factory: sessionmaker[Session] | Session | None = None,
    *,
    mail_client: Mail | None = None,
    get_features: FeatureLoader | None = None,
    dispatcher: HumanInputFormDeliveryDispatcher | None = None,
    variable_pool_loader: VariablePoolLoader = _load_variable_pool,
) -> None:
    resolved_session_factory = (
        session_factory if session_factory is not None else db_session_factory.get_session_maker()
    )
    _load_and_dispatch_form_delivery(
        form_id=form_id,
        node_title=node_title,
        session_factory=resolved_session_factory,
        delivery_method_types=FORM_DELIVERY_METHOD_TYPES,
        require_mail_inited=False,
        require_email_feature=False,
        filter_unavailable_email=True,
        log_label="form",
        mail_client=mail_client,
        get_features=get_features,
        dispatcher=dispatcher,
        variable_pool_loader=variable_pool_loader,
    )


@shared_task(queue="mail")
def dispatch_human_input_email_task(
    form_id: str,
    node_title: str | None = None,
    session_factory: sessionmaker[Session] | Session | None = None,
    *,
    mail_client: Mail | None = None,
    get_features: FeatureLoader | None = None,
    dispatcher: HumanInputFormDeliveryDispatcher | None = None,
    variable_pool_loader: VariablePoolLoader = _load_variable_pool,
) -> None:
    resolved_session_factory = (
        session_factory if session_factory is not None else db_session_factory.get_session_maker()
    )
    _load_and_dispatch_form_delivery(
        form_id=form_id,
        node_title=node_title,
        session_factory=resolved_session_factory,
        delivery_method_types=(DeliveryMethodType.EMAIL,),
        require_mail_inited=True,
        require_email_feature=True,
        filter_unavailable_email=False,
        log_label="email",
        mail_client=mail_client,
        get_features=get_features,
        dispatcher=dispatcher,
        variable_pool_loader=variable_pool_loader,
    )
