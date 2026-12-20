"""ResourceAccessService.whitelist_config adds the auto-include policy name for the confirmation dialog."""

from dataclasses import dataclass, field
from typing import override

import pytest
from pydantic import JsonValue

from configs import dify_config
from machinery.context import RequestContext
from services.enterprise.base import EnterpriseRequest
from services.rbac import contracts as dto
from services.rbac.gateways import DeploymentRBACSettings
from tests.helpers.unit.rbac_fakes import RBACDomain, RBACTransport

CONTEXT = RequestContext("request", None, "actor", "workspace")
POLICIES_ENDPOINT = "/rbac/access-policies"


def _policy(policy_key: str, name: str) -> dict[str, JsonValue]:
    return {"id": f"id-{policy_key}", "resource_type": "app", "policy_key": policy_key, "name": name}


@dataclass
class _PagedTransport(RBACTransport):
    """Answers the access-policies endpoint page by page and other endpoints like RBACTransport."""

    policy_pages: list[JsonValue] = field(default_factory=list)

    @override
    def send(
        self,
        method: str,
        endpoint: str,
        *,
        tenant_id: str,
        account_id: str | None,
        json: dict[str, object] | None,
        params: dict[str, object] | None,
        timeout: float,
    ) -> JsonValue:
        response = super().send(
            method, endpoint, tenant_id=tenant_id, account_id=account_id, json=json, params=params, timeout=timeout
        )
        if endpoint != POLICIES_ENDPOINT:
            return response
        page = int(str((params or {}).get("page_number", 1)))
        return self.policy_pages[page - 1]

    @property
    def policy_requests(self) -> list[dict[str, object] | None]:
        return [request.params for request in self.requests if request.endpoint == POLICIES_ENDPOINT]


def _page(policy: dict[str, JsonValue], page: int, total_pages: int) -> JsonValue:
    return {"data": [policy], "pagination": {"current_page": page, "total_pages": total_pages}}


def _use(transport: RBACTransport, monkeypatch: pytest.MonkeyPatch) -> RBACTransport:
    monkeypatch.setattr(EnterpriseRequest, "send_inner_rbac_request", transport.send)
    return transport


def _whitelist_responses(enabled: bool) -> dict[str, JsonValue]:
    config: JsonValue = {"account_ids": [], "automatic_include_workspace_members": enabled}
    return {f"/rbac/{segment}/whitelist": config for segment in ("apps", "datasets", "agents")}


def test_whitelist_config_has_no_policy_name_for_the_default_policy(
    rbac_domain: RBACDomain, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dify_config, "RBAC_AUTO_INCLUDE_APP_ACCESS_POLICY_KEY", "default")
    transport = _use(RBACTransport(responses=_whitelist_responses(True)), monkeypatch)

    result = rbac_domain.rbac.resources.whitelist_config(CONTEXT, dto.RBACResourceType.APP, "app", language="ja-JP")

    assert result.automatic_include_workspace_members is True
    assert result.automatic_include_access_policy_name is None
    assert [request.endpoint for request in transport.requests] == ["/rbac/apps/whitelist"]


@pytest.mark.parametrize("enabled", [True, False])
def test_whitelist_config_returns_the_localized_name_of_the_configured_policy(
    rbac_domain: RBACDomain, monkeypatch: pytest.MonkeyPatch, enabled: bool
) -> None:
    monkeypatch.setattr(dify_config, "RBAC_AUTO_INCLUDE_DATASET_ACCESS_POLICY_KEY", "app.can_preview")
    transport = _PagedTransport(
        responses=_whitelist_responses(enabled),
        policy_pages=[
            _page(_policy("app.full_control", "Full Control"), 1, 2),
            _page(_policy("app.can_preview", "アプリをプレビュー"), 2, 2),
        ],
    )
    _use(transport, monkeypatch)

    result = rbac_domain.rbac.resources.whitelist_config(
        CONTEXT, dto.RBACResourceType.DATASET, "dataset", language="ja-JP"
    )

    assert result.automatic_include_workspace_members is enabled
    assert result.automatic_include_access_policy_name == "アプリをプレビュー"
    assert transport.policy_requests == [
        {"resource_type": "dataset", "page_number": 1, "language": "ja-JP"},
        {"resource_type": "dataset", "page_number": 2, "language": "ja-JP"},
    ]
    assert {request.account_id for request in transport.requests} == {"actor"}


def test_whitelist_config_has_no_policy_name_when_the_configured_key_is_missing(
    rbac_domain: RBACDomain, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dify_config, "RBAC_AUTO_INCLUDE_APP_ACCESS_POLICY_KEY", "app.can_preview")
    transport = _PagedTransport(
        responses=_whitelist_responses(True), policy_pages=[{"data": [_policy("app.full_control", "Full Control")]}]
    )
    _use(transport, monkeypatch)

    result = rbac_domain.rbac.resources.whitelist_config(CONTEXT, dto.RBACResourceType.APP, "app", language=None)

    assert result.automatic_include_access_policy_name is None
    assert len(transport.policy_requests) == 1


def test_whitelist_config_still_succeeds_when_the_policy_lookup_fails(
    rbac_domain: RBACDomain, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dify_config, "RBAC_AUTO_INCLUDE_AGENT_ACCESS_POLICY_KEY", "agent.can_view")

    @dataclass
    class _PolicyLookupFails(RBACTransport):
        @override
        def send(
            self,
            method: str,
            endpoint: str,
            *,
            tenant_id: str,
            account_id: str | None,
            json: dict[str, object] | None,
            params: dict[str, object] | None,
            timeout: float,
        ) -> JsonValue:
            if endpoint == POLICIES_ENDPOINT:
                raise RuntimeError("rbac unavailable")
            return super().send(
                method, endpoint, tenant_id=tenant_id, account_id=account_id, json=json, params=params, timeout=timeout
            )

    _use(_PolicyLookupFails(responses=_whitelist_responses(True)), monkeypatch)

    result = rbac_domain.rbac.resources.whitelist_config(CONTEXT, dto.RBACResourceType.AGENT, "agent", language=None)

    assert result.automatic_include_workspace_members is True
    assert result.automatic_include_access_policy_name is None


@pytest.mark.parametrize(
    ("kind", "setting"),
    [
        (dto.RBACResourceType.APP, "RBAC_AUTO_INCLUDE_APP_ACCESS_POLICY_KEY"),
        (dto.RBACResourceType.DATASET, "RBAC_AUTO_INCLUDE_DATASET_ACCESS_POLICY_KEY"),
        (dto.RBACResourceType.AGENT, "RBAC_AUTO_INCLUDE_AGENT_ACCESS_POLICY_KEY"),
    ],
)
def test_deployment_settings_read_the_auto_include_policy_key_per_resource_type(
    monkeypatch: pytest.MonkeyPatch, kind: dto.RBACResourceType, setting: str
) -> None:
    settings = DeploymentRBACSettings()

    monkeypatch.setattr(dify_config, setting, "default")
    assert settings.auto_include_policy_key(kind) is None

    monkeypatch.setattr(dify_config, setting, "custom.policy")
    assert settings.auto_include_policy_key(kind) == "custom.policy"
