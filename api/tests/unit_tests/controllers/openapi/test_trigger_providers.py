import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from http import HTTPStatus

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session
from werkzeug.exceptions import BadRequest, Forbidden

from constants import HIDDEN_VALUE
from constants.oauth_bearer import TokenType
from controllers.common.fields import SimpleResultResponse
from controllers.openapi import trigger_providers
from controllers.openapi._errors import (
    CredentialOAuthOnly,
    TriggerProviderNotFound,
    TriggerSubscriptionConflict,
    TriggerSubscriptionLimitExceeded,
    TriggerSubscriptionNotFound,
    TriggerSubscriptionProviderFailed,
)
from controllers.openapi._models import (
    PageQuery,
    TriggerApiKeySubscriptionCreatePayload,
    TriggerProviderDetailResponse,
    TriggerProviderListResponse,
    TriggerSubscriptionCreatePayload,
    TriggerSubscriptionListResponse,
    TriggerSubscriptionRow,
    TriggerSubscriptionUpdatePayload,
)
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.data import AuthContext
from controllers.openapi.auth.subjects import AccountSubject
from controllers.openapi.trigger_providers import (
    TriggerProviderApi,
    TriggerProviderApiKeySubscriptionsApi,
    TriggerProvidersApi,
    TriggerProviderSubscriptionApi,
    TriggerProviderSubscriptionsApi,
    _subscription_errors,
)
from core.entities.provider_entities import ProviderConfig, ProviderConfigType
from core.plugin.entities.parameters import PluginParameterOption
from core.plugin.entities.plugin_daemon import CredentialType, PluginDaemonInnerError
from core.tools.entities.common_entities import I18nObject
from core.trigger.entities.entities import (
    EventIdentity,
    EventParameter,
    EventParameterType,
    SubscriptionConstructor,
)
from models.account import TenantAccountRole
from models.provider_ids import TriggerProviderID
from services.trigger.api_entities import (
    EventApiEntity,
    SubscriptionBuilderApiEntity,
    TriggerProviderApiEntity,
    TriggerProviderSubscriptionApiEntity,
)
from services.trigger.builder_entities import SubscriptionBuilderUpdater, TriggerCreationMethod
from services.trigger.subscription_service import (
    TriggerSubscriptionChangedError,
    TriggerSubscriptionInvalidError,
    TriggerSubscriptionLimitError,
    TriggerSubscriptionNameConflictError,
    TriggerSubscriptionNotFoundError,
    TriggerSubscriptionProviderError,
)
from tests.helpers.unit.model_factories import make_account, make_tenant

_PROVIDER = "langgenius/lark_trigger/lark_trigger"


@dataclass
class _FakeProviders:
    items: list[TriggerProviderApiEntity] = field(default_factory=list)
    get_error: Exception | None = None

    def list(self, *, tenant_id: str) -> list[TriggerProviderApiEntity]:
        assert tenant_id
        return list(self.items)

    def get(self, *, tenant_id: str, provider_id: TriggerProviderID) -> TriggerProviderApiEntity:
        assert tenant_id
        if self.get_error is not None:
            raise self.get_error
        for item in self.items:
            if item.name == str(provider_id):
                return item
        if self.items:
            return self.items[0]
        raise ValueError(f"Trigger provider {provider_id} not found")


@dataclass
class _FakeSubscriptions:
    items: list[TriggerProviderSubscriptionApiEntity] = field(default_factory=list)
    sequence: list[list[TriggerProviderSubscriptionApiEntity]] = field(default_factory=list)
    list_error: Exception | None = None
    calls: int = 0

    def list(
        self, *, tenant_id: str, account_id: str, provider_id: TriggerProviderID
    ) -> list[TriggerProviderSubscriptionApiEntity]:
        assert tenant_id
        assert account_id
        assert provider_id
        self.calls += 1
        if self.list_error is not None:
            raise self.list_error
        if self.sequence:
            return list(self.sequence.pop(0))
        return list(self.items)


@dataclass
class _FakeBuilders:
    builder: SubscriptionBuilderApiEntity | None = None
    credential_types: list[CredentialType] = field(default_factory=list)
    verify_calls: list[SubscriptionBuilderUpdater] = field(default_factory=list)
    build_calls: list[SubscriptionBuilderUpdater] = field(default_factory=list)

    def create_trigger_subscription_builder(
        self,
        *,
        tenant_id: str,
        user_id: str,
        provider_id: TriggerProviderID,
        credential_type: CredentialType,
    ) -> SubscriptionBuilderApiEntity:
        assert tenant_id
        assert user_id
        assert provider_id
        self.credential_types.append(credential_type)
        assert self.builder is not None
        return self.builder

    def update_and_verify_builder(
        self,
        *,
        tenant_id: str,
        user_id: str,
        provider_id: TriggerProviderID,
        subscription_builder_id: str,
        subscription_builder_updater: SubscriptionBuilderUpdater,
    ) -> Mapping[str, bool]:
        assert tenant_id
        assert user_id
        assert provider_id
        assert subscription_builder_id
        self.verify_calls.append(subscription_builder_updater)
        return {"verified": True}

    def update_and_build_builder(
        self,
        *,
        tenant_id: str,
        user_id: str,
        provider_id: TriggerProviderID,
        subscription_builder_id: str,
        subscription_builder_updater: SubscriptionBuilderUpdater,
    ) -> None:
        assert tenant_id
        assert user_id
        assert provider_id
        assert subscription_builder_id
        self.build_calls.append(subscription_builder_updater)


@dataclass
class _FakeSubscriptionManagement:
    updates: list[dict[str, object]] = field(default_factory=list)
    deletes: list[tuple[str, str]] = field(default_factory=list)

    def update(
        self,
        *,
        tenant_id: str,
        subscription_id: str,
        name: str | None,
        properties: Mapping[str, object] | None,
        parameters: Mapping[str, object] | None,
        credentials: Mapping[str, object] | None,
    ) -> None:
        self.updates.append(
            {
                "tenant_id": tenant_id,
                "subscription_id": subscription_id,
                "name": name,
                "properties": properties,
                "parameters": parameters,
                "credentials": credentials,
            }
        )

    def delete(self, *, tenant_id: str, subscription_id: str) -> None:
        self.deletes.append((tenant_id, subscription_id))


@dataclass
class _FakeTriggers:
    providers: _FakeProviders = field(default_factory=_FakeProviders)
    subscriptions: _FakeSubscriptions = field(default_factory=_FakeSubscriptions)
    builders: _FakeBuilders = field(default_factory=_FakeBuilders)
    subscription_management: _FakeSubscriptionManagement = field(default_factory=_FakeSubscriptionManagement)


@dataclass
class _FakeApplicationServices:
    triggers: _FakeTriggers


def _ctx(
    session: Session,
    *,
    role: TenantAccountRole = TenantAccountRole.OWNER,
    language: str = "en-US",
) -> Context:
    subject = AccountSubject(
        AuthContext(
            subject_email="caller@example.com",
            subject_issuer="dify:account",
            account_id=uuid.uuid4(),
            client_id="difyctl",
            token_id=uuid.uuid4(),
            token_type=TokenType.OAUTH_ACCOUNT,
            expires_at=None,
        )
    )
    ctx = Context(subject, session, {"workspace_id": "ws"}, grant_scopes=frozenset())
    ctx._workspace = make_tenant(tenant_id="ws")
    ctx._workspace_role = role
    ctx._caller = make_account(interface_language=language)
    return ctx


def _handler(view: Callable[..., object]) -> Callable[..., object]:
    handler = vars(view).get("__handler__")
    assert callable(handler)
    return handler


def _sub_entity(
    sub_id: str = "sub-1",
    name: str = "CE Release Bot",
    credential_type: CredentialType = CredentialType.UNAUTHORIZED,
) -> TriggerProviderSubscriptionApiEntity:
    return TriggerProviderSubscriptionApiEntity(
        id=sub_id,
        name=name,
        provider=_PROVIDER,
        credential_type=credential_type,
        credentials={},
        endpoint=f"https://example.com/triggers/plugin/{sub_id}",
        parameters={},
        properties={"lark_app_id": "cli_xxx", "lark_app_secret": "******"},
        workflows_in_use=1,
    )


def _provider_entity(
    *,
    methods: list[TriggerCreationMethod] | None = None,
    with_forms_and_events: bool = False,
    empty_descriptions: bool = False,
) -> TriggerProviderApiEntity:
    desc = I18nObject(en_US="") if empty_descriptions else I18nObject(en_US="Lark trigger provider")
    subscription_schema: list[ProviderConfig] = []
    constructor: SubscriptionConstructor | None = None
    events: list[EventApiEntity] = []

    if with_forms_and_events:
        subscription_schema = [
            ProviderConfig(
                name="lark_app_id",
                type=ProviderConfigType.TEXT_INPUT,
                required=True,
                label=I18nObject(en_US="App ID"),
                placeholder=I18nObject(en_US="cli_xxx"),
            )
        ]
        constructor = SubscriptionConstructor(
            credentials_schema=[
                ProviderConfig(
                    name="api_key",
                    type=ProviderConfigType.SECRET_INPUT,
                    required=True,
                    label=I18nObject(en_US="API Key"),
                )
            ],
            parameters=[
                EventParameter(
                    name="events_filter",
                    label=I18nObject(en_US="Events Filter"),
                    type=EventParameterType.SELECT,
                    required=True,
                    description=I18nObject(en_US="Choose event category"),
                    options=[
                        PluginParameterOption(value="message", label=I18nObject(en_US="Message")),
                        PluginParameterOption(value="approval", label=I18nObject(en_US="Approval")),
                    ],
                )
            ],
        )
        events = [
            EventApiEntity(
                name="im_message_receive_v1",
                identity=EventIdentity(
                    author="langgenius",
                    name="im_message_receive_v1",
                    label=I18nObject(en_US="Message Received"),
                ),
                description=I18nObject(en_US="") if empty_descriptions else I18nObject(en_US="Fires on IM messages"),
                parameters=[],
                output_schema=None,
            )
        ]

    return TriggerProviderApiEntity(
        author="langgenius",
        name=_PROVIDER,
        label=I18nObject(en_US="Lark Triggers"),
        description=desc,
        plugin_id="langgenius/lark_trigger",
        plugin_unique_identifier="langgenius/lark_trigger:0.1.2@abc",
        supported_creation_methods=methods if methods is not None else [TriggerCreationMethod.MANUAL],
        subscription_constructor=constructor,
        subscription_schema=subscription_schema,
        events=events,
    )


def _install_fake_triggers(monkeypatch: pytest.MonkeyPatch) -> _FakeTriggers:
    triggers = _FakeTriggers()
    services = _FakeApplicationServices(triggers=triggers)
    monkeypatch.setattr(trigger_providers, "application_services", lambda: services)
    return triggers


def _deny_rbac(**_kwargs: object) -> None:
    raise Forbidden()


def test_list_and_describe_trigger_providers_with_forms_and_events(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    triggers = _install_fake_triggers(monkeypatch)
    provider = _provider_entity(
        methods=[TriggerCreationMethod.MANUAL, TriggerCreationMethod.APIKEY],
        with_forms_and_events=True,
        empty_descriptions=True,
    )
    sub = _sub_entity()
    triggers.providers.items = [provider]
    triggers.subscriptions.items = [sub]

    ctx = _ctx(sqlite_session, language="fr-FR")
    listed = _handler(TriggerProvidersApi.get)(TriggerProvidersApi(), ctx, ctx.workspace.id, query=PageQuery())
    assert isinstance(listed, TriggerProviderListResponse)
    assert len(listed.data) == 1
    assert listed.data[0].provider == _PROVIDER
    assert listed.data[0].label == "Lark Triggers"
    assert listed.data[0].description == ""
    assert listed.data[0].event_count == 1

    detail = _handler(TriggerProviderApi.get)(TriggerProviderApi(), ctx, ctx.workspace.id, _PROVIDER)
    assert isinstance(detail, TriggerProviderDetailResponse)
    assert detail.provider == _PROVIDER
    assert detail.description == ""
    assert [f.name for f in detail.subscription_form] == ["lark_app_id"]
    assert [f.name for f in detail.credential_form] == ["api_key"]
    assert [f.name for f in detail.parameter_form] == ["events_filter"]
    assert detail.parameter_form[0].placeholder == "Choose event category"
    assert detail.parameter_form[0].options == ["message", "approval"]
    assert len(detail.events) == 1
    assert detail.events[0].name == "im_message_receive_v1"
    assert detail.events[0].description == ""
    assert len(detail.subscriptions) == 1
    assert detail.subscriptions[0].id == "sub-1"
    assert detail.subscriptions[0].endpoint == sub.endpoint
    manual_hint, api_key_hint = detail.hints
    assert manual_hint.op == "create.trigger_provider.subscription"
    assert set(manual_hint.input) == {"workspace_id", "provider", "name", "properties"}
    assert [f["name"] for f in manual_hint.form or []] == ["lark_app_id"]
    assert api_key_hint.op == "create.trigger_provider.api_key_subscription"
    assert set(api_key_hint.input) == {"workspace_id", "provider", "name", "credentials", "parameters"}
    assert [f["name"] for f in api_key_hint.form or []] == ["api_key"]


def test_describe_hints_only_offer_supported_creation_methods(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    triggers = _install_fake_triggers(monkeypatch)
    triggers.providers.items = [_provider_entity(methods=[TriggerCreationMethod.APIKEY], with_forms_and_events=True)]
    ctx = _ctx(sqlite_session)
    detail = _handler(TriggerProviderApi.get)(TriggerProviderApi(), ctx, ctx.workspace.id, _PROVIDER)
    assert isinstance(detail, TriggerProviderDetailResponse)
    assert [h.op for h in detail.hints] == ["create.trigger_provider.api_key_subscription"]
    assert "properties" not in detail.hints[0].input


def test_describe_trigger_provider_gates_subscriptions_by_role_and_rbac(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    config_overrides: Callable[..., None],
) -> None:
    triggers = _install_fake_triggers(monkeypatch)
    triggers.providers.items = [_provider_entity()]
    triggers.subscriptions.items = [_sub_entity()]

    config_overrides(RBAC_ENABLED=False)
    normal_ctx = _ctx(sqlite_session, role=TenantAccountRole.NORMAL)
    detail_low = _handler(TriggerProviderApi.get)(TriggerProviderApi(), normal_ctx, normal_ctx.workspace.id, _PROVIDER)
    assert isinstance(detail_low, TriggerProviderDetailResponse)
    assert detail_low.subscriptions == []
    assert detail_low.hints == []
    assert triggers.subscriptions.calls == 0

    config_overrides(RBAC_ENABLED=True)
    monkeypatch.setattr(trigger_providers, "enforce_rbac_checks", _deny_rbac)
    owner_ctx = _ctx(sqlite_session, role=TenantAccountRole.OWNER)
    detail_rbac_denied = _handler(TriggerProviderApi.get)(
        TriggerProviderApi(), owner_ctx, owner_ctx.workspace.id, _PROVIDER
    )
    assert isinstance(detail_rbac_denied, TriggerProviderDetailResponse)
    assert detail_rbac_denied.subscriptions == []
    assert detail_rbac_denied.hints == []
    assert triggers.subscriptions.calls == 0

    monkeypatch.setattr(trigger_providers, "enforce_rbac_checks", lambda **_kwargs: None)
    detail_rbac_allowed = _handler(TriggerProviderApi.get)(
        TriggerProviderApi(), owner_ctx, owner_ctx.workspace.id, _PROVIDER
    )
    assert isinstance(detail_rbac_allowed, TriggerProviderDetailResponse)
    assert len(detail_rbac_allowed.subscriptions) == 1
    assert len(detail_rbac_allowed.hints) == 1
    assert triggers.subscriptions.calls == 1


def test_create_manual_trigger_subscription(monkeypatch: pytest.MonkeyPatch, sqlite_session: Session) -> None:
    triggers = _install_fake_triggers(monkeypatch)
    triggers.providers.items = [_provider_entity(methods=[TriggerCreationMethod.MANUAL])]
    sub = _sub_entity(sub_id="sub-new", name="Lark Bot")
    triggers.builders.builder = SubscriptionBuilderApiEntity(
        id="sub-new",
        name="",
        provider=_PROVIDER,
        endpoint=sub.endpoint,
        parameters={},
        properties={},
        credentials={},
        credential_type=CredentialType.UNAUTHORIZED,
    )
    triggers.subscriptions.items = [sub]

    ctx = _ctx(sqlite_session)
    payload = TriggerSubscriptionCreatePayload(
        name="Lark Bot",
        properties={"lark_app_id": "cli_xxx", "lark_app_secret": "sec", "lark_verification_token": "tok"},
    )
    created = _handler(TriggerProviderSubscriptionsApi.post)(
        TriggerProviderSubscriptionsApi(), ctx, ctx.workspace.id, _PROVIDER, body=payload
    )
    assert isinstance(created, tuple)
    row, status = created
    assert isinstance(row, TriggerSubscriptionRow)

    assert status == HTTPStatus.CREATED
    assert row.id == "sub-new"
    assert row.name == "Lark Bot"
    assert triggers.builders.verify_calls == []
    assert triggers.builders.credential_types == [CredentialType.UNAUTHORIZED]
    assert len(triggers.builders.build_calls) == 1
    assert triggers.builders.build_calls[0].properties == payload.properties


def test_create_api_key_subscription_verifies_then_builds(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    triggers = _install_fake_triggers(monkeypatch)
    triggers.providers.items = [_provider_entity(methods=[TriggerCreationMethod.MANUAL, TriggerCreationMethod.APIKEY])]
    sub = _sub_entity(sub_id="sub-ak", name="GitHub", credential_type=CredentialType.API_KEY)
    triggers.builders.builder = SubscriptionBuilderApiEntity(
        id="sub-ak",
        name="",
        provider=_PROVIDER,
        endpoint=sub.endpoint,
        parameters={},
        properties={},
        credentials={},
        credential_type=CredentialType.API_KEY,
    )
    triggers.subscriptions.items = [sub]

    ctx = _ctx(sqlite_session)
    payload = TriggerApiKeySubscriptionCreatePayload(
        name="GitHub",
        credentials={"api_key": "k"},
        parameters={"repo": "langgenius/dify"},
    )
    created = _handler(TriggerProviderApiKeySubscriptionsApi.post)(
        TriggerProviderApiKeySubscriptionsApi(), ctx, ctx.workspace.id, _PROVIDER, body=payload
    )
    assert isinstance(created, tuple)
    row, status = created
    assert isinstance(row, TriggerSubscriptionRow)

    assert status == HTTPStatus.CREATED
    assert row.id == "sub-ak"
    assert triggers.builders.credential_types == [CredentialType.API_KEY]
    assert [c.credentials for c in triggers.builders.verify_calls] == [{"api_key": "k"}]
    assert len(triggers.builders.build_calls) == 1
    assert triggers.builders.build_calls[0].parameters == {"repo": "langgenius/dify"}
    assert triggers.builders.build_calls[0].properties is None


def test_api_key_payload_requires_credentials_and_rejects_credential_type() -> None:
    with pytest.raises(ValidationError):
        TriggerApiKeySubscriptionCreatePayload(name="GitHub", credentials={})
    with pytest.raises(ValidationError):
        TriggerSubscriptionCreatePayload.model_validate({"name": "Lark", "credential_type": "api-key"})


def test_create_subscription_rejects_unsupported_creation_method(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    triggers = _install_fake_triggers(monkeypatch)
    ctx = _ctx(sqlite_session)

    triggers.providers.items = [_provider_entity(methods=[TriggerCreationMethod.MANUAL])]
    with pytest.raises(BadRequest, match="does not support API-key"):
        _handler(TriggerProviderApiKeySubscriptionsApi.post)(
            TriggerProviderApiKeySubscriptionsApi(),
            ctx,
            ctx.workspace.id,
            _PROVIDER,
            body=TriggerApiKeySubscriptionCreatePayload(name="API Key", credentials={"api_key": "k"}),
        )

    triggers.providers.items = [_provider_entity(methods=[TriggerCreationMethod.APIKEY])]
    with pytest.raises(BadRequest, match="does not support manual"):
        _handler(TriggerProviderSubscriptionsApi.post)(
            TriggerProviderSubscriptionsApi(),
            ctx,
            ctx.workspace.id,
            _PROVIDER,
            body=TriggerSubscriptionCreatePayload(name="Manual"),
        )
    assert triggers.builders.build_calls == []


def test_get_update_delete_subscription(monkeypatch: pytest.MonkeyPatch, sqlite_session: Session) -> None:
    triggers = _install_fake_triggers(monkeypatch)
    triggers.providers.items = [_provider_entity()]
    sub = _sub_entity(sub_id="sub-1", name="Original")
    updated_sub = _sub_entity(sub_id="sub-1", name="Renamed")
    triggers.subscriptions.sequence = [[sub], [sub], [sub], [updated_sub], [updated_sub]]

    ctx = _ctx(sqlite_session)
    sub_page = _handler(TriggerProviderSubscriptionsApi.get)(
        TriggerProviderSubscriptionsApi(), ctx, ctx.workspace.id, _PROVIDER, query=PageQuery()
    )
    assert isinstance(sub_page, TriggerSubscriptionListResponse)
    assert len(sub_page.data) == 1

    fetched = _handler(TriggerProviderSubscriptionApi.get)(
        TriggerProviderSubscriptionApi(), ctx, ctx.workspace.id, _PROVIDER, "sub-1"
    )
    assert isinstance(fetched, TriggerSubscriptionRow)
    assert fetched.name == "Original"

    patched = _handler(TriggerProviderSubscriptionApi.patch)(
        TriggerProviderSubscriptionApi(),
        ctx,
        ctx.workspace.id,
        _PROVIDER,
        "sub-1",
        body=TriggerSubscriptionUpdatePayload(name="Renamed", properties={"lark_verification_token": "new"}),
    )
    assert isinstance(patched, TriggerSubscriptionRow)
    assert patched.name == "Renamed"
    assert len(triggers.subscription_management.updates) == 1
    # Keys the caller left out are sent as hidden so the service keeps their stored values.
    assert triggers.subscription_management.updates[0]["properties"] == {
        "lark_app_id": HIDDEN_VALUE,
        "lark_app_secret": HIDDEN_VALUE,
        "lark_verification_token": "new",
    }

    deleted = _handler(TriggerProviderSubscriptionApi.delete)(
        TriggerProviderSubscriptionApi(), ctx, ctx.workspace.id, _PROVIDER, "sub-1"
    )
    assert deleted == SimpleResultResponse(result="success")
    assert triggers.subscription_management.deletes == [(ctx.workspace.id, "sub-1")]


def test_patch_api_key_subscription_passes_credentials_and_parameters_through(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    triggers = _install_fake_triggers(monkeypatch)
    triggers.providers.items = [_provider_entity(methods=[TriggerCreationMethod.APIKEY])]
    triggers.subscriptions.items = [_sub_entity(sub_id="sub-ak", credential_type=CredentialType.API_KEY)]

    ctx = _ctx(sqlite_session)
    _handler(TriggerProviderSubscriptionApi.patch)(
        TriggerProviderSubscriptionApi(),
        ctx,
        ctx.workspace.id,
        _PROVIDER,
        "sub-ak",
        body=TriggerSubscriptionUpdatePayload(credentials={"api_key": "new"}, parameters={"repo": "x"}),
    )
    (update,) = triggers.subscription_management.updates
    assert update["credentials"] == {"api_key": "new"}
    assert update["parameters"] == {"repo": "x"}
    assert update["properties"] is None


def test_patch_rejects_credentials_on_oauth2_subscription(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    triggers = _install_fake_triggers(monkeypatch)
    triggers.providers.items = [_provider_entity()]
    oauth_sub = _sub_entity(sub_id="sub-oauth", name="OAuth Sub", credential_type=CredentialType.OAUTH2)
    triggers.subscriptions.items = [oauth_sub]

    ctx = _ctx(sqlite_session)
    with pytest.raises(CredentialOAuthOnly):
        _handler(TriggerProviderSubscriptionApi.patch)(
            TriggerProviderSubscriptionApi(),
            ctx,
            ctx.workspace.id,
            _PROVIDER,
            "sub-oauth",
            body=TriggerSubscriptionUpdatePayload(credentials={"access_token": "new"}),
        )
    assert triggers.subscription_management.updates == []


def test_missing_subscription_raises_404(monkeypatch: pytest.MonkeyPatch, sqlite_session: Session) -> None:
    triggers = _install_fake_triggers(monkeypatch)
    triggers.providers.items = [_provider_entity()]
    triggers.subscriptions.items = []
    ctx = _ctx(sqlite_session)
    with pytest.raises(TriggerSubscriptionNotFound):
        _handler(TriggerProviderSubscriptionApi.get)(
            TriggerProviderSubscriptionApi(), ctx, ctx.workspace.id, _PROVIDER, "missing"
        )


def test_nonexistent_or_malformed_provider_raises_404_across_endpoints(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    triggers = _install_fake_triggers(monkeypatch)
    triggers.providers.get_error = ValueError("Trigger provider not found")
    triggers.subscriptions.items = []
    ctx = _ctx(sqlite_session)

    with pytest.raises(TriggerProviderNotFound):
        _handler(TriggerProviderApi.get)(TriggerProviderApi(), ctx, ctx.workspace.id, "bad-provider-id")

    with pytest.raises(TriggerProviderNotFound):
        _handler(TriggerProviderApi.get)(TriggerProviderApi(), ctx, ctx.workspace.id, "missing/provider/id")

    with pytest.raises(TriggerProviderNotFound):
        _handler(TriggerProviderSubscriptionsApi.get)(
            TriggerProviderSubscriptionsApi(), ctx, ctx.workspace.id, "missing/provider/id", query=PageQuery()
        )

    with pytest.raises(TriggerProviderNotFound):
        _handler(TriggerProviderSubscriptionsApi.post)(
            TriggerProviderSubscriptionsApi(),
            ctx,
            ctx.workspace.id,
            "missing/provider/id",
            body=TriggerSubscriptionCreatePayload(name="Test"),
        )

    with pytest.raises(TriggerProviderNotFound):
        _handler(TriggerProviderApiKeySubscriptionsApi.post)(
            TriggerProviderApiKeySubscriptionsApi(),
            ctx,
            ctx.workspace.id,
            "missing/provider/id",
            body=TriggerApiKeySubscriptionCreatePayload(name="Test", credentials={"api_key": "k"}),
        )


def test_update_payload_requires_at_least_one_field() -> None:
    with pytest.raises(ValidationError):
        TriggerSubscriptionUpdatePayload()


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (TriggerSubscriptionNotFoundError("gone"), TriggerSubscriptionNotFound),
        (TriggerSubscriptionNameConflictError("dup"), TriggerSubscriptionConflict),
        (TriggerSubscriptionChangedError("stale"), TriggerSubscriptionConflict),
        (TriggerSubscriptionLimitError("max"), TriggerSubscriptionLimitExceeded),
        (TriggerSubscriptionInvalidError("bad"), BadRequest),
        (TriggerSubscriptionProviderError("upstream"), TriggerSubscriptionProviderFailed),
        (ValueError("invalid builder input"), BadRequest),
    ],
)
def test_subscription_error_mapping(exc: Exception, expected: type[Exception]) -> None:
    with pytest.raises(expected), _subscription_errors():
        raise exc


def test_plugin_daemon_inner_error_does_not_leak_internal_details() -> None:
    with pytest.raises(TriggerSubscriptionProviderFailed) as exc_info, _subscription_errors():
        raise PluginDaemonInnerError(code=-500, message="internal stacktrace / secret path")
    assert "internal stacktrace" not in (exc_info.value.description or "")
    assert exc_info.value.description == TriggerSubscriptionProviderFailed.description
