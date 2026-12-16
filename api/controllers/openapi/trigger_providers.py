"""Trigger providers and their subscriptions (manual properties and API-key). OAuth2 subscriptions need the console."""

from __future__ import annotations

import logging
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from http import HTTPStatus
from typing import Final

from flask_restx import Resource
from werkzeug.exceptions import BadRequest, Forbidden

from configs import dify_config
from constants.personal_access_token import PersonalAccessTokenPolicy
from controllers.common.fields import SimpleResultResponse
from controllers.common.rbac import RBACCheck, RBACPermission, Workspace, enforce_rbac_checks
from controllers.openapi import openapi_ns
from controllers.openapi._contract import Effect, Example, Kind, endpoint, op_of
from controllers.openapi._errors import (
    CredentialOAuthOnly,
    ProviderNotFound,
    TriggerSubscriptionConflict,
    TriggerSubscriptionLimitExceeded,
    TriggerSubscriptionNotFound,
    TriggerSubscriptionProviderFailed,
)
from controllers.openapi._i18n import localized
from controllers.openapi._models import (
    CredentialFormField,
    Hint,
    PageQuery,
    TriggerEventRow,
    TriggerProviderDetailResponse,
    TriggerProviderListResponse,
    TriggerProviderRow,
    TriggerSubscriptionCreatePayload,
    TriggerSubscriptionListResponse,
    TriggerSubscriptionRow,
    TriggerSubscriptionUpdatePayload,
)
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.requirements import (
    ADMIN_ROLES,
    EDITOR_ROLES,
    WORKSPACE_READ_GUARDS,
    CheckRBACPermission,
    CheckWorkspaceRole,
    workspace_write_guards,
)
from core.entities.provider_entities import ProviderConfig
from core.plugin.entities.plugin_daemon import CredentialType, PluginDaemonInnerError
from core.trigger.entities.entities import EventParameter
from extensions.ext_application_services import application_services
from models.provider_ids import TriggerProviderID
from services.trigger.api_entities import TriggerProviderApiEntity, TriggerProviderSubscriptionApiEntity
from services.trigger.builder_entities import SubscriptionBuilderUpdater, TriggerCreationMethod
from services.trigger.subscription_service import (
    TriggerSubscriptionChangedError,
    TriggerSubscriptionInvalidError,
    TriggerSubscriptionLimitError,
    TriggerSubscriptionNameConflictError,
    TriggerSubscriptionNotFoundError,
    TriggerSubscriptionProviderError,
)

logger = logging.getLogger(__name__)

_PROVIDER_EXAMPLE: Final = "langgenius/lark_trigger/lark_trigger"
_PROVIDERS_PATH: Final = "/workspaces/<string:workspace_id>/trigger-providers"
_PROVIDER_PATH: Final = f"{_PROVIDERS_PATH}/<path:provider>"

_SUBSCRIPTION_READ_GUARDS: Final = (
    *WORKSPACE_READ_GUARDS,
    CheckRBACPermission(RBACCheck(RBACPermission.PLUGIN_PREFERENCES, Workspace())),
    CheckWorkspaceRole(EDITOR_ROLES),
)

_REQUIRED_CREATION_METHOD: Final[dict[CredentialType, TriggerCreationMethod]] = {
    CredentialType.UNAUTHORIZED: TriggerCreationMethod.MANUAL,
    CredentialType.API_KEY: TriggerCreationMethod.APIKEY,
}


def _form(schemas: Sequence[ProviderConfig] | None, language: str | None) -> list[CredentialFormField]:
    if not schemas:
        return []
    return [
        CredentialFormField.of(
            name=field.name,
            type=field.type,
            required=field.required,
            label=field.label,
            placeholder=field.placeholder,
            options=field.options,
            language=language,
        )
        for field in schemas
    ]


def _parameter_form(parameters: Sequence[EventParameter] | None, language: str | None) -> list[CredentialFormField]:
    if not parameters:
        return []
    return [
        CredentialFormField.of(
            name=field.name,
            type=field.type,
            required=field.required,
            label=field.label,
            placeholder=field.description,
            options=field.options,
            language=language,
        )
        for field in parameters
    ]


def _subscription_row(sub: TriggerProviderSubscriptionApiEntity) -> TriggerSubscriptionRow:
    return TriggerSubscriptionRow(
        id=sub.id,
        name=sub.name,
        provider=sub.provider,
        endpoint=sub.endpoint,
        credential_type=str(sub.credential_type),
        credentials=dict(sub.credentials),
        parameters=dict(sub.parameters),
        properties=dict(sub.properties),
        workflows_in_use=sub.workflows_in_use,
    )


def _provider_row(provider: TriggerProviderApiEntity, language: str | None) -> TriggerProviderRow:
    return TriggerProviderRow(
        provider=provider.name,
        label=localized(provider.label, language) or provider.name,
        description=localized(provider.description, language) or "",
        plugin_id=provider.plugin_id,
        plugin_unique_identifier=provider.plugin_unique_identifier,
        supported_creation_methods=[str(m) for m in provider.supported_creation_methods],
        event_count=len(provider.events),
    )


@contextmanager
def _subscription_errors() -> Generator[None]:
    try:
        yield
    except TriggerSubscriptionNotFoundError as error:
        raise TriggerSubscriptionNotFound(str(error)) from error
    except (TriggerSubscriptionNameConflictError, TriggerSubscriptionChangedError) as error:
        raise TriggerSubscriptionConflict(str(error)) from error
    except TriggerSubscriptionLimitError as error:
        raise TriggerSubscriptionLimitExceeded(str(error)) from error
    except TriggerSubscriptionInvalidError as error:
        raise BadRequest(str(error)) from error
    except TriggerSubscriptionProviderError as error:
        raise TriggerSubscriptionProviderFailed(str(error)) from error
    except PluginDaemonInnerError as error:
        logger.warning("Trigger subscription operation failed with plugin code %s", error.code)
        raise TriggerSubscriptionProviderFailed() from error
    except ValueError as error:
        raise BadRequest(str(error)) from error


def _parse_provider_id(provider: str) -> TriggerProviderID:
    try:
        return TriggerProviderID(provider)
    except ValueError as error:
        raise ProviderNotFound(str(error)) from error


def _get_provider(ctx: Context, provider_id: TriggerProviderID) -> TriggerProviderApiEntity:
    try:
        return application_services().triggers.providers.get(
            tenant_id=ctx.workspace.id,
            provider_id=provider_id,
        )
    except ValueError as error:
        raise ProviderNotFound(str(error)) from error


def _can_read_subscriptions(ctx: Context) -> bool:
    if dify_config.RBAC_ENABLED:
        try:
            enforce_rbac_checks(
                tenant_id=ctx.workspace.id,
                account_id=str(ctx.subject.account_id),
                checks=(RBACCheck(RBACPermission.PLUGIN_PREFERENCES, Workspace()),),
                path_args=dict(ctx.view_args),
            )
        except Forbidden:
            return False
        return True
    return ctx.workspace_role in EDITOR_ROLES


def _list_subscriptions(
    ctx: Context, provider: str, *, provider_verified: bool = False
) -> list[TriggerProviderSubscriptionApiEntity]:
    provider_id = _parse_provider_id(provider)
    if not provider_verified:
        _get_provider(ctx, provider_id)
    try:
        return application_services().triggers.subscriptions.list(
            tenant_id=ctx.workspace.id,
            account_id=ctx.account.id,
            provider_id=provider_id,
        )
    except ValueError as error:
        raise ProviderNotFound(str(error)) from error


def _find_subscription(
    ctx: Context, provider: str, subscription_id: str, *, provider_verified: bool = False
) -> TriggerProviderSubscriptionApiEntity:
    for sub in _list_subscriptions(ctx, provider, provider_verified=provider_verified):
        if sub.id == subscription_id:
            return sub
    raise TriggerSubscriptionNotFound()


@openapi_ns.route(_PROVIDERS_PATH)
class TriggerProvidersApi(Resource):
    @endpoint(
        op="list.trigger_providers",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.LIST,
        summary="List installed trigger providers in this workspace",
        examples=(Example(title="List trigger providers", input={}),),
        requirements=WORKSPACE_READ_GUARDS,
        query=PageQuery,
        returns=(HTTPStatus.OK, TriggerProviderListResponse, "Trigger providers"),
    )
    def get(self, ctx: Context, workspace_id: str, *, query: PageQuery) -> TriggerProviderListResponse:
        providers = application_services().triggers.providers.list(tenant_id=ctx.workspace.id)
        language = ctx.account.interface_language
        rows = [_provider_row(p, language) for p in providers]
        return TriggerProviderListResponse.page_of(rows, query=query)


@openapi_ns.route(_PROVIDER_PATH)
class TriggerProviderApi(Resource):
    @endpoint(
        op="describe.trigger_provider",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Describe one trigger provider with its subscription/credential forms, events, and saved subscriptions",
        examples=(Example(title="Lark Trigger", input={"provider": _PROVIDER_EXAMPLE}),),
        requirements=WORKSPACE_READ_GUARDS,
        returns=(HTTPStatus.OK, TriggerProviderDetailResponse, "Trigger provider"),
    )
    def get(self, ctx: Context, workspace_id: str, provider: str) -> TriggerProviderDetailResponse:
        provider_id = _parse_provider_id(provider)
        entity = _get_provider(ctx, provider_id)

        language = ctx.account.interface_language
        can_manage_subscriptions = _can_read_subscriptions(ctx)
        subs = _list_subscriptions(ctx, provider, provider_verified=True) if can_manage_subscriptions else []
        sub_form = _form(entity.subscription_schema, language)
        cred_form = (
            _form(entity.subscription_constructor.credentials_schema, language)
            if entity.subscription_constructor
            else []
        )
        param_form = (
            _parameter_form(entity.subscription_constructor.parameters, language)
            if entity.subscription_constructor
            else []
        )
        events = [
            TriggerEventRow(
                name=ev.name,
                label=localized(ev.identity.label, language) or ev.name,
                description=localized(ev.description, language) or "",
            )
            for ev in entity.events
        ]
        hints = (
            [
                Hint(
                    summary="Create a trigger subscription for this provider",
                    op=op_of(TriggerProviderSubscriptionsApi.post),
                    input={"workspace_id": ctx.workspace.id, "provider": provider, "name": None, "properties": None},
                    form=[f.model_dump() for f in (sub_form or cred_form)],
                )
            ]
            if can_manage_subscriptions
            else []
        )
        return TriggerProviderDetailResponse(
            provider=entity.name,
            label=localized(entity.label, language) or entity.name,
            description=localized(entity.description, language) or "",
            plugin_id=entity.plugin_id,
            plugin_unique_identifier=entity.plugin_unique_identifier,
            supported_creation_methods=[str(m) for m in entity.supported_creation_methods],
            subscription_form=sub_form,
            credential_form=cred_form,
            parameter_form=param_form,
            events=events,
            subscriptions=[_subscription_row(s) for s in subs],
            hints=hints,
        )


@openapi_ns.route(f"{_PROVIDER_PATH}/subscriptions")
class TriggerProviderSubscriptionsApi(Resource):
    @endpoint(
        op="list.trigger_provider.subscriptions",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.LIST,
        summary="List saved subscriptions for a trigger provider (secrets masked)",
        examples=(Example(title="List Lark subscriptions", input={"provider": _PROVIDER_EXAMPLE}),),
        requirements=_SUBSCRIPTION_READ_GUARDS,
        query=PageQuery,
        returns=(HTTPStatus.OK, TriggerSubscriptionListResponse, "Trigger subscriptions"),
    )
    def get(
        self, ctx: Context, workspace_id: str, provider: str, *, query: PageQuery
    ) -> TriggerSubscriptionListResponse:
        rows = [_subscription_row(s) for s in _list_subscriptions(ctx, provider)]
        return TriggerSubscriptionListResponse.page_of(rows, query=query)

    @endpoint(
        op="create.trigger_provider.subscription",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Create a trigger subscription (manual properties or API-key) and return its endpoint URL",
        examples=(
            Example(
                title="Create a manual Lark Trigger subscription",
                input={
                    "provider": _PROVIDER_EXAMPLE,
                    "name": "CE Release Bot",
                    "credential_type": "unauthorized",
                    "properties": {
                        "lark_app_id": "<from the user>",
                        "lark_app_secret": "<from the user>",
                        "lark_verification_token": "<from the user>",
                    },
                },
            ),
        ),
        requirements=workspace_write_guards(RBACPermission.PLUGIN_PREFERENCES, roles=EDITOR_ROLES),
        body=TriggerSubscriptionCreatePayload,
        returns=(HTTPStatus.CREATED, TriggerSubscriptionRow, "Trigger subscription created"),
    )
    def post(
        self, ctx: Context, workspace_id: str, provider: str, *, body: TriggerSubscriptionCreatePayload
    ) -> tuple[TriggerSubscriptionRow, HTTPStatus]:
        provider_id = _parse_provider_id(provider)
        try:
            credential_type = CredentialType.of(body.credential_type)
        except ValueError as error:
            raise BadRequest(f"Invalid credential_type: {body.credential_type}") from error

        if credential_type == CredentialType.OAUTH2:
            raise CredentialOAuthOnly()

        entity = _get_provider(ctx, provider_id)
        required_method = _REQUIRED_CREATION_METHOD.get(credential_type)
        if required_method is None or required_method not in entity.supported_creation_methods:
            raise BadRequest(f"Provider {provider} does not support {credential_type} subscriptions.")

        builders = application_services().triggers.builders
        with _subscription_errors():
            builder = builders.create_trigger_subscription_builder(
                tenant_id=ctx.workspace.id,
                user_id=ctx.account.id,
                provider_id=provider_id,
                credential_type=credential_type,
            )
            if credential_type == CredentialType.API_KEY and body.verify:
                builders.update_and_verify_builder(
                    tenant_id=ctx.workspace.id,
                    user_id=ctx.account.id,
                    provider_id=provider_id,
                    subscription_builder_id=builder.id,
                    subscription_builder_updater=SubscriptionBuilderUpdater(credentials=body.credentials),
                )
            builders.update_and_build_builder(
                tenant_id=ctx.workspace.id,
                user_id=ctx.account.id,
                provider_id=provider_id,
                subscription_builder_id=builder.id,
                subscription_builder_updater=SubscriptionBuilderUpdater(
                    name=body.name,
                    parameters=body.parameters or None,
                    properties=body.properties or None,
                    credentials=body.credentials or None,
                ),
            )
        return (
            _subscription_row(_find_subscription(ctx, provider, builder.id, provider_verified=True)),
            HTTPStatus.CREATED,
        )


@openapi_ns.route(f"{_PROVIDER_PATH}/subscriptions/<string:subscription_id>")
class TriggerProviderSubscriptionApi(Resource):
    @endpoint(
        op="get.trigger_provider.subscription",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Get a single trigger subscription by id (secrets masked)",
        examples=(
            Example(
                title="Fetch one subscription",
                input={"provider": _PROVIDER_EXAMPLE, "subscription_id": "<subscription_id>"},
            ),
        ),
        requirements=_SUBSCRIPTION_READ_GUARDS,
        returns=(HTTPStatus.OK, TriggerSubscriptionRow, "Trigger subscription"),
    )
    def get(self, ctx: Context, workspace_id: str, provider: str, subscription_id: str) -> TriggerSubscriptionRow:
        return _subscription_row(_find_subscription(ctx, provider, subscription_id))

    @endpoint(
        op="update.trigger_provider.subscription",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Rename a trigger subscription or update its properties, parameters, or credentials",
        examples=(
            Example(
                title="Rotate Lark verification token",
                input={
                    "provider": _PROVIDER_EXAMPLE,
                    "subscription_id": "<subscription_id>",
                    "properties": {"lark_verification_token": "<new token>"},
                },
            ),
        ),
        requirements=workspace_write_guards(RBACPermission.PLUGIN_PREFERENCES, roles=EDITOR_ROLES),
        body=TriggerSubscriptionUpdatePayload,
        returns=(HTTPStatus.OK, TriggerSubscriptionRow, "Trigger subscription updated"),
    )
    def patch(
        self,
        ctx: Context,
        workspace_id: str,
        provider: str,
        subscription_id: str,
        *,
        body: TriggerSubscriptionUpdatePayload,
    ) -> TriggerSubscriptionRow:
        sub = _find_subscription(ctx, provider, subscription_id)
        if sub.credential_type == CredentialType.OAUTH2 and body.credentials is not None:
            raise CredentialOAuthOnly()
        with _subscription_errors():
            application_services().triggers.subscription_management.update(
                tenant_id=ctx.workspace.id,
                subscription_id=subscription_id,
                name=body.name,
                properties=body.properties,
                parameters=body.parameters,
                credentials=body.credentials,
            )
        return _subscription_row(_find_subscription(ctx, provider, subscription_id, provider_verified=True))

    @endpoint(
        op="delete.trigger_provider.subscription",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        effect=Effect.DESTRUCTIVE,
        summary="Delete a trigger subscription and detach its workflow bindings",
        examples=(
            Example(
                title="Remove a subscription",
                input={"provider": _PROVIDER_EXAMPLE, "subscription_id": "<subscription_id>"},
            ),
        ),
        requirements=workspace_write_guards(RBACPermission.PLUGIN_PREFERENCES, roles=ADMIN_ROLES),
        returns=(HTTPStatus.OK, SimpleResultResponse, "Trigger subscription deleted"),
    )
    def delete(self, ctx: Context, workspace_id: str, provider: str, subscription_id: str) -> SimpleResultResponse:
        _find_subscription(ctx, provider, subscription_id)
        with _subscription_errors():
            application_services().triggers.subscription_management.delete(
                tenant_id=ctx.workspace.id,
                subscription_id=subscription_id,
            )
        return SimpleResultResponse(result="success")
