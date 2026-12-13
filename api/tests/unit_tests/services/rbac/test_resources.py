"""ResourceAccessService.whitelist_config adds the auto-include policy name for the confirmation dialog."""

from dataclasses import dataclass, field
from unittest.mock import MagicMock

import pytest

from configs import dify_config
from machinery.context import RequestContext
from services.rbac import contracts as dto
from services.rbac.gateways import DeploymentRBACSettings
from services.rbac.resources import ResourceAccessService

CONTEXT = RequestContext("request", None, "actor", "workspace")


def _policy(policy_key: str, name: str) -> dto.AccessPolicy:
    return dto.AccessPolicy(id=f"id-{policy_key}", resource_type="app", policy_key=policy_key, name=name)


@dataclass
class _Settings:
    policy_key: str | None
    kinds: list[dto.RBACResourceType] = field(default_factory=list)

    def auto_include_policy_key(self, kind: dto.RBACResourceType) -> str | None:
        self.kinds.append(kind)
        return self.policy_key


def _service(policies: MagicMock, settings: _Settings, *, enabled: bool = True) -> ResourceAccessService:
    resource = MagicMock()
    resource.whitelist_config.return_value = dto.ResourceWhitelistConfig(automatic_include_workspace_members=enabled)
    clients = MagicMock()
    clients.resource.return_value = resource
    return ResourceAccessService(
        clients=clients,
        members=MagicMock(),
        apps=MagicMock(),
        datasets=MagicMock(),
        initializer=MagicMock(),
        policies=policies,
        settings=settings,
    )


def test_whitelist_config_has_no_policy_name_for_the_default_policy() -> None:
    policies = MagicMock()
    settings = _Settings(policy_key=None)

    result = _service(policies, settings).whitelist_config(CONTEXT, dto.RBACResourceType.APP, "app", language="ja-JP")

    assert result.automatic_include_workspace_members is True
    assert result.automatic_include_access_policy_name is None
    assert settings.kinds == [dto.RBACResourceType.APP]
    policies.list.assert_not_called()


@pytest.mark.parametrize("enabled", [True, False])
def test_whitelist_config_returns_the_localized_name_of_the_configured_policy(enabled: bool) -> None:
    policies = MagicMock()
    policies.list.side_effect = [
        dto.Paginated[dto.AccessPolicy](
            data=[_policy("app.full_control", "Full Control")],
            pagination=dto.Pagination(current_page=1, total_pages=2),
        ),
        dto.Paginated[dto.AccessPolicy](
            data=[_policy("app.can_preview", "アプリをプレビュー")],
            pagination=dto.Pagination(current_page=2, total_pages=2),
        ),
    ]

    result = _service(policies, _Settings(policy_key="app.can_preview"), enabled=enabled).whitelist_config(
        CONTEXT, dto.RBACResourceType.DATASET, "dataset", language="ja-JP"
    )

    assert result.automatic_include_workspace_members is enabled
    assert result.automatic_include_access_policy_name == "アプリをプレビュー"
    assert [call.kwargs["options"].page_number for call in policies.list.call_args_list] == [1, 2]
    first_call = policies.list.call_args_list[0]
    assert first_call.args == ("workspace", "actor")
    assert first_call.kwargs["resource_type"] == dto.RBACResourceType.DATASET
    assert first_call.kwargs["language"] == "ja-JP"


def test_whitelist_config_has_no_policy_name_when_the_configured_key_is_missing() -> None:
    policies = MagicMock()
    policies.list.return_value = dto.Paginated[dto.AccessPolicy](
        data=[_policy("app.full_control", "Full Control")], pagination=None
    )

    result = _service(policies, _Settings(policy_key="app.can_preview")).whitelist_config(
        CONTEXT, dto.RBACResourceType.APP, "app", language=None
    )

    assert result.automatic_include_access_policy_name is None
    policies.list.assert_called_once()


def test_whitelist_config_still_succeeds_when_the_policy_lookup_fails() -> None:
    policies = MagicMock()
    policies.list.side_effect = RuntimeError("rbac unavailable")

    result = _service(policies, _Settings(policy_key="app.can_preview")).whitelist_config(
        CONTEXT, dto.RBACResourceType.AGENT, "agent", language=None
    )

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
