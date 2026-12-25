"""Shared knowledge values independent of persistence models."""

from enum import StrEnum, auto
from typing import Literal


class ProcessRuleMode(StrEnum):
    """Dataset process-rule mode."""

    AUTOMATIC = "automatic"
    CUSTOM = "custom"
    HIERARCHICAL = "hierarchical"


class DocumentCreatedFrom(StrEnum):
    """Source of a document-creation request."""

    WEB = "web"
    API = "api"
    RAG_PIPELINE = "rag-pipeline"


class KnowledgeProviderFailure(StrEnum):
    UNINITIALIZED = "uninitialized"
    QUOTA = "quota"
    UNSUPPORTED = "unsupported"


class KeyWordType(StrEnum):
    JIEBA = "jieba"


class BuiltInField(StrEnum):
    document_name = auto()
    uploader = auto()
    upload_date = auto()
    last_update_date = auto()
    source = auto()


class MetadataDataSource(StrEnum):
    upload_file = "file_upload"
    website_crawl = "website"
    notion_import = "notion"
    local_file = "file_upload"
    online_document = "online_document"
    online_drive = "online_drive"


class DocType(StrEnum):
    TEXT = "text"
    IMAGE = "image"


class IndexStructureType(StrEnum):
    PARAGRAPH_INDEX = "text_model"
    QA_INDEX = "qa_model"
    PARENT_CHILD_INDEX = "hierarchical_model"


class IndexTechniqueType(StrEnum):
    ECONOMY = "economy"
    HIGH_QUALITY = "high_quality"


class QueryType(StrEnum):
    TEXT_QUERY = "text_query"
    IMAGE_QUERY = "image_query"


class RerankMode(StrEnum):
    RERANKING_MODEL = "reranking_model"
    WEIGHTED_SCORE = "weighted_score"


class RetrievalMethod(StrEnum):
    SEMANTIC_SEARCH = "semantic_search"
    FULL_TEXT_SEARCH = "full_text_search"
    HYBRID_SEARCH = "hybrid_search"
    KEYWORD_SEARCH = "keyword_search"

    @staticmethod
    def is_support_semantic_search(retrieval_method: str) -> bool:
        return retrieval_method in {RetrievalMethod.SEMANTIC_SEARCH, RetrievalMethod.HYBRID_SEARCH}

    @staticmethod
    def is_support_fulltext_search(retrieval_method: str) -> bool:
        return retrieval_method in {RetrievalMethod.FULL_TEXT_SEARCH, RetrievalMethod.HYBRID_SEARCH}


type PreProcessingRuleKey = Literal["remove_stopwords", "remove_extra_spaces", "remove_urls_emails"]
