"""Shared interface for document transformation and index maintenance."""

import logging
import mimetypes
import os
import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, NotRequired, TypedDict
from urllib.parse import unquote, urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session
from werkzeug.http import parse_options_header

from configs import dify_config
from core.entities.knowledge_entities import PreviewDetail
from core.file import remote_fetcher
from core.rag.index_processor.constant.doc_type import DocType
from core.rag.models.document import AttachmentDocument, Document
from core.rag.splitter.fixed_text_splitter import (
    EnhanceRecursiveCharacterTextSplitter,
    FixedRecursiveCharacterTextSplitter,
)
from core.rag.splitter.text_splitter import TextSplitter
from enums.creator import CreatorUserRole
from extensions.ext_storage import storage
from models import Account, ToolFile
from models.dataset import Dataset, DatasetProcessRule
from models.dataset import Document as DatasetDocument
from models.model import UploadFile
from services.entities.upload_file import FileUploadActor, UploadFileRecord
from services.file_service import UploadFileCreator

if TYPE_CHECKING:
    from core.model_manager import ModelInstance
    from core.rag.datasource.vdb.vector_factory import Vector


type LoadVectorFactory = Callable[[Dataset, Session], Vector]


class SummaryIndexSettingDict(TypedDict):
    enable: bool
    model_name: NotRequired[str]
    model_provider_name: NotRequired[str]
    summary_prompt: NotRequired[str]


class BaseIndexProcessor(ABC):
    """Transform extracted documents and maintain their indexes."""

    def __init__(
        self, *, files: UploadFileCreator | None = None, load_vector_factory: LoadVectorFactory | None = None
    ) -> None:
        """Build vectors only for high-quality loads, using the dataset's backend by default."""
        self._files = files
        self._load_vector_factory = load_vector_factory

    @property
    def files(self) -> UploadFileCreator:
        if self._files is None:
            raise RuntimeError("file creator is required when indexing remote or tool images")
        return self._files

    @abstractmethod
    def transform(
        self,
        documents: list[Document],
        current_user: Account | None = None,
        *,
        process_rule: Mapping[str, object],
        tenant_id: str,
        on_upload_file_created: Callable[[str], None],
        session: Session,
        embedding_model_instance: "ModelInstance | None" = None,
        doc_language: str = "English",
        preview: bool = False,
    ) -> list[Document]:
        raise NotImplementedError

    @abstractmethod
    def generate_summary_preview(
        self,
        tenant_id: str,
        preview_texts: list[PreviewDetail],
        summary_index_setting: SummaryIndexSettingDict,
        doc_language: str | None = None,
        *,
        session: Session,
    ) -> list[PreviewDetail]:
        """
        For each segment in preview_texts, generate a summary using LLM and attach it to the segment.
        The summary can be stored in a new attribute, e.g., summary.
        This method should be implemented by subclasses.

        Args:
            tenant_id: Tenant ID
            preview_texts: List of preview details to generate summaries for
            summary_index_setting: Summary index configuration
            doc_language: Optional document language to ensure summary is generated in the correct language
            session: SQLAlchemy session used for summary image lookups
        """
        raise NotImplementedError

    @abstractmethod
    def load(
        self,
        dataset: Dataset,
        documents: list[Document],
        multimodal_documents: list[AttachmentDocument] | None = None,
        with_keywords: bool = True,
        *,
        session: Session,
    ) -> None:
        raise NotImplementedError

    @abstractmethod
    def clean(
        self,
        dataset: Dataset,
        node_ids: list[str] | None,
        with_keywords: bool = True,
        *,
        session: Session,
        delete_summaries: bool = False,
        delete_child_chunks: bool = False,
        precomputed_child_node_ids: list[str] | None = None,
    ) -> None:
        raise NotImplementedError

    @abstractmethod
    def index(self, dataset: Dataset, document: DatasetDocument, chunks: Any, session: Session) -> None:
        raise NotImplementedError

    @abstractmethod
    def format_preview(self, chunks: Any) -> Mapping[str, Any]:
        raise NotImplementedError

    def _sync_graph_index(self, dataset: Dataset, documents: list[Document], *, session: Session) -> None:
        """Extract entities/relations for freshly indexed chunks.

        No-op unless the dataset has knowledge-graph indexing enabled. Failures
        are contained inside the service so the vector/keyword index is never
        rolled back because extraction was unavailable.
        """
        from core.rag.graph.graph_index_service import GraphIndexService

        GraphIndexService.build_for_documents(dataset, documents, session=session)

    def _clean_graph_index(self, dataset: Dataset, node_ids: list[str] | None, *, session: Session) -> None:
        """Drop the graph facts sourced from the given chunks, or the whole graph."""
        from core.rag.graph.graph_index_service import GraphIndexService

        if node_ids:
            GraphIndexService.delete_by_index_node_ids(dataset, node_ids, session=session)
        else:
            GraphIndexService.delete_all(dataset, session=session)

    def _get_splitter(
        self,
        processing_rule_mode: str,
        max_tokens: int,
        chunk_overlap: int,
        separator: str,
        embedding_model_instance: "ModelInstance | None",
    ) -> TextSplitter:
        """
        Get the NodeParser object according to the processing rule.
        """
        character_splitter: TextSplitter
        if processing_rule_mode in ["custom", "hierarchical"]:
            # The user-defined segmentation rule
            max_segmentation_tokens_length = dify_config.INDEXING_MAX_SEGMENTATION_TOKENS_LENGTH
            if max_tokens < 50 or max_tokens > max_segmentation_tokens_length:
                raise ValueError(f"Custom segment length should be between 50 and {max_segmentation_tokens_length}.")

            if separator:
                separator = separator.replace("\\n", "\n")

            character_splitter = FixedRecursiveCharacterTextSplitter.from_encoder(
                chunk_size=max_tokens,
                chunk_overlap=chunk_overlap,
                fixed_separator=separator,
                separators=["\n\n", "。", ". ", " ", ""],
                embedding_model_instance=embedding_model_instance,
            )
        else:
            # Automatic segmentation
            character_splitter = EnhanceRecursiveCharacterTextSplitter.from_encoder(
                chunk_size=DatasetProcessRule.AUTOMATIC_RULES["segmentation"]["max_tokens"],
                chunk_overlap=DatasetProcessRule.AUTOMATIC_RULES["segmentation"]["chunk_overlap"],
                separators=["\n\n", "。", ". ", " ", ""],
                embedding_model_instance=embedding_model_instance,
            )

        return character_splitter

    def _get_content_files(
        self,
        document: Document,
        current_user: Account | None = None,
        *,
        tenant_id: str,
        session: Session,
        on_upload_file_created: Callable[[str], None] | None = None,
    ) -> list[AttachmentDocument]:
        """
        Get the content files from the document.
        """
        multi_model_documents: list[AttachmentDocument] = []
        text = document.page_content
        images = self._extract_markdown_images(text)
        if not images:
            return multi_model_documents
        upload_file_id_list = []
        created_upload_files: dict[str, UploadFileRecord] = {}

        for image in images:
            # Collect all upload_file_ids including duplicates to preserve occurrence count

            # For data before v0.10.0
            pattern = r"/files/([a-f0-9\-]+)/image-preview(?:\?.*?)?"
            match = re.search(pattern, image)
            if match:
                upload_file_id = match.group(1)
                upload_file_id_list.append(upload_file_id)
                continue

            # For data after v0.10.0
            pattern = r"/files/([a-f0-9\-]+)/file-preview(?:\?.*?)?"
            match = re.search(pattern, image)
            if match:
                upload_file_id = match.group(1)
                upload_file_id_list.append(upload_file_id)
                continue

            # For tools directory - direct file formats (e.g., .png, .jpg, etc.)
            # Match URL including any query parameters up to common URL boundaries (space, parenthesis, quotes)
            pattern = r"/files/tools/([a-f0-9\-]+)\.([a-zA-Z0-9]+)(?:\?[^\s\)\"\']*)?"
            match = re.search(pattern, image)
            if match:
                if current_user:
                    tool_file_id = match.group(1)
                    upload_file = self._download_tool_file(
                        tool_file_id,
                        current_user,
                        tenant_id=tenant_id,
                        session=session,
                    )
                    if upload_file:
                        if on_upload_file_created is not None:
                            on_upload_file_created(upload_file.id)
                        created_upload_files[upload_file.id] = upload_file
                        upload_file_id_list.append(upload_file.id)
                continue
            if current_user:
                image_url = image.split(" ")[0]
                try:
                    parsed_url = urlparse(image_url)
                except ValueError:
                    logging.debug("Skipping malformed image reference: %s", image_url)
                    continue
                if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
                    logging.debug("Skipping non-HTTP image reference: %s", image_url)
                    continue
                upload_file = self._download_image(image_url, current_user, tenant_id=tenant_id)
                if upload_file:
                    if on_upload_file_created is not None:
                        on_upload_file_created(upload_file.id)
                    created_upload_files[upload_file.id] = upload_file
                    upload_file_id_list.append(upload_file.id)

        if not upload_file_id_list:
            return multi_model_documents

        # Get unique IDs for database query
        unique_upload_file_ids = set(upload_file_id_list).difference(created_upload_files)
        upload_files = session.scalars(
            select(UploadFile).where(
                UploadFile.tenant_id == tenant_id,
                UploadFile.id.in_(unique_upload_file_ids),
            )
        ).all()

        # Do not reload newly uploaded records through the caller's older transaction snapshot.
        upload_file_names = {upload_file.id: upload_file.name for upload_file in upload_files}
        upload_file_names.update((file.id, file.name) for file in created_upload_files.values())

        # Create a Document for each occurrence (including duplicates)
        for upload_file_id in upload_file_id_list:
            upload_file_name = upload_file_names.get(upload_file_id)
            if upload_file_name is not None:
                multi_model_documents.append(
                    AttachmentDocument(
                        page_content=upload_file_name,
                        metadata={
                            "doc_id": upload_file_id,
                            "doc_hash": "",
                            "document_id": document.metadata.get("document_id"),
                            "dataset_id": document.metadata.get("dataset_id"),
                            "doc_type": DocType.IMAGE,
                        },
                    )
                )
        return multi_model_documents

    def _extract_markdown_images(self, text: str) -> list[str]:
        """
        Extract the markdown images from the text.
        """
        pattern = r"!\[.*?\]\((.*?)\)"
        return re.findall(pattern, text)

    def _download_image(self, image_url: str, current_user: Account, *, tenant_id: str) -> UploadFileRecord | None:
        """
        Download the image from the URL.
        Image size must not exceed 2MB.
        """
        max_image_size = dify_config.ATTACHMENT_IMAGE_FILE_SIZE_LIMIT * 1024 * 1024
        download_timeout = dify_config.ATTACHMENT_IMAGE_DOWNLOAD_TIMEOUT

        try:
            # Download with timeout
            response = remote_fetcher.make_request("GET", image_url, timeout=download_timeout)
            response.raise_for_status()

            # Check Content-Length header if available
            content_length = response.headers.get("Content-Length")
            if content_length and int(content_length) > max_image_size:
                logging.warning("Image from %s exceeds 2MB limit (size: %s bytes)", image_url, content_length)
                return None

            filename = None

            content_disposition = response.headers.get("content-disposition")
            if content_disposition:
                _, params = parse_options_header(content_disposition)
                if "filename" in params:
                    # Werkzeug decodes filename*; preserve literal percent escapes in the result.
                    filename = params["filename"]

            if not filename:
                parsed_url = urlparse(image_url)
                # Decode percent-encoded characters in the URL path.
                path = unquote(parsed_url.path)
                filename = os.path.basename(path)

            if not filename:
                filename = "downloaded_image_file"

            name, current_ext = os.path.splitext(filename)

            content_type = response.headers.get("content-type", "").split(";")[0].strip()

            real_ext = mimetypes.guess_extension(content_type)

            if not current_ext and real_ext or current_ext in [".php", ".jsp", ".asp", ".html"] and real_ext:
                filename = f"{name}{real_ext}"
            # Download content with size limit
            blob = b""
            for chunk in response.iter_bytes(chunk_size=8192):
                blob += chunk
                if len(blob) > max_image_size:
                    logging.warning("Image from %s exceeds 2MB limit during download", image_url)
                    return None

            if not blob:
                logging.warning("Image from %s is empty", image_url)
                return None

            upload_file = self.files.upload_file(
                actor=FileUploadActor(id=current_user.id, creator_role=CreatorUserRole.ACCOUNT),
                tenant_id=tenant_id,
                filename=filename,
                content=blob,
                mimetype=content_type,
            )
            return upload_file
        except httpx.TimeoutException:
            logging.warning("Timeout downloading image from %s after %s seconds", image_url, download_timeout)
            return None
        except httpx.RequestError as e:
            logging.warning("Error downloading image from %s: %s", image_url, str(e))
            return None
        except Exception:
            logging.warning("Unexpected error downloading image from %s", image_url, exc_info=True)
            return None

    def _download_tool_file(
        self,
        tool_file_id: str,
        current_user: Account,
        *,
        tenant_id: str,
        session: Session,
    ) -> UploadFileRecord | None:
        """
        Download the tool file from the ID.
        """
        tool_file = session.scalar(
            select(ToolFile).where(ToolFile.id == tool_file_id, ToolFile.tenant_id == tenant_id).limit(1)
        )
        if not tool_file:
            return None
        blob = storage.load_once(tool_file.file_key)
        upload_file = self.files.upload_file(
            actor=FileUploadActor(id=current_user.id, creator_role=CreatorUserRole.ACCOUNT),
            tenant_id=tenant_id,
            filename=tool_file.name,
            content=blob,
            mimetype=tool_file.mimetype,
        )
        return upload_file
