"""Infrastructure adapters for indexing estimates."""

import logging
from collections.abc import Mapping, Sequence
from typing import cast

from configs import dify_config
from core.app.apps.exc import ModerationInvocationError
from core.credit_usage import CreditUsageCreatedBy
from core.entities.knowledge_entities import IndexingEstimate, PreviewDetail, QAPreviewDetail
from core.errors.error import LLMBadRequestError, ProviderTokenNotInitError
from core.model_context import with_credit_usage_created_by
from core.model_manager import ModelManager
from core.plugin.impl.exc import PluginDaemonClientSideError
from enums import DeploymentEdition
from enums.knowledge import IndexTechniqueType
from extensions.ext_storage import storage
from graphon.model_runtime.entities.model_entities import ModelType
from libs.datetime_utils import naive_utc_now
from services.credentials.refresh import CredentialRefreshUnavailableError
from services.entities.upload_file import CreatedUploadArtifact
from services.extraction.contracts import ExtractSetting
from services.extraction.images import ExtractionImageFileStore, ExtractionImages, ExtractionImageWriter
from services.extraction.processor import ExtractProcessor, WebsitePageReader
from services.file_service import FileService
from services.knowledge.entities.index_settings import SummaryIndexSettingDict
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.adapters.index_processor import IndexProcessorFactory
from services.knowledge.indexing.estimate import (
    EstimateDatasetReader,
    IndexingEstimateExecutionError,
    IndexingEstimateProviderUnavailableError,
)

logger = logging.getLogger(__name__)


class IndexingEstimateAdapter:
    """Extract previews without depending on the document indexing execution flow."""

    def __init__(
        self,
        *,
        images: ExtractionImageFileStore,
        datasets: EstimateDatasetReader,
        files: FileService,
        website: WebsitePageReader,
    ) -> None:
        self._images = images

        self._datasets = datasets
        self._files = files
        self._website = website

    @with_credit_usage_created_by(CreditUsageCreatedBy.KNOWLEDGE_INDEXING)
    def run(
        self,
        tenant_id: str,
        extract_settings: list[ExtractSetting],
        tmp_processing_rule: Mapping[str, object],
        doc_form: str | None = None,
        doc_language: str = "English",
        dataset_id: str | None = None,
        indexing_technique: str = "economy",
    ) -> IndexingEstimate:
        """Run an estimate, preserving terminal moderation errors and translating ordinary infrastructure failures."""
        try:
            return self._estimate(
                tenant_id, extract_settings, tmp_processing_rule, doc_form, doc_language, dataset_id, indexing_technique
            )
        except (LLMBadRequestError, ProviderTokenNotInitError, PluginDaemonClientSideError) as error:
            raise IndexingEstimateProviderUnavailableError(error.description) from error
        except (CredentialRefreshUnavailableError, ModerationInvocationError):
            raise
        except Exception as error:
            raise IndexingEstimateExecutionError(str(error)) from error

    def _estimate(
        self,
        tenant_id: str,
        extract_settings: list[ExtractSetting],
        processing_rule: Mapping[str, object],
        doc_form: str | None,
        doc_language: str,
        dataset_id: str | None,
        indexing_technique: str,
    ) -> IndexingEstimate:
        if (
            dify_config.DEPLOYMENT_EDITION == DeploymentEdition.CLOUD
            and len(extract_settings) > dify_config.BATCH_UPLOAD_LIMIT
        ):
            raise ValueError(f"You have reached the batch upload limit of {dify_config.BATCH_UPLOAD_LIMIT}.")

        self._validate_embedding_model(tenant_id, dataset_id, indexing_technique)
        processor = IndexProcessorFactory(doc_form, files=self._files).init_index_processor()
        previews: list[PreviewDetail] = []
        qa_previews: list[QAPreviewDetail] = []
        total_segments = 0
        # Stage extracted images until all preview transformations succeed.
        # FileService uploads created during transform commit independently and
        # are tracked separately below.
        created_artifacts: dict[str, CreatedUploadArtifact] = {}
        created_published_file_ids: list[str] = []
        commit_started = False

        def record_artifact(artifact: CreatedUploadArtifact) -> None:
            created_artifacts[artifact.id] = artifact

        try:
            images = ExtractionImages(self._images)
            for setting in extract_settings:
                image_writer = (
                    ExtractionImageWriter(
                        files=images,
                        tenant_id=setting.upload_file.tenant_id,
                        user_id=setting.upload_file.created_by,
                        source_file_id=setting.upload_file.id,
                        storage_type=dify_config.STORAGE_TYPE,
                        files_url=dify_config.FILES_URL,
                        save_blob=storage.save,
                        on_artifact_created=record_artifact,
                        clock=naive_utc_now,
                    )
                    if setting.upload_file is not None
                    else None
                )
                extraction = ExtractProcessor.extract(
                    setting,
                    is_automatic=processing_rule["mode"] in ("automatic", "hierarchical"),
                    image_writer=image_writer,
                    website_pages=self._website,
                )
                created_artifacts.update((artifact.id, artifact) for artifact in extraction.created_upload_artifacts)
                documents = processor.transform(
                    extraction.documents,
                    current_user=None,
                    process_rule={"mode": processing_rule["mode"], "rules": processing_rule.get("rules")},
                    tenant_id=tenant_id,
                    doc_language=doc_language,
                    preview=True,
                    uploads=images,
                    on_upload_file_created=created_published_file_ids.append,
                )
                total_segments += len(documents)
                for document in documents:
                    if doc_form == "qa_model":
                        if len(qa_previews) < 10:
                            qa_previews.append(
                                QAPreviewDetail(
                                    question=document.page_content,
                                    answer=document.metadata.get("answer") or "",
                                )
                            )
                    elif len(previews) < 10:
                        preview = PreviewDetail(content=document.page_content)
                        if document.children:
                            preview.child_chunks = [child.page_content for child in document.children]
                        previews.append(preview)
            # A commit exception has an unknown outcome. From this point,
            # cleanup must use the published file identity, never the raw key.
            commit_started = True
            images.publish()
        except Exception:
            self._cleanup_preview_uploads(tenant_id=tenant_id, file_ids=created_published_file_ids)
            if commit_started:
                self._cleanup_preview_uploads(tenant_id=tenant_id, file_ids=tuple(created_artifacts))
            else:
                self._cleanup_uncommitted_artifacts(tuple(created_artifacts.values()))
            raise
        else:
            self._cleanup_preview_uploads(
                tenant_id=tenant_id,
                file_ids=(*created_artifacts, *created_published_file_ids),
            )

        if doc_form == "qa_model":
            return IndexingEstimate(total_segments=total_segments * 20, qa_preview=qa_previews, preview=[])
        summary = processing_rule.get("summary_index_setting")
        if isinstance(summary, Mapping) and summary.get("enable") and previews:
            previews = processor.generate_summary_preview(
                tenant_id, previews, cast(SummaryIndexSettingDict, summary), doc_language, files=self._files
            )
        return IndexingEstimate(total_segments=total_segments, preview=previews)

    def _cleanup_preview_uploads(self, *, tenant_id: str, file_ids: Sequence[str]) -> None:
        for file_id in dict.fromkeys(file_ids):
            try:
                self._files.delete_file(tenant_id=tenant_id, file_id=file_id)
            except Exception:
                logger.exception("Delete image file failed while estimating indexing, upload_file_id: %s", file_id)

    def _cleanup_uncommitted_artifacts(self, artifacts: Sequence[CreatedUploadArtifact]) -> None:
        for artifact in {artifact.key: artifact for artifact in artifacts}.values():
            try:
                self._files.delete_uncommitted_artifact(artifact=artifact)
            except Exception:
                logger.exception(
                    "Failed to clean uncommitted preview artifact: file_id=%s, key=%s",
                    artifact.id,
                    artifact.key,
                )

    def _validate_embedding_model(self, tenant_id: str, dataset_id: str | None, technique: str) -> None:
        provider = None
        model_name = None
        if dataset_id:
            dataset = self._datasets.get_estimate_record(DatasetRef(tenant_id=tenant_id, dataset_id=dataset_id))
            if dataset is None:
                raise ValueError("Dataset not found.")
            if dataset.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
                technique = IndexTechniqueType.HIGH_QUALITY
            provider, model_name = dataset.embedding_model_provider, dataset.embedding_model
        if technique != IndexTechniqueType.HIGH_QUALITY:
            return
        manager = ModelManager.for_tenant(tenant_id=tenant_id)
        if provider:
            if not model_name:
                raise ValueError("Embedding model is not configured.")
            manager.get_model_instance(
                tenant_id=tenant_id, provider=provider, model_type=ModelType.TEXT_EMBEDDING, model=model_name
            )
        else:
            manager.get_default_model_instance(tenant_id=tenant_id, model_type=ModelType.TEXT_EMBEDDING)
