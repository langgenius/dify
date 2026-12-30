"""Standalone-only Graphon node. Dataset selection and authorization stay in the API."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, override

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.entities.base_node_data import BaseNodeData
from graphon.enums import BuiltinNodeTypes
from graphon.model_runtime.entities.llm_entities import LLMUsage
from graphon.node_events import NodeRunResult
from graphon.nodes.base.node import Node
from pydantic import BaseModel

from .knowledge_retrieval import run_retrieval


class SearchData(BaseNodeData):
    query_variable_selector: tuple[str, ...]
    query_attachment_selector: tuple[str, ...] | None = None


class Citation(BaseModel):
    title: str
    content: str
    summary: str | None
    metadata: dict[str, Any]


@dataclass(frozen=True)
class SearchResult:
    sources: list[Citation]
    usage: LLMUsage


class HostKnowledgeNode(Node[SearchData]):
    node_type = BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL

    def __init__(
        self,
        *args,
        retrieve: Callable[[rt.KnowledgeQuery], rt.KnowledgeResult],
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self._retrieve = retrieve

    @classmethod
    @override
    def version(cls) -> str:
        return "1"

    def _search(self, variables: dict[str, Any]) -> SearchResult:
        response = self._retrieve(
            rt.KnowledgeQuery(
                node_id=self.id,
                query=variables["query"],
                file_ids=[f.related_id for f in variables.get("attachments", ()) if f.related_id],
            )
        )
        sources = []
        for index, r in enumerate(response.records, 1):
            meta: dict[str, Any] = {
                "_source": "knowledge",
                "dataset_id": r.dataset_id,
                "dataset_name": r.dataset_name,
                "document_id": r.document_id,
                "document_name": r.document_name,
                "segment_id": r.segment_id or None,
                "data_source_type": r.data_source_type,
                "score": r.score,
                "retriever_from": "workflow",
                "position": index,
            }
            if r.metadata_json:
                meta["doc_metadata"] = json.loads(r.metadata_json)
            sources.append(
                Citation(
                    title=r.title,
                    content=r.content,
                    summary=r.summary if r.HasField("summary") else None,
                    metadata=meta,
                )
            )
        return SearchResult(sources, LLMUsage.empty_usage())

    @override
    def _run(self) -> NodeRunResult:
        return run_retrieval(
            self.runtime_state.variable_pool,
            self.node_data.query_variable_selector,
            self.node_data.query_attachment_selector,
            self._search,
        )
