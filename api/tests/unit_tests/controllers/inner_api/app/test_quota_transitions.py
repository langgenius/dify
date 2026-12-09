from collections.abc import Callable
from types import SimpleNamespace
from uuid import uuid4

import pytest
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import BadRequest, HTTPException, ServiceUnavailable, UnprocessableEntity

from controllers.inner_api.app import quota_transitions as controller
from controllers.inner_api.wraps import InnerApiUnauthorizedError
from extensions.application_services.app import AppServices
from models.app_quota import AppQuotaTransition
from tests.helpers.unit.model_factories import make_tenant


def test_billing_command_requires_internal_auth_and_opt_in(
    app: Flask,
    app_services: AppServices,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    tenant, change = uuid4(), uuid4()
    with sqlite_session_factory.begin() as s:
        s.add(make_tenant(tenant_id=str(tenant)))
    monkeypatch.setattr(controller, "application_services", lambda: SimpleNamespace(apps=app_services))
    config_overrides(
        INNER_API=True, INNER_API_KEY="service-key", DEPLOYMENT_EDITION="CLOUD", ENABLE_APP_QUOTA_DOWNGRADE_WRITES=False
    )
    endpoint = controller.WorkspaceAppQuotaTransition()
    payload = {
        "transition_id": str(change),
        "revision": 1,
        "target_limit": 5,
        "effective_at": "2020-01-02T00:00:00Z",
        "disable_excess": True,
        "preview": False,
    }
    headers = {"X-Inner-Api-Key": "service-key"}
    with app.test_request_context(method="POST", json=payload), pytest.raises(InnerApiUnauthorizedError):
        endpoint.post(tenant)
    with app.test_request_context(method="POST", json=payload, headers=headers), pytest.raises(ServiceUnavailable):
        endpoint.post(tenant)
    with app.test_request_context(method="POST", json={**payload, "preview": True}, headers=headers):
        assert endpoint.post(tenant)["outcome"] == "preview"
    config_overrides(ENABLE_APP_QUOTA_DOWNGRADE_WRITES=True, DEPLOYMENT_EDITION="COMMUNITY")
    with app.test_request_context(method="POST", json=payload, headers=headers), pytest.raises(ServiceUnavailable):
        endpoint.post(tenant)
    config_overrides(DEPLOYMENT_EDITION="CLOUD")
    invalid: list[tuple[dict[str, object], type[HTTPException]]] = [
        ({"target_limit": None}, BadRequest),
        ({"revision": 0}, UnprocessableEntity),
        ({"disable_excess": "yes"}, UnprocessableEntity),
        ({"effective_at": "2020-01-02T00:00:00.123Z"}, BadRequest),
        ({"effective_at": "2099-01-01T00:00:00Z"}, ServiceUnavailable),
    ]
    for extra, error in invalid:
        with app.test_request_context(method="POST", json={**payload, **extra}, headers=headers), pytest.raises(error):
            endpoint.post(tenant)
    with sqlite_session_factory() as s:
        assert s.get(AppQuotaTransition, (str(tenant), str(change))) is None
    with app.test_request_context(method="POST", json=payload, headers=headers):
        assert endpoint.post(tenant) == {
            "transition_id": str(change),
            "outcome": "applied",
            "disabled_apps": 0,
            "disabled_agents": 0,
            "adjustment_deadline": None,
        }
