import logging
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from pytest_mock import MockerFixture
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.rag.retrieval.retrieval_methods import RetrievalMethod
from models.dataset import Dataset, Document, DocumentPipelineExecutionLog, Pipeline
from models.enums import DataSourceType, DocumentCreatedFrom
from models.model import UploadFile
from services.entities.knowledge_entities.rag_pipeline_entities import KnowledgeConfiguration, RetrievalSetting
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from services.rag_pipeline.rag_pipeline_transform_service import RagPipelineTransformService
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_upload_file


def _dataset(
    *,
    id: str = "dataset-1",
    tenant_id: str = "tenant-1",
    name: str = "Dataset",
    description: str | None = "desc",
    created_by: str = "user-1",
    provider: str = "vendor",
    data_source_type: DataSourceType | str | None = None,
    indexing_technique: str | None = None,
    chunk_structure: str | None = None,
    pipeline_id: str | None = None,
    runtime_mode: str | None = None,
    retrieval_model: RetrievalSetting | None = None,
    embedding_model: str | None = None,
    embedding_model_provider: str | None = None,
) -> Dataset:
    return Dataset(
        id=id,
        tenant_id=tenant_id,
        name=name,
        description=description,
        created_by=created_by,
        provider=provider,
        data_source_type=data_source_type,
        indexing_technique=indexing_technique,
        chunk_structure=chunk_structure,
        pipeline_id=pipeline_id,
        runtime_mode=runtime_mode,
        retrieval_model=retrieval_model.model_dump(mode="json", exclude_unset=True) if retrieval_model else None,
        summary_index_setting=None,
        embedding_model=embedding_model,
        embedding_model_provider=embedding_model_provider,
    )


def _document(
    *,
    id: str = "document-1",
    tenant_id: str = "tenant-1",
    dataset_id: str = "dataset-1",
    position: int = 1,
    data_source_type: str = DataSourceType.UPLOAD_FILE.value,
    data_source_info: str | None = None,
    batch: str = "batch-1",
    name: str = "Document",
    created_from: DocumentCreatedFrom = DocumentCreatedFrom.WEB,
    created_by: str = "user-1",
) -> Document:
    return Document(
        id=id,
        tenant_id=tenant_id,
        dataset_id=dataset_id,
        position=position,
        data_source_type=DataSourceType(data_source_type),
        data_source_info=data_source_info,
        batch=batch,
        name=name,
        created_from=created_from,
        created_by=created_by,
    )


def _pipeline(
    *, pipeline_id: str = "p-new", tenant_id: str = "t1", workflow_id: str = "workflow-published"
) -> Pipeline:
    pipeline = Pipeline(
        tenant_id=tenant_id,
        name="Pipeline",
        description="",
        created_by="user-1",
        updated_by="user-1",
    )
    pipeline.id = pipeline_id
    pipeline.workflow_id = workflow_id
    return pipeline


def _upload_file(*, file_id: str = "file-1", tenant_id: str = "tenant-1") -> UploadFile:
    return make_upload_file(
        file_id=file_id,
        tenant_id=tenant_id,
        key="files/f.txt",
        name="f.txt",
        created_by="user-1",
        created_at=datetime.now(UTC).replace(tzinfo=None),
    )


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
    service = RagPipelineTransformService()

    result = service._get_transform_yaml(doc_form, datasource_type, indexing_technique)

    assert isinstance(result, dict)
    assert "workflow" in result


def test_get_transform_yaml_raises_for_unsupported_doc_form() -> None:
    service = RagPipelineTransformService()

    with pytest.raises(ValueError, match="Unsupported doc form"):
        service._get_transform_yaml("unknown", "upload_file", "high_quality")


@pytest.mark.parametrize("doc_form", ["text_model", "hierarchical_model"])
def test_get_transform_yaml_raises_for_unsupported_datasource_type(doc_form: str) -> None:
    service = RagPipelineTransformService()

    with pytest.raises(ValueError, match="Unsupported datasource type"):
        service._get_transform_yaml(doc_form, "unsupported", "high_quality")


def test_deal_file_extensions_filters_and_normalizes_extensions() -> None:
    service = RagPipelineTransformService()
    node = {"data": {"fileExtensions": ["pdf", "TXT", "exe"]}}

    result = service._deal_file_extensions(node)

    assert result["data"]["fileExtensions"] == ["pdf", "txt"]


def test_deal_file_extensions_returns_original_when_empty() -> None:
    service = RagPipelineTransformService()
    node = {"data": {"fileExtensions": list[object]()}}

    result = service._deal_file_extensions(node)

    assert result is node


def test_deal_dependencies_installs_missing_marketplace_plugins(mocker: MockerFixture) -> None:
    service = RagPipelineTransformService()

    installer_cls = mocker.patch("services.rag_pipeline.rag_pipeline_transform_service.PluginInstaller")
    installer_cls.return_value.list_plugins.return_value = [SimpleNamespace(plugin_id="installed-plugin")]

    migration_cls = mocker.patch("services.rag_pipeline.rag_pipeline_transform_service.PluginMigration")
    migration_cls.return_value._fetch_latest_package_identifier.return_value = "missing-plugin:1.0.0"

    install_mock = mocker.patch(
        "services.rag_pipeline.rag_pipeline_transform_service.PluginService.install_from_marketplace_pkg"
    )

    pipeline_yaml = {
        "dependencies": [
            {"type": "marketplace", "value": {"plugin_unique_identifier": "installed-plugin:0.1.0"}},
            {"type": "marketplace", "value": {"plugin_unique_identifier": "missing-plugin:0.1.0"}},
        ]
    }

    service._deal_dependencies(pipeline_yaml, "tenant-1")

    install_mock.assert_called_once_with("tenant-1", ["missing-plugin:1.0.0"])


@pytest.mark.parametrize("sqlite_session", [(Dataset, Pipeline)], indirect=True)
def test_transform_to_empty_pipeline_updates_dataset_and_commits(sqlite_session: Session) -> None:
    service = RagPipelineTransformService()

    dataset = _dataset()
    sqlite_session.add(dataset)
    sqlite_session.commit()

    result = service._transform_to_empty_pipeline(dataset, account_id="user-1", session=sqlite_session)

    pipeline = sqlite_session.get(Pipeline, result["pipeline_id"])
    assert pipeline is not None
    assert pipeline.name == "Dataset"
    assert result == {"pipeline_id": pipeline.id, "dataset_id": "dataset-1", "status": "success"}
    assert dataset.pipeline_id == pipeline.id
    assert dataset.runtime_mode == "rag_pipeline"
    assert dataset.updated_by == "user-1"


# --- transform_dataset ---


def test_transform_dataset_returns_early_when_pipeline_exists(sqlite_session: Session) -> None:
    service = RagPipelineTransformService()
    dataset = _dataset(id="d1", pipeline_id="p1", runtime_mode="rag_pipeline")
    pipeline = Pipeline(tenant_id="tenant-1", name="Pipeline", description="")
    pipeline.id = "p1"
    sqlite_session.add_all([dataset, pipeline])

    result = service.transform_dataset(dataset, "user-1", sqlite_session)

    assert result == {"pipeline_id": "p1", "dataset_id": "d1", "status": "success"}


@pytest.mark.parametrize("pipeline_tenant_id", [None, "tenant-2"])
def test_transform_dataset_rejects_missing_or_foreign_pipeline_before_side_effects(
    mocker: MockerFixture,
    sqlite_session: Session,
    pipeline_tenant_id: str | None,
) -> None:
    service = RagPipelineTransformService()
    dataset = _dataset(id="d1", pipeline_id="p1", runtime_mode="rag_pipeline")
    sqlite_session.add(dataset)
    if pipeline_tenant_id is not None:
        pipeline = Pipeline(tenant_id=pipeline_tenant_id, name="Pipeline", description="")
        pipeline.id = "p1"
        sqlite_session.add(pipeline)
    install_plugins = mocker.patch(
        "services.rag_pipeline.rag_pipeline_transform_service.PluginService.install_from_marketplace_pkg"
    )
    create_pipeline = mocker.patch.object(service, "_create_pipeline")
    transform_empty = mocker.patch.object(service, "_transform_to_empty_pipeline")

    with pytest.raises(RagPipelineResourceNotFoundError, match="Pipeline not found"):
        service.transform_dataset(dataset, "user-1", sqlite_session)

    install_plugins.assert_not_called()
    create_pipeline.assert_not_called()
    transform_empty.assert_not_called()


@pytest.mark.parametrize("sqlite_session", [(Dataset,)], indirect=True)
def test_transform_dataset_raises_for_external_dataset(sqlite_session: Session) -> None:
    service = RagPipelineTransformService()
    dataset = _dataset(id="d1", provider="external")
    sqlite_session.add(dataset)
    sqlite_session.commit()

    with pytest.raises(ValueError, match="External dataset is not supported"):
        service.transform_dataset(dataset, "user-1", sqlite_session)


@pytest.mark.parametrize("sqlite_session", [(Dataset,)], indirect=True)
def test_transform_dataset_calls_empty_pipeline_when_no_datasource(
    mocker: MockerFixture, sqlite_session: Session
) -> None:
    service = RagPipelineTransformService()
    dataset = _dataset(id="d1", data_source_type=None, indexing_technique=None)
    sqlite_session.add(dataset)
    sqlite_session.commit()

    empty_result = {"pipeline_id": "p-empty", "dataset_id": "d1", "status": "success"}
    mocker.patch.object(service, "_transform_to_empty_pipeline", return_value=empty_result)

    result = service.transform_dataset(dataset, "user-1", sqlite_session)

    assert result == empty_result


@pytest.mark.parametrize("sqlite_session", [(Dataset, Document)], indirect=True)
def test_transform_dataset_calls_empty_pipeline_when_no_doc_form(
    mocker: MockerFixture, sqlite_session: Session
) -> None:
    service = RagPipelineTransformService()
    dataset = _dataset(id="d1", data_source_type="upload_file", indexing_technique="high_quality", chunk_structure=None)
    sqlite_session.add(dataset)
    sqlite_session.commit()

    empty_result = {"pipeline_id": "p-empty", "dataset_id": "d1", "status": "success"}
    mocker.patch.object(service, "_transform_to_empty_pipeline", return_value=empty_result)

    result = service.transform_dataset(dataset, "user-1", sqlite_session)

    assert result == empty_result


# --- _deal_knowledge_index ---


def test_deal_knowledge_index_high_quality_sets_embedding(mocker: MockerFixture) -> None:
    service = RagPipelineTransformService()
    dataset = _dataset(
        embedding_model="text-embedding-ada-002",
        embedding_model_provider="openai",
        retrieval_model=None,
    )
    node = {
        "data": {
            "type": "knowledge-index",
            "indexing_technique": "high_quality",
            "embedding_model": "",
            "embedding_model_provider": "",
            "retrieval_model": {
                "search_method": "semantic_search",
                "reranking_enable": False,
                "reranking_mode": None,
                "reranking_model": None,
                "weights": None,
                "top_k": 3,
                "score_threshold_enabled": False,
                "score_threshold": None,
            },
            "chunk_structure": "text_model",
            "keyword_number": None,
            "summary_index_setting": None,
        }
    }

    # Create KnowledgeConfiguration from node data
    knowledge_configuration = KnowledgeConfiguration.model_validate(node.get("data", {}))
    retrieval_model = knowledge_configuration.retrieval_model

    result = service._deal_knowledge_index(
        knowledge_configuration,
        dataset,
        "high_quality",
        retrieval_model,
        node,
    )

    assert result["data"]["embedding_model"] == "text-embedding-ada-002"
    assert result["data"]["embedding_model_provider"] == "openai"


# --- _deal_document_data ---


@pytest.mark.parametrize("sqlite_session", [(Document, DocumentPipelineExecutionLog)], indirect=True)
def test_deal_document_data_notion(sqlite_session: Session) -> None:
    service = RagPipelineTransformService()
    dataset = _dataset(id="d1", pipeline_id="p1")
    doc = _document(
        id="doc1",
        dataset_id="d1",
        data_source_type="notion_import",
        data_source_info=(
            '{"notion_workspace_id":"ws1","notion_page_id":"page1","notion_page_icon":"icon1",'
            '"type":"page","last_edited_time":12345}'
        ),
        name="Notion Doc",
    )
    sqlite_session.add(doc)
    sqlite_session.commit()

    service._deal_document_data(dataset, sqlite_session)
    sqlite_session.flush()

    assert doc.data_source_type == "online_document"
    assert doc.data_source_info is not None
    assert "page1" in doc.data_source_info
    log = sqlite_session.scalar(select(DocumentPipelineExecutionLog))
    assert log is not None
    assert log.document_id == doc.id


@pytest.mark.parametrize(("provider", "node_id"), [("firecrawl", "1752565402678"), ("jinareader", "1752491761974")])
@pytest.mark.parametrize("sqlite_session", [(Document, DocumentPipelineExecutionLog)], indirect=True)
def test_deal_document_data_website(sqlite_session: Session, provider: str, node_id: str) -> None:
    service = RagPipelineTransformService()
    dataset = _dataset(id="d1", pipeline_id="p1")
    doc = _document(
        id="doc1",
        dataset_id="d1",
        data_source_type="website_crawl",
        data_source_info=f'{{"url":"https://example.com","provider":"{provider}"}}',
        name="Web Doc",
    )
    sqlite_session.add(doc)
    sqlite_session.commit()

    service._deal_document_data(dataset, sqlite_session)
    sqlite_session.flush()

    assert doc.data_source_type == "website_crawl"
    assert doc.data_source_info is not None
    assert "example.com" in doc.data_source_info
    log = sqlite_session.scalar(select(DocumentPipelineExecutionLog))
    assert log is not None
    assert log.datasource_node_id == node_id


# --- transform_dataset complex flow ---


@pytest.mark.parametrize("sqlite_session", [(Dataset,)], indirect=True)
def test_transform_dataset_full_flow(mocker: MockerFixture, sqlite_session: Session) -> None:
    service = RagPipelineTransformService()
    dataset = _dataset(
        id="d1",
        tenant_id="t1",
        name="D",
        description="d",
        pipeline_id=None,
        runtime_mode=None,
        provider="vendor",
        data_source_type="upload_file",
        indexing_technique="high_quality",
        chunk_structure="text_model",
        retrieval_model=RetrievalSetting(search_method=RetrievalMethod.SEMANTIC_SEARCH, top_k=3),
        embedding_model="m1",
        embedding_model_provider="p1",
    )

    sqlite_session.add(dataset)
    sqlite_session.commit()

    mocker.patch.object(service, "_deal_dependencies")
    deal_document_data = mocker.patch.object(service, "_deal_document_data")

    pipeline = _pipeline()
    create_pipeline = mocker.patch.object(service, "_create_pipeline", return_value=pipeline)

    result = service.transform_dataset(dataset, "user-1", sqlite_session)

    assert result["pipeline_id"] == "p-new"
    assert dataset.runtime_mode == "rag_pipeline"
    assert dataset.chunk_structure == "text_model"
    assert create_pipeline.call_args.kwargs == {
        "tenant_id": "t1",
        "account_id": "user-1",
        "session": sqlite_session,
    }
    deal_document_data.assert_called_once_with(dataset, sqlite_session)


@pytest.mark.parametrize("sqlite_session", [(Dataset,)], indirect=True)
def test_transform_dataset_raises_for_unsupported_doc_form_after_pipeline_create(
    mocker: MockerFixture, sqlite_session: Session
) -> None:
    service = RagPipelineTransformService()
    dataset = _dataset(
        id="d1",
        tenant_id="t1",
        name="D",
        description="d",
        pipeline_id=None,
        runtime_mode=None,
        provider="vendor",
        data_source_type="upload_file",
        indexing_technique="high_quality",
        chunk_structure="unsupported",
        retrieval_model=None,
    )
    sqlite_session.add(dataset)
    sqlite_session.commit()
    mocker.patch.object(service, "_get_transform_yaml", return_value={"workflow": {"graph": {"nodes": []}}})
    mocker.patch.object(service, "_deal_dependencies")
    mocker.patch.object(service, "_create_pipeline", return_value=_pipeline())

    with pytest.raises(ValueError, match="Unsupported doc form"):
        service.transform_dataset(dataset, "user-1", sqlite_session)


@pytest.mark.parametrize("sqlite_session", [(Dataset,)], indirect=True)
def test_transform_dataset_raises_when_transform_yaml_missing_workflow(
    mocker: MockerFixture, sqlite_session: Session
) -> None:
    service = RagPipelineTransformService()
    dataset = _dataset(
        id="d1",
        tenant_id="t1",
        name="D",
        description="d",
        pipeline_id=None,
        runtime_mode=None,
        provider="vendor",
        data_source_type="upload_file",
        indexing_technique="high_quality",
        chunk_structure="text_model",
        retrieval_model=None,
    )
    sqlite_session.add(dataset)
    sqlite_session.commit()
    mocker.patch.object(service, "_get_transform_yaml", return_value={})
    mocker.patch.object(service, "_deal_dependencies")

    with pytest.raises(ValueError, match="Missing workflow data for rag pipeline"):
        service.transform_dataset(dataset, "user-1", sqlite_session)


@pytest.mark.parametrize("sqlite_session", [()], indirect=True)
def test_create_pipeline_raises_when_workflow_data_missing(sqlite_session: Session) -> None:
    service = RagPipelineTransformService()

    with pytest.raises(ValueError, match="Missing workflow data for rag pipeline"):
        service._create_pipeline(
            {"rag_pipeline": {"name": "N"}},
            tenant_id="tenant-1",
            account_id="user-1",
            session=sqlite_session,
        )


@pytest.mark.parametrize("sqlite_session", [(Document, DocumentPipelineExecutionLog, UploadFile)], indirect=True)
def test_deal_document_data_upload_file_with_existing_file(sqlite_session: Session) -> None:
    service = RagPipelineTransformService()
    dataset = _dataset(id="d1", pipeline_id="p1")
    document = _document(
        id="doc-1",
        dataset_id="d1",
        data_source_type="upload_file",
        data_source_info='{"upload_file_id":"file-1"}',
        name="Doc",
    )
    sqlite_session.add_all([document, _upload_file()])
    sqlite_session.commit()

    service._deal_document_data(dataset, sqlite_session)
    sqlite_session.flush()

    assert document.data_source_type == "local_file"
    assert document.data_source_info is not None
    assert "real_file_id" in document.data_source_info
    log = sqlite_session.scalar(select(DocumentPipelineExecutionLog))
    assert log is not None
    assert log.document_id == document.id


@pytest.mark.parametrize(
    ("document_tenant_id", "upload_file_tenant_id"),
    [("tenant-2", "tenant-1"), ("tenant-1", "tenant-2")],
)
@pytest.mark.parametrize("sqlite_session", [(Document, DocumentPipelineExecutionLog, UploadFile)], indirect=True)
def test_deal_document_data_scopes_documents_and_upload_files_to_dataset_tenant(
    sqlite_session: Session,
    document_tenant_id: str,
    upload_file_tenant_id: str,
) -> None:
    service = RagPipelineTransformService()
    dataset = _dataset(id="d1", tenant_id="tenant-1", pipeline_id="p1")
    document = _document(
        id="doc-1",
        tenant_id=document_tenant_id,
        dataset_id="d1",
        data_source_type="upload_file",
        data_source_info='{"upload_file_id":"file-1"}',
    )
    sqlite_session.add_all([document, _upload_file(tenant_id=upload_file_tenant_id)])
    sqlite_session.commit()

    service._deal_document_data(dataset, sqlite_session)
    sqlite_session.flush()

    assert document.data_source_type == DataSourceType.UPLOAD_FILE
    assert sqlite_session.scalar(select(DocumentPipelineExecutionLog)) is None


def _make_service() -> RagPipelineTransformService:
    return RagPipelineTransformService.__new__(RagPipelineTransformService)


def test_deal_dependencies_skips_marketplace_when_disabled(
    mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    apply_config_overrides(monkeypatch, MARKETPLACE_ENABLED=False)
    installer = mocker.patch("services.rag_pipeline.rag_pipeline_transform_service.PluginInstaller").return_value
    installer.list_plugins.return_value = list[object]()
    mocker.patch("services.rag_pipeline.rag_pipeline_transform_service.PluginMigration")
    install_call = mocker.patch(
        "services.rag_pipeline.rag_pipeline_transform_service.PluginService.install_from_marketplace_pkg"
    )

    pipeline_yaml = {
        "dependencies": [
            {
                "type": "marketplace",
                "value": {"plugin_unique_identifier": "langgenius/openai:1.0.0@abc"},
            }
        ]
    }

    service = _make_service()
    with caplog.at_level(logging.WARNING):
        service._deal_dependencies(pipeline_yaml, "tenant-1")

    install_call.assert_not_called()
    assert any("Marketplace disabled" in rec.message for rec in caplog.records)


def test_deal_dependencies_installs_when_enabled(mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    apply_config_overrides(monkeypatch, MARKETPLACE_ENABLED=True)
    installer = mocker.patch("services.rag_pipeline.rag_pipeline_transform_service.PluginInstaller").return_value
    installer.list_plugins.return_value = list[object]()
    migration = mocker.patch("services.rag_pipeline.rag_pipeline_transform_service.PluginMigration").return_value
    migration._fetch_latest_package_identifier.return_value = "langgenius/openai:1.0.0@abc"
    install_call = mocker.patch(
        "services.rag_pipeline.rag_pipeline_transform_service.PluginService.install_from_marketplace_pkg"
    )

    pipeline_yaml = {
        "dependencies": [
            {
                "type": "marketplace",
                "value": {"plugin_unique_identifier": "langgenius/openai:1.0.0@abc"},
            }
        ]
    }

    service = _make_service()
    service._deal_dependencies(pipeline_yaml, "tenant-1")

    install_call.assert_called_once_with("tenant-1", ["langgenius/openai:1.0.0@abc"])
