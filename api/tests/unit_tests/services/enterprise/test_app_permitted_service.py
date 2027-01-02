from unittest.mock import patch

import pytest

from services.enterprise.app_permitted_service import list_permitted_apps
from services.entities.app_entities import PermittedAppsPage
from services.errors.app import PermittedAppsUnavailableError
from services.errors.enterprise import EnterpriseAPIError

WRAPPER = "services.enterprise.app_permitted_service.EnterpriseService.WebAppAuth.list_externally_accessible_apps"


def test_list_permitted_apps_decodes_camelcase_response() -> None:
    fake_body = {"data": [{"appId": "a"}, {"appId": "b"}], "total": 7, "hasMore": True}
    with patch(WRAPPER, return_value=fake_body) as m:
        page = list_permitted_apps(page=1, limit=10)

    assert page == PermittedAppsPage(app_ids=["a", "b"], total=7, has_more=True)
    m.assert_called_once_with(page=1, limit=10, mode=None, name=None)


def test_list_permitted_apps_passes_filters_and_handles_empty_response() -> None:
    fake_body: dict[str, object] = {"data": [], "total": 0, "hasMore": False}
    with patch(WRAPPER, return_value=fake_body) as m:
        page = list_permitted_apps(page=2, limit=5, mode="workflow", name="alpha")

    m.assert_called_once_with(page=2, limit=5, mode="workflow", name="alpha")
    assert page == PermittedAppsPage(app_ids=[], total=0, has_more=False)


@pytest.mark.parametrize("status_code", [500, 401])
def test_list_permitted_apps_unavailable_on_ee_error(status_code: int) -> None:
    with patch(WRAPPER, side_effect=EnterpriseAPIError("boom", status_code=status_code)):
        with pytest.raises(PermittedAppsUnavailableError):
            list_permitted_apps(page=1, limit=10)
