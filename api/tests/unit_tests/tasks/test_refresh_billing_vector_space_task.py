from collections.abc import Callable
from unittest.mock import patch

import pytest

from enums import DeploymentEdition
from tasks.refresh_billing_vector_space_task import (
    refresh_billing_vector_space_task,
)


@pytest.fixture(autouse=True)
def _cloud_edition(config_overrides: Callable[..., None]) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)


def test_refresh_failure_schedules_retry() -> None:
    error = RuntimeError("billing unavailable")

    with (
        patch(
            "tasks.refresh_billing_vector_space_task.BillingService.invalidate_vector_space_cache",
            side_effect=error,
        ),
        patch.object(refresh_billing_vector_space_task, "retry", side_effect=RuntimeError("retry scheduled")) as retry,
        pytest.raises(RuntimeError, match="retry scheduled"),
    ):
        refresh_billing_vector_space_task.run("tenant-1")

    retry.assert_called_once_with(exc=error, countdown=30)
