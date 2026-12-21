"""Exercise conversion templates, plugin provisioning and the atomic dataset binding."""

import json
from collections.abc import Callable
from dataclasses import dataclass

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from core.app.apps.base_app_generator import BaseAppGenerator
from core.app.apps.pipeline.pipeline_config_manager import PipelineConfigManager
from core.plugin.impl.plugin import PluginInstaller
from core.plugin.plugin_service import PluginService
from enums.account import TenantAccountRole
from machinery.context import RequestContext
from models.account import TenantAccountJoin, TenantPluginInstallPermission, TenantPluginPermission
from models.dataset import Dataset, DatasetProcessRule, Document, DocumentPipelineExecutionLog, Pipeline
from models.enums import DataSourceType, DocumentCreatedFrom, ProcessRuleMode
from models.workflow import Workflow
from repositories.knowledge.datasets.dataset_repository import SQLAlchemyDatasetRepository
from repositories.knowledge.documents.document_repository import SQLAlchemyDocumentRepository
from repositories.knowledge.rag_pipeline.rag_pipeline_repository import DatasetPipelineConversionRepository
from repositories.workspace.workspace_repository import WorkspaceRepository
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from services.knowledge.dataset_access import DatasetAccessDeniedError, DatasetAccessService
from services.knowledge.datasets.contracts import DatasetConcurrentUpdateError
from services.knowledge.entities.resource_scope import DatasetRef
from services.plugin.plugin_migration import PluginMigration
from services.rag_pipeline.adapters.marketplace import can_install_pipeline_plugins, provision_pipeline_plugins
from services.rag_pipeline.rag_pipeline_transform_service import RagPipelineTransformService, load_transform_template
from tests.helpers.unit.model_factories import make_account, make_dataset, make_document, make_tenant, make_upload_file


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
def test_get_transform_yaml_returns_workflow(
    doc_form: str, datasource_type: str, indexing_technique: str | None
) -> None:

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
    monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None], enabled: bool
) -> None:
    config_overrides(MARKETPLACE_ENABLED=enabled)
    installer = PluginInstaller()

    @dataclass
    class Installed:
        plugin_id: str

    monkeypatch.setattr(
        installer,
        "fetch_plugin_installation_by_ids",
        lambda _, keys: [Installed("installed")] if "installed" in keys else [],
    )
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
        RequestContext("request", None, "actor", "tenant"),
        installer=installer,
        can_install=lambda _: True,
    )
    assert installs == ([("tenant", ["missing:latest"])] if enabled else [])
    if enabled:
        context = RequestContext("request", None, "actor", "tenant")
        for name in ("installed", "missing"):
            yaml = {"dependencies": [{"type": "marketplace", "value": {"plugin_unique_identifier": name + ":1"}}]}
            if name == "installed":
                provision_pipeline_plugins(yaml, context, installer=installer, can_install=lambda _: False)
            else:
                with pytest.raises(DatasetAccessDeniedError):
                    provision_pipeline_plugins(yaml, context, installer=installer, can_install=lambda _: False)
        assert installs == [("tenant", ["missing:latest"])]


@pytest.mark.parametrize(
    ("role", "policy", "allowed"),
    [
        (TenantAccountRole.EDITOR, None, False),
        (TenantAccountRole.EDITOR, TenantPluginInstallPermission.EVERYONE, True),
        (TenantAccountRole.ADMIN, TenantPluginInstallPermission.ADMINS, True),
        (TenantAccountRole.OWNER, TenantPluginInstallPermission.NOBODY, False),
    ],
)
def test_conversion_uses_the_workspace_plugin_policy(
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
    role: TenantAccountRole,
    policy: TenantPluginInstallPermission | None,
    allowed: bool,
) -> None:
    config_overrides(RBAC_ENABLED=False)
    actor, tenant = make_account(), make_tenant()
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [actor, tenant, TenantAccountJoin(tenant_id=tenant.id, account_id=actor.id, role=role, current=True)]
        )
        if policy is not None:
            session.add(TenantPluginPermission(tenant_id=tenant.id, install_permission=policy))
    assert (
        can_install_pipeline_plugins(
            RequestContext("request", None, actor.id, tenant.id), sessions=sqlite_session_factory
        )
        is allowed
    )


@pytest.fixture
def conversion(sqlite_session_factory: sessionmaker[Session]) -> RagPipelineTransformService:
    store = DatasetPipelineConversionRepository(sqlite_session_factory)
    datasets = SQLAlchemyDatasetRepository(
        session_factory=sqlite_session_factory, revoke_keys_after_commit=lambda *_: None
    )
    access = DatasetAccessService(
        datasets=datasets, workspace_roles=WorkspaceRepository(sqlite_session_factory), legacy_permissions_enabled=False
    )
    return RagPipelineTransformService(store, access, lambda *_: None)


@pytest.mark.parametrize("foreign_file", [False, True])
def test_conversion_is_atomic_and_retryable(
    conversion: RagPipelineTransformService, sqlite_session_factory: sessionmaker[Session], foreign_file: bool
) -> None:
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
            data_source_info=json.dumps(
                {"upload_file_id": "file-1", "_pending_upload_cleanup_ids": ["old-attachment"]}
            ),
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
            assert session.get_one(Document, "doc").data_source_info_dict["_pending_upload_cleanup_ids"] == [
                "old-attachment"
            ]


def test_conversion_rechecks_prepared_settings(sqlite_session_factory: sessionmaker[Session]) -> None:
    ref = DatasetRef("tenant-1", "dataset-1")
    with sqlite_session_factory.begin() as session:
        session.add(make_dataset(provider="vendor"))
    store = DatasetPipelineConversionRepository(sqlite_session_factory)
    source = store.source(ref)
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, ref.dataset_id).indexing_technique = "economy"
    with pytest.raises(DatasetConcurrentUpdateError):
        store.bind(ref, "actor", source, None, None)


@pytest.mark.parametrize("doc_form", ["text_model", "hierarchical_model"])
def test_conversion_connects_mixed_sources_and_defers_legacy_crawl(
    conversion: RagPipelineTransformService, sqlite_session_factory: sessionmaker[Session], doc_form: str
) -> None:
    ref = DatasetRef("tenant-1", "dataset-1")
    original = {"provider": "firecrawl", "job_id": "old-job", "mode": "crawl", "url": "https://example.com/page"}
    with sqlite_session_factory.begin() as session:
        session.add(
            make_dataset(
                provider="vendor",
                data_source_type=DataSourceType.NOTION_IMPORT,
                chunk_structure=doc_form,
                indexing_technique="high_quality",
            )
        )
        session.add(make_upload_file(file_id="file", tenant_id=ref.tenant_id))
        for doc_id, kind, info in (
            ("notion", DataSourceType.NOTION_IMPORT, {"notion_page_id": "notion-page"}),
            ("text", DataSourceType.UPLOAD_FILE, {"upload_file_id": "file"}),
            ("web", DataSourceType.WEBSITE_CRAWL, original),
        ):
            session.add(
                make_document(
                    document_id=doc_id, data_source_type=kind, doc_form=doc_form, data_source_info=json.dumps(info)
                )
            )
    result = conversion.transform_dataset(RequestContext("request", None, "user", ref.tenant_id), ref.dataset_id)
    with sqlite_session_factory() as session:
        logs = {log.document_id: log for log in session.scalars(select(DocumentPipelineExecutionLog))}
        assert logs.keys() == {"text", "notion", "web"}
        assert json.loads(logs["text"].datasource_info)["real_file_id"] == "file"
        deferred = json.loads(logs["web"].datasource_info)
        assert deferred["source_document_id"] == "web"
        assert deferred["content"] == ""
        for workflow in session.scalars(select(Workflow).where(Workflow.app_id == result["pipeline_id"])):
            graph = workflow.graph_dict
            nodes = {node["id"]: node["data"] for node in graph["nodes"]}
            aggregator_id = next(node_id for node_id, data in nodes.items() if data["type"] == "variable-aggregator")
            edges = {(edge["source"], edge["target"]) for edge in graph["edges"]}
            for document_id in ("web", "notion"):
                start = logs[document_id].datasource_node_id
                assert (start, aggregator_id) in edges
                assert [start, "content"] in nodes[aggregator_id]["variables"]
            file_node = logs["text"].datasource_node_id
            assert nodes[file_node]["provider_type"] == "local_file"
            assert any(source == file_node and nodes[target]["type"] == "if-else" for source, target in edges)
            chunker = next(target for source, target in edges if source == aggregator_id)
            assert any(source == chunker and nodes[target]["type"] == "knowledge-index" for source, target in edges)
            assert any(v["variable"] == "firecrawl_url" for v in workflow.rag_pipeline_variables)

    documents = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    stored = documents.get_converted_website_source(ref.document("web"))
    assert stored.source_info is not None
    assert original.items() <= stored.source_info.items()
    with pytest.raises(ValueError, match="document not found"):
        documents.get_converted_website_source(DatasetRef("tenant-1", "other-dataset").document("web"))
    with pytest.raises(ValueError, match="document not found"):
        documents.get_converted_website_source(DatasetRef("other-tenant", ref.dataset_id).document("web"))


def test_watercrawl_conversion_binds_replayable_source_and_plugin_graph(
    conversion: RagPipelineTransformService, sqlite_session_factory: sessionmaker[Session]
) -> None:
    filters = {
        "logical_operator": "and",
        "conditions": [{"name": "language", "comparison_operator": "is", "value": "en"}],
    }
    stored_retrieval = {
        "search_method": "semantic_search",
        "top_k": 3,
        "metadata_filtering_conditions": filters,
    }
    with sqlite_session_factory.begin() as session:
        dataset = make_dataset(
            provider="vendor",
            data_source_type=DataSourceType.WEBSITE_CRAWL,
            chunk_structure="text_model",
            indexing_technique="economy",
            keyword_number=17,
        )
        dataset.retrieval_model = stored_retrieval
        session.add(dataset)
        rule = DatasetProcessRule(
            dataset_id="dataset-1",
            mode=ProcessRuleMode.CUSTOM,
            created_by="user",
            rules=json.dumps({"segmentation": {"separator": "---", "max_tokens": 343, "chunk_overlap": 10}}),
        )
        document = make_document(
            document_id="page",
            data_source_type=DataSourceType.WEBSITE_CRAWL,
            data_source_info=json.dumps(
                {
                    "url": "https://example.com/page",
                    "provider": "watercrawl",
                    "content": "stored page content",
                    "job_id": "job",
                    "_pending_upload_cleanup_ids": ["detached-file"],
                }
            ),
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
        assert "_pending_upload_cleanup_ids" not in json.loads(log.datasource_info)
        assert session.get_one(Document, "page").data_source_info_dict["_pending_upload_cleanup_ids"] == [
            "detached-file"
        ]
        settings = next(n["data"] for n in workflow.graph_dict["nodes"] if n["data"]["type"] == "knowledge-index")
        assert settings["keyword_number"] == 17
        dataset = session.get_one(Dataset, "dataset-1")
        assert dataset.retrieval_model == stored_retrieval
        assert dataset.retrieval_model_dict["reranking_enable"] is False
        assert settings["retrieval_model"] == {**dataset.retrieval_model_dict, "search_method": "keyword_search"}
        config = PipelineConfigManager.get_pipeline_config(
            pipeline=pipeline, workflow=workflow, start_node_id=node["id"]
        )
        prepared = BaseAppGenerator()._prepare_user_inputs(
            user_inputs=log.input_data, variables=config.rag_pipeline_variables, tenant_id=pipeline.tenant_id
        )
        assert prepared["delimiter"] == "---"
        assert prepared["max_chunk_length"] == 343


@pytest.mark.parametrize(
    ("stored", "reranking", "threshold"),
    [
        (None, True, False),
        ({}, True, False),
        ({"reranking_enable": "true", "score_threshold_enabled": "false"}, True, False),
        ({"reranking_enable": "false", "score_threshold_enabled": "true"}, False, True),
        (
            {
                "top_k": 3,
                "search_method": "hybrid_search",
                "reranking_mode": "weighted_score",
                "reranking_enable": "false",
                "score_threshold_enabled": "false",
                "weights": {
                    "weight_type": "semantic_first",
                    "vector_setting": {
                        "vector_weight": 0.7,
                        "embedding_provider_name": "provider",
                        "embedding_model_name": "model",
                    },
                    "keyword_setting": {"keyword_weight": 0.3},
                },
            },
            False,
            False,
        ),
    ],
    ids=["missing", "empty", "reranking-only", "threshold-only", "legacy-disabled-with-weights"],
)
def test_high_quality_conversion_preserves_configured_retrieval_or_fills_template_defaults(
    conversion: RagPipelineTransformService,
    sqlite_session_factory: sessionmaker[Session],
    stored: dict[str, object] | None,
    reranking: bool,
    threshold: bool,
) -> None:
    with sqlite_session_factory.begin() as session:
        dataset = make_dataset(
            provider="vendor",
            data_source_type=DataSourceType.UPLOAD_FILE,
            chunk_structure="text_model",
            indexing_technique="high_quality",
        )
        dataset.retrieval_model = stored
        session.add(dataset)
    result = conversion.transform_dataset(RequestContext("request", None, "user", "tenant-1"), "dataset-1")
    with sqlite_session_factory() as session:
        dataset = session.get_one(Dataset, "dataset-1")
        if stored:
            assert dataset.retrieval_model == stored
        workflows = session.scalars(select(Workflow).where(Workflow.app_id == result["pipeline_id"])).all()
        assert len(workflows) == 2
        for workflow in workflows:
            settings = next(
                n["data"]["retrieval_model"]
                for n in workflow.graph_dict["nodes"]
                if n["data"]["type"] == "knowledge-index"
            )
            assert settings["reranking_enable"] is reranking
            assert settings["score_threshold_enabled"] is threshold
            if stored:
                assert settings == {
                    **dataset.retrieval_model_dict,
                    "reranking_enable": reranking,
                    "score_threshold_enabled": threshold,
                }
            else:
                assert dataset.retrieval_model == settings
                assert (settings["search_method"], settings["top_k"]) == ("semantic_search", 3)


def test_conversion_rejects_incomplete_weights_before_binding(
    conversion: RagPipelineTransformService, sqlite_session_factory: sessionmaker[Session]
) -> None:
    stored = {"search_method": "hybrid_search", "weights": {"keyword_setting": {"keyword_weight": 0.3}}}
    with sqlite_session_factory.begin() as session:
        dataset = make_dataset(
            provider="vendor",
            data_source_type=DataSourceType.UPLOAD_FILE,
            chunk_structure="text_model",
            indexing_technique="high_quality",
        )
        dataset.retrieval_model = stored
        session.add(dataset)
    with pytest.raises(ValidationError, match="vector_setting"):
        conversion.transform_dataset(RequestContext("request", None, "user", "tenant-1"), "dataset-1")
    with sqlite_session_factory() as session:
        dataset = session.get_one(Dataset, "dataset-1")
        assert dataset.pipeline_id is None
        assert dataset.retrieval_model == stored
        assert session.scalar(select(func.count()).select_from(Workflow)) == 0


def test_concurrent_empty_conversion_reuses_the_first_binding(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(make_dataset(provider="vendor"))
    ref = DatasetRef("tenant-1", "dataset-1")
    store = DatasetPipelineConversionRepository(sqlite_session_factory)
    first = store.source(ref)
    competing = store.source(ref)
    winner = store.bind(ref, "user", first, None, None)
    assert store.bind(ref, "another-user", competing, None, None) == winner
    with sqlite_session_factory() as session:
        assert session.get_one(Dataset, ref.dataset_id).pipeline_id == winner
        assert session.scalars(select(Pipeline)).one().created_by == "user"


def test_conversion_keeps_notion_page_binding_and_parent_child_chunk_rules(
    conversion: RagPipelineTransformService, sqlite_session_factory: sessionmaker[Session]
) -> None:
    with sqlite_session_factory.begin() as session:
        dataset = make_dataset(
            provider="vendor",
            data_source_type=DataSourceType.NOTION_IMPORT,
            chunk_structure="hierarchical_model",
            indexing_technique="high_quality",
        )
        rule = DatasetProcessRule(
            dataset_id=dataset.id,
            mode=ProcessRuleMode.CUSTOM,
            created_by="user",
            rules=json.dumps(
                {"parent_mode": "full-doc", "subchunk_segmentation": {"separator": "|", "max_tokens": 128}}
            ),
        )
        info = {
            "credential_id": "notion-credential",
            "notion_page_id": "page",
            "notion_workspace_id": "workspace",
            "type": "page",
            "notion_page_icon": "book",
        }
        document = make_document(data_source_type=DataSourceType.NOTION_IMPORT, data_source_info=json.dumps(info))
        document.dataset_process_rule_id = rule.id
        session.add_all([dataset, rule, document])
    conversion.transform_dataset(RequestContext("request", None, "user", "tenant-1"), "dataset-1")
    with sqlite_session_factory() as session:
        log = session.scalars(select(DocumentPipelineExecutionLog)).one()
        source = json.loads(log.datasource_info)
        assert source["credential_id"] == info["credential_id"]
        assert source["workspace_id"] == "workspace"
        assert source["page"]["page_id"] == "page"
        assert log.datasource_type == DataSourceType.ONLINE_DOCUMENT
        assert (
            log.input_data["parent_mode"],
            log.input_data["child_delimiter"],
            log.input_data["child_max_chunk_length"],
        ) == ("full_doc", "|", 128)
