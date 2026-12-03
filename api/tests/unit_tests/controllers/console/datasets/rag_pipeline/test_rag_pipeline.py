from __future__ import annotations

import json
from inspect import unwrap
from typing import Never
from unittest.mock import PropertyMock, patch

import pytest
import yaml
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from controllers.console import console_ns
from controllers.console.datasets.rag_pipeline import rag_pipeline as module
from controllers.console.datasets.rag_pipeline.rag_pipeline import (
    CustomizedPipelineTemplateApi,
    CustomizedPipelineTemplatePayload,
    PipelineTemplateListApi,
    PipelineTemplateListQuery,
    PublishCustomizedPipelineTemplateApi,
)
from core.helper import encrypter
from core.plugin.impl.exc import PluginNotFoundError
from core.plugin.impl.tool import PluginToolManager
from core.rbac import RBACPermission
from models.account import Account
from models.dataset import Dataset, PipelineCustomizedTemplate
from services.entities.feature_entities import FeatureModel
from services.entities.knowledge_entities.rag_pipeline_entities import PipelineTemplateInfoEntity
from services.feature_service import FeatureService
from services.plugin.dependencies_analysis import DependenciesAnalysisService
from tests.helpers.unit.controllers.rbac_introspection import rbac_checks
from tests.helpers.unit.model_factories import make_account

from .conftest import ACTOR, BASE, DATASET, PIPELINE, TENANT, dsl_payload


def _template_item() -> dict[str, object]:
    return {
        "id": "template-1",
        "name": "Template",
        "icon": {"icon": "book", "icon_type": "emoji", "icon_background": "#fff"},
        "description": "Description",
        "position": 1,
        "chunk_structure": "general",
    }


def _payload() -> dict[str, object]:
    return {
        "name": "Updated template",
        "description": "Updated description",
        "icon_info": {"icon": "book", "icon_type": "emoji", "icon_background": "#fff"},
    }


def _account() -> Account:
    return make_account(name="Test User", email="test@example.com")


class TestPipelineTemplateListApi:
    def test_get_uses_query_defaults_and_serializes_nullable_fields(self, app: Flask, sqlite_engine: Engine) -> None:
        api = PipelineTemplateListApi()
        method = unwrap(api.get)
        tenant_id = "tenant-1"
        service_calls: list[tuple[str, str, str]] = []

        def get_pipeline_templates(
            *, type: str, language: str, current_tenant_id: str, session: Session
        ) -> dict[str, object]:
            del session
            service_calls.append((type, language, current_tenant_id))
            return {"pipeline_templates": [_template_item()]}

        with (
            Session(sqlite_engine) as session,
            app.test_request_context("/rag/pipeline/templates"),
            patch.object(module.RagPipelineService, "get_pipeline_templates", side_effect=get_pipeline_templates),
        ):
            response, status = method(api, PipelineTemplateListQuery(), session, tenant_id)

        assert status == 200
        assert service_calls == [("built-in", "en-US", tenant_id)]
        assert response == {
            "pipeline_templates": [
                {
                    **_template_item(),
                    "copyright": None,
                    "privacy_policy": None,
                }
            ]
        }

    def test_get_passes_explicit_query_to_service(self, app: Flask, sqlite_engine: Engine) -> None:
        api = PipelineTemplateListApi()
        method = unwrap(api.get)
        tenant_id = "tenant-1"
        service_calls: list[tuple[str, str, str]] = []

        def get_pipeline_templates(
            *, type: str, language: str, current_tenant_id: str, session: Session
        ) -> dict[str, object]:
            del session
            service_calls.append((type, language, current_tenant_id))
            return {"pipeline_templates": []}

        with (
            Session(sqlite_engine) as session,
            app.test_request_context("/rag/pipeline/templates?type=customized&language=ja-JP"),
            patch.object(module.RagPipelineService, "get_pipeline_templates", side_effect=get_pipeline_templates),
        ):
            response, status = method(
                api, PipelineTemplateListQuery(type="customized", language="ja-JP"), session, tenant_id
            )

        assert status == 200
        assert response == {"pipeline_templates": []}
        assert service_calls == [("customized", "ja-JP", tenant_id)]


class TestCustomizedPipelineTemplateApi:
    def test_patch_validates_payload_and_returns_empty_204(self, app: Flask, unbound_session: Session) -> None:
        api = CustomizedPipelineTemplateApi()
        method = unwrap(api.patch)
        payload = _payload()
        account = _account()
        tenant_id = "tenant-1"
        service_calls: list[tuple[str, PipelineTemplateInfoEntity, Account, str]] = []

        def update_template(
            template_id: str,
            template_info: PipelineTemplateInfoEntity,
            current_user: Account,
            current_tenant_id: str,
            *,
            session: Session,
        ) -> None:
            assert session is unbound_session
            service_calls.append((template_id, template_info, current_user, current_tenant_id))

        with (
            app.test_request_context("/rag/pipeline/customized/templates/template-1", method="PATCH", json=payload),
            patch.object(type(console_ns), "payload", new_callable=PropertyMock, return_value=payload),
            patch.object(module.RagPipelineService, "update_customized_pipeline_template", side_effect=update_template),
        ):
            response, status = method(
                api,
                CustomizedPipelineTemplatePayload.model_validate(payload),
                unbound_session,
                tenant_id,
                account,
                "template-1",
            )

        assert (response, status) == ("", 204)
        assert len(service_calls) == 1
        template_id, template_info, current_user, current_tenant_id = service_calls[0]
        assert template_id == "template-1"
        assert current_user is account
        assert current_tenant_id == tenant_id
        assert template_info.name == "Updated template"
        assert template_info.description == "Updated description"
        assert template_info.icon_info.model_dump() == {
            "icon": "book",
            "icon_background": "#fff",
            "icon_type": "emoji",
            "icon_url": None,
        }

    def test_patch_defaults_missing_icon_info_before_service_call(self, app: Flask, unbound_session: Session) -> None:
        api = CustomizedPipelineTemplateApi()
        method = unwrap(api.patch)
        payload: dict[str, object] = {
            "name": "Updated template",
            "description": "Updated description",
        }
        account = _account()
        tenant_id = "tenant-1"
        service_calls: list[tuple[str, PipelineTemplateInfoEntity, Account, str]] = []

        def update_template(
            template_id: str,
            template_info: PipelineTemplateInfoEntity,
            current_user: Account,
            current_tenant_id: str,
            *,
            session: Session,
        ) -> None:
            assert session is unbound_session
            service_calls.append((template_id, template_info, current_user, current_tenant_id))

        with (
            app.test_request_context("/rag/pipeline/customized/templates/template-1", method="PATCH", json=payload),
            patch.object(type(console_ns), "payload", new_callable=PropertyMock, return_value=payload),
            patch.object(module.RagPipelineService, "update_customized_pipeline_template", side_effect=update_template),
        ):
            response, status = method(
                api,
                CustomizedPipelineTemplatePayload.model_validate(payload),
                unbound_session,
                tenant_id,
                account,
                "template-1",
            )

        assert (response, status) == ("", 204)
        assert len(service_calls) == 1
        template_id, template_info, current_user, current_tenant_id = service_calls[0]
        assert template_id == "template-1"
        assert current_user is account
        assert current_tenant_id == tenant_id
        assert template_info.icon_info.model_dump() == {
            "icon": "",
            "icon_background": None,
            "icon_type": None,
            "icon_url": None,
        }

    def test_delete_returns_empty_204(self, app: Flask, unbound_session: Session) -> None:
        api = CustomizedPipelineTemplateApi()
        method = unwrap(api.delete)
        tenant_id = "tenant-1"
        deleted_templates: list[tuple[str, str]] = []

        def delete_template(template_id: str, current_tenant_id: str, *, session: Session) -> None:
            assert session is unbound_session
            deleted_templates.append((template_id, current_tenant_id))

        with (
            app.test_request_context("/rag/pipeline/customized/templates/template-1", method="DELETE"),
            patch.object(module.RagPipelineService, "delete_customized_pipeline_template", side_effect=delete_template),
        ):
            response, status = method(api, unbound_session, tenant_id, "template-1")

        assert (response, status) == ("", 204)
        assert deleted_templates == [("template-1", tenant_id)]


def test_published_template_uses_published_graph_metadata_and_masks_secrets(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    features = FeatureModel()
    features.knowledge_pipeline.publish_enabled = True
    monkeypatch.setattr(FeatureService, "get_features", lambda *_, **__: features)
    url = BASE + "/customized/publish"
    payload = {"name": "Template", "icon_info": {"icon": "book"}}
    draft_url = BASE + "/workflows/draft"
    graph = json.loads(dsl_payload()["yaml_content"])["workflow"]["graph"]
    secret = {
        "id": "00000000-0000-0000-0000-000000000022",
        "name": "TOKEN",
        "value_type": "secret",
        "value": "publish-fixture-key",
    }
    monkeypatch.setattr(encrypter, "encrypt_token", lambda tenant_id, token: f"{tenant_id}:{token}")
    monkeypatch.setattr(encrypter, "decrypt_token", lambda tenant_id, token: token.removeprefix(f"{tenant_id}:"))
    assert (
        client.post(
            draft_url,
            json={
                "graph": graph,
                "environment_variables": [secret],
                "conversation_variables": [{**secret, "value": "published-conversation-key"}],
            },
        ).status_code
        == 200
    )
    assert client.post(url, json=payload).status_code == 404
    assert client.post(BASE + "/workflows/publish").status_code == 200
    imported = dsl_payload()
    spec = json.loads(imported["yaml_content"])
    spec["rag_pipeline"]["description"] = "Unpublished description"
    spec["workflow"]["graph"]["nodes"][0]["data"]["title"] = "Unpublished edit"
    overwrite = client.post(
        "/console/api/rag/pipelines/imports",
        json={**imported, "yaml_content": json.dumps(spec), "pipeline_id": PIPELINE},
    )
    assert overwrite.status_code == 200, overwrite.get_json()
    response = client.post(url, json=payload)
    assert response.status_code == 204, response.get_json(silent=True)
    assert client.post(url, json=payload).status_code == 400
    with sqlite_session_factory.begin() as session:
        template = session.scalars(select(PipelineCustomizedTemplate)).one()
        assert "Unpublished description" not in template.yaml_content
        assert "Unpublished edit" not in template.yaml_content
        assert "publish-fixture-key" not in template.yaml_content
        assert "published-conversation-key" not in template.yaml_content
        assert yaml.safe_load(template.yaml_content)["workflow"]["environment_variables"][0]["value"] == ""


def test_existing_template_detail_and_download_redact_plugin_inputs_and_credentials(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    old = json.loads(dsl_payload()["yaml_content"])
    old["workflow"]["conversation_variables"] = [
        {"name": "TOKEN", "value_type": "secret", "value": "old-conversation-key"}
    ]
    old["workflow"]["graph"]["nodes"].append(
        {
            "data": {
                "type": "http-request",
                "headers": (
                    "Authorization:Bearer old-header-key\nX-Token:{{#env.PRIVATE#}}\nContent-Type:application/json"
                ),
            }
        }
    )
    old["workflow"]["environment_variables"] = [
        {"name": "PUBLIC", "value_type": "string", "value": "visible"},
        {"name": "PRIVATE", "value_type": "secret", "value": "old-fixture-secret"},
    ]
    old["workflow"]["graph"]["nodes"].append(
        {"id": "tool", "data": {"type": "tool", "credential_id": "old-fixture-credential"}}
    )
    schema = [{"name": "key", "type": "secret-input", "default": "old-fixture-plugin-key"}]
    old["workflow"]["graph"]["nodes"].extend(
        [
            {
                "data": {
                    "type": "tool",
                    "paramSchemas": schema,
                    "tool_configurations": {"key": {"type": "constant", "value": "old-fixture-plugin-key"}},
                }
            },
            {
                "data": {
                    "type": "agent",
                    "agent_parameters": {
                        "selected_tools": {
                            "value": [
                                {
                                    "schemas": schema,
                                    "settings": {
                                        "key": {"value": {"type": "mixed", "value": "old-fixture-plugin-key"}}
                                    },
                                }
                            ]
                        }
                    },
                }
            },
        ]
    )
    for version in ("plugin:1.0.0", "plugin:removed"):
        old["workflow"]["graph"]["nodes"].append(
            {
                "data": {
                    "type": "datasource",
                    "plugin_id": "plugin",
                    "provider_name": "docs",
                    "datasource_name": "pages",
                    "plugin_unique_identifier": version,
                    "datasource_parameters": {
                        "access": {"type": "constant", "value": "old-datasource-secret"},
                        "title": {"type": "constant", "value": version},
                        "saved_ref": {"type": "variable", "value": ["env", "PRIVATE"]},
                    },
                }
            }
        )
    old["workflow"]["graph"]["nodes"].append(
        {
            "data": {
                "type": "agent",
                "agent_parameters": {
                    "selected_tools": {
                        "value": [
                            {
                                "tool_name": "search",
                                "provider_name": "org/missing/tools",
                                "settings": {"access": {"value": {"type": "mixed", "value": "old-schema-less-key"}}},
                                "parameters": {"query": {"value": {"type": "mixed", "value": "{{#env.PRIVATE#}}"}}},
                            }
                        ]
                    }
                },
            }
        }
    )
    for api_key in ("old-fixture-http-key", "{{#env.PRIVATE#}}"):
        old["workflow"]["graph"]["nodes"].append(
            {"data": {"type": "http-request", "authorization": {"type": "api-key", "config": {"api_key": api_key}}}}
        )
    with sqlite_session_factory.begin() as session:
        template = PipelineCustomizedTemplate(
            name="Existing",
            description="",
            tenant_id=TENANT,
            icon={},
            language="en-US",
            created_by=ACTOR,
            yaml_content=yaml.safe_dump(old),
            install_count=0,
            position=1,
            chunk_structure="text_model",
        )
        session.add(template)
        session.flush()
        template_id = template.id
    detail_url = f"/console/api/rag/pipeline/templates/{template_id}?type=customized"
    export_url = f"/console/api/rag/pipeline/customized/templates/{template_id}"

    def missing_provider(*_args: object, **_kwargs: object) -> Never:
        raise PluginNotFoundError("Tool provider is no longer installed")

    monkeypatch.setattr(PluginToolManager, "_request_with_plugin_daemon_response", missing_provider)
    detail = client.get(detail_url)
    download = client.post(export_url)
    for result in (detail, download):
        assert result.status_code == 200, result.get_json()
        assert b"old-conversation-key" not in result.data
        assert b"old-header-key" not in result.data
        assert b"old-fixture-secret" not in result.data
        assert b"old-fixture-credential" not in result.data
        assert b"old-fixture-plugin-key" not in result.data
        assert b"old-datasource-secret" not in result.data
        assert b"old-schema-less-key" not in result.data
        assert b"old-fixture-http-key" not in result.data
        assert b"{{#env.PRIVATE#}}" in result.data
    exported = yaml.safe_load(download.get_json()["data"])
    assert exported == yaml.safe_load(detail.get_json()["export_data"])
    graph = exported["workflow"]["graph"]
    assert graph == detail.get_json()["graph"]
    source_inputs = [
        node["data"]["datasource_parameters"] for node in graph["nodes"] if node["data"].get("type") == "datasource"
    ]
    reference = {"type": "variable", "value": ["env", "PRIVATE"]}
    assert source_inputs == [
        {"title": {"type": "constant", "value": "plugin:1.0.0"}, "saved_ref": reference},
        {"saved_ref": reference},
    ]
    other_kind = client.get(detail_url.replace("customized", "unknown")).get_json()
    assert other_kind["graph"] == graph
    headers = next(node["data"]["headers"] for node in graph["nodes"] if "headers" in node["data"])
    assert headers.splitlines() == ["Authorization:", "X-Token:{{#env.PRIVATE#}}", "Content-Type:application/json"]
    assert [v["value"] for v in exported["workflow"]["environment_variables"]] == ["visible", ""]
    with sqlite_session_factory.begin() as session:
        session.get_one(PipelineCustomizedTemplate, template_id).tenant_id = "another-workspace"
    assert client.get(detail_url).status_code == 404
    assert client.post(export_url).status_code == 404


def test_template_publication_enforces_dataset_access_and_feature(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    features = FeatureModel()
    monkeypatch.setattr(FeatureService, "get_features", lambda *_, **__: features)
    target = BASE + "/customized/publish"
    assert client.post(target, json=_payload()).status_code == 403
    features.knowledge_pipeline.publish_enabled = True
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, DATASET).maintainer = "another-member"
    assert client.post(target, json=_payload()).status_code == 403
    [check] = rbac_checks(PublishCustomizedPipelineTemplateApi.post)
    assert check.scene == RBACPermission.DATASET_PIPELINE_RELEASE


def test_template_publication_rejects_a_replaced_snapshot(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    features = FeatureModel()
    features.knowledge_pipeline.publish_enabled = True
    monkeypatch.setattr(FeatureService, "get_features", lambda *_, **__: features)
    graph = json.loads(dsl_payload()["yaml_content"])["workflow"]["graph"]
    assert client.post(BASE + "/workflows/draft", json={"graph": graph}).status_code == 200
    assert client.post(BASE + "/workflows/publish").status_code == 200

    def republish(*, tenant_id: str, dependencies: list[str]) -> list[object]:
        assert tenant_id == TENANT
        assert not dependencies
        assert client.post(BASE + "/workflows/publish").status_code == 200
        return []

    monkeypatch.setattr(DependenciesAnalysisService, "generate_dependencies", republish)
    response = client.post(BASE + "/customized/publish", json=_payload())
    assert response.status_code == 409, response.get_json()
    assert response.get_json()["code"] == "dataset_concurrent_update"
    with sqlite_session_factory() as session:
        assert session.scalar(select(PipelineCustomizedTemplate.id)) is None
