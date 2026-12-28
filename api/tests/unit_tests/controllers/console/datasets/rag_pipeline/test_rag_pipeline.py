from __future__ import annotations

import json
from collections.abc import Callable
from typing import Never

import httpx
import pytest
import yaml
from flask.testing import FlaskClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from controllers.console.datasets.rag_pipeline.rag_pipeline import (
    PublishCustomizedPipelineTemplateApi,
)
from core.helper import encrypter, marketplace
from core.plugin.impl.exc import PluginNotFoundError
from core.plugin.impl.tool import PluginToolManager
from core.rbac import RBACPermission
from core.tools.tool_manager import ToolManager
from models.dataset import Dataset, PipelineCustomizedTemplate, PipelineRecommendedPlugin
from services.entities.feature_entities import FeatureModel, LicenseStatus
from services.entities.knowledge_entities.rag_pipeline_entities import IconInfo
from services.feature_service import FeatureService
from services.rag_pipeline.datasource_parameters import resolve_datasource_parameters
from services.rag_pipeline.dsl.adapters import PluginPipelineDependencies
from services.rag_pipeline.dsl.contracts import WorkflowDependencySource
from services.rag_pipeline.rag_pipeline_transform_service import load_transform_template
from services.system_feature_service import SystemFeatureService
from tests.helpers.unit.controllers.rbac_introspection import rbac_checks

from .conftest import ACTOR, BASE, DATASET, PIPELINE, TENANT, dsl_payload


def _payload() -> dict[str, object]:
    return {
        "name": "Updated template",
        "description": "Updated description",
        "icon_info": {"icon": "book", "icon_type": "emoji", "icon_background": "#fff"},
    }


def test_workspace_template_metadata_and_mutations_are_tenant_scoped(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    def template(workspace: str, name: str) -> PipelineCustomizedTemplate:
        return PipelineCustomizedTemplate(
            tenant_id=workspace,
            name=name,
            description="desc",
            icon={"icon": "📘"},
            position=1,
            chunk_structure="general",
            yaml_content="{}",
            install_count=0,
            language="ja-JP",
            created_by=ACTOR,
        )

    with sqlite_session_factory.begin() as session:
        own, other = template(TENANT, "Own"), template(DATASET, "Foreign")
        session.add_all([own, other])
        own_id, other_id = own.id, other.id

    base = "/console/api/rag/pipeline"
    listing = client.get(f"{base}/templates", query_string={"type": "customized", "language": "ja-JP"})
    assert listing.status_code == 200
    assert listing.get_json() == {
        "pipeline_templates": [
            {
                "id": own_id,
                "name": "Own",
                "description": "desc",
                "icon": {"icon": "📘"},
                "position": 1,
                "chunk_structure": "general",
                "copyright": None,
                "privacy_policy": None,
            }
        ]
    }
    path = f"{base}/customized/templates"
    assert client.patch(f"{path}/{other_id}", json={"name": "Own"}).status_code == 404
    assert client.delete(f"{path}/{other_id}").status_code == 404
    assert client.patch(f"{path}/{own_id}", json={"name": ""}).status_code == 422
    assert client.patch(f"{path}/{own_id}", json={"name": "Renamed"}).status_code == 204
    with sqlite_session_factory() as session:
        row = session.get_one(PipelineCustomizedTemplate, own_id)
        assert (row.name, row.updated_by, row.icon) == ("Renamed", ACTOR, IconInfo(icon="").model_dump())
        assert session.get_one(PipelineCustomizedTemplate, other_id).name == "Foreign"

    response = client.delete(f"{path}/{own_id}")
    assert (response.status_code, response.data) == (204, b"")
    assert client.delete(f"{path}/{own_id}").status_code == 404


def test_public_templates_fall_back_to_bundled_english_without_falling_back_for_workspace_templates(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def empty_catalog(url: str, *, params: dict[str, str], **_options: object) -> httpx.Response:
        return httpx.Response(200, request=httpx.Request("GET", url, params=params), json={"pipeline_templates": []})

    monkeypatch.setattr(httpx, "get", empty_catalog)
    path = "/console/api/rag/pipeline/templates"
    assert client.get(path).get_json() == {"pipeline_templates": []}
    assert client.get(path, query_string={"language": "unknown"}).get_json()["pipeline_templates"]
    assert client.get(path, query_string={"type": "customized", "language": "unknown"}).get_json() == {
        "pipeline_templates": []
    }


def test_public_catalog_mode_only_affects_public_templates(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = "/console/api/rag/pipeline/templates"
    monkeypatch.setattr(dify_config, "HOSTED_FETCH_PIPELINE_TEMPLATES_MODE", "builtin")
    items = client.get(path).get_json()["pipeline_templates"]
    assert items
    assert client.get(f"{path}/{items[0]['id']}").get_json()["name"] == items[0]["name"]

    monkeypatch.setattr(dify_config, "HOSTED_FETCH_PIPELINE_TEMPLATES_MODE", "unknown")
    assert client.get(path, query_string={"type": "customized"}).status_code == 200
    assert client.get(path).status_code == 400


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
                        "access": {"value": ["old-datasource-secret", "PRIVATE"]},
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


@pytest.mark.parametrize("selector_prefix", [None, ("rag",), ()], ids=["string-selector", "rag-array", "node-array"])
def test_shipped_website_template_bindings_survive_download_and_import(
    client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    selector_prefix: tuple[str, ...] | None,
) -> None:
    source = load_transform_template("text_model", "website_crawl", "high_quality")

    jina = next(n for n in source["workflow"]["graph"]["nodes"] if n["data"].get("datasource_name") == "jina_reader")
    bindings = jina["data"]["datasource_parameters"]
    url_reference = bindings["url"]["value"]
    if selector_prefix is not None:
        bindings["url"] = {"value": [*selector_prefix, jina["id"], "jina_url"]}
    expected = dict(bindings)
    bindings["url"] = {**bindings["url"], "preview": "private-prefix"}
    # An undeclared mixed string containing a literal must still be redacted.
    bindings["private"] = {"type": "mixed", "value": "private-prefix " + url_reference}
    bindings["literal"] = {"type": "constant", "value": url_reference}
    bindings["literal_array"] = {"type": "constant", "value": ["rag", jina["id"], "jina_url"]}
    bindings["untyped_literal"] = {"value": ["private-prefix", "jina_url"]}
    bindings["unknown_variable"] = {"value": ["rag", jina["id"], "private-prefix"]}
    bindings["wrong_scope"] = {"value": ["rag", "shared", "jina_url"]}
    bindings["wrong_short_scope"] = {"value": ["shared", "jina_url"]}
    bindings["undeclared_short_name"] = {"value": [jina["id"], "private-prefix"]}
    bindings["malformed"] = {"value": [{"token": "private-prefix"}, "jina_url"]}
    bindings["literal_object"] = {"type": "constant", "value": {"value": ["rag", jina["id"], "jina_url"]}}
    with sqlite_session_factory.begin() as session:
        template = PipelineCustomizedTemplate(
            name="Website",
            tenant_id=TENANT,
            description="",
            icon={},
            language="en-US",
            created_by=ACTOR,
            yaml_content=yaml.safe_dump(source),
            install_count=0,
            position=1,
            chunk_structure="text_model",
        )
        session.add(template)
        session.flush()
        template_id = template.id

    def unavailable(*_args: object, **_kwargs: object) -> Never:
        raise PluginNotFoundError("No installed declaration")

    monkeypatch.setattr(PluginToolManager, "_request_with_plugin_daemon_response", unavailable)
    download = client.post(f"/console/api/rag/pipeline/customized/templates/{template_id}")
    assert download.status_code == 200
    content = download.get_json()["data"]
    assert "private-prefix" not in content
    imported = client.post(
        "/console/api/rag/pipelines/imports",
        json={"mode": "yaml-content", "yaml_content": content, "pipeline_id": PIPELINE},
    )
    assert imported.status_code == 200, imported.get_json()
    draft = client.get(BASE + "/workflows/draft").get_json()
    imported_node = next(n for n in draft["graph"]["nodes"] if n["id"] == jina["id"])
    imported_bindings = imported_node["data"]["datasource_parameters"]
    assert imported_bindings == expected
    resolved = resolve_datasource_parameters(
        imported_bindings,
        {
            "jina_url": "https://example.com/page",
            "jina_limit": 12,
            "jina_crawl_sub_pages": True,
            "jina_use_sitemap": False,
        },
    )
    assert resolved == {"url": "https://example.com/page", "limit": 12, "crawl_sub_pages": True, "use_sitemap": False}


@pytest.mark.parametrize(
    "status", [LicenseStatus.ACTIVE, LicenseStatus.INACTIVE, LicenseStatus.EXPIRED, LicenseStatus.LOST]
)
def test_template_publication_requires_a_valid_enterprise_license(
    client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    status: LicenseStatus,
) -> None:
    features = FeatureModel()
    features.knowledge_pipeline.publish_enabled = True
    monkeypatch.setattr(FeatureService, "get_features", lambda *_, **__: features)
    graph = json.loads(dsl_payload()["yaml_content"])["workflow"]["graph"]
    assert client.post(BASE + "/workflows/draft", json={"graph": graph}).status_code == 200
    assert client.post(BASE + "/workflows/publish").status_code == 200
    monkeypatch.setattr(SystemFeatureService, "get_license_status", lambda: status)
    response = client.post(BASE + "/customized/publish", json=_payload())
    with sqlite_session_factory() as session:
        template_id = session.scalar(select(PipelineCustomizedTemplate.id))
    if status == LicenseStatus.ACTIVE:
        assert response.status_code == 204
        assert template_id is not None
    else:
        assert response.status_code == 401
        assert response.get_json()["code"] == "unauthorized_and_force_logout"
        assert template_id is None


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

    def republish(
        _adapter: PluginPipelineDependencies, workspace_id: str, source: WorkflowDependencySource
    ) -> list[dict[str, object]]:
        assert workspace_id == TENANT
        assert source.graph == graph
        assert client.post(BASE + "/workflows/publish").status_code == 200
        return []

    monkeypatch.setattr(PluginPipelineDependencies, "for_export", republish)
    response = client.post(BASE + "/customized/publish", json=_payload())
    assert response.status_code == 409, response.get_json()
    assert response.get_json()["code"] == "dataset_concurrent_update"
    with sqlite_session_factory() as session:
        assert session.scalar(select(PipelineCustomizedTemplate.id)) is None


def test_recommendations_filter_inactive_plugins_and_preserve_configured_order(
    client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(MARKETPLACE_ENABLED=True)
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                PipelineRecommendedPlugin(plugin_id=name, provider_name=name, type=category, active=active, position=i)
                for i, (name, category, active) in enumerate(
                    [
                        ("first", "tool", True),
                        ("retired", "tool", False),
                        ("unavailable", "tool", True),
                        ("second", "tool", True),
                        ("other", "datasource", True),
                    ]
                )
            ]
        )
    monkeypatch.setattr(ToolManager, "list_builtin_providers", lambda _tenant: [])
    monkeypatch.setattr(ToolManager, "list_default_builtin_providers", lambda _tenant: [])

    def fetch(ids: list[str]) -> list[dict[str, str]]:
        assert ids == ["first", "unavailable", "second"]
        return [{"plugin_id": "second"}, {"plugin_id": "first"}]

    monkeypatch.setattr(marketplace, "batch_fetch_plugin_by_ids", fetch)
    url = "/console/api/rag/pipelines/recommended-plugins"
    assert client.get(url, query_string={"type": "tool"}).get_json() == {
        "installed_recommended_plugins": [],
        "uninstalled_recommended_plugins": [{"plugin_id": "first"}, {"plugin_id": "second"}],
    }
    assert client.get(url, query_string={"type": "unconfigured"}).get_json() == {
        "installed_recommended_plugins": [],
        "uninstalled_recommended_plugins": [],
    }
