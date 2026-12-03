"""Prepare dataset conversion outside the transaction that binds its pipeline."""

from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import Any, Protocol

import yaml

from constants import DOCUMENT_EXTENSIONS
from core.rag.index_processor.constant.index_type import IndexStructureType, IndexTechniqueType
from core.rag.retrieval.retrieval_methods import RetrievalMethod
from machinery.context import RequestContext
from services.entities.knowledge_entities.rag_pipeline_entities import KnowledgeConfiguration, RetrievalSetting
from services.knowledge.dataset_access import DatasetAccess
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.contracts import StoredSource
from services.rag_pipeline.entity.workflow import WEBSITE_NODES, ConvertedWebsite, TransformSource

_TEMPLATE_PREFIXES = {"upload_file": "file", "website_crawl": "website-crawl", "notion_import": "notion"}


class DatasetConversionStore(Protocol):
    def source(self, ref: DatasetRef) -> TransformSource: ...
    def websites(self, ref: DatasetRef) -> list[StoredSource]: ...
    def bind(
        self,
        ref: DatasetRef,
        actor_id: str,
        expected: TransformSource,
        template: dict[str, Any] | None,
        retrieval_model: dict[str, Any] | None,
        websites: dict[str, ConvertedWebsite],
    ) -> str: ...


class RagPipelineTransformService:
    def __init__(
        self,
        store: DatasetConversionStore,
        access: DatasetAccess,
        provision: Callable[[dict[str, Any], RequestContext], None],
        read_page: Callable[[StoredSource], str],
    ) -> None:
        self._store = store
        self._access = access
        self._provision = provision
        self._read_page = read_page

    def transform_dataset(self, context: RequestContext, dataset_id: str) -> dict[str, str]:
        """Admit the dataset, prepare its graph, then bind at most one pipeline to it."""
        self._access.require_accessible(context, dataset_id)
        ref = DatasetRef(context.active_workspace_id, dataset_id)
        source = self._store.source(ref)
        pipeline_id = source.pipeline_id
        if pipeline_id is None:
            if source.provider != "vendor":
                raise ValueError("External dataset is not supported")
            retrieval = source.retrieval_model
            template = None
            websites: dict[str, ConvertedWebsite] = {}
            if source.doc_form and (source.datasource_type or source.indexing_technique):
                template = load_transform_template(source.doc_form, source.datasource_type, source.indexing_technique)
                pages = self._store.websites(ref)
                providers = {str((page.source_info or {}).get("provider")) for page in pages}
                if providers.difference(WEBSITE_NODES) or (pages and source.datasource_type != "website_crawl"):
                    raise ValueError("Website sources have no matching conversion template")
                if "watercrawl" in providers:
                    _add_watercrawl(template)
                for page in pages:
                    info = dict(page.source_info or {})
                    body = info.get("content") or self._read_page(page)
                    if not isinstance(body, str) or not body.strip():
                        raise ValueError("Website source content is unavailable")
                    websites[page.document_ref.document_id] = ConvertedWebsite(info, body)
                retrieval = _apply_dataset_settings(template, source)
                self._provision(template, context)
            pipeline_id = self._store.bind(ref, context.account_id, source, template, retrieval, websites)
        return {"dataset_id": dataset_id, "pipeline_id": pipeline_id, "status": "success"}


def _add_watercrawl(template: dict[str, Any]) -> None:
    """Connect the WaterCrawl plugin to the website template's existing content aggregator."""
    workflow = template["workflow"]
    graph = workflow["graph"]
    jina_id, water_id = WEBSITE_NODES["jinareader"], WEBSITE_NODES["watercrawl"]
    node = deepcopy(next(n for n in graph["nodes"] if n["id"] == jina_id))
    node["id"] = water_id
    node["data"].update(
        title="WaterCrawl",
        datasource_label="WaterCrawl",
        datasource_name="crawl",
        provider_name="watercrawl",
        plugin_id="watercrawl/watercrawl_datasource",
        datasource_parameters={"url": {"type": "variable", "value": ["rag", water_id, "watercrawl_url"]}},
    )
    for position in ("position", "positionAbsolute"):
        node[position]["y"] += 180
    graph["nodes"].append(node)
    edge = next(e for e in graph["edges"] if e["source"] == jina_id)
    graph["edges"].append({**edge, "id": edge["id"].replace(jina_id, water_id), "source": water_id})
    aggregator = next(n["data"] for n in graph["nodes"] if n["id"] == edge["target"])
    aggregator["variables"].append([water_id, "content"])
    variables = workflow["rag_pipeline_variables"]
    url = next(v for v in variables if v["belong_to_node_id"] == jina_id and v["variable"] == "jina_url")
    variables.append({**url, "variable": "watercrawl_url", "belong_to_node_id": water_id})
    template["dependencies"].append(
        {"type": "marketplace", "value": {"plugin_unique_identifier": "watercrawl/watercrawl_datasource"}}
    )


def _apply_dataset_settings(template: dict[str, Any], source: TransformSource) -> dict[str, Any] | None:
    """Apply the dataset settings to the shipped graph and return the retrieval configuration to persist."""
    retrieval = source.retrieval_model
    for node in template["workflow"]["graph"]["nodes"]:
        data = node["data"]
        if (
            data.get("type") == "datasource"
            and data.get("provider_type") == "local_file"
            and (extensions := data.get("fileExtensions"))
        ):
            data["fileExtensions"] = [ext.lower() for ext in extensions if ext in DOCUMENT_EXTENSIONS]
        elif data.get("type") == "knowledge-index":
            configuration = KnowledgeConfiguration.model_validate(data)
            if source.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
                configuration.embedding_model = source.embedding_model or ""
                configuration.embedding_model_provider = source.embedding_model_provider or ""
            if retrieval:
                configuration.retrieval_model = RetrievalSetting.model_validate(retrieval)
            if source.indexing_technique == IndexTechniqueType.ECONOMY:
                configuration.keyword_number = source.keyword_number
                configuration.retrieval_model.search_method = RetrievalMethod.KEYWORD_SEARCH
            retrieval = configuration.retrieval_model.model_dump()
            if source.summary_index_setting:
                configuration.summary_index_setting = source.summary_index_setting
            data.update(configuration.model_dump())
    return retrieval


def load_transform_template(
    doc_form: str, datasource_type: str | None, indexing_technique: str | None
) -> dict[str, Any]:
    """Load the shipped template matching a supported legacy dataset configuration."""
    if datasource_type not in _TEMPLATE_PREFIXES:
        raise ValueError("Unsupported datasource type")
    if doc_form == IndexStructureType.PARENT_CHILD_INDEX:
        suffix = "parentchild"
    elif doc_form == IndexStructureType.PARAGRAPH_INDEX:
        if indexing_technique not in (IndexTechniqueType.HIGH_QUALITY, IndexTechniqueType.ECONOMY):
            raise ValueError("Unsupported indexing technique")
        suffix = "general-high-quality" if indexing_technique == IndexTechniqueType.HIGH_QUALITY else "general-economy"
    else:
        raise ValueError("Unsupported doc form")
    path = Path(__file__).parent / "transform" / f"{_TEMPLATE_PREFIXES[datasource_type]}-{suffix}.yml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))
