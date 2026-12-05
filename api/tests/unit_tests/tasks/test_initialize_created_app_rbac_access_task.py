"""Task behavior with real workspace queries and an explicit RBAC transport."""

from collections.abc import Callable, Iterator
from typing import Protocol, cast

import pytest
from flask import Flask
from pydantic import JsonValue
from sqlalchemy import Engine
from sqlalchemy.pool import QueuePool

import tasks.initialize_created_app_rbac_access_task as task_module
from enums import DeploymentEdition
from enums.account import TenantAccountRole
from extensions.ext_application_services import build_application_services
from extensions.ext_redis import redis_client
from models import TenantAccountJoin
from models.model import App, AppMode
from services.enterprise.base import EnterpriseRequest
from services.rbac import contracts as dto
from tasks.initialize_created_app_rbac_access_task import (
    initialize_created_app_rbac_access_task,
    sync_joined_workspace_member_rbac_access_task,
)
from tests.helpers.unit.rbac_fakes import RBACDomain


class _TaskWithQueue(Protocol):
    queue: str


@pytest.fixture(autouse=True)
def workspace_services(
    monkeypatch: pytest.MonkeyPatch,
    app: Flask,
    rbac_domain: RBACDomain,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(RBAC_ENABLED=True)
    services = build_application_services(
        database_client=rbac_domain.sessions,
        deployment_edition=DeploymentEdition.COMMUNITY,
        initialization_password="",
        redis=redis_client,
    )
    monkeypatch.setitem(app.extensions, "application_services", services)


def _seed_members(domain: RBACDomain, members: tuple[str, ...]) -> None:
    with domain.sessions.begin() as session:
        for account_id in members:
            membership = TenantAccountJoin(tenant_id="tenant-1", account_id=account_id, role=TenantAccountRole.NORMAL)
            membership.id = account_id
            session.add(membership)
        session.add(TenantAccountJoin(tenant_id="other", account_id="foreign", role=TenantAccountRole.NORMAL))


def test_initialize_created_app_rbac_access_task_uses_rbac_queue() -> None:
    task = cast(_TaskWithQueue, initialize_created_app_rbac_access_task)
    assert task.queue == "app_rbac"


def test_sync_joined_workspace_member_rbac_access_task_uses_rbac_queue() -> None:
    task = cast(_TaskWithQueue, sync_joined_workspace_member_rbac_access_task)
    assert task.queue == "app_rbac"


def test_initialize_created_app_rbac_access_task_batches_workspace_members(
    monkeypatch: pytest.MonkeyPatch, rbac_domain: RBACDomain
) -> None:
    _seed_members(rbac_domain, ("acct-1", "acct-2", "acct-3"))
    monkeypatch.setattr(task_module, "APP_RBAC_ACCOUNT_POLICY_BATCH_SIZE", 2)

    initialize_created_app_rbac_access_task.run("tenant-1", "actor-1", "app-1")

    first, second = rbac_domain.transport.requests
    for request, account_ids in ((first, ["acct-1", "acct-2"]), (second, ["acct-3"])):
        assert request.method == "POST"
        assert request.endpoint == "/rbac/apps/whitelist/members/batch"
        assert (request.tenant_id, request.account_id) == ("tenant-1", "actor-1")
        assert request.params is None
        assert request.json == {"data": [{"app_id": "app-1", "account_ids": account_ids, "policy_id": "default"}]}


@pytest.mark.parametrize("kind", ["app", "dataset", "agent"])
def test_initialize_created_app_rbac_access_task_targets_the_resource_that_was_passed(
    rbac_domain: RBACDomain, kind: str
) -> None:
    _seed_members(rbac_domain, ("acct-1",))
    resource_id = f"{kind}-1"

    initialize_created_app_rbac_access_task.run("tenant-1", "actor-1", **{f"{kind}_id": resource_id})

    request = rbac_domain.transport.only_request
    assert (request.method, request.endpoint) == ("POST", f"/rbac/{kind}s/whitelist/members/batch")
    assert (request.tenant_id, request.account_id) == ("tenant-1", "actor-1")
    assert request.params is None
    assert request.json == {"data": [{f"{kind}_id": resource_id, "account_ids": ["acct-1"], "policy_id": "default"}]}


@pytest.mark.parametrize("kind", ["app", "dataset", "agent"])
def test_initialize_created_app_rbac_access_task_uses_configured_policy_and_preserves_members(
    monkeypatch: pytest.MonkeyPatch,
    rbac_domain: RBACDomain,
    config_overrides: Callable[..., None],
    kind: str,
) -> None:
    _seed_members(rbac_domain, ("acct-1", "acct-2", "acct-3", "acct-4", "acct-5"))
    monkeypatch.setattr(task_module, "APP_RBAC_ACCOUNT_POLICY_BATCH_SIZE", 2)
    resource_id = f"{kind}-1"
    policy_key = f"{kind}.can_preview"
    config_overrides(**{f"RBAC_AUTO_INCLUDE_{kind.upper()}_ACCESS_POLICY_KEY": policy_key})
    policies_endpoint = "/rbac/access-policies"
    whitelist_endpoint = f"/rbac/{kind}s/whitelist"
    rbac_domain.transport.responses[policies_endpoint] = {
        "data": [{"id": "preview-id", "name": "Preview", "resource_type": kind, "policy_key": policy_key}]
    }
    rbac_domain.transport.responses[whitelist_endpoint] = {"account_ids": ["acct-1", "acct-2", "acct-4"]}

    initialize_created_app_rbac_access_task.run("tenant-1", "actor-1", **{f"{kind}_id": resource_id})

    policies, whitelist, first, second = rbac_domain.transport.requests
    assert (policies.method, policies.endpoint) == ("GET", policies_endpoint)
    assert policies.params == {"resource_type": kind, "page_number": 1}
    assert (whitelist.method, whitelist.endpoint) == ("GET", whitelist_endpoint)
    assert whitelist.params == {f"{kind}_id": resource_id}
    for request, member_id in ((first, "acct-3"), (second, "acct-5")):
        assert (request.method, request.endpoint) == ("POST", f"{whitelist_endpoint}/members/batch")
        assert request.json == {
            "data": [{f"{kind}_id": resource_id, "account_ids": [member_id], "policy_id": "preview-id"}]
        }
    for request in (policies, whitelist, first, second):
        assert (request.tenant_id, request.account_id) == ("tenant-1", "actor-1")


@pytest.fixture
def access_policy_pages(monkeypatch: pytest.MonkeyPatch, rbac_domain: RBACDomain) -> dict[int, JsonValue | Exception]:
    pages: dict[int, JsonValue | Exception] = {}

    def send(
        method: str,
        endpoint: str,
        *,
        tenant_id: str,
        account_id: str | None,
        json: dict[str, object] | None,
        params: dict[str, object] | None,
        timeout: float,
    ) -> JsonValue:
        response = rbac_domain.transport.send(
            method, endpoint, tenant_id=tenant_id, account_id=account_id, json=json, params=params, timeout=timeout
        )
        if endpoint == "/rbac/access-policies":
            assert params is not None
            page_number = params["page_number"]
            assert isinstance(page_number, int)
            page = pages[page_number]
            if isinstance(page, Exception):
                raise page
            return page
        return response

    monkeypatch.setattr(EnterpriseRequest, "send_inner_rbac_request", send)
    return pages


@pytest.mark.parametrize("lookup_fails", [False, True])
def test_initialize_created_app_rbac_access_task_uses_default_when_policy_lookup_is_unsuccessful(
    rbac_domain: RBACDomain,
    config_overrides: Callable[..., None],
    access_policy_pages: dict[int, JsonValue | Exception],
    caplog: pytest.LogCaptureFixture,
    lookup_fails: bool,
) -> None:
    _seed_members(rbac_domain, ("acct-1", "acct-2"))
    config_overrides(RBAC_AUTO_INCLUDE_APP_ACCESS_POLICY_KEY="app.can_preview")
    no_policies: list[JsonValue] = []
    access_policy_pages[1] = ConnectionError("RBAC unavailable") if lookup_fails else {"data": no_policies}
    rbac_domain.transport.responses["/rbac/apps/whitelist"] = {"account_ids": ["acct-1"]}

    initialize_created_app_rbac_access_task.run("tenant-1", "actor-1", "app-1")

    policies, whitelist, append = rbac_domain.transport.requests
    assert policies.endpoint == "/rbac/access-policies"
    assert whitelist.endpoint == "/rbac/apps/whitelist"
    assert append.endpoint == "/rbac/apps/whitelist/members/batch"
    assert append.json == {"data": [{"app_id": "app-1", "account_ids": ["acct-2"], "policy_id": "default"}]}
    (warning,) = [record for record in caplog.records if record.name == task_module.__name__]
    assert warning.levelname == "WARNING"
    assert "using default" in warning.message
    assert "policy_key=app.can_preview" in warning.message


def test_initialize_created_app_rbac_access_task_retries_on_failure(
    monkeypatch: pytest.MonkeyPatch, rbac_domain: RBACDomain
) -> None:
    _seed_members(rbac_domain, ("acct-1",))
    failure = ConnectionError("RBAC unavailable")
    rbac_domain.transport.failure = failure
    retries: list[Exception] = []

    def retry(*, exc: Exception) -> RuntimeError:
        retries.append(exc)
        return RuntimeError("retry requested")

    monkeypatch.setattr(initialize_created_app_rbac_access_task, "retry", retry)

    with pytest.raises(RuntimeError, match="retry requested"):
        initialize_created_app_rbac_access_task.run("tenant-1", "actor-1", "app-1")

    assert retries == [failure]
    assert rbac_domain.transport.only_request.endpoint == "/rbac/apps/whitelist/members/batch"


def test_sync_joined_workspace_member_rbac_access_task_appends_auto_included_resources(
    monkeypatch: pytest.MonkeyPatch, rbac_domain: RBACDomain
) -> None:
    resources = [
        dto.ResourceWhitelistConfigResource(resource_type=kind, resource_id=resource_id)
        for kind, resource_id in (
            (dto.RBACResourceType.APP, "app-1"),
            (dto.RBACResourceType.DATASET, "dataset-1"),
            (dto.RBACResourceType.APP, "app-2"),
            (dto.RBACResourceType.AGENT, "agent-1"),
            (dto.RBACResourceType.AGENT, "agent-2"),
        )
    ]

    def resource_batches(tenant_id: str, batch_size: int) -> Iterator[list[dto.ResourceWhitelistConfigResource]]:
        assert tenant_id == "tenant-1"
        assert batch_size == task_module.APP_RBAC_RESOURCE_CONFIG_BATCH_SIZE
        yield resources

    configs = dto.ResourceWhitelistConfigsResponse(
        data=[
            dto.ResourceWhitelistConfigItem(
                resource_type=resource.resource_type,
                resource_id=resource.resource_id,
                automatic_include_workspace_members=resource.resource_id.endswith("-1"),
            )
            for resource in resources
        ]
    )
    rbac_domain.transport.responses["/rbac/whitelist/configs"] = configs.model_dump(mode="json")
    monkeypatch.setattr(task_module, "_iter_resource_config_batches", resource_batches)

    sync_joined_workspace_member_rbac_access_task.run("tenant-1", "member-1", "actor-1")

    lookup, *appends = rbac_domain.transport.requests
    assert (lookup.method, lookup.endpoint) == ("POST", "/rbac/whitelist/configs")
    assert lookup.json == {"resources": [resource.model_dump(mode="json") for resource in resources]}
    assert len(appends) == 3
    for kind, request in zip(("app", "dataset", "agent"), appends, strict=True):
        assert (request.method, request.endpoint) == ("POST", f"/rbac/{kind}s/whitelist/members/batch")
        assert request.json == {
            "data": [{f"{kind}_id": f"{kind}-1", "account_ids": ["member-1"], "policy_id": "default"}]
        }
    for request in (lookup, *appends):
        assert (request.tenant_id, request.account_id) == ("tenant-1", "actor-1")


@pytest.mark.parametrize("already_included", [False, True])
def test_sync_joined_workspace_member_rbac_access_task_resolves_policy_once_across_batches(
    monkeypatch: pytest.MonkeyPatch,
    rbac_domain: RBACDomain,
    config_overrides: Callable[..., None],
    access_policy_pages: dict[int, JsonValue | Exception],
    already_included: bool,
) -> None:
    resources = [
        dto.ResourceWhitelistConfigResource(resource_type=dto.RBACResourceType.APP, resource_id=f"app-{index}")
        for index in (1, 2)
    ]

    def resource_batches(tenant_id: str, batch_size: int) -> Iterator[list[dto.ResourceWhitelistConfigResource]]:
        assert tenant_id == "tenant-1"
        assert batch_size == task_module.APP_RBAC_RESOURCE_CONFIG_BATCH_SIZE
        yield resources

    config_overrides(RBAC_AUTO_INCLUDE_APP_ACCESS_POLICY_KEY="app.can_preview")
    monkeypatch.setattr(task_module, "_iter_resource_config_batches", resource_batches)
    monkeypatch.setattr(task_module, "APP_RBAC_MEMBER_APPEND_BATCH_SIZE", 1)
    configs = dto.ResourceWhitelistConfigsResponse(
        data=[
            dto.ResourceWhitelistConfigItem(
                resource_type=resource.resource_type,
                resource_id=resource.resource_id,
                automatic_include_workspace_members=True,
            )
            for resource in resources
        ]
    )
    rbac_domain.transport.responses["/rbac/whitelist/configs"] = configs.model_dump(mode="json")
    access_policy_pages[1] = {
        "data": [{"id": "edit-id", "name": "Edit", "resource_type": "app", "policy_key": "app.can_edit"}],
        "pagination": {"current_page": 1, "total_pages": 2},
    }
    access_policy_pages[2] = {
        "data": [{"id": "preview-id", "name": "Preview", "resource_type": "app", "policy_key": "app.can_preview"}],
        "pagination": {"current_page": 2, "total_pages": 2},
    }
    policies_endpoint = "/rbac/access-policies"
    whitelist_endpoint = "/rbac/apps/whitelist"
    rbac_domain.transport.responses[whitelist_endpoint] = {
        "account_ids": ["member-1"] if already_included else ["other-member"]
    }

    sync_joined_workspace_member_rbac_access_task.run("tenant-1", "member-1", "actor-1")

    lookup, first_page, second_page, *resource_requests = rbac_domain.transport.requests
    assert lookup.endpoint == "/rbac/whitelist/configs"
    for request, page_number in ((first_page, 1), (second_page, 2)):
        assert (request.method, request.endpoint) == ("GET", policies_endpoint)
        assert request.params == {"resource_type": "app", "page_number": page_number}
    whitelists = [request for request in resource_requests if request.method == "GET"]
    appends = [request for request in resource_requests if request.method == "POST"]
    assert len(resource_requests) == (2 if already_included else 4)
    for request, index in zip(whitelists, (1, 2), strict=True):
        assert request.endpoint == whitelist_endpoint
        assert request.params == {"app_id": f"app-{index}"}
    expected_appends = () if already_included else (1, 2)
    for request, index in zip(appends, expected_appends, strict=True):
        assert request.endpoint == f"{whitelist_endpoint}/members/batch"
        assert request.json == {
            "data": [{"app_id": f"app-{index}", "account_ids": ["member-1"], "policy_id": "preview-id"}]
        }
    for request in rbac_domain.transport.requests:
        assert (request.tenant_id, request.account_id) == ("tenant-1", "actor-1")


def _seed_owner_lookup_memberships(domain: RBACDomain) -> None:
    with domain.sessions.begin() as session:
        for membership_id, tenant_id, account_id, role in (
            ("0", "other", "foreign-owner", TenantAccountRole.OWNER),
            ("1", "tenant-1", "member-0", TenantAccountRole.NORMAL),
            ("2", "tenant-1", "owner-1", TenantAccountRole.OWNER),
            ("3", "tenant-1", "owner-2", TenantAccountRole.OWNER),
        ):
            membership = TenantAccountJoin(tenant_id=tenant_id, account_id=account_id, role=role)
            membership.id = membership_id
            session.add(membership)


def test_sync_joined_workspace_member_rbac_access_task_acts_as_the_workspace_owner(
    monkeypatch: pytest.MonkeyPatch, rbac_domain: RBACDomain
) -> None:
    _seed_owner_lookup_memberships(rbac_domain)
    resource = dto.ResourceWhitelistConfigResource(resource_type=dto.RBACResourceType.APP, resource_id="app-1")

    def resource_batches(tenant_id: str, batch_size: int) -> Iterator[list[dto.ResourceWhitelistConfigResource]]:
        assert tenant_id == "tenant-1"
        assert batch_size == task_module.APP_RBAC_RESOURCE_CONFIG_BATCH_SIZE
        yield [resource]

    configs = dto.ResourceWhitelistConfigsResponse(
        data=[
            dto.ResourceWhitelistConfigItem(
                resource_type=resource.resource_type,
                resource_id=resource.resource_id,
                automatic_include_workspace_members=True,
            )
        ]
    )
    rbac_domain.transport.responses["/rbac/whitelist/configs"] = configs.model_dump(mode="json")
    monkeypatch.setattr(task_module, "_iter_resource_config_batches", resource_batches)

    sync_joined_workspace_member_rbac_access_task.run("tenant-1", "member-1")

    lookup, append = rbac_domain.transport.requests
    assert (lookup.endpoint, append.endpoint) == ("/rbac/whitelist/configs", "/rbac/apps/whitelist/members/batch")
    for request in (lookup, append):
        assert (request.tenant_id, request.account_id) == ("tenant-1", "owner-1")


def test_sync_joined_workspace_member_rbac_access_task_skips_a_workspace_without_owner(
    rbac_domain: RBACDomain,
) -> None:
    _seed_members(rbac_domain, ("acct-1",))

    sync_joined_workspace_member_rbac_access_task.run("tenant-1", "member-1")

    assert rbac_domain.transport.requests == []


def test_resource_id_batches_are_tenant_scoped_and_hold_no_connection_between_batches(
    rbac_domain: RBACDomain, sqlite_engine: Engine
) -> None:
    with rbac_domain.sessions.begin() as session:
        for app_id, tenant_id in (
            ("app-3", "tenant-1"),
            ("app-0", "other"),
            ("app-1", "tenant-1"),
            ("app-2", "tenant-1"),
        ):
            app = App(
                tenant_id=tenant_id,
                name=app_id,
                mode=AppMode.CHAT,
                created_by="actor-1",
                enable_api=True,
                enable_site=True,
            )
            app.id = app_id
            session.add(app)
    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)
    app_kind = task_module._WHITELIST_RESOURCE_KIND_BY_TYPE[dto.RBACResourceType.APP]

    batches: list[list[str]] = []
    for batch in app_kind.iter_id_batches("tenant-1", 2):
        assert pool.checkedout() == 0
        batches.append(batch)

    assert batches == [["app-1", "app-2"], ["app-3"]]
