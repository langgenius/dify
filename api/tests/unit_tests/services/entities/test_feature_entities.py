import pytest

from services.entities.feature_entities import FeatureModel, LicenseLimitationModel


@pytest.mark.parametrize(
    ("enabled", "size", "limit", "required", "expected"),
    [
        (False, 5, 10, 3, True),
        (False, 5, 10, 10, True),
        (True, 5, 0, 3, True),
        (True, 5, 0, 100, True),
        (True, 5, 10, 3, True),
        (True, 5, 10, 5, True),
        (True, 5, 10, 1, True),
        (True, 8, 10, 3, False),
        (True, 8, 10, 2, True),
        (True, 8, 10, 1, True),
        (True, 7, 10, 3, True),
    ],
)
def test_license_limitation_availability(
    enabled: bool,
    size: int,
    limit: int,
    required: int,
    expected: bool,
) -> None:
    limitation = LicenseLimitationModel(enabled=enabled, size=size, limit=limit)

    assert limitation.is_available(required) is expected


def test_feature_response_exposes_subscription_without_legacy_billing_switch() -> None:
    features = FeatureModel(billing={"subscription": {"plan": "professional", "interval": "month"}})

    assert features.model_dump(mode="json")["billing"] == {
        "subscription": {"plan": "professional", "interval": "month"},
    }
