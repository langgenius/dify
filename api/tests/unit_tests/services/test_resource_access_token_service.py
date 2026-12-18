"""Service policy tests use the Store contract without ORM/session fixtures."""

import pytest

from constants.resource_access_token import ResourceAccessTokenManagedBy
from constants.resource_access_token import ResourceAccessTokenResourceType as ResourceType
from machinery.context import RequestContext
from services.auth.resource_access_token_contracts import (
    BoundResource,
    ResourceAccessTokenAccess,
    ResourceAccessTokenCreateResult,
    ResourceAccessTokenForbiddenError,
    ResourceAccessTokenInputError,
    ResourceAccessTokenNotFoundError,
    ResourceAccessTokenResource,
    ResourceAccessTokenRow,
)
from services.resource_access_token_service import ResourceAccessTokenService

CONTEXT = RequestContext("request", None, "owner", "workspace")
APP = ResourceAccessTokenResource(ResourceType.APP, "app")


class FakeResourceAccessTokenStore:
    def __init__(self) -> None:
        self.create_calls: list[tuple[str, str, str, tuple[ResourceAccessTokenResource, ...]]] = []
        self.update_calls: list[tuple[str, str, str, tuple[ResourceAccessTokenResource, ...] | None]] = []
        self.usage_calls: list[tuple[str, str]] = []
        self.secret_calls: list[str] = []
        self.id_calls: list[str] = []
        self.create_result = ResourceAccessTokenCreateResult("token", "secret", ())
        self.access = ResourceAccessTokenAccess("token", "workspace", True, ())

    def create(
        self, tenant_id: str, created_by: str, name: str, resources: tuple[ResourceAccessTokenResource, ...]
    ) -> ResourceAccessTokenCreateResult:
        self.create_calls.append((tenant_id, created_by, name, resources))
        return self.create_result

    def update(
        self, tenant_id: str, token_id: str, name: str, resources: tuple[ResourceAccessTokenResource, ...] | None
    ) -> tuple[ResourceAccessTokenRow, ...]:
        self.update_calls.append((tenant_id, token_id, name, resources))
        return ()

    def list_rows(
        self, tenant_id: str, page: int, limit: int, keyword: str | None = None
    ) -> tuple[ResourceAccessTokenRow, ...]:
        raise NotImplementedError

    def count_tokens(self, tenant_id: str, keyword: str | None = None) -> int:
        raise NotImplementedError

    def delete(self, tenant_id: str, token_id: str, relation_id: str) -> None:
        raise NotImplementedError

    def create_for_enterprise(
        self,
        tenant_id: str,
        created_by: str | None,
        name: str,
        resources: tuple[ResourceAccessTokenResource, ...],
        managed_by: ResourceAccessTokenManagedBy,
    ) -> ResourceAccessTokenCreateResult:
        raise NotImplementedError

    def appdeploy_access(self, token: str) -> ResourceAccessTokenAccess:
        self.secret_calls.append(token)
        return self.access

    def delete_appdeploy(self, tenant_id: str, token_id: str) -> None:
        raise NotImplementedError

    def access_by_secret(self, token: str) -> ResourceAccessTokenAccess:
        self.secret_calls.append(token)
        return self.access

    def access_by_id(self, token_id: str) -> ResourceAccessTokenAccess:
        self.id_calls.append(token_id)
        return self.access

    def record_usage(self, tenant_id: str, token_id: str) -> None:
        self.usage_calls.append((tenant_id, token_id))


@pytest.fixture
def store() -> FakeResourceAccessTokenStore:
    return FakeResourceAccessTokenStore()


@pytest.fixture
def service(store: FakeResourceAccessTokenStore) -> ResourceAccessTokenService:
    return ResourceAccessTokenService(tokens=store)


@pytest.mark.parametrize(("active", "exists"), [(False, True), (True, False)])
def test_deployment_requires_live_workspace_and_dataset(
    service: ResourceAccessTokenService, store: FakeResourceAccessTokenStore, active: bool, exists: bool
) -> None:
    store.access = ResourceAccessTokenAccess(
        "token", "workspace", active, (BoundResource(ResourceType.KNOWLEDGE, "dataset", exists, False),)
    )
    with pytest.raises(ResourceAccessTokenForbiddenError):
        service.authorize_appdeploy_knowledge(token="secret", tenant_id="workspace", dataset_ids=["dataset"])
    assert not store.usage_calls


def test_create_normalizes_and_deduplicates_with_explicit_owner(
    service: ResourceAccessTokenService, store: FakeResourceAccessTokenStore
) -> None:
    result = service.create(CONTEXT, name="  CLI  ", resources=(APP, APP))
    assert store.create_calls == [("workspace", "owner", "CLI", (APP,))]
    assert result is store.create_result


@pytest.mark.parametrize(("name", "resources"), [("  ", (APP,)), ("CLI", ())])
def test_invalid_input_never_writes(
    service: ResourceAccessTokenService,
    store: FakeResourceAccessTokenStore,
    name: str,
    resources: tuple[ResourceAccessTokenResource, ...],
) -> None:
    with pytest.raises(ResourceAccessTokenInputError):
        service.create(CONTEXT, name=name, resources=resources)
    assert store.create_calls == []
    with pytest.raises(ResourceAccessTokenInputError):
        service.update(CONTEXT, token_id="token", name=name, resources=resources)
    assert store.update_calls == []


def test_rename_preserves_bindings(service: ResourceAccessTokenService, store: FakeResourceAccessTokenStore) -> None:
    service.update(CONTEXT, token_id="token", name="  Renamed  ", resources=None)
    assert store.update_calls == [("workspace", "token", "Renamed", None)]


@pytest.mark.parametrize("app_id", [None, "app"])
def test_openapi_grant_uses_live_store_and_records_usage(
    service: ResourceAccessTokenService, store: FakeResourceAccessTokenStore, app_id: str | None
) -> None:
    store.access = ResourceAccessTokenAccess(
        "token", "workspace", True, (BoundResource(ResourceType.APP, "app", True, True),)
    )
    grant = service.authorize_openapi(token_id="token", workspace_id="workspace", app_id=app_id)
    assert grant.tenant_id == "workspace"
    assert grant.app_ids == frozenset({"app"})
    assert store.usage_calls == [("workspace", "token")]
    store.access = ResourceAccessTokenAccess("token", "workspace", True, ())
    with pytest.raises(ResourceAccessTokenForbiddenError):
        service.authorize_openapi(token_id="token", workspace_id="workspace", app_id="app")


@pytest.mark.parametrize(
    ("workspace", "active", "resource"),
    [
        ("foreign", True, BoundResource(ResourceType.APP, "app", True, True)),
        ("workspace", False, BoundResource(ResourceType.APP, "app", True, True)),
        ("workspace", True, BoundResource(ResourceType.APP, "app", True, False)),
        ("workspace", True, BoundResource(ResourceType.APP, "app", False, True)),
        ("workspace", True, BoundResource(ResourceType.KNOWLEDGE, "app", True, True)),
    ],
)
def test_openapi_denials_do_not_record_usage(
    service: ResourceAccessTokenService,
    store: FakeResourceAccessTokenStore,
    workspace: str,
    active: bool,
    resource: BoundResource,
) -> None:
    store.access = ResourceAccessTokenAccess("token", "workspace", active, (resource,))
    with pytest.raises(ResourceAccessTokenForbiddenError):
        service.authorize_openapi(token_id="token", workspace_id=workspace, app_id="app")
    assert store.usage_calls == []


def test_service_api_requires_explicit_app_when_ambiguous(
    service: ResourceAccessTokenService, store: FakeResourceAccessTokenStore
) -> None:
    store.access = ResourceAccessTokenAccess(
        "token",
        "workspace",
        True,
        (
            BoundResource(ResourceType.APP, "app", True, True),
            BoundResource(ResourceType.APP, "other", True, True),
        ),
    )
    with pytest.raises(ResourceAccessTokenInputError):
        service.resolve_app_for_service_api(token="secret", requested_app_id=None)
    assert store.usage_calls == []
    assert service.resolve_app_for_service_api(token="secret", requested_app_id="app").app_ids == frozenset({"app"})


def test_dataset_scope_never_uses_an_app_binding(
    service: ResourceAccessTokenService, store: FakeResourceAccessTokenStore
) -> None:
    store.access = ResourceAccessTokenAccess(
        "token", "workspace", True, (BoundResource(ResourceType.APP, "dataset", True, True),)
    )
    with pytest.raises(ResourceAccessTokenForbiddenError):
        service.resolve_datasets_for_service_api(token="secret", dataset_id="dataset")
    assert store.usage_calls == []


def test_dataset_grant_retains_all_knowledge_bindings(
    service: ResourceAccessTokenService, store: FakeResourceAccessTokenStore
) -> None:
    store.access = ResourceAccessTokenAccess(
        "token",
        "workspace",
        True,
        (
            BoundResource(ResourceType.KNOWLEDGE, "dataset", True, True),
            BoundResource(ResourceType.KNOWLEDGE, "other", True, True),
            BoundResource(ResourceType.APP, "app", True, True),
        ),
    )

    grant = service.resolve_datasets_for_service_api(token="secret", dataset_id="dataset")

    assert grant.token_id == "token"
    assert grant.tenant_id == "workspace"
    assert grant.dataset_ids == frozenset({"dataset", "other"})
    assert store.usage_calls == [("workspace", "token")]


def test_dataset_grant_rejects_a_dataset_outside_the_live_binding_set(
    service: ResourceAccessTokenService, store: FakeResourceAccessTokenStore
) -> None:
    store.access = ResourceAccessTokenAccess(
        "token",
        "workspace",
        True,
        (BoundResource(ResourceType.KNOWLEDGE, "dataset", True, True),),
    )

    with pytest.raises(ResourceAccessTokenForbiddenError, match="not allowed"):
        service.resolve_datasets_for_service_api(token="secret", dataset_id="other")

    assert store.usage_calls == []


def test_dataset_collection_grant_excludes_missing_and_api_disabled_bindings(
    service: ResourceAccessTokenService, store: FakeResourceAccessTokenStore
) -> None:
    store.access = ResourceAccessTokenAccess(
        "token",
        "workspace",
        True,
        (
            BoundResource(ResourceType.KNOWLEDGE, "live", True, True),
            BoundResource(ResourceType.KNOWLEDGE, "missing", False, True),
            BoundResource(ResourceType.KNOWLEDGE, "disabled", True, False),
        ),
    )

    grant = service.resolve_datasets_for_service_api(token="secret", dataset_id=None)

    assert grant.dataset_ids == frozenset({"live"})
    assert store.usage_calls == [("workspace", "token")]


@pytest.mark.parametrize(
    ("resource", "expected_error", "message"),
    [
        (
            BoundResource(ResourceType.KNOWLEDGE, "dataset", False, True),
            ResourceAccessTokenNotFoundError,
            "no longer exists",
        ),
        (
            BoundResource(ResourceType.KNOWLEDGE, "dataset", True, False),
            ResourceAccessTokenForbiddenError,
            "api access is not enabled",
        ),
    ],
)
def test_dataset_route_preserves_missing_and_disabled_resource_errors(
    service: ResourceAccessTokenService,
    store: FakeResourceAccessTokenStore,
    resource: BoundResource,
    expected_error: type[Exception],
    message: str,
) -> None:
    store.access = ResourceAccessTokenAccess("token", "workspace", True, (resource,))

    with pytest.raises(expected_error, match=message):
        service.resolve_datasets_for_service_api(token="secret", dataset_id="dataset")

    assert store.usage_calls == []


def test_dataset_collection_grant_rejects_token_without_a_usable_binding(
    service: ResourceAccessTokenService, store: FakeResourceAccessTokenStore
) -> None:
    store.access = ResourceAccessTokenAccess(
        "token",
        "workspace",
        True,
        (
            BoundResource(ResourceType.KNOWLEDGE, "missing", False, True),
            BoundResource(ResourceType.KNOWLEDGE, "disabled", True, False),
        ),
    )

    with pytest.raises(ResourceAccessTokenForbiddenError, match="not allowed"):
        service.resolve_datasets_for_service_api(token="secret", dataset_id=None)

    assert store.usage_calls == []


@pytest.mark.parametrize("dataset_id", [None, "dataset"])
def test_dataset_scope_rejects_inactive_workspace_without_recording_usage(
    service: ResourceAccessTokenService, store: FakeResourceAccessTokenStore, dataset_id: str | None
) -> None:
    store.access = ResourceAccessTokenAccess(
        "token",
        "workspace",
        False,
        (BoundResource(ResourceType.KNOWLEDGE, "dataset", True, True),),
    )

    with pytest.raises(ResourceAccessTokenForbiddenError, match="workspace unavailable"):
        service.resolve_datasets_for_service_api(token="secret", dataset_id=dataset_id)

    assert store.usage_calls == []
