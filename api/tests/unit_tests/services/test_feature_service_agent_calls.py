"""Use the deployment-owned quotas before the Call repository acquires locks."""

import pytest

from enums import DeploymentEdition
from services.billing_client.billing import SubscriptionPlanItem
from services.billing_service import BillingService
from services.feature_service import FeatureService
from tests.helpers.unit.config_override import apply_config_overrides


@pytest.mark.parametrize("edition", [DeploymentEdition.COMMUNITY, DeploymentEdition.ENTERPRISE])
def test_self_hosted_agent_calls_use_the_deployment_limit(
    monkeypatch: pytest.MonkeyPatch, edition: DeploymentEdition
) -> None:
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=edition, AGENT_CALL_CONCURRENT_LIMIT=6)

    def unexpected_plan_lookup(_tenant_ids: tuple[str, ...]) -> dict[str, SubscriptionPlanItem]:
        pytest.fail("self-hosted Call scheduling must not consult Billing")

    monkeypatch.setattr(BillingService, "get_plan_bulk_with_cache", unexpected_plan_lookup)
    assert FeatureService.get_agent_call_concurrent_limit("workspace") == 6


def test_cloud_agent_calls_use_backend_plan_limits_and_degrade_to_the_lowest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    apply_config_overrides(
        monkeypatch,
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        AGENT_CALL_SAAS_CONCURRENT_LIMITS={"sandbox": 2, "team": 9},
    )
    plans = {
        "team": SubscriptionPlanItem(plan="team", expiration_date=0),
        "unmapped": SubscriptionPlanItem(plan="professional", expiration_date=0),
    }
    requested: list[tuple[str, ...]] = []

    def get_plans(tenant_ids: tuple[str, ...]) -> dict[str, SubscriptionPlanItem]:
        requested.append(tenant_ids)
        return {tenant_id: plans[tenant_id] for tenant_id in tenant_ids if tenant_id in plans}

    monkeypatch.setattr(BillingService, "get_plan_bulk_with_cache", get_plans)

    assert FeatureService.get_agent_call_concurrent_limit("team") == 9
    assert FeatureService.get_agent_call_concurrent_limit("unmapped") == 2
    assert FeatureService.get_agent_call_concurrent_limit("missing") == 2
    assert requested == [("team",), ("unmapped",), ("missing",)]
