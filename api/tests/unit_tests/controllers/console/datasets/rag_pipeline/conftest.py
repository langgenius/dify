"""Shared admission and persistence for pipeline console route tests."""

import json
from collections.abc import Callable

import pytest
from flask.testing import FlaskClient
from sqlalchemy.orm import Session, sessionmaker

from controllers.console import bp
from core.plugin.entities.plugin_daemon import PluginDatasourceProviderEntity
from core.plugin.impl.datasource import PluginDatasourceManager
from dify_app import DifyApp
from enums import DeploymentEdition
from enums.account import TenantAccountRole
from extensions import ext_login
from extensions.ext_application_services import build_application_services
from extensions.ext_redis import RedisClientWrapper
from libs.passport import PassportService
from libs.token import generate_csrf_token
from models.account import TenantAccountJoin
from models.dataset import Pipeline
from models.enums import PermissionEnum
from tests.helpers.unit.model_factories import make_account, make_dataset, make_tenant

TENANT = "00000000-0000-0000-0000-000000000001"
PIPELINE = "00000000-0000-0000-0000-000000000002"
ACTOR = "00000000-0000-0000-0000-000000000003"
DATASET = "00000000-0000-0000-0000-000000000004"
BASE = f"/console/api/rag/pipelines/{PIPELINE}"


@pytest.fixture(scope="module")
def _rag_pipeline_app() -> DifyApp:
    app = DifyApp(__name__)
    app.register_blueprint(bp)
    ext_login.init_app(app)
    return app


@pytest.fixture
def client(
    _rag_pipeline_app: DifyApp,
    config_overrides: Callable[..., None],
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, object],
    monkeypatch: pytest.MonkeyPatch,
) -> FlaskClient:
    monkeypatch.setattr(
        PluginDatasourceManager,
        "fetch_datasource_provider",
        lambda *_: PluginDatasourceProviderEntity.model_validate(
            {
                "provider": "docs",
                "plugin_id": "plugin",
                "plugin_unique_identifier": "plugin:1.0.0",
                "declaration": {
                    "provider_type": "online_document",
                    "datasources": [
                        {
                            "identity": {
                                "author": "docs",
                                "name": "pages",
                                "label": {"en_US": "Pages"},
                                "provider": "docs",
                            },
                            "description": {"en_US": "Pages"},
                            "parameters": [
                                {
                                    "name": name,
                                    "label": {"en_US": name},
                                    "description": {"en_US": name},
                                    "type": field_type,
                                }
                                for name, field_type in (("access", "secret-input"), ("title", "string"))
                            ],
                        }
                    ],
                    "identity": {
                        "name": "docs",
                        "author": "plugin",
                        "label": {"en_US": "Docs"},
                        "description": {"en_US": "Docs"},
                        "icon": "docs.svg",
                    },
                },
            }
        ),
    )
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        SECRET_KEY="pipeline-console-test-secret-of-32-bytes",
        CONSOLE_WEB_URL="http://localhost",
        CONSOLE_API_URL="http://localhost",
        COOKIE_DOMAIN="",
        LOGIN_DISABLED=False,
        RBAC_ENABLED=False,
    )
    with sqlite_session_factory.begin() as session:
        pipeline = Pipeline(tenant_id=TENANT, name="Pipeline", description="", created_by=ACTOR)
        pipeline.id = PIPELINE
        session.add_all(
            [
                make_tenant(tenant_id=TENANT),
                make_account(account_id=ACTOR),
                TenantAccountJoin(tenant_id=TENANT, account_id=ACTOR, current=True, role=TenantAccountRole.EDITOR),
                pipeline,
                make_dataset(
                    dataset_id=DATASET,
                    tenant_id=TENANT,
                    pipeline_id=PIPELINE,
                    created_by=ACTOR,
                    maintainer=ACTOR,
                    permission=PermissionEnum.ONLY_ME,
                ),
            ]
        )
    services = build_application_services(
        database_client=sqlite_session_factory,
        deployment_edition=DeploymentEdition.CLOUD,
        initialization_password="",
        redis=redis_transport[0],
    )
    monkeypatch.setitem(_rag_pipeline_app.extensions, "application_services", services)
    monkeypatch.setitem(_rag_pipeline_app.extensions, "account_identity_loader", services.accounts.identity.load_user)
    client = _rag_pipeline_app.test_client()
    client.set_cookie("access_token", PassportService().issue({"user_id": ACTOR}))
    csrf = generate_csrf_token(ACTOR)
    client.set_cookie("csrf_token", csrf)
    client.environ_base["HTTP_X_CSRF_TOKEN"] = csrf
    return client


@pytest.fixture
def pending_cache(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    values: dict[str, str] = {}
    held: set[str] = set()

    class Lease:
        def __init__(self, key: str) -> None:
            self.key = key

        def acquire(self) -> bool:
            if self.key in held:
                return False
            held.add(self.key)
            return True

        def release(self) -> None:
            held.remove(self.key)

    monkeypatch.setattr(RedisClientWrapper, "lock", lambda _self, key, **_: Lease(key))
    monkeypatch.setattr(RedisClientWrapper, "setex", lambda _self, key, _ttl, value: values.__setitem__(key, value))
    monkeypatch.setattr(RedisClientWrapper, "get", lambda _self, key: values.get(key))
    monkeypatch.setattr(RedisClientWrapper, "delete", lambda _self, key: values.pop(key, None))
    return values


def dsl_payload(version: str = "0.1.0") -> dict[str, str]:
    node = {
        "type": "knowledge-index",
        "chunk_structure": "text_model",
        "indexing_technique": "economy",
        "retrieval_model": {"search_method": "keyword_search", "top_k": 2},
    }
    edges: list[object] = []
    content = {
        "kind": "rag_pipeline",
        "version": version,
        "rag_pipeline": {"name": "Imported"},
        "workflow": {"graph": {"nodes": [{"id": "index", "data": node}], "edges": edges}},
    }
    return {"mode": "yaml-content", "yaml_content": json.dumps(content)}
