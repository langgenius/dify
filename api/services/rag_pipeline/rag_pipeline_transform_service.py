"""Prepare dataset conversion outside the transaction that binds its pipeline."""

from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import Any, Protocol

import yaml

from constants import DOCUMENT_EXTENSIONS
from core.rag.index_processor.constant.index_type import IndexStructureType, IndexTechniqueType
from machinery.context import RequestContext
from services.entities.knowledge_entities.rag_pipeline_entities import KnowledgeConfiguration, RetrievalSetting
from services.knowledge.dataset_access import DatasetAccess
from services.knowledge.entities.resource_scope import DatasetRef
from services.rag_pipeline.entity.workflow import WEBSITE_NODES, TransformSource

_TEMPLATE_PREFIXES = {"upload_file": "file", "website_crawl": "website-crawl", "notion_import": "notion"}


class DatasetConversionStore(Protocol):
    def source(self, ref: DatasetRef) -> TransformSource: ...
    def document_sources(self, ref: DatasetRef) -> tuple[set[str], set[str]]: ...
    def bind(
        self,
        ref: DatasetRef,
        actor_id: str,
        expected: TransformSource,
        template: dict[str, Any] | None,
        retrieval_model: dict[str, Any] | None,
    ) -> str: ...


class RagPipelineTransformService:
    def __init__(
        self,
        store: DatasetConversionStore,
        access: DatasetAccess,
        provision: Callable[[dict[str, Any], RequestContext], None],
    ) -> None:
        self._store = store
        self._access = access
        self._provision = provision

    def transform_dataset(self, context: RequestContext, dataset_id: str) -> dict[str, str]:
        """Admit the dataset, prepare its graph, then bind at most one pipeline to it."""
        self._access.require_accessible(context, dataset_id)
        ref = DatasetRef(context.active_workspace_id, dataset_id)
        source = self._store.source(ref)
        pipeline_id = source.pipeline_id
        if pipeline_id is None:
            if source.provider != "vendor":
                raise ValueError("External dataset is not supported")
            retrieval = None
            template = None
            if source.doc_form and (source.datasource_type or source.indexing_technique):
                kinds, providers = self._store.document_sources(ref)
                if source.datasource_type:
                    kinds.add(source.datasource_type)
                template = _conversion_template(source.doc_form, source.indexing_technique, kinds, providers)
                retrieval = _apply_dataset_settings(template, source)
                self._provision(template, context)
            pipeline_id = self._store.bind(ref, context.account_id, source, template, retrieval)
        return {"dataset_id": dataset_id, "pipeline_id": pipeline_id, "status": "success"}


def _conversion_template(
    doc_form: str, indexing_technique: str | None, kinds: set[str], website_providers: set[str]
) -> dict[str, Any]:
    """Build one graph covering the dataset source and the sources used by its existing documents."""
    if not kinds or kinds.difference(_TEMPLATE_PREFIXES):
        raise ValueError("Unsupported datasource type")
    if website_providers.difference(WEBSITE_NODES):
        raise ValueError("Website sources have no matching conversion template")

    # The file template already merges extracted text before chunking. The website template
    # does the same for crawler output. Notion supplies text directly to either aggregator.
    templates = {
        kind: load_transform_template(doc_form, kind, indexing_technique)
        for kind in ("upload_file", "website_crawl", "notion_import")
        if kind in kinds
    }
    if "watercrawl" in website_providers:
        _add_watercrawl(templates["website_crawl"])
    base, *additional = templates.values()
    for donor in additional:
        _merge_text_sources(base, donor)
    return base


def _merge_text_sources(base: dict[str, Any], donor: dict[str, Any]) -> None:
    """Connect the donor's text-producing datasources to the base template's chunker input."""
    workflow = base["workflow"]
    graph = workflow["graph"]
    aggregator = next(n for n in graph["nodes"] if n["data"]["type"] == "variable-aggregator")
    source_workflow = donor["workflow"]
    sources = [n for n in source_workflow["graph"]["nodes"] if n["data"]["type"] == "datasource"]
    source_ids = {node["id"] for node in sources}
    bottom = max(node["position"]["y"] + node.get("height", 100) for node in graph["nodes"])
    for node in sources:
        bottom += 100
        position = {"x": aggregator["position"]["x"] - 320, "y": bottom}
        node.update(position=position, positionAbsolute=position.copy())
        bottom += node.get("height", 100)
        graph["nodes"].append(node)
        edge = next(e for e in source_workflow["graph"]["edges"] if e["source"] == node["id"])
        graph["edges"].append(
            {
                **edge,
                "id": f"{node['id']}-source-{aggregator['id']}-target",
                "target": aggregator["id"],
                "data": {**edge["data"], "targetType": "variable-aggregator"},
            }
        )
        aggregator["data"]["variables"].append([node["id"], "content"])
    workflow["rag_pipeline_variables"].extend(
        variable
        for variable in source_workflow["rag_pipeline_variables"]
        if variable["belong_to_node_id"] in source_ids
    )
    base["dependencies"].extend(dep for dep in donor["dependencies"] if dep not in base["dependencies"])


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
    """Prepare publishable index nodes from dataset settings. Invalid nodes fail before provisioning or binding."""
    retrieval = None
    for node in template["workflow"]["graph"]["nodes"]:
        data = node["data"]
        if (
            data.get("type") == "datasource"
            and data.get("provider_type") == "local_file"
            and (extensions := data.get("fileExtensions"))
        ):
            data["fileExtensions"] = [ext.lower() for ext in extensions if ext in DOCUMENT_EXTENSIONS]
        elif data.get("type") == "knowledge-index":
            data["retrieval_model"] = RetrievalSetting.from_dataset(
                source.retrieval_model or data["retrieval_model"], source.indexing_technique
            )
            if source.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
                data["embedding_model"] = source.embedding_model or ""
                data["embedding_model_provider"] = source.embedding_model_provider or ""
            elif source.indexing_technique == IndexTechniqueType.ECONOMY:
                data["keyword_number"] = source.keyword_number
            if source.summary_index_setting:
                data["summary_index_setting"] = source.summary_index_setting
            configuration = KnowledgeConfiguration.model_validate(data)
            retrieval = configuration.retrieval_model.model_dump(exclude_unset=source.retrieval_model is not None)
            data.update(configuration.model_dump(exclude={"retrieval_model"}), retrieval_model=retrieval)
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
