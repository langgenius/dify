"""Paragraph index processor."""

import contextlib
import logging
import re
import uuid
from collections.abc import Callable, Mapping
from contextlib import nullcontext
from typing import Any, TypedDict, cast, override

from core.app.apps.exc import ModerationInvocationError
from core.app.file_access import DatabaseFileAccessController
from core.credit_usage import CreditUsageCreatedBy
from core.entities.knowledge_entities import PreviewDetail
from core.llm_generator.prompts import DEFAULT_GENERATOR_SUMMARY_PROMPT
from core.model_context import with_credit_usage_created_by
from core.model_manager import ModelManager
from core.tools.utils.text_processing_utils import remove_leading_symbols
from enums.knowledge import DocType, IndexStructureType, IndexTechniqueType
from extensions.ext_login import load_account
from factories.file_factory import build_from_mapping
from graphon.file import File, FileTransferMethod, FileType, file_manager
from graphon.model_runtime.entities.llm_entities import LLMResult, LLMUsage
from graphon.model_runtime.entities.message_entities import (
    ImagePromptMessageContent,
    PromptMessage,
    PromptMessageContentUnionTypes,
    TextPromptMessageContent,
    UserPromptMessage,
)
from graphon.model_runtime.entities.model_entities import ModelFeature, ModelType
from graphon.nodes.llm.reasoning import split_reasoning
from libs import helper
from models.account import Account
from models.dataset import Dataset, DatasetProcessRule
from models.dataset import Document as DatasetDocument
from services.extraction.images import IndexFiles
from services.knowledge.embedding.token_counter import calculate_segment_token_counts
from services.knowledge.embedding.vector import Vector
from services.knowledge.entities.document import AttachmentDocument, Document, MultimodalGeneralStructureChunk
from services.knowledge.entities.index_settings import SummaryIndexSettingDict
from services.knowledge.entities.processing import Rule
from services.knowledge.indexing.adapters.cleanup import update_index_keywords
from services.knowledge.indexing.adapters.index_processor_base import (
    BaseIndexProcessor,
    IndexMaintenance,
    PipelineSegments,
    PreviewFiles,
)
from services.knowledge.indexing.cleaning import CleanProcessor
from services.knowledge.indexing.contracts import IndexDataset
from services.knowledge.keyword.jieba import Jieba

logger = logging.getLogger(__name__)


_file_access_controller = DatabaseFileAccessController()


class ParagraphFormatPreviewDict(TypedDict):
    chunk_structure: str
    preview: list[dict[str, Any]]
    total_segments: int


class ParagraphIndexProcessor(BaseIndexProcessor):
    @override
    def transform(
        self,
        documents: list[Document],
        current_user: Account | None = None,
        *,
        process_rule: Mapping[str, object],
        tenant_id: str,
        on_upload_file_created: Callable[[str], None],
        uploads: IndexFiles,
        doc_language: str = "English",
        preview: bool = False,
    ) -> list[Document]:
        if not process_rule:
            raise ValueError("No process rule found.")
        mode = process_rule.get("mode")
        if not isinstance(mode, str):
            raise ValueError("Invalid process rule mode.")
        if mode == "automatic":
            automatic_rule = DatasetProcessRule.AUTOMATIC_RULES
            rules = Rule.model_validate(automatic_rule)
        else:
            if not process_rule.get("rules"):
                raise ValueError("No rules found in process rule.")
            rules = Rule.model_validate(process_rule.get("rules"))
        # Split the text documents into nodes.
        if not rules.segmentation:
            raise ValueError("No segmentation found in rules.")
        splitter = self._get_splitter(
            processing_rule_mode=mode,
            max_tokens=rules.segmentation.max_tokens,
            chunk_overlap=rules.segmentation.chunk_overlap,
            separator=rules.segmentation.separator,
        )
        all_documents = []
        for document in documents:
            # document clean
            document_text = CleanProcessor.clean(document.page_content, dict(process_rule))
            document.page_content = document_text
            # parse document to nodes
            document_nodes = splitter.split_documents([document])
            split_documents = []
            for document_node in document_nodes:
                if document_node.page_content.strip():
                    doc_id = str(uuid.uuid4())
                    hash = helper.generate_text_hash(document_node.page_content)
                    if document_node.metadata is not None:
                        document_node.metadata["doc_id"] = doc_id
                        document_node.metadata["doc_hash"] = hash
                    multimodal_documents = (
                        self._get_content_files(
                            document_node,
                            current_user,
                            tenant_id=tenant_id,
                            uploads=uploads,
                            on_upload_file_created=on_upload_file_created,
                        )
                        if document_node.metadata
                        else None
                    )
                    if multimodal_documents:
                        document_node.attachments = multimodal_documents
                    # delete Splitter character
                    page_content = remove_leading_symbols(document_node.page_content).strip()
                    if len(page_content) > 0:
                        document_node.page_content = page_content
                        split_documents.append(document_node)
            all_documents.extend(split_documents)
        return all_documents

    @override
    def load(
        self,
        dataset: Dataset | IndexDataset,
        documents: list[Document],
        multimodal_documents: list[AttachmentDocument] | None = None,
        with_keywords: bool = True,
        *,
        upload_file_keys: dict[str, str] | None = None,
        maintenance: IndexMaintenance,
    ) -> str | None:
        if dataset.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
            vector = maintenance.vector(dataset)
            vector.create(documents)
            if multimodal_documents and dataset.is_multimodal:
                vector.create_multimodal(multimodal_documents, upload_file_keys=upload_file_keys)
            return vector.initial_index_struct
        if with_keywords:
            keyword = Jieba(dataset)
            keyword.update_texts(documents, maintenance.keywords)
        return None

    @override
    def _clean(
        self,
        dataset: Dataset | IndexDataset,
        node_ids: list[str] | None,
        with_keywords: bool = True,
        *,
        maintenance: IndexMaintenance,
        delete_child_chunks: bool = False,
        precomputed_child_node_ids: list[str] | None = None,
    ) -> None:
        if dataset.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
            vector = maintenance.vector(dataset)
            if node_ids is not None:
                vector.delete_by_ids(node_ids)
            else:
                vector.delete()
            with_keywords = False
        if with_keywords:
            keyword = Jieba(dataset)
            if node_ids is not None:
                keyword.update_texts([], maintenance.keywords, deleted_ids=node_ids)
            else:
                keyword.delete(commit_deletion=lambda: maintenance.keywords.delete_keyword_table(dataset))

    @override
    def index(
        self,
        dataset: Dataset,
        document: DatasetDocument,
        chunks: Any,
        store: PipelineSegments,
        *,
        uploads: IndexFiles,
        replace_existing: bool = False,
    ) -> None:
        documents: list[Any] = []
        all_multimodal_documents: list[Any] = []
        if isinstance(chunks, list):
            for content in chunks:
                metadata = {
                    "dataset_id": dataset.id,
                    "document_id": document.id,
                    "doc_id": str(uuid.uuid4()),
                    "doc_hash": helper.generate_text_hash(content),
                }
                doc = Document(page_content=content, metadata=metadata)
                attachments = self._get_content_files(doc, tenant_id=dataset.tenant_id, uploads=uploads)
                if attachments:
                    doc.attachments = attachments
                    all_multimodal_documents.extend(attachments)
                documents.append(doc)
        else:
            multimodal_general_structure = MultimodalGeneralStructureChunk.model_validate(chunks)
            for general_chunk in multimodal_general_structure.general_chunks:
                metadata = {
                    "dataset_id": dataset.id,
                    "document_id": document.id,
                    "doc_id": str(uuid.uuid4()),
                    "doc_hash": helper.generate_text_hash(general_chunk.content),
                }
                doc = Document(page_content=general_chunk.content, metadata=metadata)
                if general_chunk.files:
                    attachments = []
                    for file in general_chunk.files:
                        file_metadata = {
                            "doc_id": file.id,
                            "doc_hash": "",
                            "document_id": document.id,
                            "dataset_id": dataset.id,
                            "doc_type": DocType.IMAGE,
                        }
                        file_document = AttachmentDocument(
                            page_content=file.filename or "image_file", metadata=file_metadata
                        )
                        attachments.append(file_document)
                        all_multimodal_documents.append(file_document)
                    doc.attachments = attachments
                else:
                    account = load_account(document.created_by)
                    if not account:
                        raise ValueError("Invalid account")
                    doc.attachments = self._get_content_files(
                        doc,
                        current_user=account,
                        tenant_id=dataset.tenant_id,
                        uploads=uploads,
                    )
                    if doc.attachments:
                        all_multimodal_documents.extend(doc.attachments)
                documents.append(doc)
        if replace_existing and not documents:
            raise ValueError("Cannot replace a document with empty chunks")
        if documents:
            token_counts = calculate_segment_token_counts(dataset=dataset, documents=documents)
            store.save_pipeline_chunks(
                dataset, document, chunks=documents, token_counts=token_counts, replace_existing=replace_existing
            )
            if dataset.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
                vector = Vector(dataset, vector_type=store.vector_route(dataset))
                vector.create(documents)
                if all_multimodal_documents and dataset.is_multimodal:
                    files = uploads.get_files(
                        tenant_id=dataset.tenant_id,
                        file_ids=[str(item.metadata["doc_id"]) for item in all_multimodal_documents],
                    )
                    vector.create_multimodal(
                        all_multimodal_documents, upload_file_keys={key: file.key for key, file in files.items()}
                    )
            elif dataset.indexing_technique == IndexTechniqueType.ECONOMY:
                update_index_keywords(IndexDataset.model_validate(dataset), documents, store)

    @override
    def format_preview(self, chunks: Any) -> ParagraphFormatPreviewDict:
        if isinstance(chunks, list):
            preview = []
            for content in chunks:
                preview.append({"content": content})
            result: ParagraphFormatPreviewDict = {
                "chunk_structure": IndexStructureType.PARAGRAPH_INDEX,
                "preview": preview,
                "total_segments": len(chunks),
            }
            return result
        else:
            raise ValueError("Chunks is not a list")

    @override
    def generate_summary_preview(
        self,
        tenant_id: str,
        preview_texts: list[PreviewDetail],
        summary_index_setting: SummaryIndexSettingDict,
        doc_language: str | None = None,
        *,
        files: PreviewFiles,
    ) -> list[PreviewDetail]:
        """
        For each segment, concurrently call generate_summary to generate a summary
        and write it to the summary attribute of PreviewDetail.
        In preview mode, failures raise rather than returning partial previews.
        Moderation failures retain their original type for the HTTP error mapping.
        """
        import concurrent.futures

        from flask import current_app

        # Capture Flask app context for worker threads
        flask_app = None
        try:
            flask_app = current_app._get_current_object()  # type: ignore
        except RuntimeError:
            logger.warning("No Flask application context available, summary generation may fail")

        def process(preview: PreviewDetail) -> None:
            """Generate summary for a single preview item."""
            with flask_app.app_context() if flask_app else nullcontext():
                summary, _ = self.generate_summary(
                    tenant_id,
                    preview.content,
                    summary_index_setting,
                    document_language=doc_language,
                    files=files,
                )
                preview.summary = summary

        # Generate summaries concurrently using ThreadPoolExecutor
        # Set a reasonable timeout to prevent hanging (60 seconds per chunk, max 5 minutes total)
        timeout_seconds = min(300, 60 * len(preview_texts))
        errors: list[Exception] = []

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(10, len(preview_texts))) as executor:
            futures = [executor.submit(process, preview) for preview in preview_texts]
            # Wait for all tasks to complete with timeout
            done, not_done = concurrent.futures.wait(futures, timeout=timeout_seconds)

            # Cancel tasks that didn't complete in time
            if not_done:
                timeout_error_msg = (
                    f"Summary generation timeout: {len(not_done)} chunks did not complete within {timeout_seconds}s"
                )
                logger.warning("%s. Cancelling remaining tasks...", timeout_error_msg)
                # In preview mode, timeout is also an error
                errors.append(TimeoutError(timeout_error_msg))
                for future in not_done:
                    future.cancel()
                # Wait a bit for cancellation to take effect
                concurrent.futures.wait(not_done, timeout=5)

            # Collect exceptions from completed futures
            for future in done:
                try:
                    future.result()  # This will raise any exception that occurred
                except Exception as e:
                    logger.exception("Error in summary generation future")
                    errors.append(e)

        # In preview mode (indexing-estimate), if there are any errors, fail the request
        if errors:
            for error in errors:
                if isinstance(error, ModerationInvocationError):
                    raise error
            error_messages = [str(e) for e in errors]
            error_summary = (
                f"Failed to generate summaries for {len(errors)} chunk(s). "
                f"Errors: {'; '.join(error_messages[:3])}"  # Show first 3 errors
            )
            if len(errors) > 3:
                error_summary += f" (and {len(errors) - 3} more)"
            logger.error("Summary generation failed in preview mode: %s", error_summary)
            raise ValueError(error_summary)

        return preview_texts

    @staticmethod
    def generate_summary(
        tenant_id: str,
        text: str,
        summary_index_setting: SummaryIndexSettingDict | None = None,
        document_language: str | None = None,
        *,
        files: PreviewFiles,
    ) -> tuple[str, LLMUsage]:
        """
        Summarize preview text using its embedded file references for vision models.
        Stored segments supply their authorized image loader through generate_summary_from_inputs.
        """

        return ParagraphIndexProcessor.generate_summary_from_inputs(
            tenant_id,
            text,
            summary_index_setting,
            document_language=document_language,
            image_loader=lambda: ParagraphIndexProcessor._extract_images_from_text(tenant_id, text, files),
        )

    @staticmethod
    @with_credit_usage_created_by(CreditUsageCreatedBy.KNOWLEDGE_INDEXING)
    def generate_summary_from_inputs(
        tenant_id: str,
        text: str,
        summary_index_setting: SummaryIndexSettingDict | None,
        *,
        document_language: str | None,
        image_loader: Callable[[], list[File]],
    ) -> tuple[str, LLMUsage]:
        """Generate summary text with model reasoning removed.

        Requires enabled settings naming a provider and model. The image loader
        materializes images only for vision-capable models. Returns cleaned text
        and the original LLMUsage object; output containing only reasoning returns
        empty text for the caller to handle. Invalid settings or a response other
        than LLMResult raise ValueError.
        """
        if not summary_index_setting or not summary_index_setting.get("enable"):
            raise ValueError("summary_index_setting is required and must be enabled to generate summary.")

        model_name = summary_index_setting.get("model_name")
        model_provider_name = summary_index_setting.get("model_provider_name")
        summary_prompt = summary_index_setting.get("summary_prompt")

        if (
            not isinstance(model_name, str)
            or not model_name
            or not isinstance(model_provider_name, str)
            or not model_provider_name
        ):
            raise ValueError("model_name and model_provider_name are required in summary_index_setting")

        # Import default summary prompt
        is_default_prompt = False
        if not isinstance(summary_prompt, str) or not summary_prompt:
            summary_prompt = DEFAULT_GENERATOR_SUMMARY_PROMPT
            is_default_prompt = True

        # Format prompt with document language only for default prompt
        # Custom prompts are used as-is to avoid interfering with user-defined templates
        # If document_language is provided, use it; otherwise, use "the same language as the input content"
        # This is especially important for image-only chunks where text is empty or minimal
        if is_default_prompt:
            language_for_prompt = document_language or "the same language as the input content"
            # If default prompt doesn't have {language} placeholder, use it as-is
            with contextlib.suppress(KeyError):
                summary_prompt = summary_prompt.format(language=language_for_prompt)

        model_manager = ModelManager.for_tenant(tenant_id=tenant_id)
        model_instance = model_manager.get_model_instance(
            tenant_id=tenant_id,
            provider=model_provider_name,
            model_type=ModelType.LLM,
            model=model_name,
        )

        # Get model schema to check if vision is supported
        model_schema = model_instance.model_type_instance.get_model_schema(model_name, model_instance.credentials)
        supports_vision = model_schema and model_schema.features and ModelFeature.VISION in model_schema.features

        # Extract images if model supports vision
        image_files = []
        if supports_vision:
            image_files = image_loader()

        # Build prompt messages
        prompt_messages = []

        if image_files:
            # If we have images, create a UserPromptMessage with both text and images
            prompt_message_contents: list[PromptMessageContentUnionTypes] = []

            # Add images first
            for file in image_files:
                try:
                    file_content = file_manager.to_prompt_message_content(
                        file, image_detail_config=ImagePromptMessageContent.DETAIL.LOW
                    )
                    prompt_message_contents.append(file_content)
                except Exception:
                    logger.warning("Failed to convert image file to prompt message content", exc_info=True)
                    continue

            # Add text content
            if prompt_message_contents:  # Only add text if we successfully added images
                prompt_message_contents.append(TextPromptMessageContent(data=f"{summary_prompt}\n{text}"))
                prompt_messages.append(UserPromptMessage(content=prompt_message_contents))
            else:
                # If image conversion failed, fall back to text-only
                prompt = f"{summary_prompt}\n{text}"
                prompt_messages.append(UserPromptMessage(content=prompt))
        else:
            # No images, use simple text prompt
            prompt = f"{summary_prompt}\n{text}"
            prompt_messages.append(UserPromptMessage(content=prompt))

        result = model_instance.invoke_llm(
            prompt_messages=cast(list[PromptMessage], prompt_messages), model_parameters={}, stream=False
        )

        # Type assertion: when stream=False, invoke_llm returns LLMResult, not Generator
        if not isinstance(result, LLMResult):
            raise ValueError("Expected LLMResult when stream=False")

        summary_content, _ = split_reasoning(result.message.get_text_content(), "separated")
        usage = result.usage

        return summary_content, usage

    @staticmethod
    def _extract_images_from_text(tenant_id: str, text: str, files: PreviewFiles) -> list[File]:
        """
        Extract images from markdown text and convert them to File objects.

        Args:
            tenant_id: Tenant ID
            text: Text content that may contain markdown image links

        Returns:
            List of File objects representing images found in the text
        """
        # Extract markdown images using regex pattern
        pattern = r"!\[.*?\]\((.*?)\)"
        images = re.findall(pattern, text)

        if not images:
            return []

        upload_file_id_list = []

        for image in images:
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
            pattern = r"/files/tools/([a-f0-9\-]+)\.([a-zA-Z0-9]+)(?:\?[^\s\)\"\']*)?"
            match = re.search(pattern, image)
            if match:
                # Tool files are handled differently, skip for now
                continue

        if not upload_file_id_list:
            return []

        upload_files = files.get_files(tenant_id=tenant_id, file_ids=upload_file_id_list).values()

        # Create File objects from UploadFile records
        file_objects = []
        for upload_file in upload_files:
            # Only process image files
            if not upload_file.mime_type or "image" not in upload_file.mime_type:
                continue

            mapping = {
                "upload_file_id": upload_file.id,
                "transfer_method": FileTransferMethod.LOCAL_FILE.value,
                "type": FileType.IMAGE.value,
            }

            try:
                file_obj = build_from_mapping(
                    mapping=mapping,
                    tenant_id=tenant_id,
                    access_controller=_file_access_controller,
                )
                file_objects.append(file_obj)
            except Exception:
                logger.warning("Failed to create File object from UploadFile %s", upload_file.id, exc_info=True)
                continue

        return file_objects
