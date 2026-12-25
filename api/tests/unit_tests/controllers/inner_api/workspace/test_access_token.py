from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from inspect import unwrap
from uuid import UUID

import pytest
from flask import Flask
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from constants.resource_access_token import ResourceAccessTokenManagedBy, ResourceAccessTokenResourceType
from controllers.inner_api.workspace import access_token as controller
from controllers.inner_api.wraps import InnerApiUnauthorizedError
from extensions.application_services.resource_access_token import build_resource_access_token_service
from models.account import TenantAccountJoin, TenantAccountRole
from models.resource_access_token import ResourceAccessToken, ResourceAccessTokenRelation
from services.auth.resource_access_token_contracts import ResourceAccessTokenResource
from services.resource_access_token_service import ResourceAccessTokenService
from tests.helpers.unit.model_factories import make_account, make_app, make_dataset, make_tenant

TENANT_ID = "0dd1d570-cf7b-4bab-9c7f-84ebe6c36985"
OTHER_TENANT_ID = "1ee2e681-df8c-4cbc-8d8e-95fcf7d47096"
ACCOUNT_ID = "3a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
DATASET_ID = "5b3a1c2e-7f64-4c1d-9e0a-2f8b6d4c3a10"
APP_ID = "7c4b2d3f-8a75-4d2e-8f1b-3a9c7e5d4b21"
MISSING_DATASET_ID = "8d5c3e4a-9b86-4e3f-9a2c-4b0d8f6e5c32"
TOKEN_ID = UUID("9e8f7a6b-5c4d-4e3f-8a2b-1c0d9e8f7a6b")


@dataclass(frozen=True, slots=True)
class _AccessTokenApplicationServices:
    resource_access_tokens: ResourceAccessTokenService


@pytest.fixture
def access_tokens(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> ResourceAccessTokenService:
    service = build_resource_access_token_service(database_client=sqlite_session_factory)
    monkeypatch.setattr(
        controller,
        "application_services",
        lambda: _AccessTokenApplicationServices(resource_access_tokens=service),
    )
    return service


def _seed_workspace(session_factory: sessionmaker[Session]) -> None:
    with session_factory.begin() as session:
        session.add_all(
            [
                make_tenant(tenant_id=TENANT_ID),
                make_account(account_id=ACCOUNT_ID, email="owner@example.com"),
                TenantAccountJoin(tenant_id=TENANT_ID, account_id=ACCOUNT_ID, role=TenantAccountRole.OWNER),
                make_dataset(dataset_id=DATASET_ID, tenant_id=TENANT_ID, created_by=ACCOUNT_ID, enable_api=True),
            ]
        )


def _create(app: Flask, payload: dict[str, object]) -> tuple[dict[str, object], int]:
    post_handler: Callable[[controller.EnterpriseAccessTokenListApi], tuple[dict[str, object], int]] = unwrap(
        controller.EnterpriseAccessTokenListApi.post
    )
    with app.test_request_context(method="POST", json=payload):
        return post_handler(controller.EnterpriseAccessTokenListApi())


def _delete(app: Flask, token_id: UUID, *, query_string: str = "") -> dict[str, object]:
    delete_handler: Callable[[controller.EnterpriseAccessTokenApi, UUID], dict[str, object]] = unwrap(
        controller.EnterpriseAccessTokenApi.delete
    )
    path = f"/?{query_string}" if query_string else "/"
    with app.test_request_context(path, method="DELETE"):
        return delete_handler(controller.EnterpriseAccessTokenApi(), token_id)


def _appdeploy_payload() -> dict[str, object]:
    return {
        "tenant_id": TENANT_ID.upper(),
        "managed_by": "appdeploy",
        "name": "appdeploy",
        "resources": [{"type": "knowledge", "id": DATASET_ID}],
    }


def test_create_persists_managed_token_and_returns_the_secret_once(
    app: Flask,
    access_tokens: ResourceAccessTokenService,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    del access_tokens
    _seed_workspace(sqlite_session_factory)

    body, status_code = _create(app, _appdeploy_payload())

    assert status_code == 201
    token_id = body["id"]
    raw_secret = body["token"]
    assert isinstance(token_id, str)
    assert isinstance(raw_secret, str)
    UUID(token_id)
    assert raw_secret.startswith("sk-")

    with sqlite_session_factory.begin() as session:
        stored = session.get(ResourceAccessToken, token_id)
        assert stored is not None
        assert stored.tenant_id == TENANT_ID
        assert stored.managed_by == ResourceAccessTokenManagedBy.APPDEPLOY
        assert stored.name == "appdeploy"
        assert stored.created_by is None
        assert stored.token == raw_secret

        relations = session.scalars(
            select(ResourceAccessTokenRelation).where(ResourceAccessTokenRelation.token_id == token_id)
        ).all()
        assert len(relations) == 1
        assert relations[0].resource_type == ResourceAccessTokenResourceType.KNOWLEDGE
        assert relations[0].dataset_id == DATASET_ID
        assert relations[0].app_id is None

        assert ResourceAccessToken.__table__.c.managed_by.nullable is True
        unmanaged = ResourceAccessToken(
            tenant_id=TENANT_ID,
            name="legacy-nullable",
            track_id="track-legacy-nullable",
            token="hashed-legacy-token",
            created_by=None,
        )
        session.add(unmanaged)
        session.flush()
        unmanaged.managed_by = None
        session.flush()
        session.expire(unmanaged)
        assert unmanaged.managed_by is None


@pytest.mark.parametrize(
    "payload",
    [
        {**_appdeploy_payload(), "resources": []},
        {**_appdeploy_payload(), "resources": [{"type": "knowledge", "id": "not-a-uuid"}]},
        {**_appdeploy_payload(), "managed_by": "plugin"},
    ],
)
def test_create_rejects_malformed_payload_before_the_service(
    app: Flask,
    access_tokens: ResourceAccessTokenService,
    sqlite_session_factory: sessionmaker[Session],
    payload: dict[str, object],
) -> None:
    del access_tokens
    _seed_workspace(sqlite_session_factory)

    with pytest.raises(controller.InvalidAccessTokenRequestError):
        _create(app, payload)

    with sqlite_session_factory() as session:
        assert session.scalars(select(ResourceAccessToken)).all() == []


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (
            {
                "tenant_id": TENANT_ID,
                "managed_by": "user",
                "name": "missing-creator",
                "resources": [{"type": "knowledge", "id": DATASET_ID}],
            },
            controller.InvalidAccessTokenRequestError,
        ),
        (
            {
                "tenant_id": TENANT_ID,
                "managed_by": "appdeploy",
                "name": "missing-dataset",
                "resources": [{"type": "knowledge", "id": MISSING_DATASET_ID}],
            },
            controller.AccessTokenResourceNotFoundError,
        ),
        (
            {
                "tenant_id": TENANT_ID,
                "managed_by": "user",
                "name": "disabled-app-api",
                "created_by": ACCOUNT_ID,
                "resources": [{"type": "app", "id": APP_ID}],
            },
            controller.AccessTokenResourceUnavailableError,
        ),
    ],
)
def test_create_maps_service_errors(
    app: Flask,
    access_tokens: ResourceAccessTokenService,
    sqlite_session_factory: sessionmaker[Session],
    payload: dict[str, object],
    expected: type[Exception],
) -> None:
    del access_tokens
    _seed_workspace(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        session.add(make_app(app_id=APP_ID, tenant_id=TENANT_ID, enable_api=False))

    with pytest.raises(expected):
        _create(app, payload)


def test_delete_is_scoped_to_the_tenant_and_appdeploy_tokens(
    app: Flask,
    access_tokens: ResourceAccessTokenService,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _seed_workspace(sqlite_session_factory)
    other_dataset_id = "6c4b2d3f-8a75-4d2e-8f1b-3a9c7e5d4b22"
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_tenant(tenant_id=OTHER_TENANT_ID, name="Other Workspace"),
                make_dataset(
                    dataset_id=other_dataset_id,
                    tenant_id=OTHER_TENANT_ID,
                    created_by=ACCOUNT_ID,
                    enable_api=True,
                ),
            ]
        )

    managed = access_tokens.create_for_enterprise(
        tenant_id=TENANT_ID,
        managed_by=ResourceAccessTokenManagedBy.APPDEPLOY,
        name="appdeploy",
        created_by=None,
        resources=(ResourceAccessTokenResource(ResourceAccessTokenResourceType.KNOWLEDGE, DATASET_ID),),
    )
    user_token = access_tokens.create_for_enterprise(
        tenant_id=TENANT_ID,
        managed_by=ResourceAccessTokenManagedBy.USER,
        name="member-token",
        created_by=ACCOUNT_ID,
        resources=(ResourceAccessTokenResource(ResourceAccessTokenResourceType.KNOWLEDGE, DATASET_ID),),
    )
    other_tenant_token = access_tokens.create_for_enterprise(
        tenant_id=OTHER_TENANT_ID,
        managed_by=ResourceAccessTokenManagedBy.APPDEPLOY,
        name="other-appdeploy",
        created_by=None,
        resources=(ResourceAccessTokenResource(ResourceAccessTokenResourceType.KNOWLEDGE, other_dataset_id),),
    )

    result = _delete(app, UUID(managed.token_id), query_string=f"tenant_id={TENANT_ID}")
    assert result == {"message": "access token deleted."}
    assert _delete(app, UUID(managed.token_id), query_string=f"tenant_id={TENANT_ID}") == {
        "message": "access token deleted."
    }

    _delete(app, UUID(user_token.token_id), query_string=f"tenant_id={TENANT_ID}")
    _delete(app, UUID(other_tenant_token.token_id), query_string=f"tenant_id={TENANT_ID}")

    with sqlite_session_factory() as session:
        assert session.get(ResourceAccessToken, managed.token_id) is None
        assert (
            session.scalars(
                select(ResourceAccessTokenRelation).where(ResourceAccessTokenRelation.token_id == managed.token_id)
            ).all()
            == []
        )
        assert session.get(ResourceAccessToken, user_token.token_id) is not None
        assert session.get(ResourceAccessToken, other_tenant_token.token_id) is not None


def test_delete_requires_tenant_id(app: Flask, access_tokens: ResourceAccessTokenService) -> None:
    del access_tokens
    with pytest.raises(controller.InvalidAccessTokenRequestError):
        _delete(app, TOKEN_ID)


def test_create_requires_inner_api_key(
    app: Flask,
    access_tokens: ResourceAccessTokenService,
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
) -> None:
    del access_tokens
    _seed_workspace(sqlite_session_factory)
    config_overrides(INNER_API=True, INNER_API_KEY="secret", DEPLOYMENT_EDITION="CLOUD")
    with app.test_request_context(method="POST", json=_appdeploy_payload()):
        with pytest.raises(InnerApiUnauthorizedError):
            controller.EnterpriseAccessTokenListApi().post()

    with sqlite_session_factory() as session:
        assert session.scalars(select(ResourceAccessToken)).all() == []
