"""Exercise conversion templates, plugin provisioning and the atomic dataset binding."""

import json
from dataclasses import dataclass

import pytest
from sqlalchemy import func, select

from core.app.apps.base_app_generator import BaseAppGenerator
from core.app.apps.pipeline.pipeline_config_manager import PipelineConfigManager
from core.plugin.impl.plugin import PluginInstaller
from core.plugin.plugin_service import PluginService
from machinery.context import RequestContext
from models.dataset import Dataset, DatasetProcessRule, Document, DocumentPipelineExecutionLog, Pipeline
from models.enums import DataSourceType, DocumentCreatedFrom, ProcessRuleMode
from models.workflow import Workflow
from repositories.knowledge.dataset_repository import SQLAlchemyDatasetRepository
from repositories.knowledge.rag_pipeline_repository import DatasetPipelineConversionRepository
from repositories.workspace.workspace_repository import WorkspaceRepository
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from services.knowledge.dataset_access import DatasetAccessService
from services.knowledge.datasets.contracts import DatasetConcurrentUpdateError
from services.knowledge.entities.resource_scope import DatasetRef
from services.plugin.plugin_migration import PluginMigration
from services.rag_pipeline.adapters.marketplace import provision_pipeline_plugins
from services.rag_pipeline.rag_pipeline_transform_service import RagPipelineTransformService, load_transform_template
from tests.helpers.unit.model_factories import make_dataset, make_document, make_upload_file


@pytest.mark.parametrize(
    ("doc_form", "datasource_type", "indexing_technique"),
    [
        ("text_model", "upload_file", "high_quality"),
        ("text_model", "upload_file", "economy"),
        ("text_model", "notion_import", "high_quality"),
        ("text_model", "notion_import", "economy"),
        ("text_model", "website_crawl", "high_quality"),
        ("text_model", "website_crawl", "economy"),
        ("hierarchical_model", "upload_file", None),
        ("hierarchical_model", "notion_import", None),
        ("hierarchical_model", "website_crawl", None),
    ],
)
def test_get_transform_yaml_returns_workflow(doc_form: str, datasource_type: str, indexing_technique: str | None):

    result = load_transform_template(doc_form, datasource_type, indexing_technique)

    assert isinstance(result, dict)
    assert "workflow" in result


def test_get_transform_yaml_raises_for_unsupported_doc_form() -> None:

    with pytest.raises(ValueError, match="Unsupported doc form"):
        load_transform_template("unknown", "upload_file", "high_quality")


@pytest.mark.parametrize("doc_form", ["text_model", "hierarchical_model"])
def test_get_transform_yaml_raises_for_unsupported_datasource_type(doc_form: str) -> None:

    with pytest.raises(ValueError, match="Unsupported datasource type"):
        load_transform_template(doc_form, "unsupported", "high_quality")


@pytest.mark.parametrize("enabled", [False, True])
def test_marketplace_provisioning_skips_installed_plugins(
    monkeypatch: pytest.MonkeyPatch, config_overrides, enabled: bool
):
    config_overrides(MARKETPLACE_ENABLED=enabled)
    installer = PluginInstaller()

    @dataclass
    class Installed:
        plugin_id: str

    monkeypatch.setattr(installer, "list_plugins", lambda _: [Installed("installed")])
    monkeypatch.setattr(PluginMigration, "_fetch_latest_package_identifier", lambda plugin_id: f"{plugin_id}:latest")
    installs = []
    monkeypatch.setattr(
        PluginService, "install_from_marketplace_pkg", lambda tenant, packages: installs.append((tenant, packages))
    )
    provision_pipeline_plugins(
        {
            "dependencies": [
                {"type": "marketplace", "value": {"plugin_unique_identifier": f"{name}:1"}}
                for name in ("installed", "missing")
            ]
        },
        "tenant",
        installer=installer,
    )
    assert installs == ([("tenant", ["missing:latest"])] if enabled else [])


@pytest.fixture
def conversion(sqlite_session_factory):
    store = DatasetPipelineConversionRepository(sqlite_session_factory)
    datasets = SQLAlchemyDatasetRepository(
        session_factory=sqlite_session_factory, revoke_keys_after_commit=lambda *_: None
    )
    access = DatasetAccessService(
        datasets=datasets, workspace_roles=WorkspaceRepository(sqlite_session_factory), legacy_permissions_enabled=False
    )
    return RagPipelineTransformService(store, access, lambda *_: None, lambda _: "stored page content")


@pytest.mark.parametrize("foreign_file", [False, True])
def test_conversion_is_atomic_and_retryable(conversion, sqlite_session_factory, foreign_file):
    with sqlite_session_factory.begin() as session:
        session.add(
            make_dataset(
                provider="vendor",
                data_source_type=DataSourceType.UPLOAD_FILE,
                chunk_structure="text_model",
                indexing_technique="economy",
            )
        )
        session.add(make_upload_file(file_id="file-1", tenant_id="elsewhere" if foreign_file else "tenant-1"))
        doc = Document(
            id="doc",
            tenant_id="tenant-1",
            dataset_id="dataset-1",
            position=1,
            data_source_type=DataSourceType.UPLOAD_FILE,
            data_source_info=json.dumps({"upload_file_id": "file-1"}),
            batch="batch",
            name="doc",
            created_from=DocumentCreatedFrom.WEB,
            created_by="user",
        )
        session.add(doc)
    context = RequestContext("request", None, "user", "tenant-1")
    if foreign_file:
        with pytest.raises(RagPipelineResourceNotFoundError):
            conversion.transform_dataset(context, "dataset-1")
        with sqlite_session_factory() as session:
            assert session.get_one(Dataset, "dataset-1").pipeline_id is None
            assert session.scalar(select(func.count()).select_from(Pipeline)) == 0
            assert session.get_one(Document, "doc").data_source_type == DataSourceType.UPLOAD_FILE
    else:
        first = conversion.transform_dataset(context, "dataset-1")
        assert conversion.transform_dataset(context, "dataset-1") == first
        with sqlite_session_factory() as session:
            assert session.scalar(select(func.count()).select_from(Workflow)) == 2
            log = session.scalars(select(DocumentPipelineExecutionLog)).one()
            assert json.loads(log.datasource_info)["real_file_id"] == "file-1"
            assert log.pipeline_id == first["pipeline_id"]


def test_conversion_rechecks_prepared_settings(sqlite_session_factory):
    ref = DatasetRef("tenant-1", "dataset-1")
    with sqlite_session_factory.begin() as session:
        session.add(make_dataset(provider="vendor"))
    store = DatasetPipelineConversionRepository(sqlite_session_factory)
    source = store.source(ref)
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, ref.dataset_id).indexing_technique = "economy"
    with pytest.raises(DatasetConcurrentUpdateError):
        store.bind(ref, "actor", source, None, None, {})


def test_watercrawl_conversion_binds_replayable_source_and_plugin_graph(conversion, sqlite_session_factory):
    with sqlite_session_factory.begin() as session:
        session.add(
            make_dataset(
                provider="vendor",
                data_source_type="website_crawl",
                chunk_structure="text_model",
                indexing_technique="economy",
            )
        )
        rule = DatasetProcessRule(
            dataset_id="dataset-1",
            mode=ProcessRuleMode.CUSTOM,
            created_by="user",
            rules=json.dumps({"segmentation": {"separator": "---", "max_tokens": 343, "chunk_overlap": 10}}),
        )
        document = make_document(
            document_id="page",
            data_source_type=DataSourceType.WEBSITE_CRAWL,
            data_source_info=json.dumps({"url": "https://example.com/page", "provider": "watercrawl", "job_id": "job"}),
        )
        document.dataset_process_rule_id = rule.id
        session.add_all([rule, document])
    result = conversion.transform_dataset(RequestContext("request", None, "user", "tenant-1"), "dataset-1")
    with sqlite_session_factory() as session:
        pipeline = session.get_one(Pipeline, result["pipeline_id"])
        workflow = session.get_one(Workflow, pipeline.workflow_id)
        log = session.scalars(select(DocumentPipelineExecutionLog)).one()
        node = next(n for n in workflow.graph_dict["nodes"] if n["id"] == log.datasource_node_id)
        assert node["data"]["plugin_id"] == "watercrawl/watercrawl_datasource"
        assert any(edge["source"] == node["id"] for edge in workflow.graph_dict["edges"])
        assert json.loads(log.datasource_info)["content"] == "stored page content"
        assert json.loads(log.datasource_info)["source_url"] == "https://example.com/page"
        config = PipelineConfigManager.get_pipeline_config(
            pipeline=pipeline, workflow=workflow, start_node_id=node["id"]
        )
        prepared = BaseAppGenerator()._prepare_user_inputs(
            user_inputs=log.input_data, variables=config.rag_pipeline_variables, tenant_id=pipeline.tenant_id
        )
        assert prepared["delimiter"] == "---"
        assert prepared["max_chunk_length"] == 343
