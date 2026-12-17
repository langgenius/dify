from collections.abc import Callable
from dataclasses import dataclass
from unittest.mock import Mock, patch

import httpx
import pytest
from pytest_mock import MockerFixture

from enums import CloudPlan, DeploymentEdition, HostedTrialProvider
from services import feature_service as feature_service_module
from services.account_education_service import EDUCATION_EDITIONS
from services.billing_client import billing, transport
from services.entities.feature_entities import FeatureModel, LimitationModel, Quota
from services.errors.billing import BillingUpstreamInvalidResponseError, BillingUpstreamUnavailableError
from services.feature_service import FeatureService, ProviderCatalogBilling, WorkflowPublishEntitlement
from services.system_feature_service import SystemFeatureService
from tests.helpers import billing_builders as builders


@pytest.mark.parametrize("edition", [DeploymentEdition.COMMUNITY, DeploymentEdition.ENTERPRISE])
def test_local_workflow_publish_entitlement_never_calls_billing(
    config_overrides: Callable[..., None], edition: DeploymentEdition
) -> None:
    config_overrides(DEPLOYMENT_EDITION=edition)
    with patch(
        "services.feature_service.BillingService.get_info",
        side_effect=AssertionError("unexpected billing lookup"),
    ):
        assert FeatureService.get_workflow_publish_entitlement("tenant-1") is None


@pytest.mark.parametrize(("plan", "depth"), [("sandbox", 30), ("professional", 100), ("team", 150)])
def test_cloud_workflow_publish_entitlement_reads_subscription_info(
    config_overrides: Callable[..., None], plan: str, depth: int
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    with patch(
        "services.feature_service.BillingService.get_info",
        return_value=builders.subscription_info(plan, workflow_max_tree_depth=depth),
    ) as get_info:
        assert FeatureService.get_workflow_publish_entitlement("tenant-1") == WorkflowPublishEntitlement(
            plan=CloudPlan(plan),
            workflow_max_tree_depth=depth,
        )
    get_info.assert_called_once_with("tenant-1", exclude_vector_space=True)


def test_cloud_workflow_publish_entitlement_requires_a_positive_limit(config_overrides: Callable[..., None]) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    with (
        patch(
            "services.feature_service.BillingService.get_info",
            return_value=builders.subscription_info(workflow_max_tree_depth=0),
        ),
        pytest.raises(BillingUpstreamInvalidResponseError),
    ):
        FeatureService.get_workflow_publish_entitlement("tenant-1")


def test_get_features_rejects_non_positive_cloud_workflow_depth(config_overrides: Callable[..., None]) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    with (
        patch(
            "services.feature_service.BillingService.get_info",
            return_value=builders.subscription_info("professional", workflow_max_tree_depth=0),
        ),
        patch(
            "services.feature_service.BillingService.get_quota_info",
            return_value=billing.QuotaGetInfoReply(
                trigger_event=billing.QuotaFeatureInfo(usage=0, limit=0, reset_date=0),
                api_rate_limit=billing.QuotaFeatureInfo(usage=0, limit=0, reset_date=0),
                app_runs=None,
            ),
        ),
        pytest.raises(BillingUpstreamInvalidResponseError),
    ):
        FeatureService.get_features("tenant-1", exclude_vector_space=True)


def test_education_feature_is_disabled_by_default() -> None:
    assert FeatureModel().education.enabled is False


@pytest.mark.parametrize(
    ("edition", "expected"),
    [(DeploymentEdition.CLOUD, True), (DeploymentEdition.COMMUNITY, False), (DeploymentEdition.ENTERPRISE, False)],
)
def test_knowledge_subscription_limits_are_cloud_only(
    config_overrides: Callable[..., None], edition: DeploymentEdition, expected: bool
) -> None:
    config_overrides(DEPLOYMENT_EDITION=edition)
    assert FeatureService.has_knowledge_subscription_limits() is expected


@pytest.mark.parametrize(
    ("edition", "plan", "enabled", "expected", "upgrade_available"),
    [
        (DeploymentEdition.CLOUD, CloudPlan.SANDBOX, True, False, True),
        (DeploymentEdition.CLOUD, CloudPlan.SANDBOX, False, False, False),
        (DeploymentEdition.CLOUD, CloudPlan.PROFESSIONAL, True, True, False),
        (DeploymentEdition.CLOUD, CloudPlan.TEAM, True, True, False),
        (DeploymentEdition.CLOUD, CloudPlan.TEAM, False, False, False),
        (DeploymentEdition.COMMUNITY, CloudPlan.SANDBOX, True, True, False),
        (DeploymentEdition.ENTERPRISE, CloudPlan.SANDBOX, True, True, False),
        (DeploymentEdition.COMMUNITY, CloudPlan.SANDBOX, False, False, False),
    ],
)
def test_workflow_collaboration_feature_and_upgrade_use_the_loaded_plan(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    edition: DeploymentEdition,
    plan: CloudPlan,
    enabled: bool,
    expected: bool,
    upgrade_available: bool,
) -> None:
    config_overrides(DEPLOYMENT_EDITION=edition, ENABLE_COLLABORATION_MODE=enabled)
    billing_calls: list[str] = []

    def fill_billing(features: FeatureModel, tenant_id: str, exclude_vector_space: bool = False) -> None:
        assert exclude_vector_space is False
        billing_calls.append(tenant_id)
        features.billing.subscription.plan = plan

    def fail_extra_plan_lookup(_tenant_id: str) -> CloudPlan:
        raise AssertionError("the loaded plan should be reused")

    monkeypatch.setattr(FeatureService, "_fulfill_params_from_billing_api", fill_billing)
    monkeypatch.setattr(FeatureService, "get_workspace_plan", fail_extra_plan_lookup)
    monkeypatch.setattr(feature_service_module.EnterpriseService, "get_workspace_info", lambda _tenant_id: {})

    features = FeatureService.get_features("tenant-1")

    assert features.workflow_collaboration_enabled is expected
    assert features.workflow_collaboration_upgrade_available is upgrade_available
    assert billing_calls == (["tenant-1"] if edition == DeploymentEdition.CLOUD else [])


@pytest.mark.parametrize(
    ("edition", "plan", "enabled", "expected", "upgrade_available"),
    [
        (DeploymentEdition.CLOUD, CloudPlan.SANDBOX, True, False, True),
        (DeploymentEdition.CLOUD, CloudPlan.SANDBOX, False, False, False),
        (DeploymentEdition.CLOUD, CloudPlan.PROFESSIONAL, True, True, False),
        (DeploymentEdition.CLOUD, CloudPlan.TEAM, True, True, False),
        (DeploymentEdition.CLOUD, CloudPlan.TEAM, False, False, False),
        (DeploymentEdition.ENTERPRISE, CloudPlan.SANDBOX, True, True, False),
        (DeploymentEdition.ENTERPRISE, CloudPlan.SANDBOX, False, False, False),
        (DeploymentEdition.COMMUNITY, CloudPlan.SANDBOX, True, False, False),
    ],
)
def test_evaluation_feature_and_upgrade_use_the_loaded_plan(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    edition: DeploymentEdition,
    plan: CloudPlan,
    enabled: bool,
    expected: bool,
    upgrade_available: bool,
) -> None:
    config_overrides(DEPLOYMENT_EDITION=edition, ENABLE_EVALUATION=enabled)

    def fill_billing(features: FeatureModel, *_args: object, **_kwargs: object) -> None:
        features.billing.subscription.plan = plan

    def fail_extra_plan_lookup(_tenant_id: str) -> CloudPlan:
        raise AssertionError("the loaded plan should be reused")

    monkeypatch.setattr(FeatureService, "_fulfill_params_from_billing_api", fill_billing)
    monkeypatch.setattr(FeatureService, "get_workspace_plan", fail_extra_plan_lookup)
    monkeypatch.setattr(feature_service_module.EnterpriseService, "get_workspace_info", lambda _tenant_id: {})

    features = FeatureService.get_features("tenant-1")

    assert features.evaluation_enabled is expected
    assert features.evaluation_upgrade_available is upgrade_available
    assert FeatureService.is_evaluation_supported() is (enabled and edition != DeploymentEdition.COMMUNITY)


@pytest.mark.parametrize(
    ("edition", "plan", "enabled", "expected"),
    [
        (DeploymentEdition.CLOUD, CloudPlan.SANDBOX, True, False),
        (DeploymentEdition.CLOUD, CloudPlan.PROFESSIONAL, True, True),
        (DeploymentEdition.CLOUD, CloudPlan.PROFESSIONAL, False, False),
        (DeploymentEdition.ENTERPRISE, None, True, True),
        (DeploymentEdition.COMMUNITY, None, True, False),
    ],
)
def test_can_use_evaluation_looks_up_the_plan_only_when_enabled_on_cloud(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    edition: DeploymentEdition,
    plan: CloudPlan | None,
    enabled: bool,
    expected: bool,
) -> None:
    config_overrides(DEPLOYMENT_EDITION=edition, ENABLE_EVALUATION=enabled)
    plan_lookups: list[str] = []

    def get_workspace_plan(tenant_id: str) -> CloudPlan:
        plan_lookups.append(tenant_id)
        assert plan is not None
        return plan

    monkeypatch.setattr(FeatureService, "get_workspace_plan", get_workspace_plan)

    assert FeatureService.can_use_evaluation("tenant-1") is expected
    assert plan_lookups == (["tenant-1"] if enabled and edition == DeploymentEdition.CLOUD else [])


@pytest.mark.parametrize(
    "capability",
    [FeatureService.can_install_local_plugin_package, FeatureService.can_debug_plugin],
)
@pytest.mark.parametrize(
    ("edition", "plan", "expected"),
    [
        (DeploymentEdition.CLOUD, CloudPlan.SANDBOX, False),
        (DeploymentEdition.CLOUD, CloudPlan.PROFESSIONAL, True),
        (DeploymentEdition.CLOUD, CloudPlan.TEAM, True),
        (DeploymentEdition.COMMUNITY, None, True),
        (DeploymentEdition.ENTERPRISE, None, True),
    ],
)
def test_can_install_local_plugin_package_and_debug_gate_cloud_sandbox_only(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    capability: Callable[[str], bool],
    edition: DeploymentEdition,
    plan: CloudPlan | None,
    expected: bool,
) -> None:
    config_overrides(DEPLOYMENT_EDITION=edition)
    plan_lookups: list[str] = []

    def get_workspace_plan(tenant_id: str) -> CloudPlan:
        plan_lookups.append(tenant_id)
        assert plan is not None
        return plan

    monkeypatch.setattr(FeatureService, "get_workspace_plan", get_workspace_plan)

    assert capability("tenant-1") is expected
    assert plan_lookups == (["tenant-1"] if edition == DeploymentEdition.CLOUD else [])


@pytest.mark.parametrize(
    "capability",
    [FeatureService.can_install_local_plugin_package, FeatureService.can_debug_plugin],
)
def test_can_install_local_plugin_package_and_debug_deny_empty_tenant_on_cloud(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    capability: Callable[[str], bool],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)

    def fail_lookup(_tenant_id: str) -> CloudPlan:
        raise AssertionError("billing must not be queried for an empty tenant")

    monkeypatch.setattr(FeatureService, "get_workspace_plan", fail_lookup)

    assert capability("") is False


@pytest.mark.parametrize(
    "capability",
    [FeatureService.can_install_local_plugin_package, FeatureService.can_debug_plugin],
)
def test_can_install_local_plugin_package_and_debug_propagate_billing_failures(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    capability: Callable[[str], bool],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    error = BillingUpstreamUnavailableError("billing unavailable")

    def fail_lookup(_tenant_id: str) -> CloudPlan:
        raise error

    monkeypatch.setattr(FeatureService, "get_workspace_plan", fail_lookup)

    with pytest.raises(BillingUpstreamUnavailableError) as exc_info:
        capability("tenant-1")

    assert exc_info.value is error


@pytest.mark.parametrize(
    ("edition", "plan", "expected"),
    [
        (DeploymentEdition.CLOUD, CloudPlan.SANDBOX, False),
        (DeploymentEdition.CLOUD, CloudPlan.PROFESSIONAL, True),
        (DeploymentEdition.CLOUD, CloudPlan.TEAM, True),
        (DeploymentEdition.COMMUNITY, None, True),
        (DeploymentEdition.ENTERPRISE, None, True),
    ],
)
def test_get_features_exposes_plugin_install_and_debug_flags_without_extra_plan_lookup(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    edition: DeploymentEdition,
    plan: CloudPlan | None,
    expected: bool,
) -> None:
    config_overrides(DEPLOYMENT_EDITION=edition)

    def fill_billing(features: FeatureModel, *_args: object, **_kwargs: object) -> None:
        assert edition == DeploymentEdition.CLOUD
        assert plan is not None
        features.billing.subscription.plan = plan

    def fail_extra_plan_lookup(_tenant_id: str) -> CloudPlan:
        raise AssertionError("get_features must reuse the loaded subscription plan")

    monkeypatch.setattr(FeatureService, "_fulfill_params_from_billing_api", fill_billing)
    monkeypatch.setattr(FeatureService, "get_workspace_plan", fail_extra_plan_lookup)
    monkeypatch.setattr(feature_service_module.EnterpriseService, "get_workspace_info", lambda _tenant_id: {})

    features = FeatureService.get_features("tenant-1")

    assert features.plugin_local_package_install_enabled is expected
    assert features.plugin_github_install_enabled is expected
    assert features.plugin_debug_enabled is expected


@pytest.mark.parametrize("plan", list(CloudPlan))
def test_get_workspace_plan_reads_one_cloud_subscription(
    monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None], plan: CloudPlan
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    calls: list[tuple[str, bool]] = []

    def get_info(tenant_id: str, exclude_vector_space: bool = False) -> billing.GetSubscriptionInfoReply:
        calls.append((tenant_id, exclude_vector_space))
        return builders.subscription_info(plan.value)

    monkeypatch.setattr(feature_service_module.BillingService, "get_info", get_info)

    assert FeatureService.get_workspace_plan("tenant-1") is plan
    assert calls == [("tenant-1", True)]


@pytest.mark.parametrize("edition", [DeploymentEdition.COMMUNITY, DeploymentEdition.ENTERPRISE])
def test_get_workspace_plan_is_none_outside_cloud(
    monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None], edition: DeploymentEdition
) -> None:
    config_overrides(DEPLOYMENT_EDITION=edition)

    def get_info(*_args: object, **_kwargs: object) -> billing.GetSubscriptionInfoReply:
        raise AssertionError("billing must not be queried")

    monkeypatch.setattr(feature_service_module.BillingService, "get_info", get_info)

    assert FeatureService.get_workspace_plan("tenant-1") is None


def test_get_workspace_plan_propagates_billing_failures(
    monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    error = BillingUpstreamUnavailableError("billing unavailable")

    def get_info(*_args: object, **_kwargs: object) -> billing.GetSubscriptionInfoReply:
        raise error

    monkeypatch.setattr(feature_service_module.BillingService, "get_info", get_info)

    with pytest.raises(BillingUpstreamUnavailableError) as exc_info:
        FeatureService.get_workspace_plan("tenant-1")

    assert exc_info.value is error


@pytest.mark.parametrize("edition", list(DeploymentEdition))
def test_education_is_advertised_only_where_its_endpoints_exist(
    config_overrides: Callable[..., None], edition: DeploymentEdition
) -> None:
    """The frontend gates its /account/education* calls on this flag, and the admission
    decorator answers 404 on every edition outside EDUCATION_EDITIONS."""
    config_overrides(DEPLOYMENT_EDITION=edition, EDUCATION_ENABLED=True)

    with patch("services.feature_service.EnterpriseService.get_workspace_info", return_value={}):
        features = FeatureService.get_features("")

    assert features.education.enabled is (edition in EDUCATION_EDITIONS)


@pytest.mark.parametrize("edition", list(DeploymentEdition))
def test_agent_preview_feature_matches_the_chat_admission_policy(
    config_overrides: Callable[..., None], edition: DeploymentEdition
) -> None:
    config_overrides(DEPLOYMENT_EDITION=edition)

    with patch("services.feature_service.EnterpriseService.get_workspace_info", return_value={}):
        features = FeatureService.get_features("")

    expected = edition in {DeploymentEdition.CLOUD, DeploymentEdition.ENTERPRISE}
    assert FeatureService.is_agent_preview_enabled() is expected
    assert features.agent_preview_enabled is expected


def test_education_stays_disabled_on_cloud_without_the_env_flag(
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, EDUCATION_ENABLED=False)

    features = FeatureService.get_features("")

    assert features.education.enabled is False


@dataclass(frozen=True)
class HumanInputEmailDeliveryCase:
    name: str
    deployment_edition: DeploymentEdition
    tenant_id: str | None
    plan: CloudPlan
    expected: bool


CASES = [
    HumanInputEmailDeliveryCase(
        name="enterprise_edition",
        deployment_edition=DeploymentEdition.ENTERPRISE,
        tenant_id=None,
        plan=CloudPlan.SANDBOX,
        expected=True,
    ),
    HumanInputEmailDeliveryCase(
        name="community_edition",
        deployment_edition=DeploymentEdition.COMMUNITY,
        tenant_id=None,
        plan=CloudPlan.SANDBOX,
        expected=True,
    ),
    HumanInputEmailDeliveryCase(
        name="cloud_edition_requires_tenant",
        deployment_edition=DeploymentEdition.CLOUD,
        tenant_id=None,
        plan=CloudPlan.PROFESSIONAL,
        expected=False,
    ),
    HumanInputEmailDeliveryCase(
        name="professional_plan",
        deployment_edition=DeploymentEdition.CLOUD,
        tenant_id="tenant-1",
        plan=CloudPlan.PROFESSIONAL,
        expected=True,
    ),
    HumanInputEmailDeliveryCase(
        name="team_plan",
        deployment_edition=DeploymentEdition.CLOUD,
        tenant_id="tenant-1",
        plan=CloudPlan.TEAM,
        expected=True,
    ),
    HumanInputEmailDeliveryCase(
        name="sandbox_plan",
        deployment_edition=DeploymentEdition.CLOUD,
        tenant_id="tenant-1",
        plan=CloudPlan.SANDBOX,
        expected=False,
    ),
]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_resolve_human_input_email_delivery_enabled_matrix(
    config_overrides: Callable[..., None],
    case: HumanInputEmailDeliveryCase,
) -> None:
    config_overrides(DEPLOYMENT_EDITION=case.deployment_edition)
    features = FeatureModel()
    features.billing.subscription.plan = case.plan

    result = FeatureService._resolve_human_input_email_delivery_enabled(
        features=features,
        tenant_id=case.tenant_id,
    )

    assert result is case.expected


def test_get_vector_space_converts_billing_float_size(
    monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    monkeypatch.setattr(
        feature_service_module.BillingService,
        "get_vector_space",
        lambda _tenant_id: builders.vector_space(size=5120.75, limit=20480),
    )

    result = FeatureService.get_vector_space("tenant-1")

    assert result.size == 5120
    assert result.limit == 20480
    assert result.usage_unknown is False


def test_get_vector_space_preserves_unknown_usage(
    monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    monkeypatch.setattr(
        feature_service_module.BillingService,
        "get_vector_space",
        lambda _tenant_id: builders.vector_space(size=0.0, limit=50, usage_unknown=True),
    )

    result = FeatureService.get_vector_space("tenant-1")

    assert result.size == 0
    assert result.limit == 50
    assert result.usage_unknown is True


@pytest.mark.parametrize(
    ("deployment_edition", "tenant_id", "plan", "expected"),
    [
        (DeploymentEdition.COMMUNITY, "tenant-1", CloudPlan.PROFESSIONAL, 15),
        (DeploymentEdition.ENTERPRISE, "tenant-1", CloudPlan.PROFESSIONAL, 15),
        (DeploymentEdition.CLOUD, None, CloudPlan.PROFESSIONAL, 15),
        (DeploymentEdition.CLOUD, "tenant-1", CloudPlan.SANDBOX, 15),
        (DeploymentEdition.CLOUD, "tenant-1", CloudPlan.PROFESSIONAL, 50),
        (DeploymentEdition.CLOUD, "tenant-1", CloudPlan.TEAM, 50),
    ],
)
def test_get_knowledge_file_size_limit(
    mocker: MockerFixture,
    config_overrides: Callable[..., None],
    deployment_edition: DeploymentEdition,
    tenant_id: str | None,
    plan: CloudPlan,
    expected: int,
) -> None:
    config_overrides(
        DEPLOYMENT_EDITION=deployment_edition,
        UPLOAD_FILE_SIZE_LIMIT=15,
        KNOWLEDGE_UPLOAD_FILE_SIZE_LIMIT_FOR_PAID_PLAN=50,
    )
    get_info = mocker.patch.object(
        feature_service_module.BillingService, "get_info", return_value=builders.subscription_info(plan)
    )

    assert FeatureService.get_knowledge_file_size_limit(tenant_id) == expected

    if deployment_edition == DeploymentEdition.CLOUD and tenant_id:
        get_info.assert_called_once_with(tenant_id, exclude_vector_space=True)
    else:
        get_info.assert_not_called()


def test_paid_knowledge_file_size_limit_never_reduces_default(
    monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
) -> None:
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        UPLOAD_FILE_SIZE_LIMIT=100,
        KNOWLEDGE_UPLOAD_FILE_SIZE_LIMIT_FOR_PAID_PLAN=50,
    )
    monkeypatch.setattr(
        feature_service_module.BillingService,
        "get_info",
        lambda *_args, **_kwargs: builders.subscription_info("professional"),
    )

    assert FeatureService.get_knowledge_file_size_limit("tenant-1") == 100


@pytest.mark.parametrize(
    ("edition", "plan", "expected"),
    [
        (DeploymentEdition.COMMUNITY, CloudPlan.SANDBOX, True),
        (DeploymentEdition.ENTERPRISE, CloudPlan.SANDBOX, True),
        (DeploymentEdition.CLOUD, CloudPlan.SANDBOX, False),
        (DeploymentEdition.CLOUD, CloudPlan.PROFESSIONAL, True),
    ],
)
def test_site_import_entitlement(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    edition: DeploymentEdition,
    plan: CloudPlan,
    expected: bool,
) -> None:
    config_overrides(DEPLOYMENT_EDITION=edition)
    get_plan = Mock(return_value=plan)
    monkeypatch.setattr(FeatureService, "get_workspace_plan", get_plan)

    assert FeatureService.can_import_premium_site_settings("tenant-1") is expected
    assert get_plan.call_count == (1 if edition == DeploymentEdition.CLOUD else 0)


@pytest.mark.parametrize("edition", [DeploymentEdition.COMMUNITY, DeploymentEdition.ENTERPRISE])
def test_get_features_reports_plan_quotas_as_unlimited_outside_cloud(
    monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None], edition: DeploymentEdition
) -> None:
    """Non-Cloud editions report unlimited quotas without a Billing subscription."""
    config_overrides(DEPLOYMENT_EDITION=edition)
    monkeypatch.setattr(feature_service_module.EnterpriseService, "get_workspace_info", lambda _tenant_id: {})

    features = FeatureService.get_features("tenant-1")

    for quota in (features.members, features.apps, features.annotation_quota_limit, features.documents_upload_quota):
        assert (quota.size, quota.limit) == (0, 0)
    assert features.vector_space is not None
    assert features.vector_space.limit == -1
    assert (features.trigger_event.limit, features.trigger_event.reset_date) == (-1, -1)
    assert (features.api_rate_limit.limit, features.api_rate_limit.reset_date) == (-1, -1)
    assert features.app_runs == Quota(usage=0, limit=-1, reset_date=-1)


@pytest.mark.parametrize("edition", [DeploymentEdition.COMMUNITY, DeploymentEdition.ENTERPRISE])
def test_get_vector_space_is_unlimited_outside_cloud(
    config_overrides: Callable[..., None], edition: DeploymentEdition
) -> None:
    config_overrides(DEPLOYMENT_EDITION=edition)

    result = FeatureService.get_vector_space("tenant-1")

    assert (result.size, result.limit, result.usage_unknown) == (0, -1, False)


def test_skill_feature_is_disabled_by_default() -> None:
    assert FeatureModel().enable_skill is True


def test_skill_feature_follows_env_config(config_overrides: Callable[..., None]) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY, ENABLE_SKILL=True)

    features = FeatureService.get_features("")

    assert features.enable_skill is True


@pytest.mark.parametrize("enabled", [True, False])
def test_knowledge_fs_feature_follows_deployment_availability(
    config_overrides: Callable[..., None], enabled: bool
) -> None:
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
        KNOWLEDGE_FS_ENABLED=enabled,
        KNOWLEDGE_FS_COMMUNITY_DEV_ENABLED=True,
    )

    features = FeatureService.get_features("")

    assert features.enable_knowledge_fs is enabled


def test_get_public_system_features_excludes_trial_models() -> None:
    result = SystemFeatureService.get_public_system_features().model_dump()

    assert "trial_models" not in result


def test_get_trial_models_returns_providers_with_paid_or_trial_enabled(
    config_overrides: Callable[..., None],
) -> None:
    values: dict[str, object] = {}
    for provider in HostedTrialProvider:
        values[f"HOSTED_{provider.config_key}_PAID_ENABLED"] = False
        values[f"HOSTED_{provider.config_key}_TRIAL_ENABLED"] = False

    values.update(
        HOSTED_OPENAI_PAID_ENABLED=True,
        HOSTED_OPENAI_TRIAL_ENABLED=True,
        HOSTED_XAI_PAID_ENABLED=True,
        DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
    )
    config_overrides(**values)

    result = FeatureService.get_trial_models("tenant_1")

    assert result == [
        HostedTrialProvider.OPENAI.value,
        HostedTrialProvider.X.value,
    ]


@pytest.mark.parametrize(
    ("plan", "expected"),
    [
        (CloudPlan.SANDBOX, [HostedTrialProvider.OPENAI.value]),
        (CloudPlan.PROFESSIONAL, [HostedTrialProvider.X.value]),
    ],
)
def test_get_trial_models_filters_providers_by_workspace_plan(
    config_overrides: Callable[..., None],
    plan: CloudPlan,
    expected: list[str],
) -> None:
    values: dict[str, object] = {}
    for provider in HostedTrialProvider:
        values[f"HOSTED_{provider.config_key}_PAID_ENABLED"] = False
        values[f"HOSTED_{provider.config_key}_TRIAL_ENABLED"] = False
    values.update(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        HOSTED_OPENAI_TRIAL_ENABLED=True,
        HOSTED_XAI_PAID_ENABLED=True,
    )
    config_overrides(**values)
    with patch.object(
        billing, "subscription_get_subscription_info", return_value=builders.subscription_info(plan)
    ) as subscription:
        result = FeatureService.get_trial_models("tenant_1")

    assert result == expected
    subscription.assert_called_once_with(tenant_id="tenant_1", exclude_vector_space=True)


@pytest.mark.parametrize("enabled", [False, True])
def test_non_cloud_provider_settings_do_not_require_billing(
    config_overrides: Callable[..., None], enabled: bool
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY, MODEL_LB_ENABLED=enabled)
    with patch.object(
        billing, "subscription_get_subscription_info", side_effect=AssertionError("unexpected Billing read")
    ):
        catalog = ProviderCatalogBilling("workspace")
        assert catalog.load_balancing_enabled is enabled
        assert catalog.balance is None


def test_trial_models_hide_hosted_credits_when_billing_is_unavailable(config_overrides: Callable[..., None]) -> None:
    """Unknown eligibility must not expose either of the deployment's enabled credit pools."""
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, HOSTED_OPENAI_TRIAL_ENABLED=True, HOSTED_OPENAI_PAID_ENABLED=True
    )
    with patch.object(
        billing, "subscription_get_subscription_info", side_effect=billing.BillingSubscriptionUpstreamUnavailableError()
    ):
        assert FeatureService.get_trial_models("tenant-1") == []


@pytest.mark.parametrize(
    ("quota_fields", "expected"),
    [
        pytest.param({}, None, id="older-billing"),
        pytest.param({"app_runs": None}, None, id="unconfigured"),
        pytest.param(
            {"app_runs": {"usage": "42", "limit": "500", "reset_date": "1798761600"}},
            Quota(usage=42, limit=500, reset_date=1798761600),
            id="monthly",
        ),
        pytest.param(
            {"app_runs": {"usage": "0", "limit": "0", "reset_date": "1798761600"}},
            Quota(usage=0, limit=0, reset_date=1798761600),
            id="zero-capacity",
        ),
        pytest.param(
            {"app_runs": {"usage": "42", "limit": "-1", "reset_date": "-1"}},
            Quota(usage=42, limit=-1, reset_date=-1),
            id="unlimited",
        ),
    ],
)
def test_get_features_reads_app_runs_from_the_workspace_quota_snapshot(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    quota_fields: dict[str, object],
    expected: Quota | None,
) -> None:
    """Cloud preserves each Billing quota independently without an extra read or charge."""
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        BILLING_API_URL="http://billing/v1",
        BILLING_QUOTA_API_URL="http://quota/v1",
    )
    replies = {
        "/v1/subscription/info": builders.subscription_info().model_dump(mode="json"),
        "/v1/quota/info": {
            "trigger_event": {"usage": "1", "limit": "3000", "reset_date": "-1"},
            "api_rate_limit": {"usage": "2", "limit": "5000", "reset_date": "1798675200"},
            **quota_fields,
        },
    }
    paths: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        """Serve only the snapshots for the requested workspace."""
        assert request.method == "GET"
        assert request.url.params["tenant_id"] == "tenant-1"
        paths.append(request.url.path)
        return httpx.Response(200, json=replies[request.url.path])

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr(transport, "_http_client", client)
        features = FeatureService.get_features("tenant-1", exclude_vector_space=True)

    assert sorted(paths) == sorted(replies)
    assert features.trigger_event == Quota(usage=1, limit=3000, reset_date=-1)
    assert features.api_rate_limit == Quota(usage=2, limit=5000, reset_date=1798675200)
    assert features.app_runs == expected
    assert ("app_runs" in features.model_dump()) is (expected is not None)


def test_get_features_exclude_vector_space_sets_vector_space_to_none(config_overrides: Callable[..., None]) -> None:
    tenant_id = "tenant-id"
    billing_info = builders.subscription_info(
        subscription=builders.subscription_plan("professional", interval="month", education=True),
        members=billing.SubscriptionQuota(size=1, limit=10),
        apps=billing.SubscriptionQuota(size=2, limit=20),
        documents_upload_quota=billing.SubscriptionQuota(size=3, limit=100),
        annotation_quota_limit=billing.SubscriptionQuota(size=4, limit=50),
        can_replace_logo=True,
        model_load_balancing_enabled=True,
        knowledge_pipeline_publish_enabled=True,
        next_credit_reset_date=1775001600,
        workflow_max_tree_depth=150,
    )

    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        CAN_REPLACE_LOGO=False,
        MODEL_LB_ENABLED=False,
        EDUCATION_ENABLED=False,
    )
    with (
        patch("services.feature_service.BillingService.get_info", return_value=billing_info) as get_info,
        patch(
            "services.feature_service.BillingService.get_quota_info",
            return_value=billing.QuotaGetInfoReply(
                trigger_event=billing.QuotaFeatureInfo(usage=1, limit=3000, reset_date=0),
                api_rate_limit=billing.QuotaFeatureInfo(usage=2, limit=5000, reset_date=0),
                app_runs=None,
            ),
        ),
    ):
        features = FeatureService.get_features(tenant_id, exclude_vector_space=True)

    assert features.vector_space is None
    assert features.billing.subscription.plan == CloudPlan.PROFESSIONAL
    assert features.billing.subscription.interval == "month"
    assert features.education.activated is True
    assert (features.members.size, features.members.limit) == (1, 10)
    assert (features.apps.size, features.apps.limit) == (2, 20)
    assert (features.documents_upload_quota.size, features.documents_upload_quota.limit) == (3, 100)
    assert (features.annotation_quota_limit.size, features.annotation_quota_limit.limit) == (4, 50)
    assert features.can_replace_logo is True
    assert features.model_load_balancing_enabled is True
    assert features.knowledge_pipeline.publish_enabled is True
    assert features.next_credit_reset_date == 1775001600
    assert features.workflow_max_tree_depth == 150
    get_info.assert_called_once_with(tenant_id, exclude_vector_space=True)


def test_full_features_keep_treating_unknown_vector_usage_as_zero() -> None:
    vector_space = LimitationModel()

    FeatureService._fulfill_vector_space_from_billing_info(
        vector_space,
        builders.subscription_info(vector_space=builders.vector_space(size=0.0, limit=50, usage_unknown=True)),
    )

    assert vector_space.size == 0
    assert vector_space.limit == 50


@pytest.mark.parametrize(
    "edition",
    [DeploymentEdition.COMMUNITY, DeploymentEdition.ENTERPRISE],
)
def test_can_modify_model_load_balancing_allows_non_cloud_without_billing(
    edition: DeploymentEdition,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=edition, MODEL_LB_ENABLED=False)

    with patch("services.feature_service.BillingService.get_info") as get_info:
        assert FeatureService.can_modify_model_load_balancing("tenant-1") is True

    get_info.assert_not_called()


@pytest.mark.parametrize("enabled", [True, False])
def test_can_modify_model_load_balancing_reads_cloud_entitlement_flag(
    enabled: bool,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    info = builders.subscription_info(model_load_balancing_enabled=enabled)

    with patch("services.feature_service.BillingService.get_info", return_value=info) as get_info:
        assert FeatureService.can_modify_model_load_balancing("tenant-1") is enabled

    get_info.assert_called_once_with("tenant-1", exclude_vector_space=True)


def test_can_modify_model_load_balancing_rejects_empty_tenant_on_cloud(
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)

    with patch("services.feature_service.BillingService.get_info") as get_info:
        assert FeatureService.can_modify_model_load_balancing("") is False

    get_info.assert_not_called()


def test_can_modify_model_load_balancing_propagates_billing_errors_on_cloud(
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)

    with (
        patch(
            "services.feature_service.BillingService.get_info",
            side_effect=BillingUpstreamUnavailableError("billing down"),
        ),
        pytest.raises(BillingUpstreamUnavailableError),
    ):
        FeatureService.can_modify_model_load_balancing("tenant-1")


@pytest.mark.parametrize("model_lb_enabled", [True, False])
def test_get_model_load_balancing_read_policy_follows_env_outside_cloud(
    model_lb_enabled: bool,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY, MODEL_LB_ENABLED=model_lb_enabled)

    with patch("services.feature_service.BillingService.get_info") as get_info:
        policy = FeatureService.get_model_load_balancing_read_policy("tenant-1")

    assert policy.effective is model_lb_enabled
    assert policy.allow_inherit_init is True
    get_info.assert_not_called()


@pytest.mark.parametrize("enabled", [True, False])
def test_get_model_load_balancing_read_policy_follows_cloud_entitlement(
    enabled: bool,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    info = builders.subscription_info(model_load_balancing_enabled=enabled)

    with patch("services.feature_service.BillingService.get_info", return_value=info) as get_info:
        policy = FeatureService.get_model_load_balancing_read_policy("tenant-1")

    assert policy.effective is enabled
    assert policy.allow_inherit_init is enabled
    get_info.assert_called_once_with("tenant-1", exclude_vector_space=True)


def test_get_model_load_balancing_read_policy_degrades_to_read_only_when_billing_unavailable(
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)

    with patch(
        "services.feature_service.BillingService.get_info",
        side_effect=BillingUpstreamUnavailableError("billing down"),
    ):
        policy = FeatureService.get_model_load_balancing_read_policy("tenant-1")

    assert policy.effective is False
    assert policy.allow_inherit_init is False
